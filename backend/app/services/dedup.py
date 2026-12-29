# backend/app/services/dedup.py
import re
from typing import Dict, List, Optional, Set, Tuple

from rapidfuzz import fuzz

from app.config import COMPANY_STOP_WORDS
from app.utils import domain_label

LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:pvt|private|ltd|limited|llc|plc|pty|inc|incorporated|corp|corporation|co|company|"
    r"sa|s\.a\.|gmbh|ag|bv|nv|srl|sarl|fze|fzc|dmcc|industries|enterprise|enterprises|"
    r"trading|international|group|holdings?)\b\.?",
    re.I,
)


def canonical_company_tokens(name: str) -> str:
    """Strips legal suffixes & punctuation so 'Dangote Chemicals Ltd.' == 'Dangote Chemical'."""
    cleaned = LEGAL_SUFFIX_RE.sub(" ", (name or "").lower())
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", cleaned)
    tokens = [t for t in cleaned.split() if len(t) >= 2 and t not in COMPANY_STOP_WORDS]
    return " ".join(tokens) or re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def _extract_primary_phone_digits(raw_phone: str) -> Set[str]:
    out: Set[str] = set()
    for part in str(raw_phone or "").splitlines():
        d = re.sub(r"\D", "", part)
        if 9 <= len(d) <= 15:
            out.add(d)
    return out


def _pick_better_record(existing: dict, candidate: dict) -> dict:
    """Merges two duplicate buyer records while keeping the richest verified fields."""
    e_score = existing.get("_fit_score", 0)
    c_score = candidate.get("_fit_score", 0)
    primary, secondary = (candidate, existing) if c_score > e_score else (existing, candidate)

    merged = dict(primary)
    for field in ("Official Website", "Email", "Phone", "WhatsApp", "Contact Page", "Verification Source", "Industry Sector"):
        if not merged.get(field) and secondary.get(field):
            merged[field] = secondary[field]

    # Merge discovered email/phone lists
    all_emails = list(dict.fromkeys(
        list(primary.get("_all_emails") or []) + list(secondary.get("_all_emails") or [])
    ))
    all_phones = list(dict.fromkeys(
        list(primary.get("_all_phones") or []) + list(secondary.get("_all_phones") or [])
    ))
    if all_emails:
        merged["_all_emails"] = all_emails
    if all_phones:
        merged["_all_phones"] = all_phones

    if primary.get("Website Status", "").startswith("Not Found") and secondary.get("Website Status", "").startswith("VERIFIED"):
        merged["Website Status"] = secondary["Website Status"]

    merged["_fit_score"] = max(e_score, c_score)
    return merged


def deduplicate_buyers(
    records: List[dict],
    auto_merge_threshold: float = 90.0,
    flag_threshold: float = 80.0,
) -> Tuple[List[dict], dict]:
    """
    3-stage country-blocked entity resolution:
    1) Exact canonical domain match
    2) Exact shared email or phone digits match
    3) Fuzzy company-name match (RapidFuzz token_set_ratio)
       - >= auto_merge_threshold -> merged cleanly
       - [flag_threshold, auto_merge_threshold) -> kept but flagged as potential duplicate
    """
    deduped: List[dict] = []
    by_domain: Dict[Tuple[str, str], int] = {}
    by_email: Dict[Tuple[str, str], int] = {}
    by_phone: Dict[Tuple[str, str], int] = {}
    by_country_idx: Dict[str, List[int]] = {}
    token_cache: Dict[int, str] = {}

    merged_domain = 0
    merged_contact = 0
    merged_fuzzy = 0
    flagged_fuzzy = 0

    for rec in records:
        country = str(rec.get("Country") or "").strip().lower()
        dom = domain_label(rec.get("Official Website", ""))
        email = str(rec.get("Email") or "").strip().lower()
        phones = _extract_primary_phone_digits(rec.get("Phone", ""))
        tok = canonical_company_tokens(rec.get("Company Name", ""))

        match_idx: Optional[int] = None
        match_reason = ""

        # Stage 1: Exact domain + country
        if dom and (country, dom) in by_domain:
            match_idx = by_domain[(country, dom)]
            match_reason = "domain"
        # Stage 2: Exact email or phone + country
        elif email and (country, email) in by_email:
            match_idx = by_email[(country, email)]
            match_reason = "contact"
        else:
            for ph in phones:
                if (country, ph) in by_phone:
                    match_idx = by_phone[(country, ph)]
                    match_reason = "contact"
                    break

        # Stage 3: Fuzzy name match blocked by country
        flagged_parent_name = ""
        if match_idx is None and tok and len(tok) >= 4:
            best_sim = 0.0
            best_idx: Optional[int] = None
            for idx in by_country_idx.get(country, []):
                other_tok = token_cache.get(idx, "")
                if not other_tok:
                    continue
                sim = fuzz.token_set_ratio(tok, other_tok)
                if sim > best_sim:
                    best_sim = sim
                    best_idx = idx
            if best_idx is not None and best_sim >= auto_merge_threshold:
                match_idx = best_idx
                match_reason = "fuzzy"
            elif best_idx is not None and best_sim >= flag_threshold:
                flagged_parent_name = deduped[best_idx].get("Company Name", "")
                flagged_fuzzy += 1

        if match_idx is not None:
            deduped[match_idx] = _pick_better_record(deduped[match_idx], rec)
            if match_reason == "domain":
                merged_domain += 1
            elif match_reason == "contact":
                merged_contact += 1
            else:
                merged_fuzzy += 1
            continue

        new_idx = len(deduped)
        if flagged_parent_name:
            note = rec.get("Buyer Fit / Notes", "")
            flag_txt = f"Possible duplicate of {flagged_parent_name}"
            if flag_txt not in note:
                rec["Buyer Fit / Notes"] = f"{note} | {flag_txt}".strip(" |")
        deduped.append(rec)
        token_cache[new_idx] = tok
        by_country_idx.setdefault(country, []).append(new_idx)
        if dom:
            by_domain[(country, dom)] = new_idx
        if email:
            by_email[(country, email)] = new_idx
        for ph in phones:
            by_phone[(country, ph)] = new_idx

    stats = {
        "input_count": len(records),
        "output_count": len(deduped),
        "merged_total": merged_domain + merged_contact + merged_fuzzy,
        "merged_domain": merged_domain,
        "merged_contact": merged_contact,
        "merged_fuzzy": merged_fuzzy,
        "flagged_fuzzy": flagged_fuzzy,
    }
    return deduped, stats
