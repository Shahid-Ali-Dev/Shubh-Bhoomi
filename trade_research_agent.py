import concurrent.futures
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import pandas as pd
import requests
from ddgs import DDGS
from ddgs.exceptions import DDGSException, RatelimitException, TimeoutException
from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

load_dotenv()

# ==========================================
# CONFIGURATION
# ==========================================
HS_CODE = "281511"
PRODUCT_NAME = "Solid Caustic Soda (Sodium Hydroxide Flakes/Pearls)"
PERIOD = "2024"
EXCEL_FILE = "shubh_bhoomi_hs281511_research.xlsx"
COMTRADE_CACHE_FILE = "comtrade_cache.json"
BUYERS_CACHE_FILE = "buyers_cache.json"
CACHE_SCHEMA_VERSION = 2
MAX_HTML_BYTES = 400_000

GEMINI_API_KEY = (
    os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
).strip()
GEMINI_MODEL = (os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()

GROQ_API_KEY = (os.getenv("GROQ_API_KEY") or "").strip()
GROQ_MODEL = (os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b").strip()
USE_GROQ_FIRST = (os.getenv("USE_GROQ_FIRST") or "false").strip().lower() == "true"

GEMINI_FALLBACK_MODELS = list(dict.fromkeys([
    GEMINI_MODEL,
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]))

GROQ_FALLBACK_MODELS = list(dict.fromkeys([
    GROQ_MODEL,
    "openai/gpt-oss-20b",
]))

SERVICE_ACCOUNT_FILE = (
    os.getenv("SERVICE_ACCOUNT_FILE")
    or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    or "service_account.json"
).strip()

TARGET_COUNTRIES = [
    {
        "name": "Nigeria",
        "m49": "566",
        "dial_code": "234",
        "local_len": 11,  # e.g. 08174569456 -> +234 817 456 9456
        "end_use": "Laundry soap, detergent powder, cosmetics, and textile processing",
        "market_fit": "Largest solid caustic soda importer in Africa; limited domestic flake production and India holds the #1 supplier share.",
    },
    {
        "name": "Tanzania",
        "m49": "834",
        "dial_code": "255",
        "local_len": 10,  # e.g. 0659077888 -> +255 659 077 888
        "end_use": "Edible oil refining (palm/sunflower neutralization), bar soap, and detergents",
        "market_fit": "India holds ~70% import share; direct sea freight from Mundra/Pipavav to Dar es Salaam keeps landed cost competitive.",
    },
    {
        "name": "South Africa",
        "m49": "710",
        "dial_code": "27",
        "local_len": 10,  # e.g. 0877024347 -> +27 87 702 4347
        "end_use": "Mining/mineral processing, municipal water treatment, and pulp & paper",
        "market_fit": "Established industrial chemical demand with formal B2B distributors; India supplies ~65% of 2024 imports.",
    },
]

COUNTRY_MAP = {c["name"]: c for c in TARGET_COUNTRIES}

# Multi-batch queries so countries with sparser snippets (like Tanzania) auto-refill to full quota
COUNTRY_QUERY_BATCHES = {
    "Nigeria": [
        [
            "Nigeria chemical distributor caustic soda flakes sodium hydroxide 25kg",
            "Nigeria soap detergent edible oil manufacturer caustic soda",
        ],
        [
            "Lagos OR Kano industrial chemical supplier caustic soda flakes official website",
            "Nigeria bulk raw materials importer sodium hydroxide detergent",
        ],
    ],
    "Tanzania": [
        [
            "Tanzania chemical distributor caustic soda flakes sodium hydroxide 25kg",
            "Tanzania soap detergent edible oil manufacturer caustic soda",
        ],
        [
            '"Dar es Salaam" industrial chemical supplier caustic soda OR sodium hydroxide',
            '"Mwanza" OR "Arusha" Tanzania chemical company caustic soda flakes',
        ],
        [
            "Tanzania edible oil refinery washing soap manufacturer official website",
            "caustic soda flakes importers Tanzania volza OR directory",
        ],
    ],
    "South Africa": [
        [
            "South Africa chemical distributor caustic soda flakes sodium hydroxide 25kg",
            "South Africa mining water treatment detergent chemical supplier caustic soda",
        ],
        [
            "Johannesburg OR Durban bulk industrial chemical distributor sodium hydroxide",
            "South Africa inorganic chemical importer caustic soda flakes official site",
        ],
    ],
}

DIRECTORY_DOMAINS = {
    "volza.com", "panjiva.com", "importgenius.com", "trademap.org", "indiamart.com",
    "tradeindia.com", "alibaba.com", "made-in-china.com", "eximpedia.app", "exportgenius.in",
    "zauba.com", "zaubacorp.com", "linkedin.com", "facebook.com", "instagram.com",
    "twitter.com", "x.com", "youtube.com", "wikipedia.org", "zoominfo.com", "dnb.com",
    "bloomberg.com", "kompass.com", "europages.com", "globalsources.com", "seair.co.in",
    "cybex.in", "tendata.com", "tridge.com", "go4worldbusiness.com", "exportersindia.com",
    "yellowpages", "businesslist", "rocketreach.co", "apollo.io", "crunchbase.com",
    "oec.world", "worldbank.org", "un.org", "scribd.com", "issuu.com", "takealot.com", 
    "jiji.ng", "jiji.com", "jiji.co.tz", "olx.com", "gumtree.co.za",
}

CLASSIFIED_DOMAINS = {"jiji.ng", "jiji.com", "jiji.co.tz", "olx.com", "gumtree.co.za", "takealot.com"}

TRADE_REGISTRY_DOMAINS = {
    "volza.com", "panjiva.com", "importgenius.com", "trademap.org",
    "oec.world", "worldbank.org", "un.org", "rmrdc.gov.ng", "gov.ng",
}

IGNORED_EMAIL_PARTS = (
    "example.", "sentry.", "wixpress.", "volza.", "indiamart.", "tradeindia.",
    "noreply@", "no-reply@", "donotreply@", "support@google", "privacy@",
    "username@", "yourname@", "name@company", "email@domain", "test@",
    "cloudflare", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif", ".js", ".css",
)

COMPANY_STOP_WORDS = {
    "ltd", "limited", "plc", "pty", "inc", "corp", "company", "group", "industries",
    "industrial", "chemicals", "chemical", "products", "nigeria", "tanzania", "south",
    "africa", "systems", "trading", "international", "enterprises", "services", "the", "and",
}

SKIP_LINK_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".svg", ".webp", ".gif", ".zip", ".docx", ".xlsx", ".mp4",
)

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

UNAVAILABLE_MODELS: Set[str] = set()


# ==========================================
# PYDANTIC SCHEMA
# ==========================================
class BuyerRecord(BaseModel):
    company_name: str = Field(
        description="Official registered name of the bulk B2B importing/buying company operating inside the target country."
    )
    country: str = Field(description="Target country where this buyer operates.")
    industry_sector: str = Field(
        description="Specific manufacturing, edible oil, soap/detergent, water treatment, mining, or bulk chemical distribution sector."
    )
    website: str = Field(
        description="Official corporate website URL starting with https:// or http:// (empty string if not confirmed)."
    )
    contact_role_or_email: str = Field(
        description="Public email or phone number found in the snippet, or empty string if absent."
    )
    verification_source: str = Field(
        description="Exact https:// URL copied verbatim from the provided search results."
    )


class BuyerList(BaseModel):
    buyers: List[BuyerRecord]


# ==========================================
# CACHE & URL HELPERS
# ==========================================
def _strip_json_fences(text: str) -> str:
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


def load_buyers_cache() -> dict:
    if os.path.exists(BUYERS_CACHE_FILE):
        try:
            with open(BUYERS_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("_version") == CACHE_SCHEMA_VERSION:
                return data.get("countries", {})
            print("[CACHE] Outdated buyers_cache.json schema — rebuilding cleanly.")
        except Exception:
            pass
    return {}


def save_buyers_cache(countries_data: dict) -> None:
    payload = {"_version": CACHE_SCHEMA_VERSION, "countries": countries_data}
    with open(BUYERS_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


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
    """Shows domain + shortened subpage path so product pages look distinct from homepages."""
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


def is_trade_registry(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower().removeprefix("www.")
    return any(d in host for d in TRADE_REGISTRY_DOMAINS)


def sheets_hyperlink(url: str, label: str = "") -> str:
    clean_url = clean_and_validate_url(url)
    if not clean_url:
        return ""
    display = (label or domain_label(clean_url)).replace('"', '""')
    safe_url = clean_url.replace('"', '""')
    return f'=HYPERLINK("{safe_url}", "{display}")'


def is_valid_email(email: str) -> bool:
    em = email.strip().lower()
    if not re.match(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,10}$", em):
        return False
    return not any(bad in em for bad in IGNORED_EMAIL_PARTS)


def _sheets_mailto_formula(email: str) -> str:
    em = (email or "").strip()
    if not is_valid_email(em):
        return ""
    safe = em.replace('"', '""')
    return f'=HYPERLINK("mailto:{safe}", "{safe}")'


def _wa_url_from_display(phone_display: str) -> str:
    digits = re.sub(r"\D", "", str(phone_display or ""))
    if not (9 <= len(digits) <= 15) or digits.startswith("0"):
        return ""
    return f"https://wa.me/{digits}"


def _sheets_whatsapp_formula(phone_display: str) -> str:
    wa_url = _wa_url_from_display(phone_display)
    if not wa_url:
        return ""
    label = f"WA · {str(phone_display).strip()}".replace('"', '""')
    return f'=HYPERLINK("{wa_url}", "{label}")'


def create_ddgs_client():
    try:
        return DDGS(timeout=7)
    except TypeError:
        return DDGS()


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

    # Strip trunk '0' after international country code (e.g., +27 087... -> 2787...)
    for cc in ("234", "255", "254", "27"):
        if digits.startswith(cc + "0") and 11 <= len(digits) - 1 <= 13:
            digits = cc + digits[len(cc) + 1:]
            break

    # Convert local leading-0 numbers (e.g., 0877024347 or +0877024347 -> 27877024347)
    if digits.startswith("0"):
        meta = COUNTRY_MAP.get(target_country, {})
        dial = meta.get("dial_code", "")
        local_len = meta.get("local_len")
        if dial and local_len and len(digits) == local_len:
            digits = dial + digits[1:]
        else:
            return ""  # Never emit invalid E.164 starting with +0

    if not (9 <= len(digits) <= 15):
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
    dial = COUNTRY_MAP.get(target_country, {}).get("dial_code", "")

    def sort_key(item: Tuple[str, str]) -> Tuple[int, int]:
        digits, tag = item
        local_match = 0 if (dial and digits.startswith(dial)) else 1
        wa_bonus = 0 if "WA" in tag else 1
        return (local_match, wa_bonus)

    return sorted(phones.items(), key=sort_key)


# ==========================================
# HTML CONTACT & KEYWORD EXTRACTOR (STDLIB)
# ==========================================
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
                    if is_valid_email(part):
                        self.emails.append(part.lower())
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
            if any(k in path_low or k in anchor for k in ("contact", "reach-us", "get-in-touch", "enquir", "inquir", "quote", "rfq")):
                score = 1 if ("contact" in path_low or "contact" in anchor) else 2
                self.contact_links.append((score, full_url))
            elif "about" in path_low or "about" in anchor:
                self.contact_links.append((3, full_url))

    def get_clean_text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self.text_parts)).strip()


def extract_contacts_from_plain_text(
    text: str,
    emails_out: List[str],
    phones_out: Dict[str, str],
    target_country: str = "",
) -> None:
    if not text:
        return
    for em in re.findall(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}\b", text):
        if is_valid_email(em):
            emails_out.append(em.lower())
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


# ==========================================
# STEP 1: UN COMTRADE PUBLIC API (CACHED)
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
        print(f"   [429 Rate Limit] Waiting {wait_secs}s before retry {attempt + 1}/{retries}...")
        time.sleep(wait_secs)
    resp.raise_for_status()
    return resp


def fetch_partner_lookup() -> dict:
    url = "https://comtradeapi.un.org/files/v1/app/reference/partnerAreas.json"
    try:
        resp = get_with_backoff(url, timeout=15, retries=2)
        results = resp.json().get("results", [])
        return {str(item["id"]): item["text"] for item in results}
    except Exception as e:
        print(f"[WARN] Could not fetch UN partner reference table: {e}")
        return {
            "356": "India", "156": "China", "634": "Qatar",
            "784": "United Arab Emirates", "586": "Pakistan",
        }


def fetch_un_comtrade_market_data() -> pd.DataFrame:
    partner_map = fetch_partner_lookup()
    base_url = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
    rows = []

    for idx, country in enumerate(TARGET_COUNTRIES):
        if idx > 0:
            time.sleep(2.5)
        print(f"[UN Comtrade API] Fetching {PERIOD} import stats for {country['name']} (HS {HS_CODE})...")
        params = {
            "reporterCode": country["m49"],
            "period": PERIOD,
            "cmdCode": HS_CODE,
            "flowCode": "M",
            "partner2Code": "0",
            "customsCode": "C00",
            "motCode": "0",
        }
        try:
            resp = get_with_backoff(base_url, params=params, timeout=20, retries=3)
            records = resp.json().get("data", [])

            world_total = 0.0
            partners = []
            for rec in records:
                p_code = str(rec.get("partnerCode", ""))
                val = float(rec.get("primaryValue") or 0.0)
                if p_code == "0":
                    world_total = max(world_total, val)
                elif val > 0:
                    p_name = partner_map.get(p_code, f"Partner-{p_code}")
                    partners.append((p_name, val))

            if world_total == 0.0 and partners:
                world_total = sum(v for _, v in partners)

            partners.sort(key=lambda x: x[1], reverse=True)
            top_3_str = (
                "; ".join(
                    f"{i+1}. {name} (${val/1e6:.2f}M / {(val/world_total*100):.1f}%)"
                    for i, (name, val) in enumerate(partners[:3])
                )
                if world_total > 0
                else "Data pending"
            )

            rows.append({
                "Country": country["name"],
                "2024 Total Import Value (USD)": round(world_total),
                "Top 3 Supplying Countries (UN Comtrade 2024)": top_3_str,
                "Key End-Use Industries": country["end_use"],
                "Why Strong Market for Shubh Bhoomi": country["market_fit"],
                "Primary API Endpoint": (
                    f"{base_url}?reporterCode={country['m49']}"
                    f"&period={PERIOD}&cmdCode={HS_CODE}&flowCode=M"
                ),
            })
            print(f"   -> {country['name']}: ${world_total:,.0f}")
        except Exception as e:
            print(f"[ERROR] UN Comtrade fetch failed for {country['name']}: {e}")

    return pd.DataFrame(rows)


def load_or_fetch_markets(force_refresh: bool = False) -> pd.DataFrame:
    if not force_refresh and os.path.exists(COMTRADE_CACHE_FILE):
        try:
            with open(COMTRADE_CACHE_FILE, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if isinstance(cached, list) and cached:
                df = pd.DataFrame(cached)
                col = "2024 Total Import Value (USD)"
                if col in df.columns:
                    df[col] = df[col].apply(lambda x: round(parse_usd_value(x) or 0))
                if "Country" in df.columns:
                    df["Key End-Use Industries"] = df["Country"].map(
                        lambda c: COUNTRY_MAP.get(c, {}).get("end_use", "")
                    )
                    df["Why Strong Market for Shubh Bhoomi"] = df["Country"].map(
                        lambda c: COUNTRY_MAP.get(c, {}).get("market_fit", "")
                    )
                print(f"[CACHE] Loaded UN Comtrade market data from {COMTRADE_CACHE_FILE} (pass --refresh to re-fetch)")
                return df
        except Exception as e:
            print(f"[WARN] Could not read {COMTRADE_CACHE_FILE} ({e}); fetching fresh data.")

    df = fetch_un_comtrade_market_data()
    if len(df) == len(TARGET_COUNTRIES):
        with open(COMTRADE_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(df.to_dict(orient="records"), f, indent=2)
        print(f"[CACHE] Saved UN Comtrade results to {COMTRADE_CACHE_FILE}")
    elif not df.empty:
        print("[WARN] Partial UN Comtrade fetch — not caching so next run retries missing countries.")
    return df


# ==========================================
# STEP 2: DDGS SEARCH + EXTRACTION + CONTACT SCRAPING
# ==========================================
def search_web_snippets(
    queries: List[str],
    max_results: int = 7,
    seen_urls: Optional[Set[str]] = None,
) -> List[dict]:
    if seen_urls is None:
        seen_urls = set()
    collected = []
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
                    if any(d in domain_label(clean_url) for d in CLASSIFIED_DOMAINS):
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
                print(f"   [DDGS WARN] {backend} failed ({str(e)[:50]})")
            if attempt < len(backends) - 1:
                time.sleep(1.2)
        if q_idx < len(queries) - 1:
            time.sleep(0.5)

    return collected


def _call_gemini_structured(client: genai.Client, model: str, prompt: str) -> BuyerList:
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=BuyerList,
            temperature=0.1,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        ),
    )
    if not response.text:
        raise ValueError(f"{model} returned empty text.")
    return BuyerList.model_validate_json(_strip_json_fences(response.text))


def _call_groq_structured(model: str, prompt: str) -> BuyerList:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set in .env")

    schema_json = json.dumps(BuyerList.model_json_schema(), indent=2)
    full_prompt = (
        f"{prompt}\n\n"
        f"Return ONLY a valid json object matching this exact JSON schema:\n{schema_json}"
    )
    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a precise B2B trade data extractor. Respond with valid json only.",
                },
                {"role": "user", "content": full_prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
        },
        timeout=40,
    )
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")

    content = resp.json()["choices"][0]["message"]["content"]
    if not content:
        raise ValueError(f"{model} returned empty content.")
    return BuyerList.model_validate_json(_strip_json_fences(content))


