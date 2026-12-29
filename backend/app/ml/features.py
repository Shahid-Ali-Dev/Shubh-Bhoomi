# backend/app/ml/features.py
import math
import re
from typing import Dict, List, Optional, Tuple

import pandas as pd

from app.config import COUNTRY_META
from app.db.models import Buyer
from app.services.verifier import FREE_WEBMAIL_DOMAINS
from app.utils import domain_label

FEATURE_DESCRIPTIONS: Dict[str, str] = {
    "has_website": "Corporate website discovered",
    "is_verified_http": "Website returned HTTP 2xx/3xx",
    "is_bot_protected": "Website live behind bot protection",
    "is_unreachable": "Website unreachable or timed out",
    "has_email": "Direct email extracted",
    "email_mx_valid": "Email domain passed DNS MX check",
    "email_mx_invalid": "Email domain failed DNS MX check",
    "email_procurement_role": "Procurement / import / sourcing inbox",
    "email_sales_role": "Sales / trade / commercial inbox",
    "email_free_webmail": "Uses free webmail (gmail/yahoo/etc.)",
    "email_domain_match": "Email domain matches website domain",
    "has_phone": "Direct phone number found",
    "has_whatsapp": "Direct WhatsApp contact found",
    "has_contact_page": "Dedicated contact page verified",
    "phone_matches_country": "Phone dial code matches buyer HQ country",
    "foreign_phone_flag": "Foreign phone dial code detected",
    "product_match_cue": "Target product mentioned on website",
    "bulk_coa_cue": "Bulk/25kg/COA/SDS readiness cues",
    "gum_overlap_cue": "Cross-sell gum powder overlap cue",
    "diy_retail_cue": "Small-pack / DIY / retail cues",
    "regional_hq_flag": "Possible neighboring-country HQ",
    "third_party_citation": "Cited from 3rd-party directory/page",
    "entity_verified_lei": "GLEIF corporate LEI verified",
    "sector_distributor": "Industrial chemical distributor",
    "sector_soap_detergent": "Soap / detergent manufacturer",
    "sector_edible_oil": "Edible oil refinery",
    "sector_water_mining": "Water treatment / mining sector",
    "sector_textile_paper": "Textile / pulp / paper sector",
    "country_import_log": "Target market import size (log USD)",
    "country_india_share": "India share in target market (%)",
    "text_richness_log": "Extracted website text depth",
}

FEATURE_NAMES: List[str] = list(FEATURE_DESCRIPTIONS.keys())


def _phone_matches_country(phone_text: str, country: str) -> int:
    dial = COUNTRY_META.get(country, {}).get("dial_code", "")
    if not dial or not phone_text:
        return 0
    for line in str(phone_text).splitlines():
        digits = re.sub(r"\D", "", line)
        if digits.startswith(dial):
            return 1
    return 0


def _email_domain_matches(email: str, website_url: str) -> int:
    if not email or "@" not in email or not website_url:
        return 0
    em_dom = email.split("@", 1)[1].lower().removeprefix("www.")
    site_dom = domain_label(website_url).lower().removeprefix("www.")
    if not site_dom:
        return 0
    base_site = ".".join(site_dom.split(".")[-2:])
    return 1 if base_site and base_site in em_dom else 0


