# backend/app/services/async_scraper.py
import asyncio
import html as html_lib
import re
import ssl
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse

import httpx

from app.config import (
    BROWSER_HEADERS,
    COUNTRY_META,
    ENABLE_PLAYWRIGHT,
    MAX_HTML_BYTES,
    PLAYWRIGHT_MAX_CONCURRENCY,
    SCRAPER_CONNECT_TIMEOUT,
    SCRAPER_MAX_CONCURRENCY,
    SCRAPER_PER_DOMAIN_LIMIT,
    SCRAPER_READ_TIMEOUT,
)
from app.services.scraper import (
    DIY_RE,
    SiteContactParser,
    extract_contacts_from_plain_text,
    extract_structured_contacts,
)
from app.services.smart_extractor import (
    BAD_COMPANY_NAMES,
    JUNK_LIVE_BRAND_RE,
    classify_sector_deterministic,
    extract_clean_company_name,
)
from app.services.verifier import lookup_gleif_lei, verify_emails_batch
from app.utils import (
    check_public_url_safety,
    clean_and_validate_url,
    domain_label,
    format_phone,
    is_trade_registry,
    prioritize_emails,
    prioritize_phones,
)

OG_SITE_NAME_RE = re.compile(
    r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']{2,80})["\']',
    re.I,
)
HTML_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)

# Heuristic detecting client-side-rendered SPA shells needing optional Playwright fallback
SPA_SHELL_RE = re.compile(
    r'(?:id=["\'](?:root|__next|app)["\'][^>]*>\s*</div|enable javascript|please turn on javascript|cf-browser-verification)',
    re.I,
)
SOFT_403_TITLE_RE = re.compile(
    r"^\s*(?:403|access\s+denied|forbidden|just\s+a\s+moment[\s.\u2026]*|attention\s+required|error\s+403|blocked|verify\s+you\s+are\s+human)\b",
    re.I,
)
BAD_CONTACT_URL_PARTS = (
    "/cdn-cgi/", "email-protection", "/403", "/wp-login", "/careers",
    "/career/", "/media-contact", "/press-contact", "/ap/signin", "product-category",
)


def _is_ssl_error(exc: BaseException) -> bool:
    if isinstance(exc, ssl.SSLError):
        return True
    cur: Optional[BaseException] = exc
    seen: Set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ssl.SSLError):
            return True
        msg = str(cur).lower()
        if any(k in msg for k in ("certificate_verify_failed", "ssl:", "tlsv1", "handshake failure", "self signed certificate")):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def _is_soft_403(html: str) -> bool:
    if not html:
        return False
    head = html[:12_000]
    tm = HTML_TITLE_RE.search(head)
    if tm and SOFT_403_TITLE_RE.search(html_lib.unescape(re.sub(r"\s+", " ", tm.group(1))).strip()):
        return True
    if len(html) < 20_000 and "enable javascript and cookies to continue" in head.lower():
        return True
    return False


def _alt_candidate_urls(url: str, *, prefer_http: bool = False) -> List[Tuple[str, str]]:
    """Generates bounded alternate host/scheme candidates (www swap, http downgrade)."""
    p = urlparse(url)
    host = (p.netloc or "").strip()
    if not host:
        return []
    path = p.path or "/"
    if p.query:
        path = f"{path}?{p.query}"
    alt_host = host[4:] if host.lower().startswith("www.") else f"www.{host}"
    if p.scheme == "https":
        if prefer_http:
            return [
                ("http_fallback", f"http://{host}{path}"),
                ("www_swap", f"https://{alt_host}{path}"),
                ("http_www_fallback", f"http://{alt_host}{path}"),
            ]
        return [
            ("www_swap", f"https://{alt_host}{path}"),
            ("http_fallback", f"http://{host}{path}"),
            ("http_www_fallback", f"http://{alt_host}{path}"),
        ]
    return [("www_swap", f"http://{alt_host}{path}")]


