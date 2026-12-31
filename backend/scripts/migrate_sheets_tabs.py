# backend/scripts/migrate_sheets_tabs.py
"""
One-shot migration script converting legacy single-HS Google Sheet tabs into
Option A multi-HS layout:
  - 0_Index (navigation hub with clickable =HYPERLINK("#gid=...", ...) jump links)
  - {hs}_{short}_Markets
  - {hs}_{short}_Buyers
  - {hs}_{short}_Insights
  - {hs}_{short}_Review   (created ONLY when valid manual-check rows exist)
  - Sources_Methodology   (shared global tab with 'HS Code' column)
  - Run_History           (shared global append-only tab)

Safe by default:
  python scripts/migrate_sheets_tabs.py                     # dry-run preview (no writes)
  python scripts/migrate_sheets_tabs.py --apply             # migrate & keep legacy tabs as backup
  python scripts/migrate_sheets_tabs.py --apply --remove-legacy   # migrate & remove old legacy tabs
"""
import argparse
import os
import re
import sys
from typing import Dict, List, Tuple

import gspread
import pandas as pd

BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

from app.config import DEFAULT_HS_CODE  # noqa: E402
from app.services.sheets import (  # noqa: E402
    BUYER_COL_WIDTHS,
    HISTORY_COL_WIDTHS,
    HISTORY_HEADERS,
    INSIGHTS_COL_WIDTHS,
    MANUAL_COL_WIDTHS,
    MARKET_COL_WIDTHS,
    SHEET_HISTORY,
    SHEET_INDEX,
    SHEET_SOURCES,
    SOURCES_COL_WIDTHS,
    TAB_BUYERS,
    TAB_HISTORY,
    TAB_INSIGHTS,
    TAB_MANUAL_CHECK,
    TAB_MARKETS,
    TAB_SOURCES,
    _classify_manual_issue,
    _preserve_sheet_cell,
    _write_tab_values,
    apply_google_sheets_formatting,
    get_gspread_client,
    get_hs_tab_color,
    get_hs_tab_names,
    invalidate_snapshot_cache,
    is_sheets_configured,
    open_spreadsheet,
    rebuild_index_tab,
    upsert_sources_df,
)
from app.utils import (  # noqa: E402
    domain_label,
    parse_hyperlink_formula,
    strip_leading_sheet_quote,
)

LEGACY_TABS = [
    TAB_MARKETS,
    TAB_BUYERS,
    TAB_SOURCES,
    TAB_INSIGHTS,
    TAB_HISTORY,
    TAB_MANUAL_CHECK,
]


def _read_formula_tab(sh: gspread.Spreadsheet, existing_titles: set, name: str) -> Tuple[List[str], List[dict]]:
    if name not in existing_titles:
        return [], []
    vals = sh.worksheet(name).get_values("A1:P1050", value_render_option="FORMULA")
    if not vals or len(vals) < 1 or not vals[0]:
        return [], []
    headers = [str(h).replace("\ufeff", "").strip() for h in vals[0]]
    rows: List[dict] = []
    for raw in vals[1:]:
        if not any(str(c).strip() for c in raw):
            continue
        rows.append({headers[i]: (raw[i] if i < len(raw) else "") for i in range(len(headers)) if headers[i]})
    return [h for h in headers if h], rows


def _normalize_market_headers(headers: List[str], rows: List[dict]) -> Tuple[List[str], List[List]]:
    rename_map = {
        "2024 Total Import Value (USD)": "Total Import Value (USD)",
        "Top 3 Supplying Countries (UN Comtrade 2024)": "Top 3 Supplying Countries",
    }
    norm_headers = [rename_map.get(h, h) for h in headers]
    data_rows: List[List] = []
    for r in rows:
        country = strip_leading_sheet_quote(r.get("Country", "")).strip()
        if not country or country.upper().startswith("TOTAL"):
            continue
        row_vals = []
        for old_h, new_h in zip(headers, norm_headers):
            row_vals.append(_preserve_sheet_cell(r.get(old_h, ""), new_h))
        data_rows.append(row_vals)
    return norm_headers, data_rows