def extract_buyers_with_fallback(
    gemini_client: Optional[genai.Client],
    prompt: str,
) -> Tuple[BuyerList, str]:
    errors_seen: List[str] = []

    def try_gemini() -> Optional[Tuple[BuyerList, str]]:
        if gemini_client is None:
            errors_seen.append("gemini: GEMINI_API_KEY not configured")
            return None
        for model in GEMINI_FALLBACK_MODELS:
            label = f"gemini/{model}"
            if label in UNAVAILABLE_MODELS:
                continue
            try:
                print(f"   [LLM] Trying Gemini: {model}...")
                parsed = _call_gemini_structured(gemini_client, model, prompt)
                return parsed, label
            except genai_errors.APIError as e:
                code = getattr(e, "code", None)
                if code in (404, 429, 500, 503, 504):
                    UNAVAILABLE_MODELS.add(label)
                    print(f"   [FALLBACK] {model} returned HTTP {code} (skipping for rest of run)")
                else:
                    print(f"   [FALLBACK] {model} failed -> {str(e)[:90]}")
                errors_seen.append(f"{label}: HTTP {code} ({str(e)[:80]})")
            except Exception as e:
                errors_seen.append(f"{label}: {type(e).__name__} ({str(e)[:80]})")
                print(f"   [FALLBACK] {model} failed -> {str(e)[:90]}")
        return None

    def try_groq() -> Optional[Tuple[BuyerList, str]]:
        if not GROQ_API_KEY:
            errors_seen.append("groq: GROQ_API_KEY not configured")
            return None
        for model in GROQ_FALLBACK_MODELS:
            label = f"groq/{model}"
            if label in UNAVAILABLE_MODELS:
                continue
            try:
                print(f"   [LLM] Trying Groq: {model}...")
                parsed = _call_groq_structured(model, prompt)
                return parsed, label
            except Exception as e:
                UNAVAILABLE_MODELS.add(label)
                errors_seen.append(f"{label}: {type(e).__name__} ({str(e)[:80]})")
                print(f"   [FALLBACK] groq/{model} failed -> {str(e)[:90]}")
        return None

    order = [try_groq, try_gemini] if USE_GROQ_FIRST else [try_gemini, try_groq]
    for provider_fn in order:
        result = provider_fn()
        if result is not None:
            return result

    raise RuntimeError("All LLM providers failed:\n- " + "\n- ".join(errors_seen))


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


