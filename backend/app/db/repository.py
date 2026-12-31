# backend/app/db/repository.py
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import (
    COUNTRY_META,
    DEFAULT_HS_CODE,
    DEFAULT_PERIOD,
    GOOGLE_SHEET_ID,
    HS_PRESETS,
    get_hs_preset,
)
from app.db.models import (
    AiInsight,
    Buyer,
    BuyerContact,
    BuyerSnapshot,
    HsProduct,
    JobLog,
    MarketTimeseries,
    ResearchRun,
)
from app.services.outreach.personalization import compute_lead_flags
from app.utils import (
    domain_label,
    extract_sheet_id,
    is_valid_email,
    load_buyers_cache,
    load_comtrade_cache,
    parse_top_suppliers_text,
    parse_usd_value,
    smart_source_label,
    wa_url_from_display,
)


def normalize_company_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower()).strip()


def canonicalize_domain(url: str) -> str:
    host = domain_label(url)
    return host.lower().removeprefix("www.").strip()


def _email_role_hint(email: str) -> str:
    local = (email or "").split("@")[0].lower()
    for role in ("procurement", "import", "sourcing", "supply", "purchase", "sales", "export", "trade", "commercial", "enquiry", "inquiry", "info", "admin"):
        if role in local:
            return role
    return "general"


def _fmt_dt(dt: Optional[datetime]) -> str:
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


# ==========================================
# HS PRODUCTS & MARKET TIME-SERIES
# ==========================================
def upsert_hs_product(
    db: Session,
    hs_code: str,
    product_name: str = "",
    sector_terms: str = "",
    google_sheet_id: Optional[str] = None,
) -> HsProduct:
    preset = get_hs_preset(hs_code, product_name)
    obj = db.get(HsProduct, hs_code)
    clean_sheet_id = extract_sheet_id(google_sheet_id or "") if google_sheet_id else None
    eff_sectors = sector_terms.strip() or preset["sector_terms"]
    if obj is None:
        obj = HsProduct(
            hs_code=hs_code,
            label=preset["label"],
            product_name=preset["product_name"],
            keywords_json=list(preset["product_keywords"]),
            sector_terms=eff_sectors,
            google_sheet_id=clean_sheet_id,
        )
        db.add(obj)
    else:
        if product_name.strip() or hs_code in HS_PRESETS:
            obj.label = preset["label"]
            obj.product_name = preset["product_name"]
            obj.keywords_json = list(preset["product_keywords"])
        if sector_terms.strip():
            obj.sector_terms = sector_terms.strip()
        elif not obj.sector_terms:
            obj.sector_terms = preset["sector_terms"]
        if google_sheet_id is not None and google_sheet_id.strip():
            obj.google_sheet_id = clean_sheet_id
    db.commit()
    db.refresh(obj)
    return obj


def _resolve_sheet_url(sheet_id_or_url: str = "") -> str:
    sid = extract_sheet_id(sheet_id_or_url or GOOGLE_SHEET_ID)
    return f"https://docs.google.com/spreadsheets/d/{sid}/edit" if sid else ""


def list_products_summary(db: Session) -> List[dict]:
    """Lists all researched HS codes (plus built-in presets) with live DB counts & sheet links."""
    products_by_hs: Dict[str, dict] = {}
    for code, p in HS_PRESETS.items():
        products_by_hs[code] = {
            "hs_code": code,
            "label": p["label"],
            "product_name": p["product_name"],
            "sector_terms": p["sector_terms"],
            "is_preset": True,
            "buyers_count": 0,
            "markets_count": 0,
            "latest_period": "",
            "last_updated": "",
            "google_sheet_id": "",
            "sheet_url": _resolve_sheet_url(),
        }

    for prod in db.scalars(select(HsProduct)).all():
        products_by_hs[prod.hs_code] = {
            "hs_code": prod.hs_code,
            "label": prod.label,
            "product_name": prod.product_name,
            "sector_terms": prod.sector_terms or "",
            "is_preset": prod.hs_code in HS_PRESETS,
            "buyers_count": 0,
            "markets_count": 0,
            "latest_period": "",
            "last_updated": "",
            "google_sheet_id": prod.google_sheet_id or "",
            "sheet_url": _resolve_sheet_url(prod.google_sheet_id or ""),
        }

    # Include HS codes that exist in buyers/markets even if hs_products row wasn't created yet
    buyer_counts = db.execute(
        select(Buyer.hs_code, func.count(Buyer.id), func.max(Buyer.last_verified_at)).group_by(Buyer.hs_code)
    ).all()
    for code, cnt, max_dt in buyer_counts:
        if code not in products_by_hs:
            preset = get_hs_preset(code)
            products_by_hs[code] = {
                "hs_code": code,
                "label": preset["label"],
                "product_name": preset["product_name"],
                "sector_terms": preset["sector_terms"],
                "is_preset": code in HS_PRESETS,
                "buyers_count": 0,
                "markets_count": 0,
                "latest_period": "",
                "last_updated": "",
                "google_sheet_id": "",
                "sheet_url": _resolve_sheet_url(),
            }
        products_by_hs[code]["buyers_count"] = int(cnt or 0)
        if max_dt:
            products_by_hs[code]["last_updated"] = _fmt_dt(max_dt)

    market_stats = db.execute(
        select(
            MarketTimeseries.hs_code,
            func.max(MarketTimeseries.period_year),
            func.count(func.distinct(MarketTimeseries.country_m49)),
        ).group_by(MarketTimeseries.hs_code)
    ).all()
    for code, latest_yr, c_cnt in market_stats:
        if code not in products_by_hs:
            preset = get_hs_preset(code)
            products_by_hs[code] = {
                "hs_code": code,
                "label": preset["label"],
                "product_name": preset["product_name"],
                "sector_terms": preset["sector_terms"],
                "is_preset": code in HS_PRESETS,
                "buyers_count": 0,
                "markets_count": 0,
                "latest_period": "",
                "last_updated": "",
                "google_sheet_id": "",
                "sheet_url": _resolve_sheet_url(),
            }
        products_by_hs[code]["latest_period"] = str(latest_yr or "")
        products_by_hs[code]["markets_count"] = int(c_cnt or 0)

    items = list(products_by_hs.values())
    items.sort(key=lambda x: (-(1 if x["buyers_count"] > 0 or x["markets_count"] > 0 else 0), -x["buyers_count"], x["hs_code"]))
    return items


