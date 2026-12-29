# backend/app/services/search_providers.py
import asyncio
import logging
import random
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Set

import httpx
from ddgs import DDGS
from ddgs.exceptions import DDGSException, RatelimitException, TimeoutException

from app.config import BRAVE_SEARCH_API_KEY, SEARCH_PROVIDER_ORDER, SERPER_API_KEY
from app.utils import clean_and_validate_url, is_classified_domain

logger = logging.getLogger(__name__)


@dataclass
class ProviderStats:
    name: str
    queries: int = 0
    hits: int = 0
    errors: int = 0
    total_ms: float = 0.0
    cooldown_until: float = 0.0

    def is_available(self) -> bool:
        return time.time() >= self.cooldown_until

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "queries": self.queries,
            "hits": self.hits,
            "errors": self.errors,
            "avg_ms": round(self.total_ms / self.queries, 1) if self.queries else 0.0,
            "on_cooldown": not self.is_available(),
        }


def get_configured_search_providers() -> Dict[str, bool]:
    return {
        "serper": bool(SERPER_API_KEY),
        "brave": bool(BRAVE_SEARCH_API_KEY),
        "ddgs": True,
        "order": list(SEARCH_PROVIDER_ORDER),
    }


def _normalize_hits(raw_hits: List[dict], seen_urls: Set[str]) -> List[dict]:
    out: List[dict] = []
    for h in raw_hits:
        clean_url = clean_and_validate_url(h.get("url") or h.get("href") or "")
        if not clean_url or clean_url in seen_urls or is_classified_domain(clean_url):
            continue
        seen_urls.add(clean_url)
        out.append({
            "title": (h.get("title") or "").strip(),
            "url": clean_url,
            "snippet": (h.get("snippet") or h.get("description") or h.get("body") or "").strip(),
        })
    return out