def extract_buyer_feature_row(
    b: Buyer,
    market_lookup: Optional[Dict[str, Tuple[float, float]]] = None,
) -> Dict[str, float]:
    status = (b.website_status or "").upper()
    notes = (b.buyer_fit_notes or "").lower()
    sector = (b.industry_sector or "").lower()
    email = (b.primary_email or "").strip().lower()
    local = email.split("@", 1)[0] if "@" in email else ""
    em_dom = email.split("@", 1)[1] if "@" in email else ""

    market_usd, india_share = (market_lookup or {}).get(b.country, (0.0, 0.0))
    meta = b.scrape_meta_json or {}
    text_chars = float(meta.get("text_chars") or 0.0)

    return {
        "has_website": 1.0 if (b.website_url or "").strip() else 0.0,
        "is_verified_http": 1.0 if "VERIFIED" in status else 0.0,
        "is_bot_protected": 1.0 if "BOT-PROTECTED" in status else 0.0,
        "is_unreachable": 1.0 if any(k in status for k in ("UNREACHABLE", "NOT FOUND", "TIMEOUT")) else 0.0,
        "has_email": 1.0 if email else 0.0,
        "email_mx_valid": 1.0 if b.primary_email_mx_valid is True else 0.0,
        "email_mx_invalid": 1.0 if b.primary_email_mx_valid is False else 0.0,
        "email_procurement_role": 1.0 if any(k in local for k in ("procurement", "import", "sourcing", "supply", "purchase")) else 0.0,
        "email_sales_role": 1.0 if any(k in local for k in ("sales", "trade", "commercial", "export")) else 0.0,
        "email_free_webmail": 1.0 if em_dom in FREE_WEBMAIL_DOMAINS else 0.0,
        "email_domain_match": float(_email_domain_matches(email, b.website_url)),
        "has_phone": 1.0 if (b.primary_phone or "").strip() else 0.0,
        "has_whatsapp": 1.0 if (b.primary_whatsapp or "").strip() else 0.0,
        "has_contact_page": 1.0 if (b.contact_page_url or "").strip() else 0.0,
        "phone_matches_country": float(_phone_matches_country(b.primary_phone or b.primary_whatsapp, b.country)),
        "foreign_phone_flag": 1.0 if "foreign phone" in notes else 0.0,
        "product_match_cue": 1.0 if "product match" in notes else 0.0,
        "bulk_coa_cue": 1.0 if any(k in notes for k in ("bulk", "coa-ready", "sds", "25kg")) else 0.0,
        "gum_overlap_cue": 1.0 if "gum powder overlap" in notes else 0.0,
        "diy_retail_cue": 1.0 if any(k in notes for k in ("diy", "small-pack", "retail cues")) else 0.0,
        "regional_hq_flag": 1.0 if "regional supplier" in notes else 0.0,
        "third_party_citation": 1.0 if "3rd-party citation" in notes else 0.0,
        "entity_verified_lei": 1.0 if b.entity_verified else 0.0,
        "sector_distributor": 1.0 if any(k in sector for k in ("distribut", "import", "supplier", "chemical", "trading")) else 0.0,
        "sector_soap_detergent": 1.0 if any(k in sector for k in ("soap", "detergent", "cleaning", "fmcg")) else 0.0,
        "sector_edible_oil": 1.0 if any(k in sector for k in ("edible oil", "oil", "refin")) else 0.0,
        "sector_water_mining": 1.0 if any(k in sector for k in ("water", "mining", "mineral")) else 0.0,
        "sector_textile_paper": 1.0 if any(k in sector for k in ("textile", "pulp", "paper")) else 0.0,
        "country_import_log": math.log10(max(market_usd, 1.0)) if market_usd > 0 else 0.0,
        "country_india_share": float(india_share),
        "text_richness_log": math.log1p(max(text_chars, 0.0)),
    }


def build_feature_matrix(
    buyers: List[Buyer],
    market_lookup: Optional[Dict[str, Tuple[float, float]]] = None,
) -> pd.DataFrame:
    rows = [extract_buyer_feature_row(b, market_lookup) for b in buyers]
    return pd.DataFrame(rows, columns=FEATURE_NAMES).fillna(0.0)


def derive_weak_supervision_label(b: Buyer, feat: Dict[str, float]) -> int:
    """
    Honest, deterministic weak-supervision seed rule used ONLY when insufficient
    human labels exist (`buyers.human_label`). Documented in `ml/MODEL_CARD.md`.
    """
    if feat["foreign_phone_flag"] > 0 or feat["email_mx_invalid"] > 0:
        return 0
    if feat["is_unreachable"] > 0 and feat["has_email"] == 0 and feat["has_phone"] == 0:
        return 0
    if feat["diy_retail_cue"] > 0 and feat["bulk_coa_cue"] == 0:
        return 0
    score = (
        2.5 * feat["is_verified_http"]
        + 2.0 * feat["has_email"]
        + 1.5 * feat["email_mx_valid"]
        + 1.0 * feat["email_domain_match"]
        + 1.5 * feat["has_phone"]
        + 1.0 * feat["has_whatsapp"]
        + 2.0 * feat["product_match_cue"]
        + 1.0 * feat["bulk_coa_cue"]
        + 1.0 * feat["phone_matches_country"]
        + 1.0 * feat["entity_verified_lei"]
        - 1.5 * feat["email_free_webmail"]
        - 1.5 * feat["diy_retail_cue"]
        - 1.0 * feat["third_party_citation"]
    )
    return 1 if score >= 5.5 else 0
