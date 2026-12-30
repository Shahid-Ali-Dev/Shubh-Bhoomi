# backend/app/services/scraper.py
import concurrent.futures
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import pandas as pd
import requests

from app.config import (
    BROWSER_HEADERS,
    COMPANY_STOP_WORDS,
    COUNTRY_META,
    MAX_HTML_BYTES,
    SKIP_LINK_EXTENSIONS,
    build_query_batches,
    get_hs_preset,
)
from app.services.llm import create_gemini_client, extract_buyers_with_fallback
from app.services.search import search_web_snippets
from app.utils import (
    clean_and_validate_url,
    clean_extracted_email,
    decode_cf_email,
    domain_label,
    format_phone,
    is_classified_domain,
    is_directory_domain,
    is_trade_registry,
    is_valid_email,
    load_buyers_cache,
    normalize_homepage_url,
    normalize_phone_digits,
    prioritize_emails,
    prioritize_phones,
    save_buyers_cache,
)

DIY_RE = re.compile(
    r"\b(?:soap[- ]making\s+kit|craft(?:ing)?\s+soap|hobby|diy|takealot|sold\s+out)\b",
    re.I,
)


class SiteContactParser(HTMLParser):
    IGNORE_TAGS = {"script", "style", "noscript", "svg"}

    def __init__(self, base_url: str, target_country: str = ""):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.base_host = domain_label(base_url)
        self.target_country = target_country
        self.ignore_depth = 0
        self.text_parts: List[str] = []
        self.emails: List[str] = []
        self.phones: Dict[str, str] = {}
        self.contact_links: List[Tuple[int, str]] = []
        self._curr_href: Optional[str] = None
        self._curr_anchor: List[str] = []

    def _add_phone(self, raw: str, tag: str) -> None:
        digits = normalize_phone_digits(raw, self.target_country)
        if not digits:
            return
        prev = self.phones.get(digits)
        if prev is None:
            self.phones[digits] = tag
        elif prev != tag:
            self.phones[digits] = "Tel/WA"

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in self.IGNORE_TAGS:
            self.ignore_depth += 1
            return

        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if "data-cfemail" in attr_map:
            decoded = decode_cf_email(attr_map["data-cfemail"])
            if is_valid_email(decoded):
                self.emails.append(decoded)

        if t == "a":
            href = attr_map.get("href", "").strip()
            self._curr_href = href
            self._curr_anchor = []
            low_href = href.lower()

            if low_href.startswith("mailto:"):
                raw_em = unquote(href[7:].split("?")[0]).strip()
                for part in re.split(r"[,;\s]+", raw_em):
                    cleaned_em = clean_extracted_email(part)
                    if is_valid_email(cleaned_em):
                        self.emails.append(cleaned_em)
            elif low_href.startswith("tel:"):
                self._add_phone(unquote(href[4:].split("?")[0]), "Tel")
            elif "wa.me/" in low_href or "api.whatsapp.com" in low_href:
                if "phone=" in low_href:
                    p_val = parse_qs(urlparse(href).query).get("phone", [""])[0]
                    self._add_phone(p_val, "WA")
                else:
                    path_digits = urlparse(href).path.strip("/")
                    self._add_phone(path_digits, "WA")

    def handle_data(self, data: str) -> None:
        if self.ignore_depth == 0 and data:
            self.text_parts.append(data)
            if self._curr_href is not None:
                self._curr_anchor.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.IGNORE_TAGS and self.ignore_depth > 0:
            self.ignore_depth -= 1
            return
        if t == "a" and self._curr_href is not None:
            href = self._curr_href
            anchor = " ".join(self._curr_anchor).strip().lower()
            self._curr_href = None
            self._curr_anchor = []

            low = href.lower()
            if not href or low.startswith(("#", "javascript:", "mailto:", "tel:")):
                return
            full_url = clean_and_validate_url(urljoin(self.base_url, href))
            if "#" in full_url:
                p = urlparse(full_url)
                if not p.path:
                    full_url = f"{p.scheme}://{p.netloc}/#{p.fragment}"

            if not full_url or urlparse(full_url).path.lower().endswith(SKIP_LINK_EXTENSIONS):
                return
            if domain_label(full_url) != self.base_host:
                return

            path_low = urlparse(full_url).path.lower()
            # Guard against false positives like /product-category/infrared-thermometers-non-contact/, /careers/, /media-contact/
            if any(
                bad in path_low
                for bad in (
                    "non-contact", "noncontact", "product-category", "/product/", "/products/",
                    "/blog/", "/news/", "/careers", "/career/", "/media-contact", "/press-contact",
                    "/ap/signin", "/cdn-cgi/", "email-protection", "/wp-login", "/403",
                )
            ):
                return
            is_contact_path = bool(re.search(r"(?:^|/|-)(?:contact|reach-us|get-in-touch|enquir|inquir|rfq)(?:$|/|-)", path_low))
            is_contact_anchor = bool(re.search(r"\b(?:contact(?:\s+us)?|reach\s+us|get\s+in\s+touch|enquir\w*|inquir\w*|request\s+(?:a\s+)?quote|rfq)\b", anchor))
            if "non-contact" in anchor or "non contact" in anchor:
                return
            if is_contact_path or is_contact_anchor:
                score = 1 if ("contact" in path_low or "contact" in anchor) else 2
                self.contact_links.append((score, full_url))
            elif re.search(r"(?:^|/|-)(?:about)(?:$|/|-)", path_low) or "about us" in anchor:
                self.contact_links.append((3, full_url))

    def get_clean_text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self.text_parts)).strip()