def verify_and_scrape_buyer(buyer: dict) -> dict:
    """Checks live site, scrapes Email/Phone/WhatsApp/Contact Page, and audits buyer quality."""
    country = buyer["Country"]
    dial_code = COUNTRY_MAP.get(country, {}).get("dial_code", "")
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
        seen_c = set()
        ordered = []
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

    # Populate separate Email, Phone, and WhatsApp columns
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

    # Automated quality / red-flag audit
    if best_phones and dial_code:
        if not any(d.startswith(dial_code) for d, _ in best_phones):
            foreign_cc = best_phones[0][0][:2]
            notes.append(f"Foreign phone (+{foreign_cc}?) — verify HQ")
            score -= 10

    low = " ".join(combined_text_parts).lower()
    if low:
        if any(k in low for k in ("caustic soda", "sodium hydroxide", "naoh")):
            notes.append("Caustic soda listed")
            score += 3
        if any(k in low for k in ("gum acacia", "gum arabic", "gum powder")):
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
        DIY_RE = re.compile(r"\b(?:soap[- ]making\s+kit|craft(?:ing)?\s+soap|hobby|diy|takealot|sold\s+out)\b", re.I)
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
        and not any(d in domain_label(src) for d in CLASSIFIED_DOMAINS)
    )

def discover_verified_buyers(refresh_buyers: bool = False) -> pd.DataFrame:
    gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
    quotas = {"Nigeria": 4, "Tanzania": 3, "South Africa": 3}
    cache = {} if refresh_buyers else load_buyers_cache()
    selected_rows: List[dict] = []

    def use_cached(country_name: str, quota: int, reason: str) -> None:
        cached_rows = cache.get(country_name, [])[:quota]
        if cached_rows:
            print(f"   [CACHE FALLBACK] {reason}; loaded {len(cached_rows)} cached buyer(s) for {country_name}.")
            selected_rows.extend(cached_rows)
        else:
            print(f"   [WARN] {reason} and no cached buyers for {country_name}; skipping.")

    try:
        for country_name, quota in quotas.items():
            # Reuse complete cached country unless --refresh-buyers is passed
            if not refresh_buyers and len(cache.get(country_name, [])) >= quota:
                cached_rows = cache[country_name][:quota]
                print(f"[CACHE] Loaded {len(cached_rows)} cached buyer(s) for {country_name} (pass --refresh-buyers to re-scrape)")
                selected_rows.extend(cached_rows)
                continue

            batches = COUNTRY_QUERY_BATCHES.get(country_name, [])
            seen_urls: Set[str] = set()
            seen_names: Set[str] = set()
            checked_pool: List[dict] = []
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

            for batch_idx, queries in enumerate(batches, start=1):
                strong_count = sum(1 for c in checked_pool if is_qualified_buyer(c))
                if strong_count >= quota:
                    break

                need = max(quota + 2 - len(checked_pool), 3)
                print(f"[DDGS Search] {country_name} batch {batch_idx}/{len(batches)} (need {quota}, have {len(checked_pool)} verified)...")
                snippets = search_web_snippets(queries, max_results=7, seen_urls=seen_urls)
                print(f"   -> Collected {len(snippets)} new valid https results.")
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
                    f"that import, distribute, or industrially consume Solid Caustic Soda / Sodium Hydroxide Flakes "
                    f"(HS {HS_CODE}) for soap, detergent, edible oil refining, water treatment, or mining.\n\n"
                    f"Strict Rules:\n"
                    f"- ONLY include companies supported by the search results below (do not invent names).\n"
                    f"- Prefer companies headquartered IN {country_name} over foreign exporters or suppliers from neighboring countries.\n"
                    f"- EXCLUDE Indian/Chinese exporters shipping INTO {country_name} (e.g., SNDB, GACL, Grasim, DCM Shriram).\n"
                    f"- EXCLUDE small DIY/craft soap-making shops and B2B directories (Volza, TradeMap, IndiaMART, Alibaba, LinkedIn) as the buyer company.\n"
                    f"{exclude_str}"
                    f"- For verification_source, copy an EXACT https:// URL from the search results below.\n"
                    f"- For website, give the company's own homepage (prefer country-specific paths like /ng or /en-za/). Leave empty string if unsure.\n\n"
                    f"SEARCH RESULTS:\n{evidence_text}"
                )

                try:
                    parsed, model_used = extract_buyers_with_fallback(gemini_client, prompt)
                except Exception as e:
                    print(f"   [WARN] LLM extraction failed on batch {batch_idx}: {str(e)[:80]}")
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

                print(f"   -> {len(new_candidates)} new candidate(s) via {model_used}; scraping & auditing...")
                with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                    checked_pool.extend(pool.map(verify_and_scrape_buyer, new_candidates))

            if not checked_pool:
                use_cached(country_name, quota, "No candidates discovered across batches")
                continue

            checked_pool.sort(key=lambda x: x.get("_fit_score", 0), reverse=True)
            top = checked_pool[:quota]
            for item in top:
                item.pop("_fit_score", None)

            existing_cache = cache.get(country_name, [])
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

            if len(final_rows) >= len(existing_cache):
                cache[country_name] = final_rows
                save_buyers_cache(cache)
                print(f"   [CACHE] Saved {len(final_rows)}/{quota} buyer(s) for {country_name}")

            for item in final_rows:
                ph_prev = item["Phone"].replace("\n", " / ") or "-"
                print(
                    f"   -> {item['Company Name']} | {item['Website Status']} "
                    f"| Email: {item['Email'] or '-'} | Tel: {ph_prev} | WA: {item['WhatsApp'] or '-'} "
                    f"| {item['Buyer Fit / Notes']}"
                )
                selected_rows.append(item)
    finally:
        if gemini_client is not None:
            gemini_client.close()

    total_target = sum(quotas.values())
    if len(selected_rows) < total_target:
        print(f"[WARN] Extracted {len(selected_rows)}/{total_target} buyers. Re-run with --refresh-buyers or add manually.")

    return pd.DataFrame(selected_rows)