def _extract_import_usd_from_row(row: dict) -> float:
    for key in ("import_value_usd", "Total Import Value (USD)", "2024 Total Import Value (USD)"):
        if key in row and row[key] not in (None, ""):
            parsed = parse_usd_value(row[key])
            if parsed is not None:
                return float(parsed)
    for k, v in row.items():
        if "import value" in str(k).lower():
            parsed = parse_usd_value(v)
            if parsed is not None:
                return float(parsed)
    return 0.0


def _extract_suppliers_text_from_row(row: dict) -> str:
    for key in ("top_suppliers_text", "Top 3 Supplying Countries (UN Comtrade 2024)"):
        if row.get(key):
            return str(row[key])
    for k, v in row.items():
        if "supplying countries" in str(k).lower() and v:
            return str(v)
    return ""


def upsert_market_rows(
    db: Session,
    hs_code: str,
    period: str,
    df_markets: pd.DataFrame,
) -> List[MarketTimeseries]:
    saved: List[MarketTimeseries] = []
    if df_markets is None or df_markets.empty:
        return saved

    for rec in df_markets.to_dict(orient="records"):
        country = str(rec.get("Country") or rec.get("country") or "").strip()
        if not country:
            continue
        m49 = str(rec.get("country_m49") or COUNTRY_META.get(country, {}).get("m49") or country[:8])
        val = _extract_import_usd_from_row(rec)
        sup_text = _extract_suppliers_text_from_row(rec)
        sup_list = parse_top_suppliers_text(sup_text)
        india_share = next((s["share_pct"] for s in sup_list if s["name"].lower() == "india"), 0.0)
        end_use = str(rec.get("Key End-Use Industries") or rec.get("end_use") or "")
        market_fit = str(rec.get("Why Strong Market for Shubh Bhoomi") or rec.get("market_fit") or "")
        api_url = str(rec.get("Primary API Endpoint") or rec.get("api_endpoint_url") or "")

        existing = db.scalar(
            select(MarketTimeseries).where(
                MarketTimeseries.hs_code == hs_code,
                MarketTimeseries.country_m49 == m49,
                MarketTimeseries.period_year == str(period),
                MarketTimeseries.flow_code == "M",
            )
        )
        if existing is None:
            existing = MarketTimeseries(
                hs_code=hs_code,
                country_m49=m49,
                country_name=country,
                period_year=str(period),
                flow_code="M",
            )
            db.add(existing)

        existing.country_name = country
        existing.import_value_usd = round(val, 2)
        existing.india_share_pct = round(float(india_share), 2)
        existing.top_suppliers_text = sup_text
        existing.top_suppliers_json = sup_list
        existing.end_use = end_use
        existing.market_fit = market_fit
        existing.api_endpoint_url = api_url
        existing.fetched_at = datetime.now(timezone.utc)
        saved.append(existing)

    db.commit()
    return saved


# ==========================================
# RESEARCH RUNS & DURABLE JOB LOGS
# ==========================================
def create_or_update_run(
    db: Session,
    job_id: str,
    hs_code: str,
    product_name: str,
    period: str,
    selection_mode: str,
    target_countries: List[str],
    buyers_per_country: int,
    max_total_buyers: Optional[int] = None,
    request_json: Optional[dict] = None,
) -> ResearchRun:
    run = db.get(ResearchRun, job_id)
    if run is None:
        run = ResearchRun(
            job_id=job_id,
            hs_code=hs_code,
            product_name=product_name,
            period=period,
            selection_mode=selection_mode,
            target_countries_json=list(target_countries),
            buyers_per_country=buyers_per_country,
            max_total_buyers=max_total_buyers,
            request_json=request_json,
            status="queued",
            step="Queued",
            progress_pct=0,
        )
        db.add(run)
    else:
        run.target_countries_json = list(target_countries)
        run.product_name = product_name
        if request_json is not None:
            run.request_json = request_json
    db.commit()
    db.refresh(run)
    return run


def update_run_state(db: Session, job_id: str, **fields) -> None:
    run = db.get(ResearchRun, job_id)
    if not run:
        return
    for k, v in fields.items():
        if hasattr(run, k):
            setattr(run, k, v)
    db.commit()


def append_job_log(db: Session, job_id: str, message: str, level: str = "INFO") -> None:
    if not db.get(ResearchRun, job_id):
        return
    db.add(JobLog(job_id=job_id, level=level, message=message))
    db.commit()


def get_run_with_logs(db: Session, job_id: str, log_limit: int = 200) -> Optional[dict]:
    run = db.get(ResearchRun, job_id)
    if not run:
        return None
    logs = db.scalars(
        select(JobLog)
        .where(JobLog.job_id == job_id)
        .order_by(JobLog.id.desc())
        .limit(log_limit)
    ).all()
    logs = list(reversed(logs))
    return {
        "job_id": run.job_id,
        "hs_code": run.hs_code,
        "product_name": run.product_name,
        "period": run.period,
        "selection_mode": run.selection_mode,
        "target_countries": run.target_countries_json or [],
        "buyers_per_country": run.buyers_per_country,
        "max_total_buyers": run.max_total_buyers,
        "status": run.status,
        "step": run.step,
        "progress_pct": run.progress_pct,
        "started_at": _fmt_dt(run.started_at),
        "finished_at": _fmt_dt(run.finished_at) if run.finished_at else None,
        "runtime_sec": run.runtime_sec,
        "metrics": run.metrics_json or {},
        "checkpoint": run.checkpoint_json or {},
        "summary": run.summary_json,
        "error": run.error,
        "logs": [log_row.message for log_row in logs],
    }