_JSON_EMAIL_RE = re.compile(
    r'\\?"(?:email|e-mail|mail|contactEmail)\\?"\s*:\s*\\?"([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10})\\?"',
    re.I,
)
_JSON_PHONE_RE = re.compile(
    r'\\?"(?:telephone|phone|whatsapp|mobile|contactNumber)\\?"\s*:\s*\\?"(\+?[\d\s().\-]{9,22})\\?"',
    re.I,
)
_WA_URL_RE = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send\?[^\"'>\s]*phone=)(\+?\d{9,15})", re.I)


def extract_structured_contacts(
    html: str,
    emails_out: List[str],
    phones_out: Dict[str, str],
    target_country: str = "",
) -> None:
    """
    Extracts corporate emails, phone numbers, and WhatsApp links embedded inside
    JSON-LD (<script type="application/ld+json">), Next.js escaped hydration JSON,
    and inline scripts that HTMLParser's text mode skips.
    """
    if not html:
        return
    for raw_em in _JSON_EMAIL_RE.findall(html):
        cleaned = clean_extracted_email(raw_em)
        if is_valid_email(cleaned):
            emails_out.append(cleaned)
    for raw_ph in _JSON_PHONE_RE.findall(html):
        digits = normalize_phone_digits(raw_ph, target_country)
        if digits:
            prev = phones_out.get(digits)
            if prev is None:
                phones_out[digits] = "Tel"
            elif prev == "WA":
                phones_out[digits] = "Tel/WA"
    for raw_wa in _WA_URL_RE.findall(html):
        digits = normalize_phone_digits(raw_wa, target_country)
        if digits:
            prev = phones_out.get(digits)
            if prev is None:
                phones_out[digits] = "WA"
            elif prev == "Tel":
                phones_out[digits] = "Tel/WA"


def extract_contacts_from_plain_text(
    text: str,
    emails_out: List[str],
    phones_out: Dict[str, str],
    target_country: str = "",
) -> None:
    if not text:
        return
    for em in re.findall(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}\b", text):
        cleaned = clean_extracted_email(em)
        if is_valid_email(cleaned):
            emails_out.append(cleaned)
    for ph in re.findall(r"\+\d{1,3}[\s\-]?(?:\(?\d{1,4}\)?[\s\-]?){2,4}\d{2,4}", text):
        digits = normalize_phone_digits(ph, target_country)
        if digits:
            prev = phones_out.get(digits)
            if prev is None:
                phones_out[digits] = "Tel"
            elif prev == "WA":
                phones_out[digits] = "Tel/WA"


