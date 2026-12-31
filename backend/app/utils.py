# backend/app/utils.py
import ipaddress
import json
import os
import re
import secrets
import socket
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

import requests
from fastapi import HTTPException

from app.config import (
    ALLOW_OPEN_RUN,
    BUYERS_CACHE_FILE,
    CACHE_SCHEMA_VERSION,
    CLASSIFIED_DOMAINS,
    COMTRADE_CACHE_FILE,
    COUNTRY_META,
    DEFAULT_HS_CODE,
    DEFAULT_PERIOD,
    DEMO_RUN_PASSCODE,
    DIRECTORY_DOMAINS,
    IGNORED_EMAIL_PARTS,
    TRADE_REGISTRY_DOMAINS,
)

HYPERLINK_RE = re.compile(r'^=HYPERLINK\(\s*"((?:[^"]|"")*)"\s*,\s*"((?:[^"]|"")*)"\s*\)$', re.IGNORECASE)
SUPPLIER_PART_RE = re.compile(
    r"(?:\d+\.\s*)?([^$(;]+?)\s*\(\$([\d.]+)M\s*/\s*([\d.]+)%\)"
)


def strip_json_fences(text: str) -> str:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def parse_usd_value(val) -> Optional[float]:
    if isinstance(val, (int, float)):
        return float(val)
    if not val:
        return None
    cleaned = re.sub(r"[^0-9.]", "", str(val))
    try:
        return float(cleaned) if cleaned else None
    except ValueError:
        return None


def strip_leading_sheet_quote(val) -> str:
    if val is None:
        return ""
    s = str(val)
    return s[1:] if s.startswith("'") else s