def list_runs(db: Session, limit: int = 30) -> List[dict]:
    runs = db.scalars(
        select(ResearchRun).order_by(ResearchRun.started_at.desc()).limit(limit)
    ).all()
    out = []
    for r in runs:
        summary = r.summary_json or {}
        out.append({
            "Run ID": r.job_id,
            "Timestamp (UTC)": _fmt_dt(r.started_at),
            "Product / HS Code": f"HS {r.hs_code} — {r.product_name[:40]}",
            "Period": r.period,
            "Mode": r.selection_mode,
            "Target Countries": ", ".join(r.target_countries_json or []),
            "Total Import USD": summary.get("total_import_usd", 0),
            "Buyers Saved": summary.get("buyers_saved", 0),
            "Direct Contact %": f"{summary.get('direct_contact_pct', 0)}%",
            "Status": r.status.upper(),
            "Runtime (s)": r.runtime_sec or 0,
            "metrics": r.metrics_json or {},
            "has_checkpoint": bool((r.checkpoint_json or {}).get("completed_countries")),
        })
    return out


# ==========================================
# BUYERS, CONTACTS & SNAPSHOT UPSERT
# ==========================================
def upsert_buyer_record(
    db: Session,
    record: dict,
    hs_code: str,
    job_id: Optional[str] = None,
) -> Tuple[Buyer, bool]:
    """
    Upserts a buyer by (canonical_domain, country) or fallback (normalized_name, country).
    Merges contacts cleanly without losing previously verified valid emails/phones.
    Returns (Buyer, is_new).
    """
    company_name = str(record.get("Company Name") or record.get("company_name") or "").strip()
    country = str(record.get("Country") or record.get("country") or "").strip()
    website_url = str(record.get("Official Website") or record.get("website_url") or "").strip()
    canon_dom = canonicalize_domain(website_url)
    norm_name = normalize_company_name(company_name)

    # Scope strictly by hs_code so overlapping multi-product distributors NEVER get stolen across chemicals!
    existing: Optional[Buyer] = None
    if canon_dom:
        existing = db.scalar(
            select(Buyer).where(
                Buyer.hs_code == hs_code,
                Buyer.canonical_domain == canon_dom,
                Buyer.country == country,
            )
        )
    if existing is None and norm_name:
        existing = db.scalar(
            select(Buyer).where(
                Buyer.hs_code == hs_code,
                Buyer.normalized_name == norm_name,
                Buyer.country == country,
            )
        )

    is_new = existing is None
    buyer = existing or Buyer(
        hs_code=hs_code,
        company_name=company_name,
        normalized_name=norm_name or company_name.lower(),
        canonical_domain=canon_dom,
        country=country,
    )
    if is_new:
        db.add(buyer)
        db.flush()

    buyer.hs_code = hs_code or buyer.hs_code
    if company_name and (is_new or len(company_name) > len(buyer.company_name)):
        buyer.company_name = company_name
    if canon_dom and not buyer.canonical_domain:
        buyer.canonical_domain = canon_dom

    sector = str(record.get("Industry Sector") or record.get("industry_sector") or "").strip()
    if sector:
        buyer.industry_sector = sector

    if website_url:
        buyer.website_url = website_url
    status = str(record.get("Website Status") or record.get("website_status") or "").strip()
    if status:
        buyer.website_status = status
    if record.get("_http_code") is not None:
        buyer.http_code = int(record["_http_code"])
    contact_page = str(record.get("Contact Page") or record.get("contact_page_url") or "").strip()
    if contact_page:
        buyer.contact_page_url = contact_page

    ver_src = str(record.get("Verification Source") or record.get("verification_source_url") or "").strip()
    if ver_src:
        buyer.verification_source_url = ver_src
        srcs = list(buyer.source_urls_json or [])
        if ver_src not in srcs:
            srcs.append(ver_src)
        buyer.source_urls_json = srcs[:10]

    notes = str(record.get("Buyer Fit / Notes") or record.get("buyer_fit_notes") or "").strip()
    if notes:
        buyer.buyer_fit_notes = notes
    if record.get("_fit_score") is not None:
        buyer.fit_score_rule = float(record["_fit_score"])

    if record.get("_gleif_lei"):
        buyer.gleif_lei = str(record["_gleif_lei"])
        buyer.entity_verified = True
    if record.get("_potential_duplicate_of_id"):
        buyer.potential_duplicate_of_id = int(record["_potential_duplicate_of_id"])
    if isinstance(record.get("_scrape_meta"), dict):
        buyer.scrape_meta_json = record["_scrape_meta"]

    # Contacts: primary + all discovered lists
    mx_map: Dict[str, dict] = record.get("_mx_results") or {}
    raw_emails = list(record.get("_all_emails") or [])
    primary_email = str(record.get("Email") or record.get("email") or "").strip().lower()
    if primary_email and primary_email not in raw_emails:
        raw_emails.insert(0, primary_email)

    raw_phones_str = str(record.get("Phone") or record.get("phone") or "").strip()
    raw_phones = list(record.get("_all_phones") or [])
    for part in raw_phones_str.splitlines():
        p_clean = part.strip()
        if p_clean and p_clean not in raw_phones:
            raw_phones.append(p_clean)

    primary_wa = str(record.get("WhatsApp") or record.get("whatsapp_label") or "").removeprefix("WA · ").strip()

    existing_contacts = {
        (c.contact_type, c.normalized_value): c
        for c in db.scalars(select(BuyerContact).where(BuyerContact.buyer_id == buyer.id)).all()
    }

    for idx, em in enumerate(dict.fromkeys(e.strip().lower() for e in raw_emails if is_valid_email(e))):
        mx_info = mx_map.get(em, {})
        key = ("email", em)
        c = existing_contacts.get(key)
        is_prim = em == primary_email or (idx == 0 and not primary_email)
        if c is None:
            c = BuyerContact(
                buyer_id=buyer.id,
                contact_type="email",
                value=em,
                normalized_value=em,
                role_hint=_email_role_hint(em),
                is_primary=is_prim,
                mx_valid=mx_info.get("mx_valid"),
                mx_hosts=",".join(mx_info.get("mx_hosts", []))[:290],
                is_disposable=bool(mx_info.get("is_disposable", False)),
                confidence=float(mx_info.get("confidence", 0.7 if is_prim else 0.5)),
            )
            db.add(c)
            existing_contacts[key] = c
        else:
            if is_prim:
                c.is_primary = True
            if mx_info.get("mx_valid") is not None:
                c.mx_valid = mx_info["mx_valid"]
                c.mx_hosts = ",".join(mx_info.get("mx_hosts", []))[:290]
                c.is_disposable = bool(mx_info.get("is_disposable", False))
            c.verified_at = datetime.now(timezone.utc)

    for idx, ph in enumerate(dict.fromkeys(p.strip() for p in raw_phones if p.strip())):
        digits = re.sub(r"\D", "", ph)
        if len(digits) < 8:
            continue
        key = ("phone", digits)
        if key not in existing_contacts:
            c = BuyerContact(
                buyer_id=buyer.id,
                contact_type="phone",
                value=ph,
                normalized_value=digits,
                is_primary=(idx == 0),
                confidence=0.75 if idx == 0 else 0.55,
            )
            db.add(c)
            existing_contacts[key] = c

    if primary_wa:
        digits = re.sub(r"\D", "", primary_wa)
        if len(digits) >= 8:
            key = ("whatsapp", digits)
            if key not in existing_contacts:
                db.add(
                    BuyerContact(
                        buyer_id=buyer.id,
                        contact_type="whatsapp",
                        value=primary_wa,
                        normalized_value=digits,
                        is_primary=True,
                        confidence=0.8,
                    )
                )

    if primary_email:
        buyer.primary_email = primary_email
        if primary_email in mx_map and mx_map[primary_email].get("mx_valid") is not None:
            buyer.primary_email_mx_valid = bool(mx_map[primary_email]["mx_valid"])
    if raw_phones_str:
        buyer.primary_phone = raw_phones_str
    if primary_wa:
        buyer.primary_whatsapp = primary_wa

    buyer.last_verified_at = datetime.now(timezone.utc)

    if job_id:
        db.add(
            BuyerSnapshot(
                job_id=job_id,
                buyer_id=buyer.id,
                is_new_in_run=is_new,
                website_status=buyer.website_status,
                primary_email=buyer.primary_email,
                primary_phone=buyer.primary_phone,
                primary_whatsapp=buyer.primary_whatsapp,
                fit_score_rule=buyer.fit_score_rule,
            )
        )

    return buyer, is_new