def _is_path_disallowed_by_robots(robots_text: str, path: str, user_agent: str = "shubhbhoomibot") -> bool:
    """
    Lightweight RFC-9309-faithful robots.txt check.
    Fixes Python urllib.robotparser bugs where:
      - Missing `User-agent: *` (only Googlebot/Bingbot listed) falsely denies everyone
      - Wildcard / query rules like `Disallow: /?` falsely block the root homepage `/`
    """
    ua_low = user_agent.lower()
    groups: List[Tuple[List[str], List[Tuple[str, str]]]] = []
    curr_agents: List[str] = []
    curr_rules: List[Tuple[str, str]] = []

    for raw in robots_text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field_name, value = line.split(":", 1)
        fn = field_name.strip().lower()
        val = value.strip()
        if fn == "user-agent":
            if curr_rules and curr_agents:
                groups.append((curr_agents, curr_rules))
                curr_agents = []
                curr_rules = []
            curr_agents.append(val.lower())
        elif fn in ("allow", "disallow") and curr_agents:
            if val:
                curr_rules.append((fn, val))

    if curr_agents and curr_rules:
        groups.append((curr_agents, curr_rules))

    # Pick exact/prefix agent match first, else `*`
    matched_rules: List[Tuple[str, str]] = []
    for agents, rules in groups:
        if any(a != "*" and (ua_low.startswith(a) or a in ua_low) for a in agents):
            matched_rules.extend(rules)
    if not matched_rules:
        for agents, rules in groups:
            if "*" in agents:
                matched_rules.extend(rules)

    # RFC 9309: no matching group means allowed
    if not matched_rules:
        return False

    best_len = -1
    best_allow = True
    for action, pattern in matched_rules:
        # Ignore malformed query-only disallows when checking a clean path like "/"
        if "?" not in path and ("?" in pattern or pattern == "/*"):
            if pattern == "/*":
                pass
            else:
                continue
        pat_re = "^" + re.escape(pattern).replace(r"\*", ".*")
        if pattern.endswith("$"):
            pat_re = pat_re[:-2] + "$"
        if re.match(pat_re, path):
            plen = len(pattern)
            # Longest match wins; tie breaks to Allow
            if plen > best_len or (plen == best_len and action == "allow"):
                best_len = plen
                best_allow = (action == "allow")

    return not best_allow