def fetch_html_limited(url: str, timeout: int = 7) -> Tuple[int, str, str]:
    resp = None
    try:
        resp = requests.get(
            url, headers=BROWSER_HEADERS, timeout=timeout, allow_redirects=True, stream=True
        )
        code = resp.status_code
        final_url = resp.url or url
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if code >= 400 or ("text/html" not in ctype and "application/xhtml" not in ctype and ctype):
            return code, final_url, ""

        chunks = []
        total = 0
        for chunk in resp.iter_content(chunk_size=16_384):
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total >= MAX_HTML_BYTES:
                break

        raw_bytes = b"".join(chunks)
        enc = resp.encoding or "utf-8"
        try:
            html = raw_bytes.decode(enc, errors="ignore")
        except LookupError:
            html = raw_bytes.decode("utf-8", errors="ignore")
        return code, final_url, html
    finally:
        if resp is not None:
            resp.close()


def find_website_via_search(company_name: str, country: str) -> str:
    tokens = [
        t for t in re.findall(r"[a-z0-9]{3,}", company_name.lower())
        if t not in COMPANY_STOP_WORDS
    ]
    hits = search_web_snippets([f'"{company_name}" {country} official website'], max_results=4)
    for h in hits:
        if is_directory_domain(h["url"]):
            continue
        host = domain_label(h["url"])
        if tokens and any(tok in host for tok in tokens):
            return normalize_homepage_url(h["url"])
    for h in hits[:2]:
        if not is_directory_domain(h["url"]):
            return normalize_homepage_url(h["url"])
    return ""


