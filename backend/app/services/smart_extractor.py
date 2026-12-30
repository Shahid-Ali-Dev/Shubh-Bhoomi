# backend/app/services/smart_extractor.py
"""
Hybrid Zero-LLM-First candidate extractor for high-throughput B2B buyer discovery.
Extracts 80-90%+ of real corporate buyers deterministically from search results
with 0 LLM tokens, deduplicating by canonical domain and classifying sectors via
weighted keywords. Reserves LLM calls strictly for ambiguous rescue & final batch QA.
"""
import html as html_lib
import re
from typing import Dict, List, Set, Tuple
from urllib.parse import urlparse

from app.config import COUNTRY_META
from app.utils import (
    clean_and_validate_url,
    domain_label,
    is_classified_domain,
    is_directory_domain,
    normalize_homepage_url,
)

# Obvious non-buyer / exporter / report / news noise dropped before touching LLM or HTTP
NOISE_DOMAINS = {
    "statista.com", "researchandmarkets.com", "grandviewresearch.com", "mordorintelligence.com",
    "imarcgroup.com", "precedenceresearch.com", "fortunebusinessinsights.com", "ibisworld.com",
    "chemanalyst.com", "echemi.com", "lookchem.com", "chemicalbook.com", "pubchem.ncbi.nlm.nih.gov",
    "marketsandmarkets.com", "alliedmarketresearch.com", "databridgemarketresearch.com",
    "medium.com", "quora.com", "reddit.com", "pinterest.com", "tiktok.com", "slideplayer.com",
    "slideshare.net", "academia.edu", "researchgate.net", "springer.com", "sciencedirect.com",
    "news.google.com", "reuters.com", "cnbc.com", "forbes.com", "bbc.com", "aljazeera.com",
    "trade.gov", "customs.gov", "export.gov", "wto.org", "uncomtrade.org", "investopedia.com",
    "amazon.com", "ebay.com", "etsy.com", "jumia.com.ng", "jumia.co.ke", "konga.com",
    # Business blogs, market research portals, trade stats, directories & machinery OEMs
    "startuptipsdaily.com", "foramfera.com", "trendeconomy.com", "directory.africa-business.com",
    "africa-business.com", "tradeford.com", "trademo.com", "gea.com", "statista.com",
    "nairaland.com", "finelib.com", "businesslist.com.ng", "businesslist.co.za", "businesslist.co.ke",
    "tradekey.com", "ec21.com", "goafricaonline.com", "ngcontacts.com", "yellow.co.tz",
    "info-clipper.com", "beauty-africa.com", "makeyourmove.co.tz", "pulpandpaper-technology.com",
    "punchng.com", "allafrica.com", "marketresearch.com", "gtaic.ai", "resourcewise.com",
    "cseindia.org", "aocs.org", "bobshop.co.za", "journals.co.za", "gatech.edu",
    "camacausticsoda.com", "nandtengitech.com", "africaforinvestors.com",
    # Redirects, social platforms, retail marketplaces, newsletters
    "google.com", "threads.com", "amazon.eg", "substack.com",
    # Trade stats, B2B directories, company registries, profiles & SaaS pages
    "indexbox.io", "datamyne.com", "pitchbook.com", "verif.com", "f6s.com",
    "marcopolis.net", "kenresearch.com", "chemical-distributors.com", "exporthub.com",
    "tradewheel.com", "soopage.com", "cybo.com", "yellow.co.ke", "140online.com",
    "6000profiles.com", "connectnigeria.com", "factorya.net", "egyptonline.app",
    "egypttradegate.com", "rwandalinker.com", "kaleta.co", "tradiabusiness.com",
    "eindiabusiness.com", "textileinfomedia.com", "africacommons.net", "environdec.com",
    "ajol.info", "grapout.com", "ncd.co.tz", "savycon.com", "sanha.org.za",
    "ccbc.co.za", "cci-egy.com", "ebrd.com", "sczone.eg", "tips.org.za",
    "rbidz.co.za", "trykredo.com", "countmechemicals.com", "ong.ng", "worldtradepro.com",
    "recordsmarine.com", "madeinegyptgate.com", "sjn.com",
    # News, business media & regulatory sites
    "theeastafrican.co.ke", "thekenyatimes.com", "eastleighvoice.co.ke", "thecitizen.co.tz",
    "businessday.ng", "premiumtimesng.com", "thisdaylive.com", "dailytrust.com",
    "iol.co.za", "dawan.africa", "energy-news-network.com", "hydrocarbonprocessing.com",
    "industrialinfo.com", "businessfront.com", "egyptoil-gas.com", "ul.com",
    "dpworld.com", "investtanzania.info",
    # Machinery OEMs & known cross-border chemical exporters
    "oilmillplants.com", "oilexpeller.com", "nityaoilexpeller.com", "cookingoilmillmachinery.com",
    "alfalaval.us", "fycausticsoda.com", "tianshunchemical.com", "iranchemicalmine.com",
    "aozunchem.com", "drashtichemical.com", "aethonchemicals.com", "rushikainternational.com",
    "pciplindia.com", "envtekasia.com", "innovawatertreatment.com", "chemtradeasia.com",
    "atamanchemicals.com", "istaykimya.com", "causticflakes.com", "camachem.com",
    # Additional directories, news, research, museums, templates & exporters seen in live runs
    "furtherafrica.com", "zoomtanzania.net", "xirancosmetics.com", "sagaciresearch.com",
    "chemdmart.com", "wordpress.com", "adfaxmagazine.co.tz", "ichgcp.net", "trtafrika.com",
    "tanzaniainvest.com", "keonline.biz", "business.co.ke", "business.co.za", "agenda.ke",
    "businessdailyafrica.com", "b2bhint.com", "seattletimes.com", "guardian.ng",
    "buymybusiness.com.ng", "ng-check.com", "leadership.ng", "glassdoor.com", "all.biz",
    "clarifiedby.diligenciagroup.com", "wetinuneed.com", "collection.sciencemuseumgroup.org.uk",
    "millingmea.com", "doinggroup.com", "ventureradar.com", "innovationbridge.info",
    "apparelnbags.com", "hp.com", "knowde.com", "matilogistics.com", "free.globalimporter.net",
    "globalimporter.net", "investinegypt.gov.eg", "balotrade.com", "nigeriayponline.com",
    "nwaba.ng", "functionalproducts.com", "swadeshinternational.com", "jayvirorganics.com",
    "fusiontechint.com", "technogenenterprise.com", "vertexchempharmacorporation.com",
    "gobalchemicalsplus.com", "innovacorporate.com", "rmgchem.com", "vasudevchemopharma.com",
    "kaneara.com", "stellar-exports.com", "gulfchlorine.com", "itac.org.za", "scnet.co.za",
}

