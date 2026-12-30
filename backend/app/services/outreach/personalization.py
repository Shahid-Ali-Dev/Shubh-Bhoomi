# backend/app/services/outreach/personalization.py
"""
Deterministic contact-person parsing, lead hygiene flags, email-typo detection,
buyer evidence enrichment, and WhatsApp opener generation.
"""
from datetime import datetime, timezone
from difflib import SequenceMatcher
import html as html_lib
import re
from typing import Dict, List, Tuple
from urllib.parse import quote, urlparse

import httpx

from app.services.smart_extractor import is_noise_domain
from app.utils import domain_label

GENERIC_LOCAL_PARTS = {
    "info", "sales", "admin", "administration", "office", "contact", "enquiry",
    "inquiry", "enquiries", "inquiries", "support", "help", "hello", "hi", "mail",
    "general", "marketing", "procurement", "purchase", "purchasing", "sourcing",
    "supply", "supplychain", "export", "exports", "import", "imports", "trade",
    "tradedesk", "commercial", "customercare", "consumercare", "care", "service",
    "services", "md", "ceo", "director", "orders", "billing", "accounts", "finance",
    "hr", "jobs", "careers", "media", "press", "theeditor", "editor", "invest",
    "legal", "compliance", "logistics", "warehouse", "dispatch", "team", "biz",
    "business", "webmaster", "noreply", "no-reply", "eg.sample", "sample", "test",
    "sil", "cs", "reception", "frontdesk", "desk", "ops", "operations",
}

ROLE_PATTERNS: List[Tuple[str, Tuple[str, ...]]] = [
    ("md", ("md", "ceo", "founder", "managing", "director")),
    ("procurement", ("procurement", "purchas", "sourcing", "buyer", "supply")),
    ("trade_desk", ("tradedesk", "export", "import", "trade", "logistics")),
    ("sales", ("sales", "commercial", "marketing", "biz", "business")),
    ("support", ("customercare", "consumercare", "care", "support", "help")),
    ("generic", ("info", "admin", "hello", "contact", "office", "enquir", "inquir", "general", "theeditor")),
]

PLACEHOLDER_EMAILS = {
    "musa@company.com",
    "eg.sample@xyz.com",
    "example@example.com",
    "test@test.com",
    "info@example.com",
}

# Known safe common first names / pattern check for squashed locals like "jeffreyp"
LIKELY_TRAILING_INITIAL_NAMES = (
    "jeffrey", "michael", "david", "daniel", "andrew", "steven", "stephen",
    "richard", "robert", "james", "john", "peter", "paul", "simon", "kevin",
    "brian", "chris", "mark", "wayne", "wade", "shameel", "ahmed", "hassan",
    "ibrahim", "samuel", "emmanuel", "francis", "joseph", "charles", "thomas",
    "george", "martin", "anthony", "patrick", "graham", "grant", "gavin",
    "pieter", "johan", "werner", "deon", "andre", "rakesh", "rajesh", "vikram",
    "sanjay", "suresh", "anand", "arjun", "rohit", "nikhil", "amit", "ankit",
    "priya", "neha", "pooja", "fatima", "amina", "grace", "sarah", "linda",
)

COUNTRY_MAIN_PORT = {
    "Nigeria": "Apapa / Tin Can",
    "Tanzania": "Dar es Salaam",
    "South Africa": "Durban",
    "Kenya": "Mombasa",
    "Egypt": "Alexandria",
    "Ghana": "Tema",
    "Morocco": "Casablanca",
    "Brazil": "Santos",
    "Indonesia": "Jakarta",
}


def dedupe_notes(notes: str) -> str:
    """Removes repeated pipe-delimited fragments like 'Possible duplicate of X | Possible duplicate of X'."""
    if not notes:
        return ""
    seen = set()
    parts: List[str] = []
    for raw in notes.split("|"):
        p = raw.strip()
        if not p:
            continue
        key = re.sub(r"\s+", " ", p.lower())
        if key not in seen:
            seen.add(key)
            parts.append(p)
    return " | ".join(parts)


