# backend/app/routers/buyers.py
import asyncio
import html as html_lib
import json
import re
import time
from datetime import datetime, timezone
from typing import List, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import (
    BROWSER_HEADERS,
    ENABLE_PLAYWRIGHT,
    SCRAPER_CONNECT_TIMEOUT,
    SCRAPER_MAX_CONCURRENCY,
    SCRAPER_PER_DOMAIN_LIMIT,
    SCRAPER_READ_TIMEOUT,
    get_hs_preset,
)
from app.db.models import Buyer, BuyerContact
from app.db.repository import (
    _email_role_hint,
    get_buyer_detail,
    get_buyer_stats,
    get_duplicate_groups,
    query_buyers_paginated,
    serialize_buyer,
)
from app.db.session import SessionLocal, get_db
from app.schemas import BuyerLabelRequest
from app.services.async_scraper import (
    DomainRateLimiter,
    ScrapeTelemetry,
    scrape_and_audit_buyer_async,
)
from app.services.outreach.personalization import (
    PLACEHOLDER_EMAILS,
    dedupe_notes,
    enrich_buyer_evidence,
)
from app.services.sheets import (
    is_sheets_configured,
    organize_sheet_buyers_tabs,
    update_buyer_rows_in_sheets,
)
from app.services.smart_extractor import humanize_domain_name, is_noise_domain
from app.utils import is_valid_email, verify_demo_passcode

router = APIRouter(prefix="/api/buyers", tags=["Buyers (DB)"])


class BulkLabelRequest(BaseModel):
    buyer_ids: List[int] = Field(..., min_length=1, max_length=500)
    label: Optional[Literal["qualified", "disqualified", "duplicate"]] = None
    note: str = Field(default="", max_length=400)


class BuyerPatchRequest(BaseModel):
    company_name: Optional[str] = Field(default=None, min_length=1, max_length=260)
    industry_sector: Optional[str] = Field(default=None, max_length=260)
    primary_email: Optional[str] = Field(default=None, max_length=260)
    primary_phone: Optional[str] = Field(default=None, max_length=180)
    primary_whatsapp: Optional[str] = Field(default=None, max_length=120)
    buyer_fit_notes: Optional[str] = Field(default=None, max_length=1200)


class RescrapeIssuesRequest(BaseModel):
    scope: Literal["issues", "unreachable", "bot_protected", "missing_contacts", "selected"] = "issues"
    buyer_ids: Optional[List[int]] = Field(default=None, max_length=500)
    hs_code: str = Field(default="")
    sync_sheets: bool = True
    move_issues_to_tab: bool = True
    allow_playwright: bool = False
    verify_mx: bool = True
    check_robots: bool = True
    max_items: int = Field(default=150, ge=1, le=500)


@router.post("/sheets/organize")
def organize_google_sheet_tabs(
    hs_code: str = Query(default="281511"),
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
):
    """Moves manual-check/issue rows into the HS-scoped Review tab and keeps Buyers clean."""
    verify_demo_passcode(x_demo_passcode)
    if not is_sheets_configured():
        raise HTTPException(status_code=503, detail="Google Sheets credentials are not configured.")
    try:
        return organize_sheet_buyers_tabs(hs_code=hs_code.strip() or "281511")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to organize Google Sheet tabs: {exc}")


@router.get("")
def list_buyers(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=500),
    search: str = Query(default=""),
    country: str = Query(default=""),
    hs_code: str = Query(default=""),
    sector: str = Query(default=""),
    has_email: Optional[bool] = Query(default=None),
    mx_valid: Optional[bool] = Query(default=None),
    verified_only: bool = Query(default=False),
    min_score: Optional[float] = Query(default=None),
    ml_tier: str = Query(default=""),
    human_label: str = Query(default=""),
    outreach_status: str = Query(default=""),
    quick_filter: str = Query(default=""),
    sort_by: str = Query(default="fit_score_rule"),
    sort_dir: str = Query(default="desc"),
    db: Session = Depends(get_db),
):
    """Server-side paginated, searchable, filterable buyer explorer (handles 1,000-100,000+ rows)."""
    return query_buyers_paginated(
        db=db,
        page=page,
        limit=limit,
        search=search,
        country=country,
        hs_code=hs_code,
        sector=sector,
        has_email=has_email,
        mx_valid=mx_valid,
        verified_only=verified_only,
        min_score=min_score,
        ml_tier=ml_tier,
        human_label=human_label,
        outreach_status=outreach_status,
        quick_filter=quick_filter,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )


