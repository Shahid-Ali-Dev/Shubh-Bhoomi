# backend/app/services/search.py
import time
from typing import Callable, List, Optional, Set

from ddgs import DDGS
from ddgs.exceptions import DDGSException, RatelimitException, TimeoutException

from app.utils import clean_and_validate_url, is_classified_domain


def create_ddgs_client():
    try:
        return DDGS(timeout=7)
    except TypeError:
        return DDGS()


def search_web_snippets(
    queries: List[str],
    max_results: int = 7,
    seen_urls: Optional[Set[str]] = None,
    log_fn: Callable[[str], None] = print,
) -> List[dict]:
    if seen_urls is None:
        seen_urls = set()
    collected: List[dict] = []
    backends = ["auto", "lite"]

    for q_idx, q in enumerate(queries):
        for attempt, backend in enumerate(backends):
            try:
                hits = create_ddgs_client().text(q, max_results=max_results, backend=backend)
                found_any = False
                for h in hits:
                    clean_url = clean_and_validate_url(h.get("href", ""))
                    if not clean_url or clean_url in seen_urls:
                        continue
                    if is_classified_domain(clean_url):
                        continue
                    seen_urls.add(clean_url)
                    collected.append({
                        "title": (h.get("title") or "").strip(),
                        "url": clean_url,
                        "snippet": (h.get("body") or "").strip(),
                    })
                    found_any = True
                if found_any:
                    break
            except (RatelimitException, TimeoutException, DDGSException) as e:
                log_fn(f"   [DDGS WARN] {backend} failed ({str(e)[:50]})")
            if attempt < len(backends) - 1:
                time.sleep(1.0)
        if q_idx < len(queries) - 1:
            time.sleep(0.4)

    return collected