def parse_contact_person(email: str) -> Tuple[str, str]:
    """
    Returns (first_name_hint, role_tag) from an email address.
    Conservative: never returns 'Info', 'Sales', 'Tradedesk', 'Admin', etc.
    """
    em = (email or "").strip().lower()
    if "@" not in em:
        return "", "none"
    local = em.split("@", 1)[0].split("+", 1)[0].strip()
    local_clean = re.sub(r"[^a-z0-9._-]", "", local)

    # Check explicit role patterns first
    for role, tokens in ROLE_PATTERNS:
        if any(local_clean == t or local_clean.startswith(t) or t in local_clean.split(".") for t in tokens):
            if role == "generic" and "." not in local_clean:
                return "", "generic"
            if role != "generic":
                # Could still be "info.gi" etc.
                if local_clean.startswith("info."):
                    return "", "generic"
                return "", role

    if local_clean in GENERIC_LOCAL_PARTS or any(local_clean.startswith(g + ".") for g in ("info", "sales", "admin")):
        return "", "generic"

    # Reject obvious company-domain gmail handles like "ugandachemical.com@gmail.com" or "dumzchemz@gmail.com"
    if any(
        k in local_clean
        for k in (
            ".com", "chem", "group", "ltd", "limited", "export", "trading",
            "supply", "care", "enterprise", "soap", "deterg", "oil", "mining",
            "textile", "paper", "water", "agro", "pharma", "glass", "industr",
            "global", "africa", "kenya", "nigeria", "tanzania", "egypt",
        )
    ):
        return "", "generic"

    # Dotted / underscored format: john.smith@ -> John
    tokens = [t for t in re.split(r"[._-]+", local_clean) if t.isalpha() and len(t) >= 3]
    if len(tokens) >= 2:
        cand = tokens[0]
        if cand not in GENERIC_LOCAL_PARTS and 3 <= len(cand) <= 14:
            return cand.capitalize(), "named"

    # Known first name with optional trailing last initial: jeffreyp@ -> Jeffrey
    if local_clean.isalpha():
        for nm in LIKELY_TRAILING_INITIAL_NAMES:
            if local_clean == nm or (local_clean.startswith(nm) and len(local_clean) == len(nm) + 1):
                return nm.capitalize(), "named"
        # Clean standalone first-name style token (4-10 alpha chars, vowels present)
        if 4 <= len(local_clean) <= 10 and re.search(r"[aeiou]", local_clean) and not re.search(r"[0-9]", local_clean):
            # Avoid acronyms or obvious brand prefixes
            if local_clean not in {"mamudacare", "asfar", "zenith", "flocochem", "chemco"}:
                return local_clean.capitalize(), "named"

    return "", "general"