def _merge_and_split_buyers(
    ver_headers: List[str],
    ver_rows: List[dict],
    man_headers: List[str],
    man_rows: List[dict],
) -> Tuple[List[str], List[List], List[str], List[List]]:
    source_headers = ver_headers or man_headers
    base_headers = [h for h in source_headers if h != "Issue Reason"]
    if "Company Name" not in base_headers:
        base_headers.insert(0, "Company Name")
    manual_headers = base_headers + ["Issue Reason"]

    def _key(rec: dict) -> str:
        _, site_u = parse_hyperlink_formula(rec.get("Official Website", ""))
        dom = domain_label(site_u).lower().removeprefix("www.") if site_u else ""
        cc = strip_leading_sheet_quote(rec.get("Country", "")).strip().lower()
        name = re.sub(r"[^a-z0-9]+", "", strip_leading_sheet_quote(rec.get("Company Name", "")).lower())
        return f"{dom}|{cc}" if dom else f"n:{name}|{cc}"

    def _merge(prev: dict, inc: dict) -> dict:
        out = dict(prev)
        for k, v in inc.items():
            if str(v or "").strip() or not str(out.get(k, "") or "").strip():
                out[k] = v
        return out

    merged: Dict[str, dict] = {}
    for rec in man_rows:
        k = _key(rec)
        merged[k] = _merge(merged[k], rec) if k in merged else dict(rec)
    for rec in ver_rows:
        k = _key(rec)
        merged[k] = _merge(merged[k], rec) if k in merged else dict(rec)

    clean_out: List[List] = []
    review_out: List[List] = []
    for rec in merged.values():
        em_label, _ = parse_hyperlink_formula(rec.get("Email", ""))
        wa_label, _ = parse_hyperlink_formula(rec.get("WhatsApp", ""))
        reason = _classify_manual_issue({
            "Website Status": rec.get("Website Status", ""),
            "Email": em_label,
            "Phone": rec.get("Phone", ""),
            "WhatsApp": wa_label,
            "Buyer Fit / Notes": rec.get("Buyer Fit / Notes", ""),
        })
        base_row = [_preserve_sheet_cell(rec.get(h, ""), h) for h in base_headers]
        if reason:
            review_out.append(base_row + [reason])
        else:
            clean_out.append(base_row)

    return base_headers, clean_out, manual_headers, review_out


def _write_formula_tab(
    sh: gspread.Spreadsheet,
    tab_name: str,
    headers: List[str],
    data_rows: List[List],
    widths: List[int],
    color_hex: str,
    has_total: bool = False,
):
    try:
        ws = sh.worksheet(tab_name)
        ws.clear()
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=tab_name, rows=max(120, len(data_rows) + 20), cols=max(16, len(headers) + 2))

    rows = [headers] + data_rows
    if has_total and data_rows:
        tot = [""] * len(headers)
        tot[0] = f"TOTAL ({len(data_rows)} Markets)"
        tot[1] = f"=SUM(B2:B{len(data_rows) + 1})"
        tot[2] = "Combined addressable imports across target markets"
        rows.append(tot)

    needed_rows = len(rows) + 10
    if ws.row_count < needed_rows or ws.col_count < len(headers):
        ws.resize(rows=max(ws.row_count, needed_rows), cols=max(ws.col_count, len(headers)))

    chunk_size = 250
    for start in range(0, len(rows), chunk_size):
        ws.update(range_name=f"A{start + 1}", values=rows[start : start + chunk_size], value_input_option="USER_ENTERED")

    dummy_df = pd.DataFrame(data_rows, columns=headers) if data_rows else pd.DataFrame(columns=headers)
    return (ws, dummy_df, widths, color_hex, has_total)


