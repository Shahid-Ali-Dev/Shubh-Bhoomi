# backend/app/services/async_scraper.py
import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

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
)
from app.services.smart_extractor import (
    classify_sector_deterministic,
    extract_clean_company_name,
)
from app.services.verifier import lookup_gleif_lei, verify_emails_batch
from app.utils import (
    clean_and_validate_url,
    domain_label,
    format_phone,
    is_safe_public_url,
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
    r"^\s*(?:403|access\s+denied|forbidden|just\s+a\s+moment|attention\s+required|error\s+403|blocked)\b",
    re.I,
)


@dataclass
class ScrapeTelemetry:
    total_urls: int = 0
    ok: int = 0
    bot_protected: int = 0
    failed: int = 0
    robots_skipped: int = 0
    playwright_used: int = 0
    bytes_read: int = 0
    latencies_ms: List[float] = field(default_factory=list)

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
            "bytes_mb": round(self.bytes_read / (1024 * 1024), 2),
            "p50_ms": round(p50, 1),
            "p95_ms": round(p95, 1),
        }


class DomainRateLimiter:
    """Caps concurrent requests per domain and caches robots.txt & dead domains."""

    def __init__(self, per_domain: int = SCRAPER_PER_DOMAIN_LIMIT) -> None:
        self._per_domain = max(1, per_domain)
        self._sems: Dict[str, asyncio.Semaphore] = {}
        self._dead_hosts: Dict[str, float] = {}
        self._robots: Dict[str, Tuple[float, Optional[RobotFileParser]]] = {}

    def sem_for(self, url: str) -> asyncio.Semaphore:
        host = domain_label(url) or "_default"
        if host not in self._sems:
            self._sems[host] = asyncio.Semaphore(self._per_domain)
        return self._sems[host]

    def is_dead(self, url: str) -> bool:
        host = domain_label(url)
        until = self._dead_hosts.get(host, 0.0)
        if until and until > time.time():
            return True
        if until:
            self._dead_hosts.pop(host, None)
        return False

    def mark_dead(self, url: str, ttl_sec: float = 300.0) -> None:
        host = domain_label(url)
        if host:
            self._dead_hosts[host] = time.time() + ttl_sec

    async def is_allowed_robots(self, client: httpx.AsyncClient, url: str) -> bool:
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        now = time.time()
        cached = self._robots.get(base)
        if cached and cached[0] > now:
            rp = cached[1]
            return True if rp is None else rp.can_fetch("ShubhBhoomiBot", url)

        try:
            resp = await client.get(f"{base}/robots.txt", timeout=3.0)
            if resp.status_code == 200 and "text" in (resp.headers.get("content-type") or "").lower():
                rp = RobotFileParser()
                rp.parse(resp.text.splitlines())
                self._robots[base] = (now + 1800, rp)
                return rp.can_fetch("ShubhBhoomiBot", url)
        except Exception:
            pass
        self._robots[base] = (now + 1800, None)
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


async def fetch_html_async(
    client: httpx.AsyncClient,
    url: str,
    limiter: DomainRateLimiter,
    telemetry: ScrapeTelemetry,
    allow_playwright: bool = False,
    pw_sem: Optional[asyncio.Semaphore] = None,
    check_robots: bool = True,
    h1_client: Optional[httpx.AsyncClient] = None,
) -> Tuple[int, str, str, bool]:
    """
    Fetches limited HTML via pooled HTTP/2 async httpx client.
    Returns (status_code, final_url, html, used_playwright).
    """
    clean = clean_and_validate_url(url)
    if not clean:
        return 0, url, "", False
    if limiter.is_dead(clean):
        return -1, clean, "", False
    if not await asyncio.to_thread(is_safe_public_url, clean):
        return -2, clean, "", False

    if check_robots and not await limiter.is_allowed_robots(client, clean):
        telemetry.robots_skipped += 1
        return 451, clean, "", False

    telemetry.total_urls += 1
    t0 = time.perf_counter()
    used_pw = False

    async with limiter.sem_for(clean):
        try:
            async with client.stream("GET", clean, follow_redirects=True) as resp:
                code = resp.status_code
                final_url = str(resp.url) or clean
                ctype = (resp.headers.get("content-type") or "").lower()
                html = ""
                if code < 400 and ("text/html" in ctype or "application/xhtml" in ctype or not ctype):
                    chunks: List[bytes] = []
                    total = 0
                    async for chunk in resp.aiter_bytes(chunk_size=16_384):
                        chunks.append(chunk)
                        total += len(chunk)
                        if total >= MAX_HTML_BYTES:
                            break
                    raw = b"".join(chunks)
                    telemetry.bytes_read += len(raw)
                    html = raw.decode(resp.encoding or "utf-8", errors="ignore")

            dt_ms = (time.perf_counter() - t0) * 1000
            telemetry.latencies_ms.append(dt_ms)

            # Optional Playwright fallback only on bot block or empty SPA shell
            needs_pw = allow_playwright and (
                code in (403, 503) or (code == 200 and len(html) < 4000 and bool(SPA_SHELL_RE.search(html)))
            )
            if needs_pw and pw_sem is not None:
                async with pw_sem:
                    try:
                        pw_code, pw_url, pw_html = await _fetch_with_playwright(clean)
                        if pw_html and pw_code < 400:
                            code, final_url, html = pw_code, pw_url, pw_html
                            used_pw = True
                            telemetry.playwright_used += 1
                    except Exception:
                        pass

            # Detect soft-403 / WAF challenge pages that return HTTP 200
            if code == 200 and html:
                tm = HTML_TITLE_RE.search(html[:12_000])
                if tm and SOFT_403_TITLE_RE.search(re.sub(r"\s+", " ", tm.group(1)).strip()):
                    code = 403
                    html = ""

            if code < 400:
                telemetry.ok += 1
            elif code in (401, 403, 406, 429):
                telemetry.bot_protected += 1
            else:
                telemetry.failed += 1
            return code, final_url, html, used_pw
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError, httpx.ReadError, httpx.TimeoutException) as first_exc:
            # Reuse a SINGLE shared HTTP/1.1 client for handshake/timeout fallback (never spawn a new pool per URL!)
            if h1_client is not None:
                try:
                    r1 = await h1_client.get(clean, timeout=httpx.Timeout(9.0, connect=5.0))
                    code = r1.status_code
                    final_url = str(r1.url) or clean
                    ctype = (r1.headers.get("content-type") or "").lower()
                    html = r1.text[:MAX_HTML_BYTES] if (code < 400 and ("text/html" in ctype or not ctype)) else ""
                    if code == 200 and html:
                        tm = HTML_TITLE_RE.search(html[:12_000])
                        if tm and SOFT_403_TITLE_RE.search(re.sub(r"\s+", " ", tm.group(1)).strip()):
                            code = 403
                            html = ""
                    if code < 400:
                        telemetry.ok += 1
                    elif code in (401, 403, 406, 429):
                        telemetry.bot_protected += 1
                    else:
                        telemetry.failed += 1
                    telemetry.latencies_ms.append((time.perf_counter() - t0) * 1000)
                    return code, final_url, html, False
                except Exception:
                    pass
            if not isinstance(first_exc, httpx.TimeoutException):
                limiter.mark_dead(clean, ttl_sec=180.0)
            telemetry.failed += 1
            telemetry.latencies_ms.append((time.perf_counter() - t0) * 1000)
            return (-3 if isinstance(first_exc, httpx.TimeoutException) else -1), clean, "", False
        except Exception:
            telemetry.failed += 1
            telemetry.latencies_ms.append((time.perf_counter() - t0) * 1000)
            return -4, clean, "", False