def detect_email_domain_mismatch(email: str, website_url: str) -> Tuple[bool, str]:
    """
    Detects likely email domain typos (e.g. sales@africaglobalpackaking.com vs africaglobalpackaging.co.za).
    Returns (is_suspicious_mismatch, note_or_suggestion).
    """
    em = (email or "").strip().lower()
    if "@" not in em or not website_url:
        return False, ""
    em_dom = em.split("@", 1)[1].strip()
    site_dom = domain_label(website_url).lower().removeprefix("www.")
    if not em_dom or not site_dom:
        return False, ""
    if em_dom in ("gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "zoho.com"):
        return False, ""
    if em_dom == site_dom:
        return False, ""

    em_stem = em_dom.split(".")[0]
    site_stem = site_dom.split(".")[0]
    if em_stem == site_stem:
        return False, ""

    ratio = SequenceMatcher(None, em_stem, site_stem).ratio()
    if 0.72 <= ratio < 1.0:
        return True, f"Possible typo: @{em_dom} vs site {site_dom}"
    return False, ""


def detect_product_form_cue(verification_url: str, notes: str = "", company_name: str = "") -> str:
    """Extracts the exact verified product form cue from source URL / notes / title."""
    blob = f"{verification_url} {notes} {company_name}".lower()
    if "lye" in blob or "liquid" in blob:
        return "caustic soda lye"
    if "pearl" in blob:
        return "caustic soda pearls"
    if "flake" in blob and ("25kg" in blob or "25-kg" in blob or "25 kg" in blob):
        return "25 kg caustic soda flakes"
    if "flake" in blob:
        return "caustic soda flakes"
    if "gum powder" in blob or "gum-powder" in blob or "gum arabic" in blob:
        return "gum powder"
    if "edible-oil" in blob or "edible oil" in blob or "alkali-refining" in blob:
        return "refining-grade caustic soda"
    if "water-treatment" in blob or "water treatment" in blob:
        return "water-treatment grade caustic soda"
    if "soap" in blob or "detergent" in blob:
        return "soap/detergent grade caustic soda"
    if "pulp" in blob or "paper" in blob:
        return "pulp & paper grade caustic soda"
    if "textile" in blob or "dyeing" in blob:
        return "textile-grade caustic soda"
    if "caustic" in blob or "sodium-hydroxide" in blob or "naoh" in blob:
        return "caustic soda"
    return ""


def compute_lead_flags(
    company_name: str,
    website_url: str,
    website_status: str,
    email: str,
    phone: str,
    whatsapp: str,
    contact_page_url: str,
    buyer_fit_notes: str,
    verification_source_url: str,
) -> Dict[str, object]:
    """Computes clean UI & routing flags for a buyer row without DB mutations."""
    name_hint, role = parse_contact_person(email)
    mismatch, typo_hint = detect_email_domain_mismatch(email, website_url)
    deduped = dedupe_notes(buyer_fit_notes)
    low_notes = deduped.lower()
    low_email = (email or "").strip().lower()

    foreign_phone = "foreign phone" in low_notes or "verify hq" in low_notes
    possible_dup = "possible duplicate" in low_notes
    small_pack = "small-pack" in low_notes or "retail cues" in low_notes or "verify moq" in low_notes
    bonus_overlap = "bonus" in low_notes or "gum powder overlap" in low_notes

    noise_reason = ""
    if low_email in PLACEHOLDER_EMAILS:
        noise_reason = "placeholder_email"
    elif website_url and is_noise_domain(website_url):
        noise_reason = f"noise_domain:{domain_label(website_url)}"
    elif not website_url and "not found" in (website_status or "").lower():
        noise_reason = "unconfirmed_no_url"
    elif re.search(r"^(?:25\s*kg|50\s*kg|working at|companies for|largest\s+caustic|pulp and paper manufacture:)", company_name or "", re.I):
        noise_reason = "seo_or_article_title"

    coverage = (
        (2 if email and low_email not in PLACEHOLDER_EMAILS else 0)
        + (2 if whatsapp else 0)
        + (1 if phone else 0)
        + (1 if contact_page_url else 0)
    )
    personalization_ready = bool(
        (email and low_email not in PLACEHOLDER_EMAILS)
        and not noise_reason
        and not foreign_phone
        and not mismatch
    )

    return {
        "contact_name_hint": name_hint,
        "contact_role": role,
        "email_domain_mismatch": mismatch,
        "email_typo_suggestion": typo_hint,
        "foreign_phone_flag": foreign_phone,
        "possible_duplicate": possible_dup,
        "small_pack_flag": small_pack,
        "bonus_overlap": bonus_overlap,
        "is_noise_suspect": bool(noise_reason),
        "noise_reason": noise_reason,
        "product_form_cue": detect_product_form_cue(verification_source_url, deduped, company_name),
        "deduped_notes": deduped,
        "personalization_ready": personalization_ready,
        "contact_coverage_score": coverage,
    }


def _strip_html(raw: str) -> str:
    txt = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw or "")
    txt = re.sub(r"(?s)<[^>]+>", " ", txt)
    txt = html_lib.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _extract_meta(raw_html: str) -> Tuple[str, str]:
    title_m = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw_html or "")
    title = _strip_html(title_m.group(1))[:160] if title_m else ""
    desc_m = re.search(
        r'(?is)<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
        raw_html or "",
    )
    if not desc_m:
        desc_m = re.search(
            r'(?is)<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']description["\']',
            raw_html or "",
        )
    desc = html_lib.unescape(desc_m.group(1)).strip()[:320] if desc_m else ""
    return title, desc