@dataclass
class ScrapeTelemetry:
    total_urls: int = 0
    ok: int = 0
    bot_protected: int = 0
    failed: int = 0
    robots_skipped: int = 0
    playwright_used: int = 0
    ssl_fallback_ok: int = 0
    decoding_fallback_ok: int = 0
    alt_url_ok: int = 0
    bytes_read: int = 0
    latencies_ms: List[float] = field(default_factory=list)
    fail_reasons: Dict[str, int] = field(default_factory=dict)

    def record_reason(self, reason: str) -> None:
        self.fail_reasons[reason] = self.fail_reasons.get(reason, 0) + 1

    def to_dict(self) -> dict:
        lats = sorted(self.latencies_ms)
        p50 = lats[len(lats) // 2] if lats else 0.0
        p95 = lats[min(len(lats) - 1, int(len(lats) * 0.95))] if lats else 0.0
        return {
            "total_urls": self.total_urls,
            "ok": self.ok,
            "bot_protected": self.bot_protected,
            "failed": self.failed,
            "robots_skipped": self.robots_skipped,
            "playwright_used": self.playwright_used,
            "ssl_fallback_ok": self.ssl_fallback_ok,
            "decoding_fallback_ok": self.decoding_fallback_ok,
            "alt_url_ok": self.alt_url_ok,
            "bytes_mb": round(self.bytes_read / (1024 * 1024), 2),
            "p50_ms": round(p50, 1),
            "p95_ms": round(p95, 1),
            "fail_reasons": dict(self.fail_reasons),
        }


class DomainRateLimiter:
    """Caps concurrent requests per domain and caches robots.txt & hard-dead hosts."""

    def __init__(self, per_domain: int = SCRAPER_PER_DOMAIN_LIMIT) -> None:
        self._per_domain = max(1, per_domain)
        self._sems: Dict[str, asyncio.Semaphore] = {}
        # Keyed by scheme://netloc so http:// fallback & other subdomains aren't poisoned
        self._dead_origins: Dict[str, float] = {}
        self._robots: Dict[str, Tuple[float, str]] = {}

    def _origin(self, url: str) -> str:
        p = urlparse(url)
        return f"{p.scheme}://{p.netloc}".lower()

    def sem_for(self, url: str) -> asyncio.Semaphore:
        host = domain_label(url) or "_default"
        if host not in self._sems:
            self._sems[host] = asyncio.Semaphore(self._per_domain)
        return self._sems[host]

    def is_dead(self, url: str) -> bool:
        origin = self._origin(url)
        until = self._dead_origins.get(origin, 0.0)
        if until and until > time.time():
            return True
        if until:
            self._dead_origins.pop(origin, None)
        return False

    def mark_dead(self, url: str, ttl_sec: float = 60.0) -> None:
        origin = self._origin(url)
        if origin and "://" in origin:
            self._dead_origins[origin] = time.time() + ttl_sec

    async def is_allowed_robots(self, client: httpx.AsyncClient, url: str) -> bool:
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        now = time.time()
        cached = self._robots.get(base)
        if cached and cached[0] > now:
            txt = cached[1]
            return True if not txt else not _is_path_disallowed_by_robots(txt, path)

        try:
            resp = await client.get(f"{base}/robots.txt", timeout=3.0, follow_redirects=True)
            if resp.status_code == 200 and "text" in (resp.headers.get("content-type") or "").lower():
                txt = resp.text[:40_000]
                self._robots[base] = (now + 1800, txt)
                return not _is_path_disallowed_by_robots(txt, path)
        except Exception:
            pass
        self._robots[base] = (now + 1800, "")
        return True


async def _fetch_with_playwright(url: str, timeout_ms: int = 12000) -> Tuple[int, str, str]:
    """
    Optional headless Chromium fallback for JS-rendered / bot-protected pages.
    Dynamically imported so the app runs cleanly without Playwright installed.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return 0, url, ""

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            context = await browser.new_context(user_agent=BROWSER_HEADERS["User-Agent"])
            page = await context.new_page()
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            await page.wait_for_timeout(1200)
            html = await page.content()
            status = resp.status if resp else 200
            return status, page.url, html[:MAX_HTML_BYTES]
        finally:
            await browser.close()


async def _read_stream_html(resp: httpx.Response, telemetry: ScrapeTelemetry) -> str:
    ctype = (resp.headers.get("content-type") or "").lower()
    if resp.status_code >= 400 or (ctype and "text/html" not in ctype and "application/xhtml" not in ctype):
        return ""
    chunks: List[bytes] = []
    total = 0
    async for chunk in resp.aiter_bytes(chunk_size=16_384):
        chunks.append(chunk)
        total += len(chunk)
        if total >= MAX_HTML_BYTES:
            break
    raw = b"".join(chunks)
    telemetry.bytes_read += len(raw)
    return raw.decode(resp.encoding or "utf-8", errors="ignore")


async def _try_simple_get(
    client: httpx.AsyncClient,
    url: str,
    telemetry: ScrapeTelemetry,
    *,
    identity_encoding: bool = False,
    timeout: Optional[httpx.Timeout] = None,
) -> Tuple[int, str, str]:
    req_headers = {**BROWSER_HEADERS, "Accept-Encoding": "identity"} if identity_encoding else None
    t_out = timeout or httpx.Timeout(9.0, connect=5.0)
    kwargs = {"follow_redirects": True, "timeout": t_out}
    if req_headers is not None:
        kwargs["headers"] = req_headers
    async with client.stream("GET", url, **kwargs) as resp:
        code = resp.status_code
        final_url = str(resp.url) or url
        html = await _read_stream_html(resp, telemetry)
    return code, final_url, html


async def fetch_html_async(
    client: httpx.AsyncClient,
    url: str,
    limiter: DomainRateLimiter,
    telemetry: ScrapeTelemetry,
    allow_playwright: bool = False,
    pw_sem: Optional[asyncio.Semaphore] = None,
    check_robots: bool = True,
    h1_client: Optional[httpx.AsyncClient] = None,
    nossl_client: Optional[httpx.AsyncClient] = None,
    meta_out: Optional[dict] = None,
) -> Tuple[int, str, str, bool]:
    """
    Resilient HTML fetch ladder:
      1. Pooled HTTP/2 client (verify=True)
      2. Shared HTTP/1.1 client (verify=True) — handles protocol resets & timeouts
      3. Accept-Encoding: identity retry on DecodingError (broken server gzip)
      4. Shared SSL-relaxed HTTP/1.1 client (verify=False) ONLY on SSL cert errors
      5. Bounded alternate URL fallback (www swap & https->http downgrade)
    Returns (status_code, final_url, html, used_playwright).
    """
    clean = clean_and_validate_url(url)
    if not clean:
        if meta_out is not None:
            meta_out["reason"] = "invalid_url"
        return 0, url, "", False
    if limiter.is_dead(clean):
        if meta_out is not None:
            meta_out["reason"] = "dns_cached_dead"
        telemetry.record_reason("dns_cached_dead")
        return -5, clean, "", False

    safe_ok, safe_reason = await asyncio.to_thread(check_public_url_safety, clean)
    if not safe_ok:
        # Before giving up on a DNS failure, try www.<host> <-> <host> swap!
        if safe_reason == "dns_fail":
            for label, a_url in _alt_candidate_urls(clean):
                if label != "www_swap":
                    continue
                alt_ok, _ = await asyncio.to_thread(check_public_url_safety, a_url)
                if alt_ok:
                    clean = a_url
                    safe_ok = True
                    break
        if not safe_ok:
            if safe_reason == "dns_fail":
                limiter.mark_dead(clean, ttl_sec=45.0)
            if meta_out is not None:
                meta_out["reason"] = safe_reason
            telemetry.record_reason(safe_reason)
            return (-5 if safe_reason == "dns_fail" else -2), clean, "", False

    if check_robots and not await limiter.is_allowed_robots(client, clean):
        telemetry.robots_skipped += 1
        if meta_out is not None:
            meta_out["reason"] = "robots"
        telemetry.record_reason("robots")
        return 451, clean, "", False

    telemetry.total_urls += 1
    t0 = time.perf_counter()
    # Hard wall-clock budget per URL so dead hosts never stall a batch for 60s+
    deadline = t0 + 16.0
    used_pw = False
    code = 0
    final_url = clean
    html = ""
    reason = "ok"
    ssl_unverified = False
    saw_ssl_err = False
    first_exc: Optional[BaseException] = None

    def _rem_timeout(cap_read: float = 6.5, cap_conn: float = 4.0) -> Optional[httpx.Timeout]:
        rem = deadline - time.perf_counter()
        if rem <= 1.2:
            return None
        r = min(cap_read, rem)
        return httpx.Timeout(r, connect=min(cap_conn, r))

    async with limiter.sem_for(clean):
        # Step 1: Primary pooled HTTP/2 fetch
        try:
            code, final_url, html = await _try_simple_get(
                client,
                clean,
                telemetry,
                timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT),
            )
        except Exception as exc:
            first_exc = exc
            if _is_ssl_error(exc):
                saw_ssl_err = True

        # Step 2: Broken gzip/brotli DecodingError -> retry with Accept-Encoding: identity
        if first_exc is not None and isinstance(first_exc, httpx.DecodingError):
            t_out = _rem_timeout(cap_read=8.0, cap_conn=4.0)
            if t_out is not None:
                target_c = h1_client or client
                try:
                    code, final_url, html = await _try_simple_get(
                        target_c, clean, telemetry, identity_encoding=True, timeout=t_out
                    )
                    first_exc = None
                    reason = "decoding_fallback_ok"
                    telemetry.decoding_fallback_ok += 1
                except Exception as exc2:
                    first_exc = exc2
                    reason = "decoding_error"

        # Step 3: SSL cert chain error -> retry with SSL-relaxed shared client (flagged!)
        if first_exc is not None and saw_ssl_err:
            t_out = _rem_timeout(cap_read=6.5, cap_conn=4.0)
            if nossl_client is not None and t_out is not None:
                try:
                    code, final_url, html = await _try_simple_get(
                        nossl_client, clean, telemetry, timeout=t_out
                    )
                    first_exc = None
                    ssl_unverified = True
                    reason = "ssl_fallback_ok"
                    telemetry.ssl_fallback_ok += 1
                except Exception as exc_ssl:
                    first_exc = exc_ssl
                    reason = "ssl_error"
            else:
                reason = "ssl_error"

        # Step 4: HTTP/1.1 fallback for protocol errors / resets / timeouts / connect errors
        if first_exc is not None and not saw_ssl_err and h1_client is not None and isinstance(
            first_exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError, httpx.ReadError, httpx.TimeoutException)
        ):
            t_out = _rem_timeout(cap_read=6.5, cap_conn=4.0)
            if t_out is not None:
                try:
                    code, final_url, html = await _try_simple_get(h1_client, clean, telemetry, timeout=t_out)
                    first_exc = None
                    reason = "h1_fallback_ok"
                except httpx.DecodingError:
                    t_dec = _rem_timeout(cap_read=6.0, cap_conn=3.5)
                    if t_dec is not None:
                        try:
                            code, final_url, html = await _try_simple_get(
                                h1_client, clean, telemetry, identity_encoding=True, timeout=t_dec
                            )
                            first_exc = None
                            reason = "decoding_fallback_ok"
                            telemetry.decoding_fallback_ok += 1
                        except Exception as exc_dec:
                            first_exc = exc_dec
                            reason = "decoding_error"
                except Exception as exc_h1:
                    if _is_ssl_error(exc_h1):
                        saw_ssl_err = True
                        t_ssl = _rem_timeout(cap_read=6.0, cap_conn=3.5)
                        if nossl_client is not None and t_ssl is not None:
                            try:
                                code, final_url, html = await _try_simple_get(
                                    nossl_client, clean, telemetry, timeout=t_ssl
                                )
                                first_exc = None
                                ssl_unverified = True
                                reason = "ssl_fallback_ok"
                                telemetry.ssl_fallback_ok += 1
                            except Exception as exc_ssl2:
                                first_exc = exc_ssl2
                                reason = "ssl_error"
                    else:
                        first_exc = exc_h1

        # Step 5: Bounded alternate URL fallback (prefer http:// first on SSL/HTTPS failures)
        if first_exc is not None:
            fallback_client = nossl_client or h1_client or client
            for alt_label, alt_url in _alt_candidate_urls(clean, prefer_http=True):
                t_out = _rem_timeout(cap_read=6.0, cap_conn=4.0)
                if t_out is None:
                    break
                alt_safe, _ = await asyncio.to_thread(check_public_url_safety, alt_url, 1)
                if not alt_safe:
                    continue
                try:
                    code, final_url, html = await _try_simple_get(
                        fallback_client, alt_url, telemetry, timeout=t_out
                    )
                    if 0 < code < 400:
                        first_exc = None
                        reason = alt_label
                        if alt_url.startswith("http://") and not final_url.startswith("https://"):
                            ssl_unverified = False
                        telemetry.alt_url_ok += 1
                        break
                except Exception:
                    continue

        # Still failed after full ladder — classify exact reason truthfully
        if first_exc is not None:
            if isinstance(first_exc, httpx.TimeoutException):
                ret_code, reason = -3, "timeout"
            elif _is_ssl_error(first_exc) or (saw_ssl_err and reason == "ssl_error"):
                ret_code, reason = -6, "ssl_error"
            elif isinstance(first_exc, httpx.DecodingError) or reason == "decoding_error":
                ret_code, reason = -7, "decoding_error"
            elif isinstance(first_exc, httpx.RemoteProtocolError):
                ret_code, reason = -1, "protocol_reset"
            elif isinstance(first_exc, httpx.ConnectError):
                ret_code, reason = -1, "connect_error"
            else:
                ret_code, reason = -4, type(first_exc).__name__.lower()

            telemetry.failed += 1
            telemetry.record_reason(reason)
            telemetry.latencies_ms.append((time.perf_counter() - t0) * 1000)
            if meta_out is not None:
                meta_out["reason"] = reason
            return ret_code, clean, "", False

        # Optional Playwright fallback only on bot block or empty SPA shell
        needs_pw = allow_playwright and (
            code in (403, 503) or (code == 200 and len(html) < 4000 and bool(SPA_SHELL_RE.search(html)))
        )
        if needs_pw and pw_sem is not None:
            async with pw_sem:
                try:
                    pw_code, pw_url, pw_html = await _fetch_with_playwright(final_url or clean)
                    if pw_html and pw_code < 400:
                        code, final_url, html = pw_code, pw_url, pw_html
                        used_pw = True
                        telemetry.playwright_used += 1
                except Exception:
                    pass

        # Detect soft-403 / Cloudflare WAF challenge pages that return HTTP 200
        if code == 200 and _is_soft_403(html):
            code = 403
            html = ""
            reason = "waf_403"

        telemetry.latencies_ms.append((time.perf_counter() - t0) * 1000)
        if code < 400:
            telemetry.ok += 1
        elif code in (401, 403, 406, 429):
            telemetry.bot_protected += 1
            reason = f"waf_{code}"
            telemetry.record_reason(reason)
        else:
            telemetry.failed += 1
            reason = f"http_{code}"
            telemetry.record_reason(reason)

        if meta_out is not None:
            meta_out["reason"] = reason
            if ssl_unverified:
                meta_out["ssl_unverified"] = True
        return code, final_url, html, used_pw


def _parse_html_contacts(html: str, url: str, country: str) -> Tuple[str, List[str], Dict[str, str], List[Tuple[int, str]]]:
    parser = SiteContactParser(url, country)
    parser.feed(html)
    text = parser.get_clean_text()
    emails = list(parser.emails)
    phones = dict(parser.phones)
    extract_contacts_from_plain_text(text, emails, phones, country)
    extract_structured_contacts(html, emails, phones, country)
    return text, emails, phones, parser.contact_links


def _merge_phones(target: Dict[str, str], incoming: Dict[str, str]) -> None:
    for d, tag in incoming.items():
        if d in target and target[d] != tag:
            target[d] = "Tel/WA"
        else:
            target[d] = tag


async def scrape_and_audit_buyer_async(
    buyer: dict,
    product_keywords: Tuple[str, ...],
    client: httpx.AsyncClient,
    limiter: DomainRateLimiter,
    telemetry: ScrapeTelemetry,
    allow_playwright: bool = False,
    pw_sem: Optional[asyncio.Semaphore] = None,
    verify_mx: bool = True,
    verify_gleif: bool = False,
    check_robots: bool = True,
    h1_client: Optional[httpx.AsyncClient] = None,
    nossl_client: Optional[httpx.AsyncClient] = None,
) -> dict:
    """
    Fast async website scraper + structured/HTML contact extractor + parallel contact-page fan-out + audit.
    Never triggers nested DDGS searches inside workers (eliminates rate-limit cascades!).
    """
    t0 = time.perf_counter()
    country = buyer["Country"]
    dial_code = COUNTRY_META.get(country, {}).get("dial_code", "")
    emails: List[str] = []
    phones: Dict[str, str] = {}
    notes: List[str] = []
    combined_text_parts: List[str] = []
    contact_page = ""
    used_pw_any = False
    fetch_meta: dict = {}

    seed_contact = buyer.pop("_seed_contact", "")
    extract_contacts_from_plain_text(seed_contact, emails, phones, country)

    url = clean_and_validate_url(buyer.get("Official Website", ""))
    if not url:
        buyer.update({
            "Website Status": "Not Found / Check Manually",
            "Email": "",
            "Phone": "",
            "WhatsApp": "",
            "Contact Page": "",
            "Buyer Fit / Notes": "Website unconfirmed",
            "_fit_score": -4,
            "_http_code": None,
            "_scrape_meta": {"ms": round((time.perf_counter() - t0) * 1000, 1), "reason": "no_url"},
        })
        return buyer

    score = 0
    contact_candidates: List[Tuple[int, str]] = []
    code, final_url, html, used_pw = await fetch_html_async(
        client, url, limiter, telemetry,
        allow_playwright=allow_playwright, pw_sem=pw_sem, check_robots=check_robots,
        h1_client=h1_client, nossl_client=nossl_client, meta_out=fetch_meta,
    )
    used_pw_any = used_pw_any or used_pw
    http_code = code if code > 0 else None

    if 0 < code < 400:
        ssl_tag = " [SSL]" if fetch_meta.get("ssl_unverified") else ""
        js_tag = " [JS]" if used_pw else ""
        buyer["Website Status"] = f"VERIFIED (HTTP {code}){js_tag}{ssl_tag}"
        score += 3
        if html:
            # Upgrade company name & sector from live HTML metadata (skipping template/WAF titles!)
            if buyer.get("_extraction_method") == "deterministic":
                og_m = OG_SITE_NAME_RE.search(html[:25_000])
                title_m = HTML_TITLE_RE.search(html[:25_000])
                live_brand = ""
                if og_m:
                    live_brand = html_lib.unescape(re.sub(r"\s+", " ", og_m.group(1))).strip()
                elif title_m:
                    raw_t = re.sub(r"\s+", " ", title_m.group(1)).strip()
                    live_brand = extract_clean_company_name(raw_t, final_url)
                if (
                    live_brand
                    and 3 <= len(live_brand) <= 65
                    and live_brand.lower().strip(".,!") not in BAD_COMPANY_NAMES
                    and not JUNK_LIVE_BRAND_RE.search(live_brand)
                ):
                    buyer["Company Name"] = live_brand

            text, ems, phs, c_links = _parse_html_contacts(html, final_url, country)
            combined_text_parts.append(text)
            emails.extend(ems)
            _merge_phones(phones, phs)
            contact_candidates = c_links

            if buyer.get("_extraction_method") == "deterministic" and text:
                refined = classify_sector_deterministic(
                    text[:4000], company_name=buyer.get("Company Name", ""), url=final_url
                )
                if refined != "Industrial Chemical Buyer / Distributor":
                    buyer["Industry Sector"] = refined
    elif code in (401, 403, 406, 429):
        buyer["Website Status"] = f"LIVE (Bot-Protected / {code})"
        score += 1
    elif code == 451:
        buyer["Website Status"] = "Skipped (robots.txt)"
        score += 0
    elif code == -3:
        buyer["Website Status"] = "Unreachable / Timeout"
        score -= 3
    elif code == -5:
        buyer["Website Status"] = "Unreachable / DNS"
        score -= 3
    elif code == -6:
        buyer["Website Status"] = "Unreachable / SSL"
        score -= 2
    elif code < 0:
        buyer["Website Status"] = "Unreachable / Check Manually"
        score -= 3
    else:
        buyer["Website Status"] = f"HTTP {code}"
        score -= 2

    # Fan-out top 2 contact/about pages concurrently (instead of sequential blocking!)
    sub_urls: List[str] = []
    base_for_sub = final_url if (0 < code < 400 and final_url) else url
    if contact_candidates:
        seen_c: Set[str] = set()
        for _, c_url in sorted(contact_candidates, key=lambda x: x[0]):
            low_cu = c_url.lower()
            if any(bad in low_cu for bad in BAD_CONTACT_URL_PARTS):
                continue
            if c_url not in seen_c and c_url.rstrip("/") != base_for_sub.rstrip("/"):
                seen_c.add(c_url)
                sub_urls.append(c_url)
        if sub_urls:
            contact_page = sub_urls[0]
    elif buyer["Website Status"].startswith("VERIFIED") and (not emails or not phones):
        sub_urls = [urljoin(base_for_sub, "contact"), urljoin(base_for_sub, "contact-us")]

    ver_src = clean_and_validate_url(buyer.get("Verification Source", ""))
    site_dom = domain_label(url)
    src_dom = domain_label(ver_src)

    fetch_targets: List[str] = []
    if (not emails or not phones) and sub_urls:
        fetch_targets.extend(sub_urls[:2])
    if ver_src and src_dom == site_dom and ver_src.rstrip("/") != base_for_sub.rstrip("/") and ver_src not in fetch_targets:
        fetch_targets.append(ver_src)

    if fetch_targets and buyer["Website Status"].startswith("VERIFIED"):
        sub_results = await asyncio.gather(
            *(
                fetch_html_async(
                    client, t_url, limiter, telemetry,
                    allow_playwright=False, check_robots=check_robots,
                    h1_client=h1_client, nossl_client=nossl_client,
                )
                for t_url in fetch_targets
            ),
            return_exceptions=True,
        )
        for t_url, res in zip(fetch_targets, sub_results):
            if isinstance(res, Exception):
                continue
            s_code, s_final, s_html, _ = res
            if 0 < s_code < 400 and s_html:
                if not contact_page and ("contact" in t_url.lower() or "about" in t_url.lower()):
                    contact_page = s_final
                s_text, s_ems, s_phs, _ = _parse_html_contacts(s_html, s_final, country)
                combined_text_parts.append(s_text)
                emails.extend(s_ems)
                _merge_phones(phones, s_phs)

    best_emails = prioritize_emails(emails, url)
    best_phones = prioritize_phones(phones, country)

    mx_results = await verify_emails_batch(best_emails[:4], check_mx=verify_mx) if best_emails else {}
    if mx_results:
        best_emails = sorted(
            best_emails,
            key=lambda e: (
                0 if mx_results.get(e, {}).get("mx_valid") is True else (2 if mx_results.get(e, {}).get("mx_valid") is False else 1),
                -mx_results.get(e, {}).get("confidence", 0.5),
            ),
        )

    tel_numbers = [format_phone(d) for d, tag in best_phones if "Tel" in tag and format_phone(d)]
    wa_numbers = [format_phone(d) for d, tag in best_phones if "WA" in tag and format_phone(d)]

    buyer["Email"] = best_emails[0] if best_emails else ""
    buyer["Phone"] = "\n".join(tel_numbers[:2])
    buyer["WhatsApp"] = wa_numbers[0] if wa_numbers else ""
    buyer["Contact Page"] = contact_page
    buyer["_all_emails"] = best_emails[:5]
    buyer["_all_phones"] = tel_numbers[:4]
    buyer["_mx_results"] = mx_results
    buyer["_http_code"] = http_code

    if buyer["Email"]:
        em_mx = mx_results.get(buyer["Email"], {}).get("mx_valid")
        if em_mx is True:
            score += 3
            notes.append("MX-verified email")
        elif em_mx is False:
            score -= 1
            notes.append("Email MX invalid")
        else:
            score += 2
    if tel_numbers or wa_numbers:
        score += 2
    if contact_page:
        score += 1

    # Automated HQ & quality audit
    if best_phones and dial_code and not any(d.startswith(dial_code) for d, _ in best_phones):
        foreign_cc = best_phones[0][0][:2]
        notes.append(f"Foreign phone (+{foreign_cc}?) — verify HQ")
        score -= 10

    low = " ".join(combined_text_parts).lower()
    if low:
        if any(k in low for k in product_keywords):
            notes.append("Product match listed")
            score += 3
        if any(k in low for k in ("gum acacia", "gum arabic", "gum powder")) and "gum" not in " ".join(product_keywords):
            notes.append("Bonus: Gum powder overlap")
            score += 1
        if any(k in low for k in ("coa", "sds", "msds", "25kg", "25 kg", "50kg", "50 kg", "metric ton")):
            notes.append("Bulk / COA-ready")
            score += 1
        if country == "Tanzania" and ("nairobi" in low or "kenya" in low):
            if not any(tz in low for tz in ("dar es salaam", "mwanza", "arusha", "dodoma", "tanga")):
                notes.append("Regional supplier (verify TZ HQ)")
                score -= 2
        if country == "Nigeria" and ("shandong" in low or "headquartered in china" in low):
            notes.append("China-affiliated distributor")
            score -= 2
        if DIY_RE.search(low):
            notes.append("Small-pack / DIY cues — verify MOQ")
            score -= 2
        elif "add to cart" in low and not any(
            b in low for b in ("metric ton", "container", "wholesale", "industrial grade", "25kg", "25 kg", "50kg", "50 kg")
        ):
            notes.append("Retail cues — check pack size")
            score -= 2

    if ver_src and src_dom != site_dom and not is_trade_registry(ver_src):
        notes.append("3rd-party citation")
        score -= 1

    if verify_gleif:
        lei = await lookup_gleif_lei(client, buyer.get("Company Name", ""))
        if lei:
            buyer["_gleif_lei"] = lei
            notes.append("GLEIF LEI verified")
            score += 2

    buyer["Buyer Fit / Notes"] = " | ".join(notes) if notes else "Industrial buyer / distributor"
    buyer["_fit_score"] = score
    buyer["_scrape_meta"] = {
        "ms": round((time.perf_counter() - t0) * 1000, 1),
        "used_playwright": used_pw_any,
        "text_chars": len(low),
        "emails_found": len(best_emails),
        "phones_found": len(tel_numbers),
        "reason": fetch_meta.get("reason", "ok"),
        "ssl_unverified": bool(fetch_meta.get("ssl_unverified")),
    }
    return buyer


async def scrape_buyers_concurrently(
    candidates: List[dict],
    product_keywords: Tuple[str, ...],
    max_concurrency: int = SCRAPER_MAX_CONCURRENCY,
    per_domain_limit: int = SCRAPER_PER_DOMAIN_LIMIT,
    allow_playwright: bool = ENABLE_PLAYWRIGHT,
    verify_mx: bool = True,
    verify_gleif: bool = False,
    check_robots: bool = True,
    client: Optional[httpx.AsyncClient] = None,
    h1_client: Optional[httpx.AsyncClient] = None,
    nossl_client: Optional[httpx.AsyncClient] = None,
    global_sem: Optional[asyncio.Semaphore] = None,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> Tuple[List[dict], dict]:
    """Scrapes up to 1,000+ candidate websites concurrently with bounded global pools and telemetry."""
    if not candidates:
        return [], ScrapeTelemetry().to_dict()

    telemetry = ScrapeTelemetry()
    limiter = DomainRateLimiter(per_domain=per_domain_limit)
    sem = global_sem or asyncio.Semaphore(max(1, max_concurrency))
    pw_sem = asyncio.Semaphore(PLAYWRIGHT_MAX_CONCURRENCY) if allow_playwright else None
    done_count = 0
    total = len(candidates)

    owns_client = client is None
    if owns_client:
        client = httpx.AsyncClient(
            headers=BROWSER_HEADERS,
            http2=True,
            verify=True,
            timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT),
            limits=httpx.Limits(
                max_connections=max(30, max_concurrency * 2),
                max_keepalive_connections=max(15, max_concurrency),
            ),
        )

    owns_h1 = h1_client is None
    if owns_h1:
        h1_client = httpx.AsyncClient(
            headers=BROWSER_HEADERS,
            http2=False,
            verify=True,
            timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT),
            follow_redirects=True,
            limits=httpx.Limits(
                max_connections=max(20, max_concurrency),
                max_keepalive_connections=max(10, max_concurrency // 2),
            ),
        )

    owns_nossl = nossl_client is None
    if owns_nossl:
        nossl_client = httpx.AsyncClient(
            headers=BROWSER_HEADERS,
            http2=False,
            verify=False,
            timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT),
            follow_redirects=True,
            limits=httpx.Limits(
                max_connections=max(12, max_concurrency),
                max_keepalive_connections=max(6, max_concurrency // 2),
            ),
        )

    async def _worker(item: dict) -> dict:
        nonlocal done_count
        async with sem:
            result = await scrape_and_audit_buyer_async(
                buyer=item,
                product_keywords=product_keywords,
                client=client,
                limiter=limiter,
                telemetry=telemetry,
                allow_playwright=allow_playwright,
                pw_sem=pw_sem,
                verify_mx=verify_mx,
                verify_gleif=verify_gleif,
                check_robots=check_robots,
                h1_client=h1_client,
                nossl_client=nossl_client,
            )
            done_count += 1
            if on_progress and (done_count % 5 == 0 or done_count == total):
                on_progress(done_count, total)
            return result

    try:
        results = await asyncio.gather(*(_worker(c) for c in candidates))
        return list(results), telemetry.to_dict()
    finally:
        if owns_client and client is not None:
            await client.aclose()
        if owns_h1 and h1_client is not None:
            await h1_client.aclose()
        if owns_nossl and nossl_client is not None:
            await nossl_client.aclose()