def _parse_html_contacts(html: str, url: str, country: str) -> Tuple[str, List[str], Dict[str, str], List[Tuple[int, str]]]:
    parser = SiteContactParser(url, country)
    parser.feed(html)
    text = parser.get_clean_text()
    emails = list(parser.emails)
    phones = dict(parser.phones)
    extract_contacts_from_plain_text(text, emails, phones, country)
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
) -> dict:
    """
    Fast async website scraper + contact extractor + parallel contact-page fan-out + audit.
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
            "_scrape_meta": {"ms": round((time.perf_counter() - t0) * 1000, 1)},
        })
        return buyer

    score = 0
    contact_candidates: List[Tuple[int, str]] = []
    code, final_url, html, used_pw = await fetch_html_async(
        client, url, limiter, telemetry,
        allow_playwright=allow_playwright, pw_sem=pw_sem, check_robots=check_robots,
        h1_client=h1_client,
    )
    used_pw_any = used_pw_any or used_pw
    http_code = code if code > 0 else None

    if 0 < code < 400:
        buyer["Website Status"] = f"VERIFIED (HTTP {code})" + (" [JS]" if used_pw else "")
        score += 3
        if html:
            # Upgrade company name & sector from live HTML metadata (higher quality than snippets!)
            if buyer.get("_extraction_method") == "deterministic":
                import html as html_lib
                og_m = OG_SITE_NAME_RE.search(html[:25_000])
                title_m = HTML_TITLE_RE.search(html[:25_000])
                live_brand = ""
                if og_m:
                    live_brand = html_lib.unescape(re.sub(r"\s+", " ", og_m.group(1))).strip()
                elif title_m:
                    raw_t = re.sub(r"\s+", " ", title_m.group(1)).strip()
                    live_brand = extract_clean_company_name(raw_t, final_url)
                if live_brand and 3 <= len(live_brand) <= 65:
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
    elif code < 0:
        buyer["Website Status"] = "Unreachable / Check Manually"
        score -= 3
    else:
        buyer["Website Status"] = f"HTTP {code}"
        score -= 2

    # Fan-out top 2 contact/about pages concurrently (instead of sequential blocking!)
    sub_urls: List[str] = []
    # Filter out non-human contact URLs (Cloudflare email-protection, /403, /wp-login, etc.)
    if contact_candidates:
        seen_c: Set[str] = set()
        for _, c_url in sorted(contact_candidates, key=lambda x: x[0]):
            low_cu = c_url.lower()
            if any(bad in low_cu for bad in ("/cdn-cgi/", "email-protection", "/403", "/wp-login", "/careers", "product-category")):
                continue
            if c_url not in seen_c and c_url.rstrip("/") != url.rstrip("/"):
                seen_c.add(c_url)
                sub_urls.append(c_url)
        if sub_urls:
            contact_page = sub_urls[0]
    elif buyer["Website Status"].startswith("VERIFIED") and (not emails or not phones):
        sub_urls = [urljoin(url, "contact"), urljoin(url, "contact-us")]

    ver_src = clean_and_validate_url(buyer.get("Verification Source", ""))
    site_dom = domain_label(url)
    src_dom = domain_label(ver_src)

    fetch_targets: List[str] = []
    if (not emails or not phones) and sub_urls:
        fetch_targets.extend(sub_urls[:2])
    if ver_src and src_dom == site_dom and ver_src.rstrip("/") != url.rstrip("/") and ver_src not in fetch_targets:
        fetch_targets.append(ver_src)

    if fetch_targets and buyer["Website Status"].startswith("VERIFIED"):
        sub_results = await asyncio.gather(
            *(
                fetch_html_async(
                    client, t_url, limiter, telemetry,
                    allow_playwright=False, check_robots=check_robots,
                    h1_client=h1_client,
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
    # Prefer email whose MX actually passes DNS check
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