KNOWN_EXPORTER_RE = re.compile(
    r"\b(?:sndb|gacl|grasim|dcm\s+shriram|tgv\s+sraac|gujarat\s+alkalies|"
    r"shandong|sinochem|qingdao|tianjin|zhejiang|jiangsu|hebei|sichuan|"
    r"made[\s-]in[\s-]china|china\s+manufacturer|indian\s+exporter|exporter\s+from\s+india)\b",
    re.I,
)

ARTICLE_TITLE_RE = re.compile(
    r"\b(?:top\s+\d+|best\s+\d+|list\s+of|market\s+size|market\s+share|market\s+report|"
    r"market\s+research|feasibility\s+report|business\s+plan|open\s+data\s+portal|"
    r"price\s+today|price\s+trend|forecast\s+20\d\d|hs\s*code|import\s+duty|tariff|"
    r"how\s+to\s+make|diy\s+soap|wikipedia|global\s+market|industry\s+analysis|"
    r"shipment\s+data|customs\s+data|buyers?\s+directory|importers?\s+list|buyers?\s+list)\b",
    re.I,
)

BUYER_ROLE_RE = re.compile(
    r"\b(?:manufacturer|manufacturing|factory|plant|refinery|refining|distributor|distribution|"
    r"importer|import|supplier|wholesale|bulk|industrial|chemicals?|detergent|soap|"
    r"edible\s+oil|water\s+treatment|mining|textile|pulp|paper|fmcg|cosmetics?|"
    r"raw\s+materials?|cleaning\s+products?|solvents?|reagents?|trading|limited|ltd|plc|pty)\b",
    re.I,
)