def upsert_buyers_batch(
    db: Session,
    records: List[dict],
    hs_code: str,
    job_id: Optional[str] = None,
) -> Tuple[int, int]:
    """Upserts a batch of buyers and commits once. Returns (total_saved, new_count)."""
    new_count = 0
    for rec in records:
        _, is_new = upsert_buyer_record(db, rec, hs_code=hs_code, job_id=job_id)
        if is_new:
            new_count += 1
    db.commit()
    return len(records), new_count


# ==========================================
# SERIALIZERS & PAGINATED QUERIES
# ==========================================
def serialize_buyer(b: Buyer, include_details: bool = False) -> dict:
    wa_url = wa_url_from_display(b.primary_whatsapp)
    flags = compute_lead_flags(
        company_name=b.company_name,
        website_url=b.website_url,
        website_status=b.website_status,
        email=b.primary_email,
        phone=b.primary_phone,
        whatsapp=b.primary_whatsapp,
        contact_page_url=b.contact_page_url,
        buyer_fit_notes=b.buyer_fit_notes,
        verification_source_url=b.verification_source_url,
    )
    item = {
        "id": b.id,
        "hs_code": b.hs_code,
        "company_name": b.company_name,
        "country": b.country,
        "industry_sector": b.industry_sector,
        "website_label": domain_label(b.website_url) if b.website_url else "",
        "website_url": b.website_url,
        "website_status": b.website_status,
        "email": b.primary_email,
        "email_href": f"mailto:{b.primary_email}" if is_valid_email(b.primary_email) else "",
        "email_mx_valid": b.primary_email_mx_valid,
        "phone": b.primary_phone,
        "whatsapp_label": f"WA · {b.primary_whatsapp}" if b.primary_whatsapp else "",
        "whatsapp_url": wa_url,
        "contact_page_label": "Contact Page" if b.contact_page_url else "",
        "contact_page_url": b.contact_page_url,
        "buyer_fit_notes": flags["deduped_notes"],
        "fit_score_rule": b.fit_score_rule,
        "ml_fit_prob": b.ml_fit_prob,
        "ml_tier": b.ml_tier,
        "entity_verified": b.entity_verified,
        "gleif_lei": b.gleif_lei,
        "potential_duplicate_of_id": b.potential_duplicate_of_id,
        "human_label": b.human_label,
        "outreach_status": b.outreach_status,
        "verification_source_label": smart_source_label(b.verification_source_url) if b.verification_source_url else "",
        "verification_source_url": b.verification_source_url,
        "verified_at": _fmt_dt(b.last_verified_at),
        "first_seen_at": _fmt_dt(b.first_seen_at),
        **flags,
        "has_enrichment": bool(isinstance(b.scrape_meta_json, dict) and b.scrape_meta_json.get("enrichment")),
    }
    if include_details:
        item["source_urls"] = b.source_urls_json or []
        item["ml_explanation"] = b.ml_explanation_json
        item["scrape_meta"] = b.scrape_meta_json or {}
        item["enrichment"] = (b.scrape_meta_json or {}).get("enrichment") if isinstance(b.scrape_meta_json, dict) else None
        item["human_label_note"] = b.human_label_note
        item["contacts"] = [
            {
                "id": c.id,
                "type": c.contact_type,
                "value": c.value,
                "role_hint": c.role_hint,
                "is_primary": c.is_primary,
                "mx_valid": c.mx_valid,
                "mx_hosts": c.mx_hosts,
                "is_disposable": c.is_disposable,
                "confidence": c.confidence,
                "verified_at": _fmt_dt(c.verified_at),
            }
            for c in b.contacts
        ]
        item["history"] = [
            {
                "job_id": s.job_id,
                "is_new_in_run": s.is_new_in_run,
                "website_status": s.website_status,
                "primary_email": s.primary_email,
                "primary_phone": s.primary_phone,
                "primary_whatsapp": s.primary_whatsapp,
                "fit_score_rule": s.fit_score_rule,
                "recorded_at": _fmt_dt(s.recorded_at),
            }
            for s in b.snapshots[:20]
        ]
    return item