class SearchRouter:
    """
    Async multi-provider search router with automatic failover and circuit breaker:
    Serper.dev -> Brave Search API -> DDGS (zero-key fallback).
    """

    def __init__(
        self,
        http_client: Optional[httpx.AsyncClient] = None,
        provider_order: Optional[List[str]] = None,
        serper_key: Optional[str] = None,
        brave_key: Optional[str] = None,
        max_concurrency: int = 6,
    ) -> None:
        self._client = http_client
        self._owns_client = http_client is None
        self.serper_key = SERPER_API_KEY if serper_key is None else serper_key
        self.brave_key = BRAVE_SEARCH_API_KEY if brave_key is None else brave_key
        self.order = [p.lower() for p in (provider_order or SEARCH_PROVIDER_ORDER)]
        self._sem = asyncio.Semaphore(max(1, max_concurrency))
        # DDGS rate-limits aggressively; keep it strictly gentler
        self._ddgs_sem = asyncio.Semaphore(2)
        self._ddgs_lock = threading.Lock()
        self._stats: Dict[str, ProviderStats] = {
            "serper": ProviderStats("serper"),
            "brave": ProviderStats("brave"),
            "ddgs": ProviderStats("ddgs"),
        }

    async def __aenter__(self) -> "SearchRouter":
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(10.0, connect=5.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self

    async def __aexit__(self, *_exc) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def stats_summary(self) -> List[dict]:
        return [s.to_dict() for s in self._stats.values() if s.queries > 0 or s.errors > 0]

    def _is_enabled(self, name: str) -> bool:
        if name == "serper":
            return bool(self.serper_key)
        if name == "brave":
            return bool(self.brave_key)
        return name == "ddgs"

    def _cool_down(self, name: str, seconds: float) -> None:
        st = self._stats[name]
        st.cooldown_until = time.time() + seconds

    async def _query_serper(self, query: str, num: int) -> List[dict]:
        assert self._client is not None
        resp = await self._client.post(
            "https://google.serper.dev/search",
            headers={
                "X-API-KEY": self.serper_key,
                "Content-Type": "application/json",
            },
            json={"q": query, "num": max(1, min(num, 20))},
        )
        if resp.status_code in (401, 402, 403, 429):
            cool = 600.0 if resp.status_code in (401, 402, 403) else 90.0
            self._cool_down("serper", cool)
            raise RuntimeError(f"Serper HTTP {resp.status_code}")
        resp.raise_for_status()
        data = resp.json()
        return [
            {
                "title": item.get("title", ""),
                "url": item.get("link", ""),
                "snippet": item.get("snippet", ""),
            }
            for item in data.get("organic", [])
        ]

    async def _query_brave(self, query: str, num: int) -> List[dict]:
        assert self._client is not None
        resp = await self._client.get(
            "https://api.search.brave.com/res/v1/web/search",
            headers={
                "X-Subscription-Token": self.brave_key,
                "Accept": "application/json",
            },
            params={"q": query, "count": max(1, min(num, 20))},
        )
        if resp.status_code in (401, 402, 403, 429):
            cool = 600.0 if resp.status_code in (401, 402, 403) else 90.0
            self._cool_down("brave", cool)
            raise RuntimeError(f"Brave HTTP {resp.status_code}")
        resp.raise_for_status()
        data = resp.json()
        return [
            {
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("description", ""),
            }
            for item in (data.get("web") or {}).get("results", [])
        ]

    def _ddgs_sync_call(self, query: str, num: int) -> List[dict]:
        for backend in ("auto", "lite"):
            try:
                client = DDGS(timeout=7)
                hits = client.text(query, max_results=num, backend=backend)
                if hits:
                    return [
                        {
                            "title": h.get("title", ""),
                            "url": h.get("href", ""),
                            "snippet": h.get("body", ""),
                        }
                        for h in hits
                    ]
            except (RatelimitException, TimeoutException, DDGSException):
                time.sleep(0.4 + random.random() * 0.4)
        return []

    async def _query_ddgs(self, query: str, num: int) -> List[dict]:
        async with self._ddgs_sem:
            return await asyncio.to_thread(self._ddgs_sync_call, query, num)

    async def search_one(
        self,
        query: str,
        max_results: int = 10,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> tuple[List[dict], str]:
        """Runs a single query across providers in failover order. Returns (raw_hits, provider_used)."""
        async with self._sem:
            for name in self.order:
                if not self._is_enabled(name):
                    continue
                st = self._stats.get(name)
                if not st or not st.is_available():
                    continue
                t0 = time.perf_counter()
                try:
                    if name == "serper":
                        hits = await self._query_serper(query, max_results)
                    elif name == "brave":
                        hits = await self._query_brave(query, max_results)
                    else:
                        hits = await self._query_ddgs(query, max_results)
                    dt_ms = (time.perf_counter() - t0) * 1000
                    st.queries += 1
                    st.total_ms += dt_ms
                    st.hits += len(hits)
                    if hits:
                        return hits, name
                except Exception as exc:
                    st.errors += 1
                    if name != "ddgs":
                        self._cool_down(name, 60.0)
                    else:
                        self._cool_down(name, 20.0)
                    if log_fn:
                        log_fn(f"   [SEARCH FALLBACK] {name} failed ({str(exc)[:60]})")
            return [], "none"

    async def search_many(
        self,
        queries: List[str],
        max_results_per_query: int = 10,
        seen_urls: Optional[Set[str]] = None,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> tuple[List[dict], Dict[str, int]]:
        """Executes a batch of queries concurrently, deduplicating URLs cleanly."""
        if seen_urls is None:
            seen_urls = set()

        tasks = [self.search_one(q, max_results=max_results_per_query, log_fn=log_fn) for q in queries]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        collected: List[dict] = []
        provider_counts: Dict[str, int] = {}
        for item in results:
            if isinstance(item, Exception):
                continue
            raw_hits, prov = item
            provider_counts[prov] = provider_counts.get(prov, 0) + 1
            collected.extend(_normalize_hits(raw_hits, seen_urls))

        return collected, provider_counts