COUNTRY_TLD_MAP: Dict[str, Tuple[str, ...]] = {
    "Nigeria": (".ng", ".com.ng"),
    "Tanzania": (".tz", ".co.tz", ".or.tz"),
    "South Africa": (".za", ".co.za"),
    "Kenya": (".ke", ".co.ke"),
    "Egypt": (".eg", ".com.eg"),
    "Ghana": (".gh", ".com.gh"),
    "Morocco": (".ma",),
    "Ethiopia": (".et", ".com.et"),
    "Uganda": (".ug", ".co.ug"),
    "Brazil": (".br", ".com.br"),
    "Indonesia": (".id", ".co.id"),
    "Viet Nam": (".vn", ".com.vn"),
    "Vietnam": (".vn", ".com.vn"),
    "Türkiye": (".tr", ".com.tr"),
    "Turkey": (".tr", ".com.tr"),
    "Malaysia": (".my", ".com.my"),
    "Thailand": (".th", ".co.th"),
    "United Arab Emirates": (".ae",),
    "Bangladesh": (".bd", ".com.bd"),
    "Pakistan": (".pk", ".com.pk"),
    "Saudi Arabia": (".sa", ".com.sa"),
    "Mexico": (".mx", ".com.mx"),
    "Colombia": (".co", ".com.co"),
    "Poland": (".pl",),
    "Germany": (".de",),
}

SECTOR_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("Soap & Detergent Manufacturer", ("soap", "detergent", "laundry", "bleach", "dishwash", "cleaning product", "fmcg")),
    ("Edible Oil Refinery", ("edible oil", "palm oil", "cooking oil", "sunflower oil", "oil refinery", "vegetable oil")),
    ("Water Treatment & Mining", ("water treatment", "wastewater", "mining", "mineral", "gold", "flotation", "effluent")),
    ("Textile / Pulp & Paper", ("textile", "dyeing", "bleaching", "pulp", "paper", "packaging mill")),
    ("Glass / Ceramics / Fertilizer", ("glass", "ceramic", "fiberglass", "fertilizer", "foundry", "metallurg")),
    ("Food / Beverage / Pharma", ("food", "beverage", "confectionery", "pharma", "bakery", "dairy", "adhesive")),
    ("Bulk Chemical Distributor", ("chemical", "distributor", "importer", "wholesale", "raw material", "solvents", "industrial supply")),
]

STRIP_PREFIX_RE = re.compile(
    r"^(?:welcome\s+to|home\s*[-|:•]|official\s+(?:website|site)\s+of|about\s+us\s*[-|:•]|contact\s+us\s*[-|:•])\s*",
    re.I,
)
BAD_COMPANY_NAMES = {
    "home", "index", "welcome", "about", "about us", "contact", "contact us",
    "products", "services", "shop", "store", "buy", "caustic soda", "sodium hydroxide",
    "borax", "gum arabic", "chemical", "chemicals", "suppliers", "distributors",
    "create next app", "my store", "app", "loading", "untitled", "default",
    "403", "403 forbidden", "403 access denied", "access denied", "just a moment",
}
JUNK_LIVE_BRAND_RE = re.compile(
    r"(?:create\s+next\s+app|^my\s+store$|^app$|just\s+a\s+moment|"
    r"access\s+denied|403\s+forbidden|7factory|responsive\s+industry|"
    r"elementor\s+page|page\s+not\s+found|domain\s+for\s+sale|attention\s+required)",
    re.I,
)
SPLIT_TITLE_RE = re.compile(r"\s*(?:\||—|–|•|::|\s+-\s+|\s+:\s+)\s*")
INLINE_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}\b")