def query_buyers_paginated(
    db: Session,
    page: int = 1,
    limit: int = 50,
    search: str = "",
    country: str = "",
    hs_code: str = "",
    sector: str = "",
    has_email: Optional[bool] = None,
    mx_valid: Optional[bool] = None,
    verified_only: bool = False,
    min_score: Optional[float] = None,
    ml_tier: str = "",
    human_label: str = "",
    outreach_status: str = "",
    quick_filter: str = "",
    sort_by: str = "fit_score_rule",
    sort_dir: str = "desc",
) -> dict:
    stmt = select(Buyer)
    count_stmt = select(func.count(Buyer.id))
    filters = []

    if search.strip():
        needle = f"%{search.strip().lower()}%"
        filters.append(
            or_(
                func.lower(Buyer.company_name).like(needle),
                func.lower(Buyer.canonical_domain).like(needle),
                func.lower(Buyer.primary_email).like(needle),
                func.lower(Buyer.industry_sector).like(needle),
                func.lower(Buyer.buyer_fit_notes).like(needle),
            )
        )
    if country.strip():
        filters.append(func.lower(Buyer.country) == country.strip().lower())
    if hs_code.strip():
        filters.append(Buyer.hs_code == hs_code.strip())
    if sector.strip():
        filters.append(func.lower(Buyer.industry_sector).like(f"%{sector.strip().lower()}%"))
    if has_email is True:
        filters.append(Buyer.primary_email != "")
    elif has_email is False:
        filters.append(Buyer.primary_email == "")
    if mx_valid is not None:
        filters.append(Buyer.primary_email_mx_valid == mx_valid)
    if verified_only:
        filters.append(Buyer.website_status.like("%VERIFIED%"))
    if min_score is not None:
        filters.append(Buyer.fit_score_rule >= min_score)
    if ml_tier.strip():
        filters.append(Buyer.ml_tier == ml_tier.strip())
    if human_label.strip():
        if human_label == "unlabeled":
            filters.append(Buyer.human_label.is_(None))
        else:
            filters.append(Buyer.human_label == human_label.strip())
    if outreach_status.strip():
        filters.append(Buyer.outreach_status == outreach_status.strip())

    for f in filters:
        stmt = stmt.where(f)
        count_stmt = count_stmt.where(f)

    sort_cols = {
        "fit_score_rule": Buyer.fit_score_rule,
        "ml_fit_prob": Buyer.ml_fit_prob,
        "company_name": Buyer.company_name,
        "country": Buyer.country,
        "last_verified_at": Buyer.last_verified_at,
        "first_seen_at": Buyer.first_seen_at,
        "outreach_status": Buyer.outreach_status,
    }
    qf = quick_filter.strip().lower()
    col = sort_cols.get(sort_by, Buyer.fit_score_rule)
    order_fn = asc if sort_dir.lower() == "asc" else desc
    stmt = stmt.order_by(order_fn(col), desc(Buyer.id))

    limit = max(1, min(limit, 500))
    page = max(1, page)

    if qf:
        all_rows = db.scalars(stmt).all()
        serialized = [serialize_buyer(b) for b in all_rows]
        if qf == "outreach_ready":
            serialized = [x for x in serialized if x["personalization_ready"]]
        elif qf == "named_contacts":
            serialized = [x for x in serialized if x["contact_name_hint"]]
        elif qf == "whatsapp_only":
            serialized = [x for x in serialized if x["whatsapp_url"] and not x["email"]]
        elif qf == "has_whatsapp":
            serialized = [x for x in serialized if x["whatsapp_url"]]
        elif qf == "needs_review":
            serialized = [x for x in serialized if x["is_noise_suspect"] or x["foreign_phone_flag"] or x["email_domain_mismatch"] or x["possible_duplicate"]]
        elif qf == "foreign_phone":
            serialized = [x for x in serialized if x["foreign_phone_flag"]]
        elif qf == "duplicates":
            serialized = [x for x in serialized if x["possible_duplicate"]]
        elif qf == "noise":
            serialized = [x for x in serialized if x["is_noise_suspect"]]
        elif qf == "missing_email":
            serialized = [x for x in serialized if not x["email"]]
        elif qf == "site_issues":
            serialized = [x for x in serialized if "verified" not in (x.get("website_status") or "").lower()]
        elif qf == "unlabeled":
            serialized = [x for x in serialized if not x["human_label"]]
        elif qf == "bonus":
            serialized = [x for x in serialized if x["bonus_overlap"]]

        if sort_by == "contact_coverage":
            serialized.sort(key=lambda x: x["contact_coverage_score"], reverse=(sort_dir.lower() != "asc"))

        total = len(serialized)
        start = (page - 1) * limit
        return {
            "items": serialized[start:start + limit],
            "total": total,
            "page": page,
            "limit": limit,
            "pages": max(1, (total + limit - 1) // limit),
        }

    if sort_by == "contact_coverage":
        all_rows = db.scalars(stmt).all()
        serialized = [serialize_buyer(b) for b in all_rows]
        serialized.sort(key=lambda x: x["contact_coverage_score"], reverse=(sort_dir.lower() != "asc"))
        total = len(serialized)
        start = (page - 1) * limit
        return {
            "items": serialized[start:start + limit],
            "total": total,
            "page": page,
            "limit": limit,
            "pages": max(1, (total + limit - 1) // limit),
        }

    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(stmt.offset((page - 1) * limit).limit(limit)).all()

    return {
        "items": [serialize_buyer(b) for b in rows],
        "total": total,
        "page": page,
        "limit": limit,
        "pages": max(1, (total + limit - 1) // limit),
    }


def get_buyer_detail(db: Session, buyer_id: int) -> Optional[dict]:
    buyer = db.scalar(
        select(Buyer)
        .options(selectinload(Buyer.contacts), selectinload(Buyer.snapshots))
        .where(Buyer.id == buyer_id)
    )
    return serialize_buyer(buyer, include_details=True) if buyer else None


def get_buyer_stats(db: Session, hs_code: str = "") -> dict:
    base = select(Buyer)
    if hs_code:
        base = base.where(Buyer.hs_code == hs_code)
    total = int(db.scalar(select(func.count()).select_from(base.subquery())) or 0)
    with_email = int(
        db.scalar(
            select(func.count()).select_from(base.where(Buyer.primary_email != "").subquery())
        )
        or 0
    )
    mx_valid = int(
        db.scalar(
            select(func.count()).select_from(base.where(Buyer.primary_email_mx_valid.is_(True)).subquery())
        )
        or 0
    )
    verified_sites = int(
        db.scalar(
            select(func.count()).select_from(base.where(Buyer.website_status.like("%VERIFIED%")).subquery())
        )
        or 0
    )
    with_whatsapp = int(
        db.scalar(
            select(func.count()).select_from(base.where(Buyer.primary_whatsapp != "").subquery())
        )
        or 0
    )
    entity_verified = int(
        db.scalar(
            select(func.count()).select_from(base.where(Buyer.entity_verified.is_(True)).subquery())
        )
        or 0
    )
    by_country_q = select(Buyer.country, func.count(Buyer.id))
    if hs_code:
        by_country_q = by_country_q.where(Buyer.hs_code == hs_code)
    by_country = [
        {"country": c, "count": int(cnt)}
        for c, cnt in db.execute(by_country_q.group_by(Buyer.country).order_by(desc(func.count(Buyer.id)))).all()
    ]
    by_label_q = select(Buyer.human_label, func.count(Buyer.id))
    if hs_code:
        by_label_q = by_label_q.where(Buyer.hs_code == hs_code)
    by_label = {
        (lbl or "unlabeled"): int(cnt)
        for lbl, cnt in db.execute(by_label_q.group_by(Buyer.human_label)).all()
    }
    # Compute live data-health metrics for the Leads Explorer health strip
    all_rows = db.scalars(base).all()
    health = {
        "outreach_ready": 0,
        "named_contacts": 0,
        "foreign_phone": 0,
        "duplicates": 0,
        "noise_suspect": 0,
        "email_typos": 0,
        "whatsapp_only": 0,
        "missing_email": 0,
        "site_issues": 0,
    }
    for b in all_rows:
        fl = compute_lead_flags(
            company_name=b.company_name,
            website_url=b.website_url,
            website_status=b.website_status,
            email=b.primary_email,
            phone=b.primary_phone,
            whatsapp=b.primary_whatsapp,
            contact_page_url=b.contact_page_url,
            buyer_fit_notes=b.buyer_fit_notes,
            verification_source_url=b.verification_source_url,
        )
        if fl["personalization_ready"]:
            health["outreach_ready"] += 1
        if fl["contact_name_hint"]:
            health["named_contacts"] += 1
        if fl["foreign_phone_flag"]:
            health["foreign_phone"] += 1
        if fl["possible_duplicate"]:
            health["duplicates"] += 1
        if fl["is_noise_suspect"]:
            health["noise_suspect"] += 1
        if fl["email_domain_mismatch"]:
            health["email_typos"] += 1
        if b.primary_whatsapp and not b.primary_email:
            health["whatsapp_only"] += 1
        if not b.primary_email:
            health["missing_email"] += 1
        if "verified" not in (b.website_status or "").lower():
            health["site_issues"] += 1

    return {
        "total_buyers": total,
        "verified_sites": verified_sites,
        "with_email": with_email,
        "mx_valid_emails": mx_valid,
        "with_whatsapp": with_whatsapp,
        "entity_verified": entity_verified,
        "by_country": by_country,
        "by_human_label": by_label,
        "health": health,
    }


def get_duplicate_groups(db: Session) -> list[dict]:
    """Groups buyers that share canonical_domain across countries or carry duplicate notes."""
    buyers = db.scalars(select(Buyer).order_by(Buyer.canonical_domain.asc(), Buyer.id.asc())).all()
    by_dom: Dict[str, List[dict]] = {}
    for b in buyers:
        dom = (b.canonical_domain or "").strip().lower()
        if not dom:
            continue
        by_dom.setdefault(dom, []).append(serialize_buyer(b))
    groups = []
    for dom, members in by_dom.items():
        if len(members) > 1:
            groups.append({
                "key": dom,
                "reason": "shared_domain_across_rows",
                "count": len(members),
                "countries": sorted({m["country"] for m in members}),
                "items": members,
            })
    # Also surface buyers flagged with possible_duplicate in audit notes
    note_flagged = [serialize_buyer(b) for b in buyers if "possible duplicate" in (b.buyer_fit_notes or "").lower()]
    if note_flagged:
        groups.append({
            "key": "note-flagged",
            "reason": "flagged_in_audit_notes",
            "count": len(note_flagged),
            "countries": sorted({m["country"] for m in note_flagged}),
            "items": note_flagged,
        })
    return groups


def compute_run_diff(db: Session, job_id: str) -> Optional[dict]:
    run = db.get(ResearchRun, job_id)
    if not run:
        return None
    curr_snaps = db.scalars(
        select(BuyerSnapshot).where(BuyerSnapshot.job_id == job_id)
    ).all()
    prev_run = db.scalar(
        select(ResearchRun)
        .where(
            ResearchRun.hs_code == run.hs_code,
            ResearchRun.job_id != job_id,
            ResearchRun.started_at < run.started_at,
            ResearchRun.status == "completed",
        )
        .order_by(ResearchRun.started_at.desc())
        .limit(1)
    )
    prev_map: Dict[int, BuyerSnapshot] = {}
    if prev_run:
        for ps in db.scalars(select(BuyerSnapshot).where(BuyerSnapshot.job_id == prev_run.job_id)).all():
            prev_map[ps.buyer_id] = ps

    buyer_names = {
        b.id: (b.company_name, b.country)
        for b in db.scalars(select(Buyer).where(Buyer.id.in_([s.buyer_id for s in curr_snaps]))).all()
    } if curr_snaps else {}

    new_buyers = []
    email_changes = []
    status_changes = []

    for s in curr_snaps:
        name, country = buyer_names.get(s.buyer_id, (f"Buyer #{s.buyer_id}", ""))
        if s.is_new_in_run or s.buyer_id not in prev_map:
            new_buyers.append({"buyer_id": s.buyer_id, "company_name": name, "country": country})
            continue
        prev = prev_map[s.buyer_id]
        if prev.primary_email != s.primary_email:
            email_changes.append({
                "buyer_id": s.buyer_id,
                "company_name": name,
                "from": prev.primary_email,
                "to": s.primary_email,
            })
        if prev.website_status != s.website_status:
            status_changes.append({
                "buyer_id": s.buyer_id,
                "company_name": name,
                "from": prev.website_status,
                "to": s.website_status,
            })

    return {
        "job_id": job_id,
        "compared_with_job_id": prev_run.job_id if prev_run else None,
        "total_in_run": len(curr_snaps),
        "new_buyers_count": len(new_buyers),
        "email_changes_count": len(email_changes),
        "status_changes_count": len(status_changes),
        "new_buyers": new_buyers[:100],
        "email_changes": email_changes[:100],
        "status_changes": status_changes[:100],
    }


def save_ai_insight(db: Session, insights_dict: dict, model_used: str = "", job_id: Optional[str] = None) -> AiInsight:
    row = AiInsight(
        hs_code=str(insights_dict.get("hs_code") or DEFAULT_HS_CODE),
        product_name=str(insights_dict.get("product_name") or ""),
        period=str(insights_dict.get("period") or DEFAULT_PERIOD),
        job_id=job_id,
        executive_summary=str(insights_dict.get("executive_summary") or ""),
        top_priority_market=str(insights_dict.get("top_priority_market") or ""),
        outreach_priority_json=list(insights_dict.get("outreach_priority") or []),
        risks_and_gaps_json=list(insights_dict.get("risks_and_gaps") or []),
        thirty_day_plan_json=list(insights_dict.get("thirty_day_plan") or []),
        model_used=model_used,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def build_db_snapshot_payload(db: Session, hs_code: str = "", buyer_limit: int = 1000) -> Optional[dict]:
    """Builds the exact SnapshotResponse shape expected by the Next.js frontend strictly scoped to one HS code."""
    total_buyers_all = int(db.scalar(select(func.count(Buyer.id))) or 0)
    total_markets_all = int(db.scalar(select(func.count(MarketTimeseries.id))) or 0)
    if total_buyers_all == 0 and total_markets_all == 0:
        return None

    explicit_hs = (hs_code or "").strip()
    if explicit_hs:
        active_hs = explicit_hs
        latest_run = db.scalar(
            select(ResearchRun)
            .where(ResearchRun.hs_code == active_hs, ResearchRun.status == "completed")
            .order_by(ResearchRun.started_at.desc())
            .limit(1)
        )
    else:
        latest_run = db.scalar(
            select(ResearchRun)
            .where(ResearchRun.status == "completed")
            .order_by(ResearchRun.started_at.desc())
            .limit(1)
        )
        if latest_run:
            active_hs = latest_run.hs_code
        else:
            # Prefer default HS code if populated, else pick whichever HS has the most buyers
            has_default = int(db.scalar(select(func.count(Buyer.id)).where(Buyer.hs_code == DEFAULT_HS_CODE)) or 0)
            if has_default > 0:
                active_hs = DEFAULT_HS_CODE
            else:
                top_hs = db.scalar(
                    select(Buyer.hs_code).group_by(Buyer.hs_code).order_by(desc(func.count(Buyer.id))).limit(1)
                )
                active_hs = top_hs or DEFAULT_HS_CODE

    prod_row = db.get(HsProduct, active_hs)
    # Determine latest available trade year specifically for this HS code
    active_period = (
        latest_run.period
        if latest_run
        else (
            db.scalar(
                select(func.max(MarketTimeseries.period_year)).where(MarketTimeseries.hs_code == active_hs)
            )
            or DEFAULT_PERIOD
        )
    )
    preset = get_hs_preset(active_hs, (prod_row.product_name if prod_row else (latest_run.product_name if latest_run else "")))

    m_rows = db.scalars(
        select(MarketTimeseries)
        .where(MarketTimeseries.hs_code == active_hs, MarketTimeseries.period_year == active_period)
        .order_by(desc(MarketTimeseries.import_value_usd))
    ).all()
    if not m_rows and active_period != DEFAULT_PERIOD:
        latest_yr = db.scalar(
            select(func.max(MarketTimeseries.period_year)).where(MarketTimeseries.hs_code == active_hs)
        )
        if latest_yr:
            active_period = latest_yr
            m_rows = db.scalars(
                select(MarketTimeseries)
                .where(MarketTimeseries.hs_code == active_hs, MarketTimeseries.period_year == active_period)
                .order_by(desc(MarketTimeseries.import_value_usd))
            ).all()

    markets = [
        {
            "country": m.country_name,
            "import_value_usd": round(m.import_value_usd),
            "top_suppliers_text": m.top_suppliers_text,
            "top_suppliers": m.top_suppliers_json or parse_top_suppliers_text(m.top_suppliers_text),
            "india_share_pct": m.india_share_pct,
            "end_use": m.end_use,
            "market_fit": m.market_fit,
            "api_endpoint_url": m.api_endpoint_url,
            "api_endpoint_label": "UN Comtrade JSON",
        }
        for m in m_rows
    ]

    all_hs_buyers = db.scalars(
        select(Buyer)
        .where(Buyer.hs_code == active_hs)
        .order_by(desc(Buyer.fit_score_rule), desc(Buyer.last_verified_at))
    ).all()
    b_rows = all_hs_buyers[:buyer_limit]
    buyers = [serialize_buyer(b) for b in b_rows]

    ins = db.scalar(
        select(AiInsight).where(AiInsight.hs_code == active_hs).order_by(desc(AiInsight.created_at)).limit(1)
    )
    insights = (
        {
            "meta": f"HS {ins.hs_code} — {ins.product_name} | Updated: {_fmt_dt(ins.created_at)}",
            "executive_summary": ins.executive_summary,
            "top_priority_market": ins.top_priority_market,
            "outreach_priority": ins.outreach_priority_json or [],
            "risks_and_gaps": ins.risks_and_gaps_json or [],
            "thirty_day_plan": ins.thirty_day_plan_json or [],
        }
        if ins
        else None
    )

    hs_runs = db.scalars(
        select(ResearchRun).where(ResearchRun.hs_code == active_hs).order_by(ResearchRun.started_at.desc()).limit(25)
    ).all()
    history = [
        {
            "Run ID": r.job_id,
            "Timestamp (UTC)": _fmt_dt(r.started_at),
            "Product / HS Code": f"HS {r.hs_code} — {r.product_name[:40]}",
            "Period": r.period,
            "Mode": r.selection_mode,
            "Target Countries": ", ".join(r.target_countries_json or []),
            "Total Import USD": (r.summary_json or {}).get("total_import_usd", 0),
            "Buyers Saved": (r.summary_json or {}).get("buyers_saved", 0),
            "Direct Contact %": f"{(r.summary_json or {}).get('direct_contact_pct', 0)}%",
            "Status": r.status.upper(),
            "Runtime (s)": r.runtime_sec or 0,
        }
        for r in hs_runs
    ]
    if not history and not explicit_hs:
        history = list_runs(db, limit=15)

    total_usd = sum(m["import_value_usd"] for m in markets)
    total_buyers = len(all_hs_buyers)
    verified_sites = sum(1 for b in all_hs_buyers if "VERIFIED" in (b.website_status or "").upper())
    with_email = sum(1 for b in all_hs_buyers if (b.primary_email or "").strip())
    with_whatsapp = sum(1 for b in all_hs_buyers if (b.primary_whatsapp or "").strip())
    with_direct = sum(
        1
        for b in all_hs_buyers
        if (b.primary_email or "").strip() or (b.primary_phone or "").strip() or (b.primary_whatsapp or "").strip()
    )
    avg_india_share = round(
        sum(m["india_share_pct"] * m["import_value_usd"] for m in markets) / total_usd, 1
    ) if total_usd > 0 else 0.0

    sources = [
        {
            "dataset": f"Macro Import Values & Partner Shares ({active_period})",
            "source": f"UN Comtrade Public API v1 (HS {active_hs})",
            "url_label": "comtradeapi.un.org",
            "url": "https://comtradeapi.un.org/public/v1/preview/C/A/HS",
            "notes": f"Stored historically in database across runs for {preset['product_name']}.",
        },
        {
            "dataset": "Buyer Discovery, Async Contact Scraping & Verification",
            "source": "Serper / Brave / DDGS + Hybrid Extractor + httpx Async Crawler + MX/GLEIF Check",
            "url_label": "volza.com",
            "url": preset["volza_url"],
            "notes": "Isolated strictly per HS code; deduplicated by canonical domain, phone/email, and fuzzy name matching.",
        },
    ]

    custom_sid = prod_row.google_sheet_id if (prod_row and prod_row.google_sheet_id) else ""
    fallback_sheet_url = _resolve_sheet_url(custom_sid)
    last_upd = (
        _fmt_dt(latest_run.started_at)
        if latest_run
        else (buyers[0]["verified_at"] if buyers else "")
    )

    return {
        "source": "database",
        "hs_code": active_hs,
        "period": active_period,
        "sheet_url": ((latest_run.summary_json or {}).get("sheet_url", "") if latest_run else "") or fallback_sheet_url,
        "last_updated": last_upd,
        "active_product": f"HS {active_hs} — {preset['product_name']}",
        "available_products": list_products_summary(db),
        "kpis": {
            "total_import_usd": total_usd,
            "markets_count": len(markets),
            "weighted_india_share_pct": avg_india_share,
            "buyers_count": total_buyers,
            "buyers_returned": len(buyers),
            "verified_sites_count": verified_sites,
            "buyers_with_email": with_email,
            "buyers_with_whatsapp": with_whatsapp,
            "direct_contact_pct": round((with_direct / total_buyers) * 100, 1) if total_buyers else 0.0,
        },
        "markets": markets,
        "buyers": buyers,
        "sources": sources,
        "insights": insights,
        "history": history,
    }


def migrate_legacy_caches_to_db(db: Session, hs_code: str = DEFAULT_HS_CODE) -> dict:
    """Imports existing local JSON caches (comtrade_cache.json & buyers_cache.json) into DB."""
    markets_imported = 0
    buyers_imported = 0

    comtrade_rows = load_comtrade_cache(f"{hs_code}:{DEFAULT_PERIOD}:focus_markets")
    if comtrade_rows:
        df_m = pd.DataFrame(comtrade_rows)
        markets_imported = len(upsert_market_rows(db, hs_code=hs_code, period=DEFAULT_PERIOD, df_markets=df_m))

    buyers_by_country = load_buyers_cache(hs_code)
    records = []
    for rows in buyers_by_country.values():
        if isinstance(rows, list):
            records.extend(rows)
    if records:
        buyers_imported, _ = upsert_buyers_batch(db, records, hs_code=hs_code)

    return {"markets_imported": markets_imported, "buyers_imported": buyers_imported}