# ==========================================
# STEP 3: CLICKABLE, FORMATTED EXCEL + GOOGLE SHEETS
# ==========================================
def build_sources_df() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "Dataset": "Macro Import Values & Partner Shares (2024)",
            "Source": "UN Comtrade Public API v1 (HS 281511)",
            "URL": "https://comtradeapi.un.org/public/v1/preview/C/A/HS",
            "Notes": "Automated JSON query for Nigeria (566), Tanzania (834), and South Africa (710) with retry/backoff and local cache.",
        },
        {
            "Dataset": "Cross-Verification Trade Portal",
            "Source": "World Bank WITS & OEC Bilateral Trade",
            "URL": "https://wits.worldbank.org/trade/comtrade/en/country/ALL/year/2024/tradeflow/Imports/partner/WLD/product/281511",
            "Notes": "Confirms HS 281511 (solid flakes/pearls) is preferred over liquid HS 281512 for 20-ft container shipping.",
        },
        {
            "Dataset": "Buyer Discovery, Contact Scraping & Audit",
            "Source": "Multi-Batch DDGS Search + Structured LLM Extraction + HTML Contact Scraper",
            "URL": "https://www.volza.com/p/caustic-soda-flakes/buyers/",
            "Notes": "Refills weak markets via city/port queries, splits Email/Phone/WhatsApp into clickable CRM columns, flags foreign phone codes & small-pack cues, and checks HTTP status.",
        },
    ])