def verify_and_scrape_buyer(buyer: dict, product_keywords: Tuple[str, ...]) -> dict:
    country = buyer["Country"]
    dial_code = COUNTRY_META.get(country, {}).get("dial_code", "")
    emails: List[str] = []
    phones: Dict[str, str] = {}
    notes: List[str] = []
    combined_text_parts: List[str] = []
    contact_page = ""

    seed_contact = buyer.pop("_seed_contact", "")
    extract_contacts_from_plain_text(seed_contact, emails, phones, country)

    if not buyer["Official Website"]:
        found = find_website_via_search(buyer["Company Name"], country)
        if found:
            buyer["Official Website"] = found
            if not buyer["Verification Source"]:
                buyer["Verification Source"] = found

    url = clean_and_validate_url(buyer["Official Website"])
    if not url:
        buyer["Website Status"] = "Not Found / Check Manually"
        buyer["Email"] = ""
        buyer["Phone"] = ""
        buyer["WhatsApp"] = ""
        buyer["Contact Page"] = ""
        buyer["Buyer Fit / Notes"] = "Website unconfirmed"
        buyer["_fit_score"] = -4
        return buyer

    score = 0
    contact_candidates: List[Tuple[int, str]] = []

    try:
        code, final_url, html = fetch_html_limited(url, timeout=7)
        if code < 400:
            buyer["Website Status"] = f"VERIFIED (HTTP {code})"
            score += 3
            if html:
                parser = SiteContactParser(final_url, country)
                parser.feed(html)
                page_text = parser.get_clean_text()
                combined_text_parts.append(page_text)
                emails.extend(parser.emails)
                for d, tag in parser.phones.items():
                    phones[d] = "Tel/WA" if (d in phones and phones[d] != tag) else tag
                extract_contacts_from_plain_text(page_text, emails, phones, country)
                contact_candidates = parser.contact_links
        elif code in (401, 403, 406, 429):
            buyer["Website Status"] = f"LIVE (Bot-Protected / {code})"
            score += 1
        else:
            buyer["Website Status"] = f"HTTP {code}"
            score -= 2
    except requests.exceptions.SSLError:
        buyer["Website Status"] = "SSL Issue / Check Manually"
        score -= 1
    except requests.exceptions.Timeout:
        buyer["Website Status"] = "Unreachable / Timeout"
        score -= 3
    except Exception:
        buyer["Website Status"] = "Unreachable / Check Manually"
        score -= 3

    if contact_candidates:
        seen_c: Set[str] = set()
        ordered: List[str] = []
        for _, c_url in sorted(contact_candidates, key=lambda x: x[0]):
            if c_url not in seen_c and c_url.rstrip("/") != url.rstrip("/"):
                seen_c.add(c_url)
                ordered.append(c_url)
        if ordered:
            contact_page = ordered[0]

        if not emails or not phones:
            for c_url in ordered[:2]:
                try:
                    c_code, c_final, c_html = fetch_html_limited(c_url, timeout=6)
                    if c_code < 400 and c_html:
                        cp = SiteContactParser(c_final, country)
                        cp.feed(c_html)
                        c_text = cp.get_clean_text()
                        combined_text_parts.append(c_text)
                        emails.extend(cp.emails)
                        for d, tag in cp.phones.items():
                            phones[d] = "Tel/WA" if (d in phones and phones[d] != tag) else tag
                        extract_contacts_from_plain_text(c_text, emails, phones, country)
                        if emails and phones:
                            break
                except Exception:
                    continue
    elif buyer["Website Status"].startswith("VERIFIED") and (not emails or not phones):
        for guess in ("contact", "contact-us"):
            g_url = urljoin(url, guess)
            try:
                g_code, g_final, g_html = fetch_html_limited(g_url, timeout=5)
                if g_code < 400 and g_html:
                    contact_page = contact_page or g_final
                    gp = SiteContactParser(g_final, country)
                    gp.feed(g_html)
                    g_text = gp.get_clean_text()
                    combined_text_parts.append(g_text)
                    emails.extend(gp.emails)
                    for d, tag in gp.phones.items():
                        phones[d] = "Tel/WA" if (d in phones and phones[d] != tag) else tag
                    extract_contacts_from_plain_text(g_text, emails, phones, country)
                    if emails or phones:
                        break
            except Exception:
                continue

    if not emails and not phones:
        snippet_hits = search_web_snippets(
            [f'"{buyer["Company Name"]}" {country} email OR contact phone'],
            max_results=4,
        )
        blob = " ".join(f"{h['title']} {h['snippet']}" for h in snippet_hits)
        extract_contacts_from_plain_text(blob, emails, phones, country)

    ver_src = clean_and_validate_url(buyer["Verification Source"])
    site_dom = domain_label(url)
    src_dom = domain_label(ver_src)
    if ver_src and src_dom == site_dom and ver_src.rstrip("/") != url.rstrip("/"):
        try:
            v_code, v_final, v_html = fetch_html_limited(ver_src, timeout=5)
            if v_code < 400 and v_html:
                vp = SiteContactParser(v_final, country)
                vp.feed(v_html)
                combined_text_parts.append(vp.get_clean_text())
        except Exception:
            pass

    best_emails = prioritize_emails(emails, url)
    best_phones = prioritize_phones(phones, country)

    tel_numbers = [format_phone(d) for d, tag in best_phones if "Tel" in tag and format_phone(d)]
    wa_numbers = [format_phone(d) for d, tag in best_phones if "WA" in tag and format_phone(d)]

    buyer["Email"] = best_emails[0] if best_emails else ""
    buyer["Phone"] = "\n".join(tel_numbers[:2])
    buyer["WhatsApp"] = wa_numbers[0] if wa_numbers else ""
    buyer["Contact Page"] = contact_page

    if buyer["Email"]:
        score += 2
    if tel_numbers or wa_numbers:
        score += 2
    if contact_page:
        score += 1

    # Automated HQ & quality audit
    if best_phones and dial_code:
        if not any(d.startswith(dial_code) for d, _ in best_phones):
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

    buyer["Buyer Fit / Notes"] = " | ".join(notes) if notes else "Industrial buyer / distributor"
    buyer["_fit_score"] = score
    return buyer


def is_qualified_buyer(row: dict) -> bool:
    note = row.get("Buyer Fit / Notes", "")
    src = row.get("Verification Source", "")
    return (
        row.get("_fit_score", 0) >= 6
        and "Foreign phone" not in note
        and not is_classified_domain(src)
    )