@router.get("/stats")
def buyers_stats(
    hs_code: str = Query(default=""),
    db: Session = Depends(get_db),
):
    return get_buyer_stats(db, hs_code=hs_code)


@router.get("/duplicates")
def buyer_duplicates(db: Session = Depends(get_db)):
    groups = get_duplicate_groups(db)
    return {"groups": groups, "total_groups": len(groups)}


@router.post("/bulk-label")
def bulk_label_buyers(
    req: BulkLabelRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    buyers = db.scalars(select(Buyer).where(Buyer.id.in_(req.buyer_ids))).all()
    for b in buyers:
        b.human_label = req.label
        if req.note:
            b.human_label_note = req.note.strip()
    db.commit()
    return {"updated": len(buyers), "label": req.label}


@router.get("/{buyer_id}")
def buyer_detail(buyer_id: int, db: Session = Depends(get_db)):
    data = get_buyer_detail(db, buyer_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Buyer {buyer_id} not found.")
    return data


@router.patch("/{buyer_id}")
def patch_buyer(
    buyer_id: int,
    req: BuyerPatchRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    verify_demo_passcode(x_demo_passcode)
    buyer = db.get(Buyer, buyer_id)
    if not buyer:
        raise HTTPException(status_code=404, detail=f"Buyer {buyer_id} not found.")
    updates = req.model_dump(exclude_none=True)
    if "company_name" in updates:
        buyer.company_name = updates["company_name"].strip()
    if "industry_sector" in updates:
        buyer.industry_sector = updates["industry_sector"].strip()
    if "primary_email" in updates:
        buyer.primary_email = updates["primary_email"].strip().lower()
    if "primary_phone" in updates:
        buyer.primary_phone = updates["primary_phone"].strip()
    if "primary_whatsapp" in updates:
        buyer.primary_whatsapp = updates["primary_whatsapp"].strip()
    if "buyer_fit_notes" in updates:
        buyer.buyer_fit_notes = dedupe_notes(updates["buyer_fit_notes"])
    db.commit()
    db.refresh(buyer)
    return serialize_buyer(buyer, include_details=True)


@router.post("/{buyer_id}/enrich")
def enrich_buyer_endpoint(
    buyer_id: int,
    fetch_live: bool = Query(default=True),
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Crawls buyer homepage + product page (with fast fallback) and caches AI personalization brief."""
    verify_demo_passcode(x_demo_passcode)
    buyer = db.get(Buyer, buyer_id)
    if not buyer:
        raise HTTPException(status_code=404, detail=f"Buyer {buyer_id} not found.")
    brief = enrich_buyer_evidence(
        company_name=buyer.company_name,
        country=buyer.country,
        industry_sector=buyer.industry_sector,
        website_url=buyer.website_url,
        verification_source_url=buyer.verification_source_url,
        buyer_fit_notes=buyer.buyer_fit_notes,
        email=buyer.primary_email,
        fetch_live=fetch_live,
    )
    meta = dict(buyer.scrape_meta_json or {}) if isinstance(buyer.scrape_meta_json, dict) else {}
    meta["enrichment"] = brief
    buyer.scrape_meta_json = meta
    db.commit()
    return {"buyer_id": buyer.id, "enrichment": brief}


def _select_rescrape_targets(db: Session, req: RescrapeIssuesRequest) -> List[Buyer]:
    stmt = select(Buyer)
    if req.hs_code:
        stmt = stmt.where(Buyer.hs_code == req.hs_code)
    if req.scope == "selected":
        if not req.buyer_ids:
            return []
        stmt = stmt.where(Buyer.id.in_(req.buyer_ids))
        return list(db.scalars(stmt).all())[: req.max_items]

    rows = list(db.scalars(stmt.order_by(Buyer.id.asc())).all())
    selected: List[Buyer] = []
    for b in rows:
        st = (b.website_status or "").lower()
        has_url = bool((b.website_url or "").strip())
        if req.scope == "issues":
            match = has_url and "verified" not in st
        elif req.scope == "unreachable":
            match = has_url and any(k in st for k in ("unreachable", "timeout", "dns", "ssl", "http 5", "http 404", "http 400", "skipped"))
        elif req.scope == "bot_protected":
            match = has_url and any(k in st for k in ("bot-protected", "403", "406", "429", "401"))
        elif req.scope == "missing_contacts":
            match = has_url and not (b.primary_email or "").strip() and not (b.primary_phone or "").strip()
        else:
            match = False
        if match:
            selected.append(b)
        if len(selected) >= req.max_items:
            break
    return selected


def _apply_rescrape_to_buyer(db: Session, buyer: Buyer, scraped: dict) -> dict:
    """Updates ONLY this buyer row in place, preserving valid contacts if a retry fails."""
    old_status = buyer.website_status or ""
    old_email = buyer.primary_email or ""
    old_phone = buyer.primary_phone or ""

    new_status = str(scraped.get("Website Status") or "").strip()
    new_verified = "verified" in new_status.lower()
    old_verified = "verified" in old_status.lower()

    if new_status and (new_verified or not old_verified):
        buyer.website_status = new_status
        if scraped.get("_http_code") is not None:
            buyer.http_code = int(scraped["_http_code"])
    if scraped.get("Contact Page"):
        buyer.contact_page_url = str(scraped["Contact Page"]).strip()
    if scraped.get("Buyer Fit / Notes") and (new_verified or not old_verified):
        buyer.buyer_fit_notes = dedupe_notes(str(scraped["Buyer Fit / Notes"]))
    if scraped.get("_fit_score") is not None and (new_verified or not old_verified):
        buyer.fit_score_rule = float(scraped["_fit_score"])

    meta = dict(buyer.scrape_meta_json or {}) if isinstance(buyer.scrape_meta_json, dict) else {}
    if isinstance(scraped.get("_scrape_meta"), dict):
        meta.update(scraped["_scrape_meta"])
    meta["last_rescraped_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    buyer.scrape_meta_json = meta

    new_email = str(scraped.get("Email") or "").strip().lower()
    new_phone = str(scraped.get("Phone") or "").strip()
    new_wa = str(scraped.get("WhatsApp") or "").removeprefix("WA · ").strip()
    mx_map = scraped.get("_mx_results") or {}

    if new_email and is_valid_email(new_email):
        if not buyer.primary_email or new_verified:
            buyer.primary_email = new_email
            if new_email in mx_map and mx_map[new_email].get("mx_valid") is not None:
                buyer.primary_email_mx_valid = bool(mx_map[new_email]["mx_valid"])
    if new_phone and (not buyer.primary_phone or new_verified):
        buyer.primary_phone = new_phone
    if new_wa and (not buyer.primary_whatsapp or new_verified):
        buyer.primary_whatsapp = new_wa

    # Merge any newly found BuyerContact rows without dropping existing ones
    existing_keys = {
        (c.contact_type, c.normalized_value)
        for c in db.scalars(select(BuyerContact).where(BuyerContact.buyer_id == buyer.id)).all()
    }
    for em in dict.fromkeys(e.strip().lower() for e in (scraped.get("_all_emails") or []) if is_valid_email(e)):
        if ("email", em) not in existing_keys:
            mx_info = mx_map.get(em, {})
            db.add(
                BuyerContact(
                    buyer_id=buyer.id,
                    contact_type="email",
                    value=em,
                    normalized_value=em,
                    role_hint=_email_role_hint(em),
                    is_primary=(em == buyer.primary_email),
                    mx_valid=mx_info.get("mx_valid"),
                    mx_hosts=",".join(mx_info.get("mx_hosts", []))[:290],
                    is_disposable=bool(mx_info.get("is_disposable", False)),
                    confidence=float(mx_info.get("confidence", 0.7)),
                )
            )
            existing_keys.add(("email", em))
    for ph in dict.fromkeys(p.strip() for p in (scraped.get("_all_phones") or []) if p.strip()):
        digits = re.sub(r"\D", "", ph)
        if len(digits) >= 8 and ("phone", digits) not in existing_keys:
            db.add(
                BuyerContact(
                    buyer_id=buyer.id,
                    contact_type="phone",
                    value=ph,
                    normalized_value=digits,
                    is_primary=(ph == new_phone),
                    confidence=0.75,
                )
            )
            existing_keys.add(("phone", digits))
    if new_wa:
        digits = re.sub(r"\D", "", new_wa)
        if len(digits) >= 8 and ("whatsapp", digits) not in existing_keys:
            db.add(
                BuyerContact(
                    buyer_id=buyer.id,
                    contact_type="whatsapp",
                    value=new_wa,
                    normalized_value=digits,
                    is_primary=True,
                    confidence=0.8,
                )
            )

    buyer.last_verified_at = datetime.now(timezone.utc)
    ts_str = buyer.last_verified_at.strftime("%Y-%m-%d %H:%M UTC")
    return {
        "fixed": (not old_verified) and new_verified,
        "new_email": bool(new_email and new_email != old_email),
        "new_phone": bool(new_phone and new_phone != old_phone),
        "old_status": old_status,
        "new_status": buyer.website_status,
        "email": buyer.primary_email,
        "phone": buyer.primary_phone,
        "sheet_row": {
            "_hs_code": buyer.hs_code,
            "Company Name": buyer.company_name,
            "Country": buyer.country,
            "Industry Sector": buyer.industry_sector,
            "Official Website": buyer.website_url,
            "Website Status": buyer.website_status,
            "Email": buyer.primary_email,
            "Phone": buyer.primary_phone,
            "WhatsApp": buyer.primary_whatsapp,
            "Contact Page": buyer.contact_page_url,
            "Buyer Fit / Notes": buyer.buyer_fit_notes,
            "Verification Source": buyer.verification_source_url,
            "Verified At": ts_str,
        },
    }


@router.post("/rescrape-issues")
async def rescrape_issue_buyers(
    req: RescrapeIssuesRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
):
    """
    Streams NDJSON terminal logs while re-scraping ONLY problematic buyer websites,
    updating matched DB rows in place, and optionally batch-updating ONLY those rows
    in Google Sheets without wiping the sheet.
    """
    verify_demo_passcode(x_demo_passcode)

    async def _stream():
        def _emit(payload: dict) -> str:
            return json.dumps(payload) + "\n"

        t0 = time.perf_counter()
        db = SessionLocal()
        try:
            targets = _select_rescrape_targets(db, req)
            if not targets:
                yield _emit({"type": "log", "level": "info", "line": f"No buyers matched scope='{req.scope}'. Nothing to re-scrape."})
                yield _emit({"type": "done", "summary": {"total": 0, "fixed": 0, "new_emails": 0, "new_phones": 0, "still_failing": 0, "sheets_updated": 0, "elapsed_sec": 0.0}})
                return

            yield _emit({
                "type": "start",
                "total": len(targets),
                "scope": req.scope,
                "sync_sheets": req.sync_sheets,
            })
            yield _emit({
                "type": "log",
                "level": "info",
                "line": f"[Start] Re-scraping {len(targets)} buyer website(s) (scope={req.scope}, mx={req.verify_mx}, sheets={req.sync_sheets})",
            })

            # Prepare lightweight work items detached from session
            work_items = [
                {
                    "_buyer_id": b.id,
                    "_hs_code": b.hs_code,
                    "_old_status": b.website_status or "",
                    "Company Name": b.company_name,
                    "Country": b.country,
                    "Industry Sector": b.industry_sector,
                    "Official Website": b.website_url,
                    "Verification Source": b.verification_source_url,
                    "_extraction_method": "rescrape",
                }
                for b in targets
            ]

            queue: asyncio.Queue = asyncio.Queue()
            fixed_count = 0
            new_email_count = 0
            new_phone_count = 0
            still_fail_count = 0
            sheet_rows_to_sync: List[dict] = []

            telemetry = ScrapeTelemetry()
            limiter = DomainRateLimiter(per_domain=SCRAPER_PER_DOMAIN_LIMIT)
            sem = asyncio.Semaphore(max(1, min(8, SCRAPER_MAX_CONCURRENCY)))
            use_pw = bool(req.allow_playwright and ENABLE_PLAYWRIGHT)
            pw_sem = asyncio.Semaphore(2) if use_pw else None
            limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)

            async def _worker(idx: int, item: dict, h2_c, h1_c, ns_c):
                bid = item["_buyer_id"]
                old_st = item["_old_status"]
                hs_code = item["_hs_code"]
                preset = get_hs_preset(hs_code)
                kws = tuple(preset["product_keywords"])
                async with sem:
                    await queue.put({
                        "type": "log",
                        "level": "dim",
                        "line": f"[{idx}/{len(work_items)}] Checking {item['Company Name']} ({item['Country']}) -> {item['Official Website']}",
                    })
                    try:
                        scraped = await scrape_and_audit_buyer_async(
                            buyer=dict(item),
                            product_keywords=kws,
                            client=h2_c,
                            limiter=limiter,
                            telemetry=telemetry,
                            allow_playwright=use_pw,
                            pw_sem=pw_sem,
                            verify_mx=req.verify_mx,
                            verify_gleif=False,
                            check_robots=req.check_robots,
                            h1_client=h1_c,
                            nossl_client=ns_c,
                        )
                        await queue.put({"type": "_result", "buyer_id": bid, "scraped": scraped, "old_status": old_st})
                    except Exception as exc:
                        await queue.put({"type": "_error", "buyer_id": bid, "name": item["Company Name"], "err": str(exc)[:140]})

            async def _runner():
                async with httpx.AsyncClient(
                    headers=BROWSER_HEADERS, http2=True, verify=True,
                    timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT), limits=limits,
                ) as h2_c, httpx.AsyncClient(
                    headers=BROWSER_HEADERS, http2=False, verify=True, follow_redirects=True,
                    timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT), limits=limits,
                ) as h1_c, httpx.AsyncClient(
                    headers=BROWSER_HEADERS, http2=False, verify=False, follow_redirects=True,
                    timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT), limits=limits,
                ) as ns_c:
                    await asyncio.gather(*(_worker(i + 1, it, h2_c, h1_c, ns_c) for i, it in enumerate(work_items)))
                await queue.put({"type": "_finished"})

            task = asyncio.create_task(_runner())
            done_n = 0
            while True:
                msg = await queue.get()
                mtype = msg.get("type")
                if mtype == "_finished":
                    break
                if mtype == "log":
                    yield _emit(msg)
                elif mtype == "_error":
                    done_n += 1
                    still_fail_count += 1
                    yield _emit({
                        "type": "item",
                        "done": done_n,
                        "total": len(work_items),
                        "level": "error",
                        "line": f"   ✖ {msg['name']}: unexpected error ({msg['err']})",
                    })
                elif mtype == "_result":
                    done_n += 1
                    bid = msg["buyer_id"]
                    scraped = msg["scraped"]
                    buyer_obj = db.get(Buyer, bid)
                    if not buyer_obj:
                        continue
                    outcome = _apply_rescrape_to_buyer(db, buyer_obj, scraped)
                    db.commit()
                    if outcome["fixed"]:
                        fixed_count += 1
                    if outcome["new_email"]:
                        new_email_count += 1
                    if outcome["new_phone"]:
                        new_phone_count += 1
                    if "verified" in (outcome["new_status"] or "").lower():
                        level = "ok"
                        badge = "✓ FIXED" if outcome["fixed"] else "✓ OK"
                    else:
                        still_fail_count += 1
                        level = "warn"
                        badge = "⚠ STILL"
                    if (
                        outcome["fixed"]
                        or outcome["new_email"]
                        or outcome["new_phone"]
                        or (outcome["new_status"] or "") != (outcome["old_status"] or "")
                    ):
                        sheet_rows_to_sync.append(outcome["sheet_row"])
                    reason = (scraped.get("_scrape_meta") or {}).get("reason", "")
                    extras = []
                    if outcome["new_email"]:
                        extras.append(f"+email {outcome['email']}")
                    if outcome["new_phone"]:
                        extras.append("+phone")
                    if reason and reason not in ("ok", "h1_fallback_ok"):
                        extras.append(f"via {reason}")
                    extra_str = f" ({', '.join(extras)})" if extras else ""
                    yield _emit({
                        "type": "item",
                        "done": done_n,
                        "total": len(work_items),
                        "buyer_id": bid,
                        "fixed": outcome["fixed"],
                        "level": level,
                        "line": f"   {badge} {buyer_obj.company_name}: {outcome['old_status'] or '—'} → {outcome['new_status']}{extra_str}",
                    })

            await task

            sheets_result = {"updated_rows": 0, "unmatched": 0, "skipped": ""}
            if req.sync_sheets and is_sheets_configured() and (sheet_rows_to_sync or req.move_issues_to_tab):
                affected_hs = sorted({str(r.get("_hs_code") or req.hs_code or "281511") for r in sheet_rows_to_sync}) or ([req.hs_code] if req.hs_code else ["281511"])
                if sheet_rows_to_sync:
                    yield _emit({
                        "type": "log",
                        "level": "info",
                        "line": f"[Sheets] Updating {len(sheet_rows_to_sync)} changed row(s) in place across {len(affected_hs)} HS tab group(s)...",
                    })
                    try:
                        total_upd = 0
                        total_unm = 0
                        for hs_key in affected_hs:
                            hs_rows = [
                                {k: v for k, v in r.items() if k != "_hs_code"}
                                for r in sheet_rows_to_sync
                                if str(r.get("_hs_code") or req.hs_code or "281511") == hs_key
                            ]
                            res_hs = await asyncio.to_thread(update_buyer_rows_in_sheets, hs_rows, hs_code=hs_key)
                            total_upd += int(res_hs.get("updated_rows", 0))
                            total_unm += int(res_hs.get("unmatched", 0))
                        sheets_result = {"updated_rows": total_upd, "unmatched": total_unm}
                        yield _emit({
                            "type": "log",
                            "level": "ok",
                            "line": f"[Sheets] Updated {total_upd} row(s) in place ({total_unm} unmatched).",
                        })
                    except Exception as exc:
                        sheets_result = {"updated_rows": 0, "unmatched": len(sheet_rows_to_sync), "error": str(exc)[:140]}
                        yield _emit({
                            "type": "log",
                            "level": "error",
                            "line": f"[Sheets] Failed to update sheet rows: {str(exc)[:140]}",
                        })
                if req.move_issues_to_tab:
                    yield _emit({
                        "type": "log",
                        "level": "info",
                        "line": "[Sheets] Sorting clean verified buyers vs manual-check issues into HS-scoped tabs...",
                    })
                    try:
                        for hs_key in affected_hs:
                            org = await asyncio.to_thread(organize_sheet_buyers_tabs, hs_code=hs_key)
                            yield _emit({
                                "type": "log",
                                "level": "ok",
                                "line": (
                                    f"[Sheets] HS {hs_key} sorted: {org.get('verified_count', 0)} verified · "
                                    f"{org.get('manual_count', 0)} review "
                                    f"(moved {org.get('moved_to_manual', 0)}→review, {org.get('moved_to_verified', 0)}→verified)"
                                ),
                            })
                    except Exception as exc:
                        yield _emit({
                            "type": "log",
                            "level": "warn",
                            "line": f"[Sheets] Could not sort tabs: {str(exc)[:140]}",
                        })
            elif req.sync_sheets and not is_sheets_configured():
                yield _emit({
                    "type": "log",
                    "level": "dim",
                    "line": "[Sheets] Not configured — database updated cleanly.",
                })

            elapsed = round(time.perf_counter() - t0, 1)
            summary = {
                "total": len(work_items),
                "fixed": fixed_count,
                "new_emails": new_email_count,
                "new_phones": new_phone_count,
                "still_failing": still_fail_count,
                "sheets_updated": sheets_result.get("updated_rows", 0),
                "elapsed_sec": elapsed,
            }
            yield _emit({
                "type": "log",
                "level": "ok",
                "line": f"[Done] {fixed_count}/{len(work_items)} fixed · +{new_email_count} email(s) · +{new_phone_count} phone(s) · {sheets_result.get('updated_rows', 0)} Sheet row(s) updated in {elapsed}s",
            })
            yield _emit({"type": "done", "summary": summary})
        finally:
            db.close()

    return StreamingResponse(
        _stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/cleanup")
def cleanup_noisy_buyers_endpoint(
    apply: bool = Query(default=False, description="Set true to delete noisy/unconfirmed rows & fix HTML entities."),
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Previews or removes noisy blog/directory/report/gov/edu/placeholder rows, dedupes notes & cleans SEO names."""
    import re

    verify_demo_passcode(x_demo_passcode)
    buyers = db.scalars(select(Buyer)).all()
    to_delete = []
    renamed = 0
    notes_deduped = 0
    contact_fixed = 0
    rename_preview = []

    seo_bad_re = re.compile(
        r"^(?:25\s*kg|50\s*kg|supplier\s+of\s+|suppliers?\s+of\s+|cleaning\s+chemicals?\s*:|"
        r"detergent\s+grade\s+in\s+|soaps?\s*&\s*detergents?\s+raw\s+materials?|"
        r"construction,\s*engineering\s*&\s*supply|"
        r"industrial\s+(?:&\s+specialty\s+)?chemicals?\s*(?:&|supplier|\bin\b)|"
        r"chemicals\s+for\s+water\s+treatment|largest\s+caustic|working\s+at\b|companies\s+for\b)",
        re.I,
    )

    for b in buyers:
        reason = ""
        if b.website_url and is_noise_domain(b.website_url):
            reason = f"noise_domain:{b.canonical_domain}"
        elif not b.website_url and "not found" in (b.website_status or "").lower():
            reason = "unconfirmed_no_url"
        elif (b.primary_email or "").lower() in PLACEHOLDER_EMAILS:
            reason = "placeholder_email"
        elif re.match(r"^\s*(?:403|access\s+denied|forbidden|error\s+403)\b", b.company_name or "", re.I):
            reason = "soft_403_page"

        if reason:
            to_delete.append({"id": b.id, "company_name": b.company_name, "country": b.country, "reason": reason})
            if apply:
                db.delete(b)
            continue

        # Clean HTML entities, trailing dashes, SEO-garbage names
        new_name = html_lib.unescape(b.company_name or "").replace("\xa0", " ").strip()
        new_name = re.sub(r"\s*[-|:]\s*$", "", new_name).strip()
        if seo_bad_re.search(new_name) and b.website_url:
            candidate = humanize_domain_name(b.website_url)
            if candidate and len(candidate) >= 3:
                new_name = candidate
        if " - " in new_name and len(new_name) > 36:
            head, tail = new_name.split(" - ", 1)
            if len(head.strip()) >= 3 and len(tail.strip()) > 12:
                new_name = head.strip()
        if " | " in new_name:
            parts = [p.strip() for p in new_name.split(" | ") if p.strip()]
            if len(parts) == 2 and parts[0].lower() in ("soap", "home", "products"):
                new_name = parts[1]

        if new_name != b.company_name and new_name:
            renamed += 1
            if len(rename_preview) < 25:
                rename_preview.append({"id": b.id, "from": b.company_name, "to": new_name})
            if apply:
                b.company_name = new_name

        # Deduplicate repeated pipe-delimited audit notes
        deduped = dedupe_notes(b.buyer_fit_notes or "")
        if deduped != (b.buyer_fit_notes or ""):
            notes_deduped += 1
            if apply:
                b.buyer_fit_notes = deduped

        if any(bad in (b.contact_page_url or "").lower() for bad in ("non-contact", "product-category", "/cdn-cgi/", "email-protection", "/403")):
            contact_fixed += 1
            if apply:
                b.contact_page_url = ""

    if apply:
        deleted_ids = {d["id"] for d in to_delete}
        if deleted_ids:
            for b in buyers:
                if b.potential_duplicate_of_id in deleted_ids:
                    b.potential_duplicate_of_id = None
        db.commit()

    return {
        "applied": apply,
        "deleted_count": len(to_delete),
        "renamed_count": renamed,
        "notes_deduped_count": notes_deduped,
        "contact_pages_cleaned": contact_fixed,
        "preview": to_delete[:80],
        "rename_preview": rename_preview,
    }


@router.post("/{buyer_id}/label")
def label_buyer(
    buyer_id: int,
    req: BuyerLabelRequest,
    x_demo_passcode: str = Header(default="", alias="X-Demo-Passcode"),
    db: Session = Depends(get_db),
):
    """Human-in-the-loop active-learning label endpoint (feeds Milestone 2 ML retrainer)."""
    verify_demo_passcode(x_demo_passcode)
    buyer = db.get(Buyer, buyer_id)
    if not buyer:
        raise HTTPException(status_code=404, detail=f"Buyer {buyer_id} not found.")
    buyer.human_label = req.label
    buyer.human_label_note = req.note.strip()
    db.commit()
    db.refresh(buyer)
    return serialize_buyer(buyer)