def save_formatted_excel(
    df_markets: pd.DataFrame,
    df_buyers: pd.DataFrame,
    df_sources: pd.DataFrame,
) -> None:
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    header_fill = PatternFill("solid", fgColor="1B365D")
    zebra_fill = PatternFill("solid", fgColor="F4F7FA")
    total_fill = PatternFill("solid", fgColor="E2E8F0")
    green_fill = PatternFill("solid", fgColor="DCFCE7")
    amber_fill = PatternFill("solid", fgColor="FEF3C7")
    red_fill = PatternFill("solid", fgColor="FEE2E2")

    header_font = Font(color="FFFFFF", bold=True, size=10)
    body_font = Font(color="111827", size=10)
    link_font = Font(color="1D4ED8", underline="single", size=10)
    bold_font = Font(color="111827", bold=True, size=10)
    green_font = Font(color="166534", bold=True, size=10)
    amber_font = Font(color="92400E", bold=True, size=10)
    red_font = Font(color="991B1B", bold=True, size=10)

    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    url_labels = {
        "Primary API Endpoint": lambda u: "UN Comtrade JSON",
        "Contact Page": lambda u: "Contact Page",
        "Official Website": domain_label,
        "Verification Source": smart_source_label,
        "URL": domain_label,
    }

    tab_specs = {
        "1_Target_Markets": (df_markets, [15, 24, 44, 34, 46, 22], True),
        "2_Verified_Buyers": (df_buyers, [26, 13, 26, 23, 22, 27, 22, 20, 14, 32, 28, 19], False),
        "3_Sources_Methodology": (df_sources, [34, 42, 26, 58], False),
    }

    with pd.ExcelWriter(EXCEL_FILE, engine="openpyxl") as writer:
        for tab_name, (df, widths, add_total) in tab_specs.items():
            df.to_excel(writer, sheet_name=tab_name, index=False)
            ws = writer.sheets[tab_name]
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            ws.views.sheetView[0].showGridLines = True

            for c_idx, width in enumerate(widths[: len(df.columns)], start=1):
                ws.column_dimensions[get_column_letter(c_idx)].width = width

            ws.row_dimensions[1].height = 30
            for c_idx in range(1, len(df.columns) + 1):
                cell = ws.cell(row=1, column=c_idx)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                cell.border = border

            for r_idx in range(2, len(df) + 2):
                max_lines = 2
                for c_idx, col_name in enumerate(df.columns, start=1):
                    cell = ws.cell(row=r_idx, column=c_idx)
                    val_str = "" if cell.value is None else str(cell.value)
                    cell.font = body_font
                    cell.border = border
                    if r_idx % 2 == 1:
                        cell.fill = zebra_fill

                    if col_name in url_labels:
                        clean_u = clean_and_validate_url(val_str)
                        if clean_u:
                            cell.value = url_labels[col_name](clean_u)
                            cell.hyperlink = clean_u
                            cell.font = link_font
                        else:
                            cell.value = ""
                        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
                    elif col_name == "Email" and is_valid_email(val_str):
                        cell.hyperlink = f"mailto:{val_str.strip()}"
                        cell.font = link_font
                        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
                    elif col_name == "WhatsApp" and _wa_url_from_display(val_str):
                        cell.value = f"WA · {val_str.strip()}"
                        cell.hyperlink = _wa_url_from_display(val_str)
                        cell.font = link_font
                        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
                    else:
                        cell.alignment = Alignment(
                            horizontal="right" if col_name == "2024 Total Import Value (USD)" else "left",
                            vertical="center",
                            wrap_text=True,
                        )
                        if col_name == "2024 Total Import Value (USD)":
                            cell.number_format = "$#,##0"
                        max_lines = max(max_lines, val_str.count("\n") + 1, (len(val_str) // 34) + 1)

                    if col_name == "Website Status":
                        if "VERIFIED" in val_str:
                            cell.fill, cell.font = green_fill, green_font
                        elif "Bot-Protected" in val_str or "403" in val_str:
                            cell.fill, cell.font = amber_fill, amber_font
                        elif "Not Found" in val_str or "Unreachable" in val_str or "SSL" in val_str:
                            cell.fill, cell.font = red_fill, red_font

                ws.row_dimensions[r_idx].height = max(28, min(78, max_lines * 15 + 8))

            if add_total and not df.empty:
                tot_row = len(df) + 2
                ws.row_dimensions[tot_row].height = 26
                ws.cell(row=tot_row, column=1, value="TOTAL (3 Markets)")
                sum_cell = ws.cell(row=tot_row, column=2, value=f"=SUM(B2:B{tot_row-1})")
                sum_cell.number_format = "$#,##0"
                ws.cell(row=tot_row, column=3, value="Combined 2024 addressable imports across target markets")
                for c_idx in range(1, len(df.columns) + 1):
                    c = ws.cell(row=tot_row, column=c_idx)
                    c.fill = total_fill
                    c.font = bold_font
                    c.border = border
                    c.alignment = Alignment(
                        horizontal="right" if c_idx == 2 else "left",
                        vertical="center",
                    )

    print(f"[SUCCESS] Saved formatted Excel workbook with clickable links: {EXCEL_FILE}")


def _rgb(hex_color: str) -> dict:
    h = hex_color.lstrip("#")
    return {
        "red": int(h[0:2], 16) / 255.0,
        "green": int(h[2:4], 16) / 255.0,
        "blue": int(h[4:6], 16) / 255.0,
    }


def _safe_sheets_value(v, col_name: str):
    url_labels = {
        "Primary API Endpoint": lambda u: "UN Comtrade JSON",
        "Contact Page": lambda u: "Contact Page",
        "Official Website": domain_label,
        "Verification Source": smart_source_label,
        "URL": domain_label,
    }
    raw = "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)

    if col_name in url_labels:
        clean_u = clean_and_validate_url(raw)
        return sheets_hyperlink(clean_u, url_labels[col_name](clean_u)) if clean_u else ""
    if col_name == "Email":
        return _sheets_mailto_formula(raw)
    if col_name == "WhatsApp":
        return _sheets_whatsapp_formula(raw)

    if isinstance(v, (int, float)):
        return v
    if raw.startswith(("+", "-", "=", "@")):
        return "'" + raw
    return raw


def _is_link_cell_populated(val, col_name: str) -> bool:
    s = str(val or "").strip()
    if not s:
        return False
    if col_name == "Email":
        return is_valid_email(s)
    if col_name == "WhatsApp":
        return bool(_wa_url_from_display(s))
    return bool(clean_and_validate_url(s))


def apply_google_sheets_formatting(sh, tab_meta: List[Tuple]) -> None:
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties.sheetId,conditionalFormats)"})
    existing_cf = {
        s["properties"]["sheetId"]: len(s.get("conditionalFormats", []))
        for s in meta.get("sheets", [])
    }

    requests_batch = []
    navy = _rgb("1B365D")
    white = _rgb("FFFFFF")
    zebra = _rgb("F4F7FA")
    total_bg = _rgb("E2E8F0")
    border_col = _rgb("CBD5E1")
    text_dark = _rgb("111827")
    link_blue = _rgb("1D4ED8")

    thin_border = {"style": "SOLID", "color": border_col}
    link_cols = {
        "Official Website", "Email", "WhatsApp", "Contact Page",
        "Verification Source", "Primary API Endpoint", "URL",
    }

    for ws, df, col_widths, tab_hex, has_total_row in tab_meta:
        sid = ws.id
        num_cols = len(df.columns)
        data_rows = len(df)
        total_rows = 1 + data_rows + (1 if has_total_row and data_rows else 0)
        filter_end_row = 1 + data_rows

        for idx in range(existing_cf.get(sid, 0) - 1, -1, -1):
            requests_batch.append({
                "deleteConditionalFormatRule": {"sheetId": sid, "index": idx}
            })

        # Clear stale filter and leftover formatting from earlier column layouts
        requests_batch.append({"clearBasicFilter": {"sheetId": sid}})
        requests_batch.append({
            "repeatCell": {
                "range": {
                    "sheetId": sid,
                    "startRowIndex": 0,
                    "endRowIndex": max(total_rows + 5, 50),
                    "startColumnIndex": 0,
                    "endColumnIndex": max(num_cols + 5, 16),
                },
                "cell": {"userEnteredFormat": {}},
                "fields": "userEnteredFormat",
            }
        })

        requests_batch.append({
            "updateSheetProperties": {
                "properties": {
                    "sheetId": sid,
                    "tabColorStyle": {"rgbColor": _rgb(tab_hex)},
                    "gridProperties": {"frozenRowCount": 1},
                },
                "fields": "tabColorStyle,gridProperties.frozenRowCount",
            }
        })

        requests_batch.append({
            "setBasicFilter": {
                "filter": {
                    "range": {
                        "sheetId": sid,
                        "startRowIndex": 0,
                        "endRowIndex": filter_end_row,
                        "startColumnIndex": 0,
                        "endColumnIndex": num_cols,
                    }
                }
            }
        })

        requests_batch.append({
            "repeatCell": {
                "range": {
                    "sheetId": sid,
                    "startRowIndex": 0,
                    "endRowIndex": total_rows,
                    "startColumnIndex": 0,
                    "endColumnIndex": num_cols,
                },
                "cell": {
                    "userEnteredFormat": {
                        "backgroundColor": white,
                        "textFormat": {
                            "fontFamily": "Inter",
                            "fontSize": 10,
                            "foregroundColor": text_dark,
                            "bold": False,
                            "underline": False,
                        },
                        "verticalAlignment": "MIDDLE",
                        "horizontalAlignment": "LEFT",
                        "wrapStrategy": "WRAP",
                        "padding": {"top": 6, "bottom": 6, "left": 8, "right": 8},
                    }
                },
                "fields": "userEnteredFormat(backgroundColor,textFormat,verticalAlignment,horizontalAlignment,wrapStrategy,padding)",
            }
        })

        requests_batch.append({
            "updateBorders": {
                "range": {
                    "sheetId": sid,
                    "startRowIndex": 0,
                    "endRowIndex": total_rows,
                    "startColumnIndex": 0,
                    "endColumnIndex": num_cols,
                },
                "top": thin_border,
                "bottom": thin_border,
                "left": thin_border,
                "right": thin_border,
                "innerHorizontal": thin_border,
                "innerVertical": thin_border,
            }
        })

        requests_batch.append({
            "repeatCell": {
                "range": {
                    "sheetId": sid,
                    "startRowIndex": 0,
                    "endRowIndex": 1,
                    "startColumnIndex": 0,
                    "endColumnIndex": num_cols,
                },
                "cell": {
                    "userEnteredFormat": {
                        "backgroundColor": navy,
                        "textFormat": {
                            "fontFamily": "Inter",
                            "fontSize": 10,
                            "foregroundColor": white,
                            "bold": True,
                        },
                        "verticalAlignment": "MIDDLE",
                    }
                },
                "fields": "userEnteredFormat(backgroundColor,textFormat,verticalAlignment)",
            }
        })
        requests_batch.append({
            "updateDimensionProperties": {
                "range": {"sheetId": sid, "dimension": "ROWS", "startIndex": 0, "endIndex": 1},
                "properties": {"pixelSize": 38},
                "fields": "pixelSize",
            }
        })

        for r in range(2, filter_end_row, 2):
            requests_batch.append({
                "repeatCell": {
                    "range": {
                        "sheetId": sid,
                        "startRowIndex": r,
                        "endRowIndex": r + 1,
                        "startColumnIndex": 0,
                        "endColumnIndex": num_cols,
                    },
                    "cell": {"userEnteredFormat": {"backgroundColor": zebra}},
                    "fields": "userEnteredFormat.backgroundColor",
                }
            })

        if has_total_row and data_rows:
            requests_batch.append({
                "repeatCell": {
                    "range": {
                        "sheetId": sid,
                        "startRowIndex": filter_end_row,
                        "endRowIndex": total_rows,
                        "startColumnIndex": 0,
                        "endColumnIndex": num_cols,
                    },
                    "cell": {
                        "userEnteredFormat": {
                            "backgroundColor": total_bg,
                            "textFormat": {"bold": True, "fontSize": 10, "foregroundColor": text_dark},
                        }
                    },
                    "fields": "userEnteredFormat(backgroundColor,textFormat)",
                }
            })

        for c_idx, col_name in enumerate(df.columns):
            px = col_widths[c_idx] if c_idx < len(col_widths) else 180
            requests_batch.append({
                "updateDimensionProperties": {
                    "range": {
                        "sheetId": sid,
                        "dimension": "COLUMNS",
                        "startIndex": c_idx,
                        "endIndex": c_idx + 1,
                    },
                    "properties": {"pixelSize": px},
                    "fields": "pixelSize",
                }
            })

            if col_name in link_cols and data_rows:
                requests_batch.append({
                    "repeatCell": {
                        "range": {
                            "sheetId": sid,
                            "startRowIndex": 1,
                            "endRowIndex": filter_end_row,
                            "startColumnIndex": c_idx,
                            "endColumnIndex": c_idx + 1,
                        },
                        "cell": {"userEnteredFormat": {"wrapStrategy": "CLIP"}},
                        "fields": "userEnteredFormat.wrapStrategy",
                    }
                })
                for r_offset, val in enumerate(df[col_name].tolist()):
                    if _is_link_cell_populated(val, col_name):
                        requests_batch.append({
                            "repeatCell": {
                                "range": {
                                    "sheetId": sid,
                                    "startRowIndex": 1 + r_offset,
                                    "endRowIndex": 2 + r_offset,
                                    "startColumnIndex": c_idx,
                                    "endColumnIndex": c_idx + 1,
                                },
                                "cell": {
                                    "userEnteredFormat": {
                                        "textFormat": {
                                            "foregroundColor": link_blue,
                                            "underline": True,
                                        }
                                    }
                                },
                                "fields": "userEnteredFormat.textFormat(foregroundColor,underline)",
                            }
                        })

            if col_name == "2024 Total Import Value (USD)":
                requests_batch.append({
                    "repeatCell": {
                        "range": {
                            "sheetId": sid,
                            "startRowIndex": 1,
                            "endRowIndex": total_rows,
                            "startColumnIndex": c_idx,
                            "endColumnIndex": c_idx + 1,
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "horizontalAlignment": "RIGHT",
                                "numberFormat": {"type": "CURRENCY", "pattern": "$#,##0"},
                            }
                        },
                        "fields": "userEnteredFormat(horizontalAlignment,numberFormat)",
                    }
                })

            if col_name == "Website Status" and data_rows:
                status_rules = [
                    ("VERIFIED", "DCFCE7", "166534"),
                    ("Bot-Protected", "FEF3C7", "92400E"),
                    ("Not Found", "FEE2E2", "991B1B"),
                    ("Unreachable", "FEE2E2", "991B1B"),
                    ("SSL", "FEE2E2", "991B1B"),
                ]
                for idx, (needle, bg_hex, fg_hex) in enumerate(status_rules):
                    requests_batch.append({
                        "addConditionalFormatRule": {
                            "index": idx,
                            "rule": {
                                "ranges": [{
                                    "sheetId": sid,
                                    "startRowIndex": 1,
                                    "endRowIndex": filter_end_row,
                                    "startColumnIndex": c_idx,
                                    "endColumnIndex": c_idx + 1,
                                }],
                                "booleanRule": {
                                    "condition": {
                                        "type": "TEXT_CONTAINS",
                                        "values": [{"userEnteredValue": needle}],
                                    },
                                    "format": {
                                        "backgroundColor": _rgb(bg_hex),
                                        "textFormat": {
                                            "foregroundColor": _rgb(fg_hex),
                                            "bold": True,
                                        },
                                    },
                                },
                            },
                        }
                    })

        if total_rows > 1:
            requests_batch.append({
                "autoResizeDimensions": {
                    "dimensions": {
                        "sheetId": sid,
                        "dimension": "ROWS",
                        "startIndex": 1,
                        "endIndex": total_rows,
                    }
                }
            })

    sh.batch_update({"requests": requests_batch})