def is_noise_domain(url: str) -> bool:
    dom = domain_label(url)
    if not dom:
        return True
    if is_directory_domain(url) or is_classified_domain(url):
        return True
    # Block government, academic, NGO/edu, and careers subdomains
    if dom.startswith(("jobs.", "careers.", "repository.", "directory.", "news.", "blog.")):
        return True
    if any(dom.endswith(tld) for tld in (".gov", ".gov.ng", ".go.tz", ".go.ke", ".gov.za", ".edu", ".edu.ng", ".ac.za", ".ac.tz", ".ac.ke", ".org", ".substack.com", ".4abz.com", ".bitmarte.com")):
        return True
    low_url = (url or "").lower()
    if any(bad in low_url for bad in ("google.com/goto", "/cdn-cgi/", "/elementor-page-", "/403/")):
        return True
    return any(dom == nd or dom.endswith("." + nd) for nd in NOISE_DOMAINS)


def humanize_domain_name(url: str) -> str:
    dom = domain_label(url)
    if not dom:
        return ""
    base = dom.split(".")[0]
    parts = [p for p in re.split(r"[-_]+", base) if p and p not in ("www", "mail", "shop", "portal")]
    return " ".join(w.capitalize() for w in parts) if parts else base.capitalize()


SEO_TITLE_RE = re.compile(
    r"^(?:caustic\s+soda|sodium\s+hydroxide|buy\s+|best\s+|leading\s+|largest\s+|"
    r"working\s+at\s+|companies\s+for\s+|chemicals\s+for\s+|25\s*kg\s+|50\s*kg\s+|"
    r"supplier\s+of\s+|suppliers?\s+of\s+|cleaning\s+chemicals?\s*:|"
    r"detergent\s+grade\s+in\s+|soaps?\s*&\s*detergents?\s+raw\s+materials?|"
    r"construction,\s*engineering\s*&\s*supply|"
    r"industrial\s+(?:&\s+specialty\s+)?chemicals?\s*(?:&|supplier|\bin\b)|"
    r"industrial\s+chemical\s+supplier\s+in\b)|market\s+overview",
    re.I,
)


def extract_clean_company_name(title: str, url: str) -> str:
    # Unescape HTML entities like &#8211;, &amp;, &nbsp; BEFORE splitting!
    unescaped = html_lib.unescape(title or "").replace("\xa0", " ").strip()
    raw = STRIP_PREFIX_RE.sub("", unescaped)
    if raw:
        chunks = [c.strip() for c in SPLIT_TITLE_RE.split(raw) if c.strip()]
        # Deduplicate repeated identical halves like "SAR Nigeria Limited - SAR Nigeria Limited"
        seen_c = set()
        dedup_chunks = []
        for c in chunks:
            k = re.sub(r"[^a-z0-9]", "", c.lower())
            if k and k not in seen_c:
                seen_c.add(k)
                dedup_chunks.append(c)

        for chunk in dedup_chunks:
            low = chunk.lower().strip(".,!")
            if low in BAD_COMPANY_NAMES or len(low) < 3 or len(chunk) > 65:
                continue
            if ARTICLE_TITLE_RE.search(chunk) or SEO_TITLE_RE.search(chunk):
                continue
            cleaned = re.sub(r"\s+", " ", chunk).strip(" -|:,")
            if cleaned:
                return cleaned
    return humanize_domain_name(url)


def classify_sector_deterministic(text: str, company_name: str = "", url: str = "") -> str:
    """
    Weights company name & domain strongly so chemical distributors who mention
    'for soap & detergent' aren't misclassified as soap manufacturers.
    """
    brand_low = f"{company_name} {domain_label(url)}".lower()
    if any(k in brand_low for k in ("chem", "trading", "commodit", "supply", "supplies", "distribut", "mineral")):
        if not any(k in brand_low for k in ("soap", "oil", "textile", "paper", "pulp", "mining", "glass", "food")):
            if any(k in brand_low for k in ("mining", "water")):
                return "Water Treatment & Mining"
            return "Bulk Chemical Distributor"

    low = (text or "").lower()
    best_label = "Industrial Chemical Buyer / Distributor"
    best_hits = 0
    for label, kws in SECTOR_RULES:
        hits = sum(1 for k in kws if k in low)
        if hits > best_hits:
            best_hits = hits
            best_label = label
    return best_label