def enrich_buyer_evidence(
    company_name: str,
    country: str,
    industry_sector: str,
    website_url: str,
    verification_source_url: str,
    buyer_fit_notes: str,
    email: str,
    fetch_live: bool = True,
) -> Dict[str, object]:
    """
    Produces a structured Buyer Research Brief used by AI email drafting & dossier UI.
    Tries a quick 4s HTTP fetch of homepage + verification source URL; falls back cleanly to metadata cues.
    """
    name_hint, role = parse_contact_person(email)
    form_cue = detect_product_form_cue(verification_source_url, buyer_fit_notes, company_name)
    deduped = dedupe_notes(buyer_fit_notes)
    site_title = ""
    site_desc = ""
    product_page_snippet = ""
    fetched_urls: List[str] = []

    if fetch_live and website_url and website_url.startswith(("http://", "https://")):
        headers = {"User-Agent": "Mozilla/5.0 (compatible; ShubhBhoomiResearch/2.5)"}
        try:
            with httpx.Client(timeout=4.5, follow_redirects=True, headers=headers) as client:
                r = client.get(website_url)
                if r.status_code == 200 and "text/html" in r.headers.get("content-type", ""):
                    site_title, site_desc = _extract_meta(r.text[:60_000])
                    fetched_urls.append(website_url)

                if verification_source_url and verification_source_url.startswith(("http://", "https://")) and verification_source_url != website_url:
                    rp = client.get(verification_source_url)
                    if rp.status_code == 200 and "text/html" in rp.headers.get("content-type", ""):
                        pt, pd_txt = _extract_meta(rp.text[:60_000])
                        body_txt = _strip_html(rp.text[:60_000])
                        product_page_snippet = (pd_txt or pt or body_txt[:220])[:240]
                        fetched_urls.append(verification_source_url)
        except Exception:
            pass

    bullets: List[str] = []
    if site_desc:
        bullets.append(site_desc[:180])
    elif industry_sector:
        bullets.append(f"Operates as a {industry_sector} in {country}.")

    if form_cue:
        src_path = urlparse(verification_source_url).path.strip("/") if verification_source_url else ""
        if src_path:
            bullets.append(f"Verified product/reference cue: {form_cue} (/{src_path[:60]}).")
        else:
            bullets.append(f"Matched product interest: {form_cue}.")

    if name_hint:
        bullets.append(f"Named inbox contact detected: {name_hint} ({email}).")
    elif role and role not in ("none", "generic", "general"):
        bullets.append(f"Decision-role inbox detected: {role.replace('_', ' ').title()} ({email}).")

    if "gum powder" in deduped.lower():
        bullets.append("Potential multi-product buyer (gum powder overlap noted).")
    if "foreign phone" in deduped.lower():
        bullets.append("Risk flag: phone prefix differs from target country — verify HQ before quoting.")
    if "small-pack" in deduped.lower():
        bullets.append("Risk flag: retail/small-pack cues — confirm 20-ft FCL MOQ early.")

    # Craft a single concrete human icebreaker line
    if product_page_snippet and form_cue:
        icebreaker = f"Saw your listing covering {form_cue} in {country}."
    elif form_cue:
        icebreaker = f"Noticed {company_name}'s {form_cue} line in {country}."
    elif site_desc:
        icebreaker = f"Came across {company_name} while researching {(industry_sector or 'chemical buyers').lower()} in {country}."
    else:
        icebreaker = f"Saw {company_name}'s work in {(industry_sector or 'industrial supply').lower()} across {country}."

    return {
        "enriched_at": datetime.now(timezone.utc).isoformat(),
        "site_title": site_title,
        "site_description": site_desc,
        "product_page_snippet": product_page_snippet,
        "product_form_cue": form_cue or "caustic soda",
        "contact_name_hint": name_hint,
        "contact_role": role,
        "icebreaker": icebreaker,
        "bullets": bullets[:5],
        "fetched_live": bool(fetched_urls),
        "fetched_urls": fetched_urls,
    }


def generate_whatsapp_opener(
    company_name: str,
    country: str,
    whatsapp_display: str,
    email: str,
    product_name: str,
    sender_name: str,
    sender_company: str,
    load_port: str = "Mundra",
    product_form_cue: str = "",
) -> Dict[str, str]:
    """Generates a short, non-spammy WhatsApp opener + prefilled wa.me link."""
    digits = re.sub(r"\D", "", whatsapp_display or "")
    name_hint, _ = parse_contact_person(email)
    greeting = f"Hi {name_hint}," if name_hint else f"Hi {company_name} team,"
    port = COUNTRY_MAIN_PORT.get(country, country)
    item = product_form_cue or product_name.replace("Solid ", "").split("(")[0].strip() or "Caustic Soda Flakes"
    clean_sender = sender_name or "Export Team"
    clean_co = sender_company or "Shubh Bhoomi Exports"

    text = (
        f"{greeting} {clean_sender} from {clean_co} (India). "
        f"We ship {item} directly from {load_port} to {port} (25 kg bags, 20-ft FCL, COA + SGS ready). "
        f"Are you open to comparing an indicative CFR {port} rate for your next shipment?"
    )
    wa_url = f"https://wa.me/{digits}?text={quote(text)}" if digits else ""
    return {
        "whatsapp_number": whatsapp_display,
        "message": text,
        "wa_url": wa_url,
    }