def export_to_sheets_and_excel(df_markets: pd.DataFrame, df_buyers: pd.DataFrame) -> None:
    df_sources = build_sources_df()
    save_formatted_excel(df_markets, df_buyers, df_sources)

    if not os.path.exists(SERVICE_ACCOUNT_FILE):
        print(f"[INFO] {SERVICE_ACCOUNT_FILE} not found — skipping Google Sheets sync.")
        return

    import gspread

    gc = gspread.service_account(filename=SERVICE_ACCOUNT_FILE)
    sheet_id = (os.getenv("GOOGLE_SHEET_ID") or "").strip()
    if not sheet_id:
        raise ValueError("GOOGLE_SHEET_ID is missing in .env")

    sh = (
        gc.open_by_url(sheet_id)
        if sheet_id.startswith("http")
        else gc.open_by_key(sheet_id)
    )

    tab_configs = [
        ("1_Target_Markets", df_markets, [130, 185, 310, 260, 320, 165], "1B365D", True),
        ("2_Verified_Buyers", df_buyers, [215, 105, 210, 175, 165, 215, 165, 155, 115, 245, 215, 150], "0F766E", False),
        ("3_Sources_Methodology", df_sources, [240, 290, 190, 420], "475569", False),
    ]

    tab_meta = []
    for tab_name, df, widths, tab_hex, has_total in tab_configs:
        try:
            ws = sh.worksheet(tab_name)
            ws.clear()
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(title=tab_name, rows=100, cols=15)

        if not df.empty:
            cols = df.columns.tolist()
            rows = [cols]
            for record in df.values.tolist():
                rows.append([_safe_sheets_value(v, col_name) for v, col_name in zip(record, cols)])
            if has_total:
                total_row = [""] * len(cols)
                total_row[0] = "TOTAL (3 Markets)"
                total_row[1] = f"=SUM(B2:B{len(df)+1})"
                total_row[2] = "Combined 2024 addressable imports across target markets"
                rows.append(total_row)

            ws.update(range_name="A1", values=rows, value_input_option="USER_ENTERED")
            tab_meta.append((ws, df, widths, tab_hex, has_total))

    try:
        default_ws = sh.worksheet("Sheet1")
        if len(sh.worksheets()) > 1:
            sh.del_worksheet(default_ws)
    except Exception:
        pass

    if tab_meta:
        print("[Sheets] Applying corporate formatting, clickable links, and highlights...")
        apply_google_sheets_formatting(sh, tab_meta)

    print(f"[SUCCESS] Live Google Sheet updated & formatted: {sh.url}")


if __name__ == "__main__":
    t0 = time.time()
    refresh_markets = "--refresh" in sys.argv or "--refresh-all" in sys.argv
    refresh_buyers = "--refresh-buyers" in sys.argv or "--refresh-all" in sys.argv
    markets_df = load_or_fetch_markets(force_refresh=refresh_markets)
    buyers_df = discover_verified_buyers(refresh_buyers=refresh_buyers)
    export_to_sheets_and_excel(markets_df, buyers_df)
    print(f"[DONE] Total runtime: {time.time() - t0:.1f}s")