def discover_verified_buyers(
    hs_code: str,
    product_name: str,
    target_countries: List[str],
    buyers_per_country: int = 3,
    refresh_buyers: bool = False,
    log_fn: Callable[[str], None] = print,
    on_country_done: Optional[Callable[[int, int, str], None]] = None,
) -> pd.DataFrame:
    preset = get_hs_preset(hs_code, product_name)
    product_keywords = tuple(preset["product_keywords"])
    gemini_client = create_gemini_client()

    # Keep previous cache as fallback even when refresh_buyers=True
    prev_cache = load_buyers_cache(hs_code)
    cache = dict(prev_cache)
    selected_rows: List[dict] = []

    def use_cached(country_name: str, quota: int, reason: str) -> None:
        cached_rows = prev_cache.get(country_name, [])[:quota]
        if cached_rows:
            log_fn(f"   [CACHE FALLBACK] {reason}; loaded {len(cached_rows)} cached buyer(s) for {country_name}.")
            selected_rows.extend(cached_rows)
        else:
            log_fn(f"   [WARN] {reason} and no cached buyers for {country_name}; skipping.")

    try:
        total_c = len(target_countries)
        for idx_c, country_name in enumerate(target_countries, start=1):
            quota = buyers_per_country
            # Preserve original 4-buyer weighting for Nigeria only when default 3-market 10-buyer setup is used
            if (
                hs_code == "281511"
                and country_name == "Nigeria"
                and buyers_per_country == 3
                and len(target_countries) == 3
            ):
                quota = 4

            if not refresh_buyers and len(prev_cache.get(country_name, [])) >= quota:
                cached_rows = prev_cache[country_name][:quota]
                log_fn(f"[CACHE] Loaded {len(cached_rows)} cached buyer(s) for {country_name}")
                selected_rows.extend(cached_rows)
                if on_country_done:
                    on_country_done(idx_c, total_c, country_name)
                continue

            batches = build_query_batches(country_name, hs_code, preset)
            seen_urls: Set[str] = set()
            seen_names: Set[str] = set()
            checked_pool: List[dict] = []
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

            for batch_idx, queries in enumerate(batches, start=1):
                strong_count = sum(1 for c in checked_pool if is_qualified_buyer(c))
                if strong_count >= quota:
                    break

                need = max(quota + 2 - len(checked_pool), 3)
                log_fn(f"[DDGS Search] {country_name} batch {batch_idx}/{len(batches)} (need {quota}, have {len(checked_pool)})...")
                snippets = search_web_snippets(queries, max_results=7, seen_urls=seen_urls, log_fn=log_fn)
                log_fn(f"   -> Collected {len(snippets)} new valid https results.")
                if not snippets:
                    continue

                evidence_text = "\n\n".join(
                    f"[{i+1}] TITLE: {s['title']}\nURL: {s['url']}\nSNIPPET: {s['snippet']}"
                    for i, s in enumerate(snippets)
                )
                exclude_str = ""
                if checked_pool:
                    exclude_names = ", ".join(c["Company Name"] for c in checked_pool)
                    exclude_str = f"- DO NOT repeat already extracted companies: {exclude_names}.\n"

                prompt = (
                    f"From the web search results below, extract up to {need} real BULK B2B BUYER companies "
                    f"headquartered or operating a factory/warehouse INSIDE {country_name} "
                    f"that import, distribute, or industrially consume {preset['product_name']} (HS {hs_code}).\n\n"
                    f"Strict Rules:\n"
                    f"- ONLY include companies supported by the search results below (do not invent names).\n"
                    f"- Prefer companies headquartered IN {country_name} over foreign exporters or neighboring suppliers.\n"
                    f"- EXCLUDE Indian/Chinese exporters shipping INTO {country_name} (e.g., SNDB, GACL, Grasim, DCM Shriram).\n"
                    f"- EXCLUDE small DIY/craft shops and B2B directories (Volza, TradeMap, IndiaMART, Alibaba, LinkedIn) as the buyer company.\n"
                    f"{exclude_str}"
                    f"- For verification_source, copy an EXACT https:// URL from the search results below.\n"
                    f"- For website, give the company's own homepage (prefer country-specific paths like /ng or /en-za/). Leave empty string if unsure.\n\n"
                    f"SEARCH RESULTS:\n{evidence_text}"
                )

                try:
                    parsed, model_used = extract_buyers_with_fallback(gemini_client, prompt, log_fn=log_fn)
                except Exception as e:
                    log_fn(f"   [WARN] LLM extraction failed on batch {batch_idx}: {str(e)[:80]}")
                    continue

                new_candidates: List[dict] = []
                for b in parsed.buyers:
                    norm_key = re.sub(r"[^a-z0-9]", "", b.company_name.lower())
                    if not norm_key or norm_key in seen_names:
                        continue
                    seen_names.add(norm_key)

                    clean_site = clean_and_validate_url(b.website)
                    if clean_site and is_directory_domain(clean_site):
                        clean_site = ""
                    elif clean_site:
                        path = urlparse(clean_site).path.strip("/").lower()
                        if path not in ("ng", "tz", "en-za", "za"):
                            clean_site = normalize_homepage_url(clean_site)

                    clean_src = clean_and_validate_url(b.verification_source)
                    new_candidates.append({
                        "Company Name": b.company_name.strip(),
                        "Country": country_name,
                        "Industry Sector": b.industry_sector.strip(),
                        "Official Website": clean_site,
                        "Website Status": "",
                        "Email": "",
                        "Phone": "",
                        "WhatsApp": "",
                        "Contact Page": "",
                        "Buyer Fit / Notes": "",
                        "Verification Source": clean_src or clean_site,
                        "Verified At": timestamp,
                        "_seed_contact": (b.contact_role_or_email or "").strip(),
                    })

                if not new_candidates:
                    continue

                log_fn(f"   -> {len(new_candidates)} new candidate(s) via {model_used}; scraping & auditing...")
                with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                    checked_pool.extend(
                        pool.map(lambda c: verify_and_scrape_buyer(c, product_keywords), new_candidates)
                    )

            if not checked_pool:
                use_cached(country_name, quota, "No candidates discovered across batches")
                if on_country_done:
                    on_country_done(idx_c, total_c, country_name)
                continue

            checked_pool.sort(key=lambda x: x.get("_fit_score", 0), reverse=True)
            top = checked_pool[:quota]
            for item in top:
                item.pop("_fit_score", None)

            existing_cache = prev_cache.get(country_name, [])
            final_rows = list(top)
            if len(final_rows) < quota and existing_cache:
                seen_final = {
                    re.sub(r"[^a-z0-9]", "", r.get("Company Name", "").lower())
                    for r in final_rows
                }
                for c_row in existing_cache:
                    key = re.sub(r"[^a-z0-9]", "", c_row.get("Company Name", "").lower())
                    if key and key not in seen_final:
                        final_rows.append(c_row)
                        seen_final.add(key)
                    if len(final_rows) >= quota:
                        break

            # Save only if non-empty and at least as complete as before (or fresh refresh)
            if final_rows and (len(final_rows) >= len(existing_cache) or refresh_buyers):
                cache[country_name] = final_rows
                save_buyers_cache(hs_code, cache)
                log_fn(f"   [CACHE] Saved {len(final_rows)}/{quota} buyer(s) for {country_name}")

            for item in final_rows:
                ph_prev = (item.get("Phone") or "").replace("\n", " / ") or "-"
                log_fn(
                    f"   -> {item['Company Name']} | {item['Website Status']} "
                    f"| Email: {item['Email'] or '-'} | Tel: {ph_prev} | WA: {item['WhatsApp'] or '-'}"
                )
                selected_rows.append(item)

            if on_country_done:
                on_country_done(idx_c, total_c, country_name)
    finally:
        if gemini_client is not None:
            gemini_client.close()

    return pd.DataFrame(selected_rows)