def extract_candidates_deterministic(
    snippets: List[dict],
    country_name: str,
    product_keywords: Tuple[str, ...],
    seen_domains: Set[str],
    seen_names: Set[str],
    timestamp: str,
) -> Tuple[List[dict], List[dict]]:
    """
    Splits search snippets into:
    1. `confident_candidates`: real corporate sites extracted with ZERO LLM tokens
    2. `ambiguous_snippets`: compact subset worth passing to optional LLM rescue ONLY if short of quota
    """
    confident: List[dict] = []
    ambiguous: List[dict] = []

    country_low = country_name.lower()
    country_tlds = COUNTRY_TLD_MAP.get(country_name, ())
    city_words = [
        c.strip().lower()
        for c in COUNTRY_META.get(country_name, {}).get("cities", "").split("OR")
        if c.strip()
    ]

    for s in snippets:
        url = clean_and_validate_url(s.get("url", ""))
        title = (s.get("title") or "").strip()
        body = (s.get("snippet") or "").strip()
        if not url:
            continue

        # Hard skip directories, classifieds, market-report mills, social sites
        if is_noise_domain(url):
            continue

        dom = domain_label(url)
        if not dom or dom in seen_domains:
            continue

        blob = f"{title} {body}"
        low = blob.lower()
        parsed = urlparse(url)

        # Reject clearly foreign regional site paths (e.g. /en-my/ Malaysia page for Tanzania)
        foreign_path_re = re.compile(r"^/(?:en-my|en-in|en-cn|en-sg|en-us|en-gb|en-au|zh-cn|ms-my)(?:/|$)", re.I)
        if foreign_path_re.search(parsed.path):
            continue

        # Skip PDFs / market articles / listicles
        if parsed.path.lower().endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx")):
            ambiguous.append(s)
            continue
        if ARTICLE_TITLE_RE.search(title) or any(seg in parsed.path.lower() for seg in ("/marketresearchreports/", "/feasibility-report/", "/business-plan/", "/data/commodity_")):
            continue
        if KNOWN_EXPORTER_RE.search(blob) and not any(dom.endswith(tld) for tld in country_tlds):
            continue

        # Relevance signals
        has_product = any(k in low for k in product_keywords)
        has_buyer_role = bool(BUYER_ROLE_RE.search(blob))
        has_local_tld = any(dom.endswith(tld) for tld in country_tlds)
        mentions_country = country_low in low or any(cw in low for cw in city_words)
        has_contact_hint = bool(INLINE_EMAIL_RE.search(body))

        score = (
            (3 if has_local_tld else 0)
            + (2 if mentions_country else 0)
            + (2 if has_product else 0)
            + (2 if has_buyer_role else 0)
            + (1 if has_contact_hint else 0)
        )

        if score >= 4:
            comp_name = extract_clean_company_name(title, url)
            norm_key = re.sub(r"[^a-z0-9]", "", comp_name.lower())
            if not norm_key or norm_key in seen_names:
                continue

            path = parsed.path.strip("/").lower()
            homepage = url if path in ("ng", "tz", "en-za", "za", "ke", "eg") else normalize_homepage_url(url)

            seen_domains.add(dom)
            seen_names.add(norm_key)
            seed_contact = ""
            em_match = INLINE_EMAIL_RE.search(body)
            if em_match:
                seed_contact = em_match.group(0)

            confident.append({
                "Company Name": comp_name,
                "Country": country_name,
                "Industry Sector": classify_sector_deterministic(blob, company_name=comp_name, url=homepage),
                "Official Website": homepage,
                "Website Status": "",
                "Email": "",
                "Phone": "",
                "WhatsApp": "",
                "Contact Page": "",
                "Buyer Fit / Notes": "",
                "Verification Source": url,
                "Verified At": timestamp,
                "_seed_contact": seed_contact,
                "_extraction_method": "deterministic",
                "_snippet_score": score,
            })
        elif score >= 2:
            ambiguous.append(s)

    confident.sort(key=lambda x: x.get("_snippet_score", 0), reverse=True)
    return confident, ambiguous