def migrate_sheet(
    hs_code: str = DEFAULT_HS_CODE,
    product_name: str = "",
    sheet_id: str = "",
    apply: bool = False,
    remove_legacy: bool = False,
) -> None:
    if not is_sheets_configured(sheet_id=sheet_id):
        raise RuntimeError("Google Sheets credentials or GOOGLE_SHEET_ID are not configured.")

    gc = get_gspread_client()
    sh = open_spreadsheet(gc, sheet_id=sheet_id)
    worksheets = sh.worksheets()
    existing_titles = {ws.title for ws in worksheets}
    tabs = get_hs_tab_names(hs_code, product_name)
    color_hex = get_hs_tab_color(hs_code)

    print(f"Spreadsheet: {sh.url}")
    print(f"Existing tabs: {sorted(existing_titles)}")
    print(f"Target Option A tabs for HS {hs_code}: {tabs} (color #{color_hex})")
    print(f"Shared tabs: {SHEET_INDEX}, {SHEET_SOURCES}, {SHEET_HISTORY}")

    mkt_hdrs, mkt_rows = _read_formula_tab(sh, existing_titles, TAB_MARKETS)
    ver_hdrs, ver_rows = _read_formula_tab(sh, existing_titles, TAB_BUYERS)
    man_hdrs, man_rows = _read_formula_tab(sh, existing_titles, TAB_MANUAL_CHECK)
    src_hdrs, src_rows = _read_formula_tab(sh, existing_titles, TAB_SOURCES)
    ins_hdrs, ins_rows = _read_formula_tab(sh, existing_titles, TAB_INSIGHTS)
    his_hdrs, his_rows = _read_formula_tab(sh, existing_titles, TAB_HISTORY)

    # Fallback if already partially migrated
    if not src_rows and SHEET_SOURCES in existing_titles:
        src_hdrs, src_rows = _read_formula_tab(sh, existing_titles, SHEET_SOURCES)
    if not his_rows and SHEET_HISTORY in existing_titles:
        his_hdrs, his_rows = _read_formula_tab(sh, existing_titles, SHEET_HISTORY)

    norm_mkt_hdrs, norm_mkt_rows = _normalize_market_headers(mkt_hdrs, mkt_rows)
    base_buy_hdrs, clean_buy_rows, rev_hdrs, rev_rows = _merge_and_split_buyers(
        ver_hdrs, ver_rows, man_hdrs, man_rows
    )

    # Prepare shared Sources_Methodology DF (unwrapping =HYPERLINK so upsert re-writes cleanly)
    raw_src_df = pd.DataFrame(src_rows, columns=src_hdrs) if src_rows else pd.DataFrame()
    if not raw_src_df.empty and "URL" in raw_src_df.columns:
        raw_src_df["URL"] = raw_src_df["URL"].map(
            lambda v: parse_hyperlink_formula(v)[1] or strip_leading_sheet_quote(v)
        )
    merged_src_df = upsert_sources_df(existing_df=None, new_df=raw_src_df, hs_code=hs_code)

    # If shared Sources_Methodology already existed with other HS codes, merge safely
    if SHEET_SOURCES in existing_titles:
        cur_src_hdrs, cur_src_rows = _read_formula_tab(sh, existing_titles, SHEET_SOURCES)
        cur_src_df = pd.DataFrame(cur_src_rows, columns=cur_src_hdrs) if cur_src_rows else pd.DataFrame()
        if not cur_src_df.empty and "URL" in cur_src_df.columns:
            cur_src_df["URL"] = cur_src_df["URL"].map(
                lambda v: parse_hyperlink_formula(v)[1] or strip_leading_sheet_quote(v)
            )
        merged_src_df = upsert_sources_df(existing_df=cur_src_df, new_df=raw_src_df, hs_code=hs_code)

    # Prepare shared Run_History DF
    his_df = pd.DataFrame(his_rows, columns=his_hdrs) if his_rows else pd.DataFrame(columns=HISTORY_HEADERS)
    if not his_df.empty:
        for col in HISTORY_HEADERS:
            if col not in his_df.columns:
                his_df[col] = ""
        his_df = his_df[HISTORY_HEADERS].head(100)

    ins_data_rows = [
        [_preserve_sheet_cell(r.get(h, ""), h) for h in ins_hdrs]
        for r in ins_rows
    ] if ins_hdrs else []

    print("\n--- Migration Preview ---")
    print(f"  {tabs['markets']:<26} <- {len(norm_mkt_rows)} market row(s)")
    print(f"  {tabs['buyers']:<26} <- {len(clean_buy_rows)} verified buyer row(s)")
    if rev_rows:
        print(f"  {tabs['review']:<26} <- {len(rev_rows)} manual-review row(s) (will be created)")
    else:
        print(f"  {tabs['review']:<26} <- 0 manual-review row(s) (skipped — zero empty tabs)")
    print(f"  {tabs['insights']:<26} <- {len(ins_data_rows)} insight row(s)")
    print(f"  {SHEET_SOURCES:<26} <- {len(merged_src_df)} row(s) (upserted by HS Code + Dataset)")
    print(f"  {SHEET_HISTORY:<26} <- {len(his_df)} run history row(s)")
    print(f"  {SHEET_INDEX:<26} <- navigation hub rebuilt with clickable #gid= links")
    legacy_present = [t for t in LEGACY_TABS if t in existing_titles]
    print(f"  Legacy tabs detected: {legacy_present or 'none'}")
    print(f"  Remove legacy tabs: {'YES' if (apply and remove_legacy) else 'NO (kept as backup)'}")

    if not apply:
        print("\nDry run complete. Re-run with --apply to commit changes to Google Sheets.")
        return

    tab_meta = []
    if norm_mkt_rows:
        tab_meta.append(
            _write_formula_tab(sh, tabs["markets"], norm_mkt_hdrs, norm_mkt_rows, MARKET_COL_WIDTHS, color_hex, has_total=True)
        )
    if clean_buy_rows:
        tab_meta.append(
            _write_formula_tab(sh, tabs["buyers"], base_buy_hdrs, clean_buy_rows, BUYER_COL_WIDTHS[: len(base_buy_hdrs)], color_hex)
        )
    if rev_rows:
        tab_meta.append(
            _write_formula_tab(sh, tabs["review"], rev_hdrs, rev_rows, MANUAL_COL_WIDTHS[: len(rev_hdrs)], color_hex)
        )
    if ins_data_rows:
        tab_meta.append(
            _write_formula_tab(sh, tabs["insights"], ins_hdrs, ins_data_rows, INSIGHTS_COL_WIDTHS, color_hex)
        )
    if not merged_src_df.empty:
        m = _write_tab_values(sh, SHEET_SOURCES, merged_src_df, SOURCES_COL_WIDTHS, "475569", False)
        if m:
            tab_meta.append(m)
    if not his_df.empty:
        m = _write_tab_values(sh, SHEET_HISTORY, his_df, HISTORY_COL_WIDTHS, "334155", False)
        if m:
            tab_meta.append(m)

    if tab_meta:
        apply_google_sheets_formatting(sh, [m for m in tab_meta if m and not m[1].empty])

    hist_dicts = [
        {k: strip_leading_sheet_quote(v) for k, v in rec.items()}
        for rec in his_df.to_dict(orient="records")
    ]
    rebuild_index_tab(sh, history_rows=hist_dicts)

    if remove_legacy:
        current_titles = {ws.title for ws in sh.worksheets()}
        for t in LEGACY_TABS:
            if t in current_titles and len(sh.worksheets()) > 1:
                try:
                    sh.del_worksheet(sh.worksheet(t))
                    print(f"  [Deleted legacy tab] {t}")
                except Exception as exc:
                    print(f"  [WARN] Could not delete {t}: {exc}")

    try:
        default_ws = sh.worksheet("Sheet1")
        if len(sh.worksheets()) > 1:
            sh.del_worksheet(default_ws)
    except Exception:
        pass

    invalidate_snapshot_cache()
    print("\nMigration completed cleanly! Open 0_Index in Google Sheets to jump across tabs.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate legacy single-HS Sheet tabs to Option A multi-HS layout.")
    parser.add_argument("--hs-code", default=DEFAULT_HS_CODE, help="HS code for existing legacy data (default: 281511).")
    parser.add_argument("--product-name", default="", help="Optional commodity name override.")
    parser.add_argument("--sheet-id", default="", help="Optional Google Sheet URL/ID override.")
    parser.add_argument("--apply", action="store_true", help="Commit changes to Google Sheets (default is dry-run).")
    parser.add_argument("--remove-legacy", action="store_true", help="Delete legacy 1_..6_ tabs after copying.")
    args = parser.parse_args()
    migrate_sheet(
        hs_code=args.hs_code,
        product_name=args.product_name,
        sheet_id=args.sheet_id,
        apply=args.apply,
        remove_legacy=args.remove_legacy,
    )


if __name__ == "__main__":
    main()