# ==========================================
# GENERIC JSON & VERSIONED CACHE HELPERS
# ==========================================
def load_json_file(path: str, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default


def save_json_file(path: str, payload) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def load_buyers_cache(hs_code: str = DEFAULT_HS_CODE) -> dict:
    """Loads cached buyers keyed by HS code while staying compatible with legacy v2 format."""
    data = load_json_file(BUYERS_CACHE_FILE, {})
    if not isinstance(data, dict) or data.get("_version") != CACHE_SCHEMA_VERSION:
        return {}
    by_hs = data.get("by_hs")
    if isinstance(by_hs, dict):
        return dict(by_hs.get(hs_code, {}))
    # Legacy v2 file stored {"_version": 2, "countries": {...}} for 281511
    if hs_code == DEFAULT_HS_CODE and isinstance(data.get("countries"), dict):
        return dict(data["countries"])
    return {}


def save_buyers_cache(hs_code: str, countries_data: dict) -> None:
    existing = load_json_file(BUYERS_CACHE_FILE, {})
    by_hs: Dict[str, dict] = {}
    if isinstance(existing, dict) and existing.get("_version") == CACHE_SCHEMA_VERSION:
        if isinstance(existing.get("by_hs"), dict):
            by_hs = dict(existing["by_hs"])
        elif isinstance(existing.get("countries"), dict):
            by_hs[DEFAULT_HS_CODE] = dict(existing["countries"])
    by_hs[hs_code] = countries_data
    payload = {"_version": CACHE_SCHEMA_VERSION, "by_hs": by_hs}
    if hs_code == DEFAULT_HS_CODE:
        payload["countries"] = countries_data
    save_json_file(BUYERS_CACHE_FILE, payload)


def load_comtrade_cache(cache_key: str) -> Optional[List[dict]]:
    data = load_json_file(COMTRADE_CACHE_FILE, None)
    # Legacy flat list belongs to 281511:2024:focus_markets
    if isinstance(data, list) and data:
        if cache_key == f"{DEFAULT_HS_CODE}:{DEFAULT_PERIOD}:focus_markets":
            return data
        return None
    if isinstance(data, dict):
        entries = data.get("entries", {})
        val = entries.get(cache_key)
        if isinstance(val, list) and val:
            return val
    return None


def save_comtrade_cache(cache_key: str, records: List[dict]) -> None:
    existing = load_json_file(COMTRADE_CACHE_FILE, {})
    entries: Dict[str, List[dict]] = {}
    if isinstance(existing, dict) and isinstance(existing.get("entries"), dict):
        entries = dict(existing["entries"])
    elif isinstance(existing, list) and existing:
        entries[f"{DEFAULT_HS_CODE}:{DEFAULT_PERIOD}:focus_markets"] = existing
    entries[cache_key] = records
    save_json_file(COMTRADE_CACHE_FILE, {"_version": 2, "entries": entries})


# ==========================================
# URL & HYPERLINK HELPERS
# ==========================================
def clean_and_validate_url(raw_url: str) -> str:
    if not raw_url:
        return ""
    url = raw_url.strip()

    parsed = urlparse(url)
    if parsed.query:
        qs = parse_qs(parsed.query)
        for key in ("uddg", "ru", "u", "url"):
            if key in qs and qs[key]:
                candidate = unquote(qs[key][0]).strip()
                if candidate.startswith(("http://", "https://")):
                    url = candidate
                    parsed = urlparse(url)
                    break

    if parsed.scheme not in ("http", "https"):
        return ""
    host = (parsed.netloc or "").lower()
    if not host or "." not in host or "/go/v1/" in parsed.path:
        return ""
    return url


def normalize_homepage_url(url: str) -> str:
    cleaned = clean_and_validate_url(url)
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    return f"{parsed.scheme}://{parsed.netloc}/"


def domain_label(url: str) -> str:
    cleaned = clean_and_validate_url(url)
    if not cleaned:
        return ""
    return (urlparse(cleaned).netloc or "").lower().removeprefix("www.") or cleaned


def smart_source_label(url: str) -> str:
    cleaned = clean_and_validate_url(url)
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    host = (parsed.netloc or "").lower().removeprefix("www.")
    path = parsed.path.strip("/")
    if not path:
        return host
    if len(path) <= 20:
        return f"{host}/{path}"
    last_seg = path.split("/")[-1]
    short_seg = last_seg if len(last_seg) <= 18 else last_seg[:16] + "…"
    return f"{host}/…/{short_seg}"


def is_directory_domain(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower().removeprefix("www.")
    return any(d in host for d in DIRECTORY_DOMAINS)


def is_classified_domain(url: str) -> bool:
    host = domain_label(url)
    return any(d in host for d in CLASSIFIED_DOMAINS)


def is_trade_registry(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower().removeprefix("www.")
    return any(d in host for d in TRADE_REGISTRY_DOMAINS)


def sheets_hyperlink(url: str, label: str = "") -> str:
    clean_url = clean_and_validate_url(url)
    if not clean_url:
        return ""
    clean_url = re.sub(r"[\r\n\t]+", "", clean_url).strip()
    display = re.sub(r"[\r\n\t]+", " ", str(label or domain_label(clean_url))).strip()
    display = display.replace('"', '""')
    safe_url = clean_url.replace('"', '""')
    return f'=HYPERLINK("{safe_url}", "{display}")'


def parse_hyperlink_formula(cell_val) -> Tuple[str, str]:
    """Parses =HYPERLINK("url", "label") from Sheets FORMULA render mode into (label, url)."""
    if cell_val is None:
        return "", ""
    s = str(cell_val).strip()
    m = HYPERLINK_RE.match(s)
    if m:
        url = m.group(1).replace('""', '"').strip()
        label = m.group(2).replace('""', '"').strip()
        return label, url
    cleaned = strip_leading_sheet_quote(s).strip()
    if cleaned.startswith(("http://", "https://")):
        return domain_label(cleaned), cleaned
    return cleaned, ""


def parse_top_suppliers_text(text: str) -> List[dict]:
    """Turns '1. India ($14.36M / 32.8%); ...' into chart-ready JSON dicts."""
    if not text:
        return []
    out = []
    for part in str(text).split(";"):
        m = SUPPLIER_PART_RE.search(part.strip())
        if m:
            out.append({
                "name": m.group(1).strip(),
                "value_usd": round(float(m.group(2)) * 1_000_000),
                "value_musd": float(m.group(2)),
                "share_pct": float(m.group(3)),
            })
    return out


# ==========================================
# EMAIL & PHONE HELPERS
# ==========================================
_GLUED_ROLE_EMAIL_RE = re.compile(
    r"^\d{2,}(?=(?:info|sales|contact|admin|export|import|procurement|purchase|"
    r"sourcing|supply|trade|commercial|enquir|inquir|hello|support|orders?|"
    r"office|general|marketing|customercare|consumercare|helpdesk|reception|"
    r"billing|accounts?)\b)",
    re.I,
)


def clean_extracted_email(email: str) -> str:
    """Strips glued leading phone digits (e.g. '555info@co.com' -> 'info@co.com')."""
    em = (email or "").strip().lower()
    if "@" not in em:
        return em
    local, dom = em.split("@", 1)
    cleaned_local = _GLUED_ROLE_EMAIL_RE.sub("", local)
    return f"{cleaned_local}@{dom}" if cleaned_local else em


def is_valid_email(email: str) -> bool:
    em = clean_extracted_email(email)
    if not re.match(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,10}$", em):
        return False
    return not any(bad in em for bad in IGNORED_EMAIL_PARTS)


def sheets_mailto_formula(email: str) -> str:
    em = (email or "").strip()
    if not is_valid_email(em):
        return ""
    safe = em.replace('"', '""')
    return f'=HYPERLINK("mailto:{safe}", "{safe}")'


def wa_url_from_display(phone_display: str) -> str:
    digits = re.sub(r"\D", "", str(phone_display or ""))
    if not (9 <= len(digits) <= 15) or digits.startswith("0"):
        return ""
    return f"https://wa.me/{digits}"


def sheets_whatsapp_formula(phone_display: str) -> str:
    wa_url = wa_url_from_display(phone_display)
    if not wa_url:
        return ""
    label = f"WA · {str(phone_display).strip()}".replace('"', '""')
    return f'=HYPERLINK("{wa_url}", "{label}")'


def decode_cf_email(cf_hex: str) -> str:
    try:
        raw = bytes.fromhex(cf_hex.strip())
        key = raw[0]
        return "".join(chr(b ^ key) for b in raw[1:]).strip().lower()
    except Exception:
        return ""


def normalize_phone_digits(raw: str, target_country: str = "") -> str:
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]

    # Strip trunk '0' after known international country codes (e.g., +27 087... -> 2787...)
    known_ccs = sorted({m["dial_code"] for m in COUNTRY_META.values() if m.get("dial_code")}, key=len, reverse=True)
    for cc in known_ccs:
        if digits.startswith(cc + "0") and 10 <= len(digits) - 1 <= 14:
            digits = cc + digits[len(cc) + 1:]
            break

    # Convert local leading-0 numbers using target country metadata
    if digits.startswith("0"):
        meta = COUNTRY_META.get(target_country, {})
        dial = meta.get("dial_code", "")
        local_len = meta.get("local_len")
        if dial and local_len and len(digits) == local_len:
            digits = dial + digits[1:]
        else:
            return ""

    if not (9 <= len(digits) <= 13):
        return ""
    if digits.startswith(("99", "00", "88", "77", "900")):
        return ""
    if digits.startswith("27") and len(digits) != 11:
        return ""
    if digits.startswith("234") and len(digits) not in (12, 13):
        return ""
    if digits.startswith(("255", "254")) and len(digits) != 12:
        return ""
    if digits.startswith("91") and len(digits) != 12:
        return ""
    if len(set(digits)) <= 2 or "1234567" in digits or "000000" in digits:
        return ""
    return digits


def format_phone(digits: str) -> str:
    if not digits or digits.startswith("0"):
        return ""
    if digits.startswith("234") and len(digits) == 13:
        return f"+{digits[:3]} {digits[3:6]} {digits[6:9]} {digits[9:]}"
    if digits.startswith(("255", "254")) and len(digits) == 12:
        return f"+{digits[:3]} {digits[3:6]} {digits[6:9]} {digits[9:]}"
    if digits.startswith("27") and len(digits) == 11:
        return f"+{digits[:2]} {digits[2:4]} {digits[4:7]} {digits[7:]}"
    if digits.startswith("20") and len(digits) == 12:
        return f"+{digits[:2]} {digits[2:5]} {digits[5:8]} {digits[8:]}"
    return f"+{digits}"


def prioritize_emails(emails: List[str], website: str) -> List[str]:
    site_host = domain_label(website)
    base_dom = ".".join(site_host.split(".")[-2:]) if site_host else ""
    priority_prefixes = (
        "procurement", "import", "sourcing", "supply", "purchase",
        "sales", "export", "trade", "commercial", "enquiry", "inquiry", "info",
    )

    def score(em: str) -> Tuple[int, int]:
        same_dom = 0 if (base_dom and base_dom in em.split("@")[-1]) else 1
        pref = len(priority_prefixes)
        for i, p in enumerate(priority_prefixes):
            if em.startswith(p):
                pref = i
                break
        return (same_dom, pref)

    return sorted(dict.fromkeys(e.lower() for e in emails if is_valid_email(e)), key=score)


def prioritize_phones(phones: Dict[str, str], target_country: str) -> List[Tuple[str, str]]:
    dial = COUNTRY_META.get(target_country, {}).get("dial_code", "")

    def sort_key(item: Tuple[str, str]) -> Tuple[int, int]:
        digits, tag = item
        local_match = 0 if (dial and digits.startswith(dial)) else 1
        wa_bonus = 0 if "WA" in tag else 1
        return (local_match, wa_bonus)

    return sorted(phones.items(), key=sort_key)


# ==========================================
# HTTP RETRY HELPER
# ==========================================
def get_with_backoff(
    url: str,
    params: Optional[dict] = None,
    timeout: int = 20,
    retries: int = 3,
) -> requests.Response:
    for attempt in range(retries):
        resp = requests.get(url, params=params, timeout=timeout)
        if resp.status_code != 429:
            resp.raise_for_status()
            return resp
        retry_after = resp.headers.get("Retry-After")
        wait_secs = (
            int(retry_after)
            if (retry_after and retry_after.isdigit())
            else 4 * (attempt + 1)
        )
        time.sleep(wait_secs)
    resp.raise_for_status()
    return resp


def verify_demo_passcode(provided: str) -> None:
    """Validates X-Demo-Passcode header against DEMO_RUN_PASSCODE unless ALLOW_OPEN_RUN is enabled."""
    if ALLOW_OPEN_RUN:
        return
    if not DEMO_RUN_PASSCODE:
        raise HTTPException(
            status_code=503,
            detail="DEMO_RUN_PASSCODE is not configured on the server.",
        )
    if not provided or not secrets.compare_digest(provided.strip(), DEMO_RUN_PASSCODE):
        raise HTTPException(status_code=401, detail="Invalid demo passcode.")


_dns_safety_cache: Dict[str, Tuple[float, bool, str]] = {}
_DNS_OK_TTL_SEC = 1800.0
_DNS_FAIL_TTL_SEC = 45.0


def check_public_url_safety(url: str, retries: int = 2) -> Tuple[bool, str]:
    """
    Blocks loopback, private, link-local, or non-HTTP(S) targets before live agent fetches.
    Caches resolved hosts in-memory so concurrent subpage scrapes don't flood DNS.
    Returns (is_safe, reason) where reason is 'ok', 'invalid_url', 'ssrf_blocked', or 'dns_fail'.
    """
    cleaned = clean_and_validate_url(url)
    if not cleaned:
        return False, "invalid_url"
    host = (urlparse(cleaned).hostname or "").strip().lower()
    if not host or host in ("localhost", "0.0.0.0") or host.endswith((".local", ".internal")):
        return False, "ssrf_blocked"

    now = time.time()
    cached = _dns_safety_cache.get(host)
    if cached and cached[0] > now:
        return cached[1], cached[2]

    last_reason = "dns_fail"
    for attempt in range(max(1, retries)):
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            for info in infos:
                ip_str = info[4][0].split("%")[0]
                ip_obj = ipaddress.ip_address(ip_str)
                if (
                    ip_obj.is_private
                    or ip_obj.is_loopback
                    or ip_obj.is_link_local
                    or ip_obj.is_reserved
                    or ip_obj.is_multicast
                ):
                    _dns_safety_cache[host] = (now + _DNS_OK_TTL_SEC, False, "ssrf_blocked")
                    return False, "ssrf_blocked"
            _dns_safety_cache[host] = (now + _DNS_OK_TTL_SEC, True, "ok")
            return True, "ok"
        except socket.gaierror:
            last_reason = "dns_fail"
            if attempt + 1 < retries:
                time.sleep(0.15)
        except Exception:
            last_reason = "dns_fail"
            break

    _dns_safety_cache[host] = (now + _DNS_FAIL_TTL_SEC, False, last_reason)
    return False, last_reason


def extract_sheet_id(raw: str) -> str:
    """Accepts either a full Google Sheets URL or a bare spreadsheet ID and returns the ID."""
    trimmed = (raw or "").strip()
    if not trimmed:
        return ""
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", trimmed)
    return m.group(1) if m else trimmed


def is_safe_public_url(url: str) -> bool:
    """Blocks loopback, private, link-local, or non-HTTP(S) targets before live agent fetches."""
    ok, _ = check_public_url_safety(url)
    return ok