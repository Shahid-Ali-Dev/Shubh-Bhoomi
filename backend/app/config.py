# backend/app/config.py
import os
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

load_dotenv()

# ==========================================
# PATHS & DEFAULTS
# ==========================================
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR") or BASE_DIR)
EXCEL_FILE = str(DATA_DIR / "shubh_bhoomi_hs281511_research.xlsx")
COMTRADE_CACHE_FILE = str(DATA_DIR / "comtrade_cache.json")
BUYERS_CACHE_FILE = str(DATA_DIR / "buyers_cache.json")

CACHE_SCHEMA_VERSION = 2
MAX_HTML_BYTES = 400_000
DEFAULT_HS_CODE = "281511"
DEFAULT_PERIOD = "2024"
SNAPSHOT_CACHE_TTL_SEC = int(os.getenv("SNAPSHOT_CACHE_TTL_SEC") or "15")

# ==========================================
# LLM CONFIG
# ==========================================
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

MODEL_COOLDOWN_SECONDS = 120

# ==========================================
# GOOGLE SHEETS & SECURITY CONFIG
# ==========================================
SERVICE_ACCOUNT_FILE = (
    os.getenv("SERVICE_ACCOUNT_FILE")
    or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    or str(BASE_DIR / "service_account.json")
).strip()
GOOGLE_SERVICE_ACCOUNT_JSON = (os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON") or "").strip()
GOOGLE_SHEET_ID = (os.getenv("GOOGLE_SHEET_ID") or "").strip()

DEMO_RUN_PASSCODE = (os.getenv("DEMO_RUN_PASSCODE") or "").strip()
ALLOW_OPEN_RUN = (os.getenv("ALLOW_OPEN_RUN") or "false").strip().lower() == "true"

raw_origins = os.getenv("CORS_ORIGINS") or "http://localhost:3000,http://127.0.0.1:3000"
CORS_ORIGINS = [o.strip().rstrip("/") for o in raw_origins.split(",") if o.strip()]

# ==========================================
# V2 DATABASE (NEON POSTGRES + SQLITE FALLBACK)
# ==========================================
def _normalize_database_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        return f"sqlite:///{(DATA_DIR / 'shubh_bhoomi.db').as_posix()}"
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    # Prefer psycopg3 if installed, otherwise psycopg2
    if url.startswith("postgresql://"):
        try:
            import psycopg  # noqa: F401
            return "postgresql+psycopg://" + url[len("postgresql://"):]
        except ImportError:
            return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _normalize_database_url(os.getenv("DATABASE_URL") or "")
IS_POSTGRES = DATABASE_URL.startswith("postgresql")

# ==========================================
# V2 SEARCH PROVIDERS (SERPER / BRAVE / DDGS)
# ==========================================
SERPER_API_KEY = (os.getenv("SERPER_API_KEY") or "").strip()
BRAVE_SEARCH_API_KEY = (os.getenv("BRAVE_SEARCH_API_KEY") or "").strip()
SEARCH_PROVIDER_ORDER = [
    p.strip().lower()
    for p in (os.getenv("SEARCH_PROVIDER_ORDER") or "serper,brave,ddgs").split(",")
    if p.strip()
]

# ==========================================
# V2 HIGH-THROUGHPUT SCRAPER & VERIFICATION
# ==========================================
SCRAPER_MAX_CONCURRENCY = int(os.getenv("SCRAPER_MAX_CONCURRENCY") or "12")
SCRAPER_PER_DOMAIN_LIMIT = int(os.getenv("SCRAPER_PER_DOMAIN_LIMIT") or "2")
SCRAPER_CONNECT_TIMEOUT = float(os.getenv("SCRAPER_CONNECT_TIMEOUT") or "6.0")
SCRAPER_READ_TIMEOUT = float(os.getenv("SCRAPER_READ_TIMEOUT") or "10.0")
# Smooth LLM pacing to avoid free-tier Gemini 503 & Groq 429 bursts
LLM_MAX_CONCURRENCY = int(os.getenv("LLM_MAX_CONCURRENCY") or "1")
LLM_MIN_INTERVAL_SEC = float(os.getenv("LLM_MIN_INTERVAL_SEC") or "1.5")
LLM_MAX_EXTRACTION_CALLS_PER_COUNTRY = int(os.getenv("LLM_MAX_EXTRACTION_CALLS_PER_COUNTRY") or "2")
GLEIF_VERIFY_ENABLED = (os.getenv("GLEIF_VERIFY_ENABLED") or "true").strip().lower() == "true"
ENABLE_PLAYWRIGHT = (os.getenv("ENABLE_PLAYWRIGHT") or "false").strip().lower() == "true"
PLAYWRIGHT_MAX_CONCURRENCY = int(os.getenv("PLAYWRIGHT_MAX_CONCURRENCY") or "2")
SHEETS_MAX_BUYER_ROWS = int(os.getenv("SHEETS_MAX_BUYER_ROWS") or "1000")

# ==========================================
# V2 EMAIL OUTREACH (BREVO + DRY RUN DEFAULT)
# ==========================================
EMAIL_DRY_RUN = (os.getenv("EMAIL_DRY_RUN") or "true").strip().lower() == "true"
BREVO_API_KEY = (os.getenv("BREVO_API_KEY") or "").strip()
BREVO_SENDER_EMAIL = (os.getenv("BREVO_SENDER_EMAIL") or "").strip()
BREVO_SENDER_NAME = (os.getenv("BREVO_SENDER_NAME") or "Shubh Bhoomi Exports").strip()
BREVO_WEBHOOK_SECRET = (os.getenv("BREVO_WEBHOOK_SECRET") or "").strip()

# ==========================================
# V2 PIPELINE LIMITS
# ==========================================
MAX_COUNTRIES_PER_RUN = 30
MAX_BUYERS_PER_COUNTRY = 200
MAX_BUYERS_PER_RUN = 1000

# ==========================================
# DOMAIN / HS CODE PRESETS
# ==========================================
HS_PRESETS: Dict[str, dict] = {
    "281511": {
        "hs_code": "281511",
        "label": "Caustic Soda Flakes",
        "product_name": "Solid Caustic Soda (Sodium Hydroxide Flakes/Pearls)",
        "product_keywords": ("caustic soda", "sodium hydroxide", "naoh"),
        "search_term": "caustic soda flakes sodium hydroxide",
        "sector_terms": "soap detergent edible oil water treatment mining",
        "trade_note": "Confirms HS 281511 (solid flakes/pearls) is preferred over liquid HS 281512 for 20-ft container shipping.",
        "volza_url": "https://www.volza.com/p/caustic-soda-flakes/buyers/",
    },
    "2840": {
        "hs_code": "2840",
        "label": "Borax / Borates",
        "product_name": "Borax (Disodium Tetraborate & Related Borates)",
        "product_keywords": ("borax", "sodium borate", "tetraborate", "boric"),
        "search_term": "borax sodium tetraborate disodium borate",
        "sector_terms": "glass ceramics fiberglass detergent fertilizer metallurgy",
        "trade_note": "Tracks HS 2840 borates; note Turkey and US hold dominant global export share compared to caustic soda.",
        "volza_url": "https://www.volza.com/p/borax/buyers/",
    },
    "130120": {
        "hs_code": "130120",
        "label": "Gum Arabic / Powder",
        "product_name": "Gum Arabic / Gum Acacia Powder",
        "product_keywords": ("gum arabic", "gum acacia", "gum powder", "acacia gum"),
        "search_term": "gum arabic gum acacia powder",
        "sector_terms": "food beverage confectionery pharmaceutical textile adhesive",
        "trade_note": "Directly supports Shubh Bhoomi's stated gum powder export line alongside industrial chemicals.",
        "volza_url": "https://www.volza.com/p/gum-arabic-powder/buyers/",
    },
}

DEFAULT_FOCUS_ORDER = ["Nigeria", "Tanzania", "South Africa", "Kenya", "Egypt"]

COUNTRY_META: Dict[str, dict] = {
    "Nigeria": {
        "m49": "566",
        "dial_code": "234",
        "local_len": 11,
        "end_use": "Laundry soap, detergent powder, cosmetics, and textile processing",
        "market_fit": "Largest solid caustic soda importer in Africa; limited domestic flake production and India holds the #1 supplier share.",
        "cities": "Lagos OR Kano",
    },
    "Tanzania": {
        "m49": "834",
        "dial_code": "255",
        "local_len": 10,
        "end_use": "Edible oil refining (palm/sunflower neutralization), bar soap, and detergents",
        "market_fit": "India holds ~70% import share; direct sea freight from Mundra/Pipavav to Dar es Salaam keeps landed cost competitive.",
        "cities": "Dar es Salaam OR Mwanza OR Arusha",
    },
    "South Africa": {
        "m49": "710",
        "dial_code": "27",
        "local_len": 10,
        "end_use": "Mining/mineral processing, municipal water treatment, and pulp & paper",
        "market_fit": "Established industrial chemical demand with formal B2B distributors; India supplies ~65% of 2024 imports.",
        "cities": "Johannesburg OR Durban",
    },
    "Kenya": {
        "m49": "404",
        "dial_code": "254",
        "local_len": 10,
        "end_use": "Soap/detergent manufacturing, edible oil refining, textiles, and East Africa re-export",
        "market_fit": "Regional East African trade hub via Mombasa port with active bulk chemical importers.",
        "cities": "Nairobi OR Mombasa",
    },
    "Egypt": {
        "m49": "818",
        "dial_code": "20",
        "local_len": 11,
        "end_use": "Detergents, textiles, water treatment, alumina, and food processing",
        "market_fit": "Large industrial manufacturing base bridging North Africa and MENA demand.",
        "cities": "Cairo OR Alexandria",
    },
    "Ghana": {"m49": "288", "dial_code": "233", "local_len": 10, "cities": "Accra OR Tema"},
    "Morocco": {"m49": "504", "dial_code": "212", "local_len": 10, "cities": "Casablanca"},
    "Ethiopia": {"m49": "231", "dial_code": "251", "local_len": 10, "cities": "Addis Ababa"},
    "Uganda": {"m49": "800", "dial_code": "256", "local_len": 10, "cities": "Kampala"},
    "Brazil": {"m49": "76", "dial_code": "55", "local_len": 11, "cities": "Sao Paulo"},
    "Indonesia": {"m49": "360", "dial_code": "62", "local_len": 11, "cities": "Jakarta OR Surabaya"},
    "Viet Nam": {"m49": "704", "dial_code": "84", "local_len": 10, "cities": "Ho Chi Minh OR Hanoi"},
    "Vietnam": {"m49": "704", "dial_code": "84", "local_len": 10, "cities": "Ho Chi Minh OR Hanoi"},
    "Türkiye": {"m49": "792", "dial_code": "90", "local_len": 11, "cities": "Istanbul OR Izmir"},
    "Turkey": {"m49": "792", "dial_code": "90", "local_len": 11, "cities": "Istanbul OR Izmir"},
    "Malaysia": {"m49": "458", "dial_code": "60", "local_len": 10, "cities": "Kuala Lumpur OR Penang"},
    "Thailand": {"m49": "764", "dial_code": "66", "local_len": 10, "cities": "Bangkok"},
    "United Arab Emirates": {"m49": "784", "dial_code": "971", "local_len": 10, "cities": "Dubai OR Sharjah"},
    "Bangladesh": {"m49": "50", "dial_code": "880", "local_len": 11, "cities": "Dhaka OR Chattogram"},
    "Pakistan": {"m49": "586", "dial_code": "92", "local_len": 11, "cities": "Karachi OR Lahore"},
    "Saudi Arabia": {"m49": "682", "dial_code": "966", "local_len": 10, "cities": "Riyadh OR Jeddah"},
    "Mexico": {"m49": "484", "dial_code": "52", "local_len": 10, "cities": "Mexico City OR Monterrey"},
    "Colombia": {"m49": "170", "dial_code": "57", "local_len": 10, "cities": "Bogota OR Medellin"},
    "Poland": {"m49": "616", "dial_code": "48", "local_len": 9, "cities": "Warsaw"},
    "Germany": {"m49": "276", "dial_code": "49", "local_len": 11, "cities": "Hamburg OR Frankfurt"},
    "USA": {"m49": "842", "dial_code": "1", "local_len": 10, "cities": "Houston OR Chicago"},
}

COUNTRY_MAP = COUNTRY_META

# Preserved tuned batches for HS 281511 core African markets
COUNTRY_QUERY_BATCHES: Dict[str, List[List[str]]] = {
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


def get_hs_preset(hs_code: str, custom_name: str = "") -> dict:
    code = hs_code.strip()
    if code in HS_PRESETS:
        return dict(HS_PRESETS[code])
    name = (custom_name or f"HS {code} Commodity").strip()
    tokens = tuple(t.lower() for t in name.replace("(", " ").replace(")", " ").split() if len(t) >= 4)[:5]
    return {
        "hs_code": code,
        "label": name[:30],
        "product_name": name,
        "product_keywords": tokens or (name.lower(),),
        "search_term": name,
        "sector_terms": "manufacturer distributor industrial bulk importer",
        "trade_note": f"Custom HS {code} research run using UN Comtrade API v1.",
        "volza_url": "https://www.volza.com/",
    }


def build_query_batches(country_name: str, hs_code: str, preset: dict) -> List[List[str]]:
    if hs_code == "281511" and country_name in COUNTRY_QUERY_BATCHES:
        return COUNTRY_QUERY_BATCHES[country_name]

    search_term = preset["search_term"]
    sectors = preset["sector_terms"]
    cities = COUNTRY_META.get(country_name, {}).get("cities", country_name)
    return [
        [
            f"{country_name} distributor supplier {search_term} bulk 25kg",
            f"{country_name} {sectors} {search_term} official website",
        ],
        [
            f"{cities} {country_name} importer {search_term} contact",
            f"{search_term} importers buyers {country_name} HS {hs_code} volza OR directory",
        ],
    ]


# ==========================================
# FILTER & SCRAPING CONSTANTS
# ==========================================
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
    "africa-business.com", "tradeford.com", "trademo.com", "trendeconomy.com",
    "tradekey.com", "ec21.com", "goafricaonline.com", "ngcontacts.com", "yellow.co.tz",
    "info-clipper.com", "beauty-africa.com", "makeyourmove.co.tz", "pulpandpaper-technology.com",
    "punchng.com", "allafrica.com", "marketresearch.com", "gtaic.ai", "resourcewise.com",
    "cseindia.org", "aocs.org", "bobshop.co.za", "journals.co.za", "gatech.edu",
    "camacausticsoda.com", "nandtengitech.com",
}

CLASSIFIED_DOMAINS = {
    "jiji.ng", "jiji.com", "jiji.co.tz", "olx.com", "gumtree.co.za", "takealot.com",
}

TRADE_REGISTRY_DOMAINS = {
    "volza.com", "panjiva.com", "importgenius.com", "trademap.org",
    "oec.world", "worldbank.org", "un.org", "rmrdc.gov.ng", "gov.ng",
}

IGNORED_EMAIL_PARTS = (
    "example.", "sentry.", "wixpress.", "volza.", "indiamart.", "tradeindia.",
    "noreply@", "no-reply@", "donotreply@", "support@google", "privacy@",
    "username@", "yourname@", "name@company", "email@domain", "test@",
    "@company.com", "@yourdomain", "@domain.com", "@email.com", "musa@company",
    "sample@xyz", "@xyz.com", "eg.sample@",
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
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-CH-UA": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    "Sec-CH-UA-Mobile": "?0",
    "Sec-CH-UA-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}