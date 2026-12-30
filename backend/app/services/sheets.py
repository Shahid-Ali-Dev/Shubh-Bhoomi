# backend/app/services/sheets.py
import json
import os
import threading
import time
from typing import Dict, List, Optional, Tuple

import gspread
import pandas as pd

from app.config import (
    GOOGLE_SERVICE_ACCOUNT_JSON,
    GOOGLE_SHEET_ID,
    SERVICE_ACCOUNT_FILE,
    SNAPSHOT_CACHE_TTL_SEC,
)
from app.utils import (
    clean_and_validate_url,
    domain_label,
    is_valid_email,
    parse_hyperlink_formula,
    parse_top_suppliers_text,
    parse_usd_value,
    sheets_hyperlink,
    sheets_mailto_formula,
    sheets_whatsapp_formula,
    smart_source_label,
    strip_leading_sheet_quote,
    wa_url_from_display,
)

TAB_MARKETS = "1_Target_Markets"
TAB_BUYERS = "2_Verified_Buyers"
TAB_SOURCES = "3_Sources_Methodology"
TAB_INSIGHTS = "4_AI_Insights"
TAB_HISTORY = "5_Run_History"
TAB_MANUAL_CHECK = "6_Manual_Check_Issues"

BUYER_COL_WIDTHS = [215, 105, 210, 175, 165, 215, 165, 155, 115, 245, 215, 150]
MANUAL_COL_WIDTHS = [215, 105, 210, 175, 165, 215, 165, 155, 115, 245, 215, 150, 210]


def _classify_manual_issue(row: dict) -> str:
    """Returns empty string if buyer is clean/verified with contact info, else a clear reason."""
    status = strip_leading_sheet_quote(row.get("Website Status", "")).strip()
    st_low = status.lower()
    email = strip_leading_sheet_quote(row.get("Email", "")).strip()
    phone = strip_leading_sheet_quote(row.get("Phone", "")).strip()
    wa = strip_leading_sheet_quote(row.get("WhatsApp", "")).strip()
    notes = strip_leading_sheet_quote(row.get("Buyer Fit / Notes", "")).strip().lower()

    if "verified" not in st_low:
        return status or "Unverified website"
    if "foreign phone" in notes:
        return "Foreign phone — verify local HQ"
    if not email and not phone and not wa:
        return "Verified site — missing email/phone/WA"
    return ""


def _split_verified_vs_manual(df_buyers: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Splits buyers DataFrame into (clean_verified_df, manual_check_issues_df)."""
    if df_buyers is None or df_buyers.empty:
        return pd.DataFrame(), pd.DataFrame()
    verified_rows = []
    manual_rows = []
    for rec in df_buyers.to_dict(orient="records"):
        reason = _classify_manual_issue(rec)
        if reason:
            row_copy = dict(rec)
            row_copy["Issue Reason"] = reason
            manual_rows.append(row_copy)
        else:
            verified_rows.append(rec)
    df_ver = pd.DataFrame(verified_rows, columns=df_buyers.columns.tolist()) if verified_rows else pd.DataFrame(columns=df_buyers.columns.tolist())
    manual_cols = [c for c in df_buyers.columns.tolist() if c != "Issue Reason"] + ["Issue Reason"]
    df_man = pd.DataFrame(manual_rows, columns=manual_cols) if manual_rows else pd.DataFrame(columns=manual_cols)
    return df_ver, df_man

HISTORY_HEADERS = [
    "Run ID", "Timestamp (UTC)", "Product / HS Code", "Period", "Mode",
    "Target Countries", "Total Import USD", "Buyers Saved",
    "Direct Contact %", "Status", "Runtime (s)",
]

_snapshot_lock = threading.Lock()
_snapshot_cache: Optional[Tuple[float, dict]] = None


def invalidate_snapshot_cache() -> None:
    global _snapshot_cache
    with _snapshot_lock:
        _snapshot_cache = None


def is_sheets_configured() -> bool:
    has_creds = bool(GOOGLE_SERVICE_ACCOUNT_JSON) or os.path.exists(SERVICE_ACCOUNT_FILE)
    return has_creds and bool(GOOGLE_SHEET_ID)


def get_gspread_client() -> gspread.Client:
    if GOOGLE_SERVICE_ACCOUNT_JSON:
        creds = json.loads(GOOGLE_SERVICE_ACCOUNT_JSON)
        pk = creds.get("private_key", "")
        if pk and "\\n" in pk and "\n" not in pk:
            creds["private_key"] = pk.replace("\\n", "\n")
        return gspread.service_account_from_dict(creds)
    if os.path.exists(SERVICE_ACCOUNT_FILE):
        return gspread.service_account(filename=SERVICE_ACCOUNT_FILE)
    raise RuntimeError("No Google Service Account credentials configured.")


def open_spreadsheet(gc: gspread.Client) -> gspread.Spreadsheet:
    if not GOOGLE_SHEET_ID:
        raise ValueError("GOOGLE_SHEET_ID is missing in environment.")
    return (
        gc.open_by_url(GOOGLE_SHEET_ID)
        if GOOGLE_SHEET_ID.startswith("http")
        else gc.open_by_key(GOOGLE_SHEET_ID)
    )


def _rgb(hex_color: str) -> dict:
    h = hex_color.lstrip("#")
    return {
        "red": int(h[0:2], 16) / 255.0,
        "green": int(h[2:4], 16) / 255.0,
        "blue": int(h[4:6], 16) / 255.0,
    }


def _escape_phone_for_sheet(val) -> str:
    """Formats Phone cells as literal text starting with '+...' prefixed by apostrophe so Sheets never parses as formula or drops '+'."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    if isinstance(val, float) and val.is_integer():
        raw = str(int(val))
    else:
        raw = str(val).strip()
    raw = raw.lstrip("'").strip()
    if not raw:
        return ""
    lines = []
    for line in raw.replace("\r\n", "\n").split("\n"):
        p = line.strip()
        if not p:
            continue
        digits_only = "".join(ch for ch in p if ch.isdigit())
        # Restore missing '+' if Google Sheets previously coerced the phone to a plain number
        if not p.startswith("+") and p.replace(" ", "").isdigit() and 9 <= len(digits_only) <= 15:
            p = "+" + p
        lines.append(p)
    joined = "\n".join(lines)
    return "'" + joined if joined else ""


def _preserve_sheet_cell(val, col_name: str):
    """Safely re-writes a cell read via valueRenderOption='FORMULA' without turning phones into formulas."""
    if val is None:
        return ""
    if col_name == "Phone":
        return _escape_phone_for_sheet(val)
    if isinstance(val, (int, float)):
        return val
    s = str(val).strip()
    if not s:
        return ""
    if s.startswith("=HYPERLINK(") or s.startswith("=SUM("):
        # Rebuild =HYPERLINK safely if possible so quotes/newlines never cause #ERROR!
        if s.startswith("=HYPERLINK("):
            lbl, u = parse_hyperlink_formula(s)
            if u:
                if col_name == "Email":
                    return sheets_mailto_formula(lbl.removeprefix("mailto:"))
                if col_name == "WhatsApp":
                    return sheets_whatsapp_formula(lbl.removeprefix("WA · "))
                return sheets_hyperlink(u, lbl)
            return "'" + s.lstrip("=")
        return s
    # Re-apply apostrophe escaping (FORMULA render strips the leading ')
    if s.startswith(("+", "-", "=", "@")):
        return "'" + s
    return s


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
        return sheets_mailto_formula(raw)
    if col_name == "WhatsApp":
        return sheets_whatsapp_formula(raw)
    if col_name == "Phone":
        return _escape_phone_for_sheet(v)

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
        return bool(wa_url_from_display(s))
    return bool(clean_and_validate_url(s))


def apply_google_sheets_formatting(sh: gspread.Spreadsheet, tab_meta: List[Tuple]) -> None:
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
        if df.empty:
            continue
        sid = ws.id
        num_cols = len(df.columns)
        data_rows = len(df)
        total_rows = 1 + data_rows + (1 if has_total_row and data_rows else 0)
        filter_end_row = 1 + data_rows

        for idx in range(existing_cf.get(sid, 0) - 1, -1, -1):
            requests_batch.append({
                "deleteConditionalFormatRule": {"sheetId": sid, "index": idx}
            })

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
                # Column-range styling (1 API request per column instead of 1 per cell!)
                # Prevents Google Sheets API payload/rate limits at 1,000+ rows.
                requests_batch.append({
                    "repeatCell": {
                        "range": {
                            "sheetId": sid,
                            "startRowIndex": 1,
                            "endRowIndex": filter_end_row,
                            "startColumnIndex": c_idx,
                            "endColumnIndex": c_idx + 1,
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "wrapStrategy": "CLIP",
                                "textFormat": {
                                    "foregroundColor": link_blue,
                                    "underline": True,
                                },
                            }
                        },
                        "fields": "userEnteredFormat(wrapStrategy,textFormat(foregroundColor,underline))",
                    }
                })

            if col_name in ("2024 Total Import Value (USD)", "Total Import USD"):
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

    if requests_batch:
        sh.batch_update({"requests": requests_batch})


def _write_tab_values(
    sh: gspread.Spreadsheet,
    tab_name: str,
    df: pd.DataFrame,
    widths: List[int],
    tab_hex: str,
    has_total: bool,
) -> Optional[Tuple]:
    try:
        ws = sh.worksheet(tab_name)
        ws.clear()
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=tab_name, rows=max(120, len(df) + 20), cols=16)

    if df.empty:
        return None

    needed_rows = len(df) + 10
    if ws.row_count < needed_rows:
        ws.resize(rows=needed_rows, cols=max(ws.col_count, len(df.columns) + 2))

    cols = df.columns.tolist()
    rows = [cols]
    for record in df.values.tolist():
        rows.append([_safe_sheets_value(v, col_name) for v, col_name in zip(record, cols)])
    if has_total:
        total_row = [""] * len(cols)
        total_row[0] = f"TOTAL ({len(df)} Markets)"
        total_row[1] = f"=SUM(B2:B{len(df)+1})"
        total_row[2] = "Combined addressable imports across target markets"
        rows.append(total_row)

    # Chunk writes so 1,000+ rows never hit Google Sheets payload limits
    chunk_size = 250
    for start in range(0, len(rows), chunk_size):
        chunk = rows[start : start + chunk_size]
        ws.update(range_name=f"A{start + 1}", values=chunk, value_input_option="USER_ENTERED")
    return (ws, df, widths, tab_hex, has_total)


def update_insights_tab_in_sheets(df_insights: pd.DataFrame) -> str:
    """Writes and formats only the 4_AI_Insights tab in Google Sheets without touching other tabs."""
    gc = get_gspread_client()
    sh = open_spreadsheet(gc)
    meta = _write_tab_values(sh, TAB_INSIGHTS, df_insights, [190, 165, 620], "6D28D9", False)
    if meta:
        apply_google_sheets_formatting(sh, [meta])
    invalidate_snapshot_cache()
    return sh.url


def update_buyer_rows_in_sheets(records: List[dict]) -> dict:
    """
    Updates ONLY matching rows in 2_Verified_Buyers in place via a single batch_update.
    Never clears or wipes the sheet, leaving healthy rows and other tabs untouched.
    Matches by (canonical_domain, country) first, then (normalized_name, country).
    """
    import re

    if not records:
        return {"updated_rows": 0, "unmatched": 0, "sheet_url": ""}
    if not is_sheets_configured():
        return {"updated_rows": 0, "unmatched": len(records), "sheet_url": "", "skipped": "Sheets not configured"}

    gc = get_gspread_client()
    sh = open_spreadsheet(gc)
    existing_titles = {ws.title for ws in sh.worksheets()}
    target_tabs = [t for t in (TAB_BUYERS, TAB_MANUAL_CHECK) if t in existing_titles]
    if not target_tabs:
        return {"updated_rows": 0, "unmatched": len(records), "sheet_url": sh.url, "skipped": "No buyer tabs found"}

    def _norm_name(s: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", (s or "").lower()).strip()

    def _col_letter(n: int) -> str:
        res = ""
        while n > 0:
            n, rem = divmod(n - 1, 26)
            res = chr(65 + rem) + res
        return res

    # Index rows across both 2_Verified_Buyers and 6_Manual_Check_Issues
    matched_ids = set()
    total_matched = 0
    for tab_name in target_tabs:
        ws = sh.worksheet(tab_name)
        vals = ws.get_values("A1:P1050", value_render_option="FORMULA")
        if len(vals) < 2 or not vals[0]:
            continue
        headers = [str(h).strip() for h in vals[0]]
        col_idx = {h: i for i, h in enumerate(headers)}
        end_col = _col_letter(len(headers))
        by_dom_country: Dict[Tuple[str, str], int] = {}
        by_name_country: Dict[Tuple[str, str], int] = {}

        for r_offset, row in enumerate(vals[1:], start=2):
            def _cell(col_name: str, _row=row, _col_idx=col_idx) -> str:
                idx = _col_idx.get(col_name)
                return str(_row[idx]) if (idx is not None and idx < len(_row)) else ""

            name_raw = strip_leading_sheet_quote(_cell("Company Name")).strip()
            country_raw = strip_leading_sheet_quote(_cell("Country")).strip().lower()
            _, site_url = parse_hyperlink_formula(_cell("Official Website"))
            dom = domain_label(site_url).lower().removeprefix("www.") if site_url else ""
            if dom and country_raw:
                by_dom_country[(dom, country_raw)] = r_offset
            if name_raw and country_raw:
                by_name_country[(_norm_name(name_raw), country_raw)] = r_offset

        updates = []
        for idx_r, rec in enumerate(records):
            if idx_r in matched_ids:
                continue
            country_l = str(rec.get("Country") or "").strip().lower()
            dom = domain_label(str(rec.get("Official Website") or "")).lower().removeprefix("www.")
            nn = _norm_name(str(rec.get("Company Name") or ""))
            row_num = by_dom_country.get((dom, country_l)) if dom else None
            if row_num is None and nn:
                row_num = by_name_country.get((nn, country_l))
            if row_num is None:
                continue
            matched_ids.add(idx_r)
            rec_with_reason = dict(rec)
            # Never overwrite an existing non-empty Company Name with blank
            if not str(rec_with_reason.get("Company Name") or "").strip():
                existing_name = strip_leading_sheet_quote(vals[row_num - 1][col_idx["Company Name"]]) if ("Company Name" in col_idx and col_idx["Company Name"] < len(vals[row_num - 1])) else ""
                if existing_name.strip():
                    rec_with_reason["Company Name"] = existing_name.strip()
            if "Issue Reason" in headers and "Issue Reason" not in rec_with_reason:
                rec_with_reason["Issue Reason"] = _classify_manual_issue(rec_with_reason)
            row_values = [_safe_sheets_value(rec_with_reason.get(h, ""), h) for h in headers]
            updates.append({"range": f"A{row_num}:{end_col}{row_num}", "values": [row_values]})
            total_matched += 1

        if updates:
            ws.batch_update(updates, value_input_option="USER_ENTERED")

    if total_matched:
        invalidate_snapshot_cache()

    return {"updated_rows": total_matched, "unmatched": len(records) - len(matched_ids), "sheet_url": sh.url}


def organize_sheet_buyers_tabs() -> dict:
    """
    Moves all manual-check / issue rows out of 2_Verified_Buyers into 6_Manual_Check_Issues
    (and promotes any now-VERIFIED rows with contacts from 6_Manual_Check_Issues back to
    2_Verified_Buyers), preserving clickable =HYPERLINK/mailto/wa.me formulas and leaving
    all other tabs untouched. Zero rows are lost.
    """
    import re

    if not is_sheets_configured():
        return {"skipped": "Google Sheets not configured", "verified_count": 0, "manual_count": 0}

    gc = get_gspread_client()
    sh = open_spreadsheet(gc)
    existing_titles = {ws.title for ws in sh.worksheets()}

    def _read_formula_dicts(title: str) -> Tuple[List[str], List[dict]]:
        if title not in existing_titles:
            return [], []
        ws = sh.worksheet(title)
        vals = ws.get_values("A1:P1050", value_render_option="FORMULA")
        if len(vals) < 2 or not vals[0]:
            return [], []
        # Strip BOM / extra whitespace from headers so "Company Name" always maps cleanly
        hdrs = [str(h).replace("\ufeff", "").strip() for h in vals[0]]
        out = []
        for row in vals[1:]:
            if not any(str(c).strip() for c in row):
                continue
            out.append({hdrs[i]: (row[i] if i < len(row) else "") for i in range(len(hdrs)) if hdrs[i]})
        return [h for h in hdrs if h], out

    ver_headers, old_verified = _read_formula_dicts(TAB_BUYERS)
    man_headers, old_manual = _read_formula_dicts(TAB_MANUAL_CHECK)
    source_headers = ver_headers or man_headers
    if not source_headers:
        return {"verified_count": 0, "manual_count": 0, "moved_to_manual": 0, "moved_to_verified": 0, "sheet_url": sh.url}

    base_headers = [h for h in source_headers if h != "Issue Reason"]
    if "Company Name" not in base_headers:
        base_headers.insert(0, "Company Name")
    manual_headers = base_headers + ["Issue Reason"]

    def _row_key(rec: dict) -> str:
        _, site_u = parse_hyperlink_formula(rec.get("Official Website", ""))
        dom = domain_label(site_u).lower().removeprefix("www.") if site_u else ""
        cc = strip_leading_sheet_quote(rec.get("Country", "")).strip().lower()
        name = re.sub(r"[^a-z0-9]+", "", strip_leading_sheet_quote(rec.get("Company Name", "")).lower())
        return f"{dom}|{cc}" if dom else f"n:{name}|{cc}"

    def _ensure_company_name(rec: dict) -> dict:
        out = dict(rec)
        cur = strip_leading_sheet_quote(out.get("Company Name", "")).strip()
        if not cur:
            from app.services.smart_extractor import humanize_domain_name
            _, site_u = parse_hyperlink_formula(out.get("Official Website", ""))
            if not site_u:
                _, site_u = parse_hyperlink_formula(out.get("Verification Source", ""))
            if site_u:
                out["Company Name"] = humanize_domain_name(site_u) or domain_label(site_u)
        return out

    def _merge_non_empty(prev_rec: dict, new_rec: dict) -> dict:
        merged_rec = dict(prev_rec)
        for k, v in new_rec.items():
            # Never overwrite a populated Company Name or contact with a blank value
            if str(v or "").strip() or not str(merged_rec.get(k, "") or "").strip():
                merged_rec[k] = v
        return _ensure_company_name(merged_rec)

    def _raw_classify(rec: dict) -> str:
        # Unwrap =HYPERLINK formulas for email/wa checks
        em_label, _ = parse_hyperlink_formula(rec.get("Email", ""))
        wa_label, _ = parse_hyperlink_formula(rec.get("WhatsApp", ""))
        return _classify_manual_issue({
            "Website Status": rec.get("Website Status", ""),
            "Email": em_label,
            "Phone": rec.get("Phone", ""),
            "WhatsApp": wa_label,
            "Buyer Fit / Notes": rec.get("Buyer Fit / Notes", ""),
        })

    # Combine without losing any row OR dropping Company Name / populated cells
    merged: Dict[str, Tuple[str, dict]] = {}
    for rec in old_manual:
        k = _row_key(rec)
        prev = merged.get(k)
        merged[k] = ("manual", _merge_non_empty(prev[1], rec) if prev else _ensure_company_name(rec))
    for rec in old_verified:
        k = _row_key(rec)
        prev = merged.get(k)
        merged[k] = ("verified", _merge_non_empty(prev[1], rec) if prev else _ensure_company_name(rec))

    new_verified_rows: List[List] = []
    new_manual_rows: List[List] = []
    moved_to_manual = 0
    moved_to_verified = 0

    for origin, rec in merged.values():
        reason = _raw_classify(rec)
        if reason:
            if origin == "verified":
                moved_to_manual += 1
            row = [_preserve_sheet_cell(rec.get(h, ""), h) for h in base_headers] + [reason]
            new_manual_rows.append(row)
        else:
            if origin == "manual":
                moved_to_verified += 1
            row = [_preserve_sheet_cell(rec.get(h, ""), h) for h in base_headers]
            new_verified_rows.append(row)

    def _write_raw_formula_tab(tab_name: str, headers: List[str], data_rows: List[List], widths: List[int], tab_hex: str):
        try:
            ws = sh.worksheet(tab_name)
            ws.clear()
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(title=tab_name, rows=max(120, len(data_rows) + 20), cols=max(14, len(headers) + 1))
        rows = [headers] + data_rows
        needed = len(rows) + 10
        if ws.row_count < needed or ws.col_count < len(headers):
            ws.resize(rows=max(ws.row_count, needed), cols=max(ws.col_count, len(headers)))
        chunk_size = 250
        for start in range(0, len(rows), chunk_size):
            ws.update(range_name=f"A{start + 1}", values=rows[start : start + chunk_size], value_input_option="USER_ENTERED")
        dummy_df = pd.DataFrame(data_rows, columns=headers) if data_rows else pd.DataFrame(columns=headers)
        return (ws, dummy_df, widths, tab_hex, False)

    metas = [
        _write_raw_formula_tab(TAB_BUYERS, base_headers, new_verified_rows, BUYER_COL_WIDTHS[: len(base_headers)], "0F766E"),
        _write_raw_formula_tab(TAB_MANUAL_CHECK, manual_headers, new_manual_rows, MANUAL_COL_WIDTHS[: len(manual_headers)], "D97706"),
    ]
    apply_google_sheets_formatting(sh, [m for m in metas if m and not m[1].empty])
    invalidate_snapshot_cache()
    return {
        "verified_count": len(new_verified_rows),
        "manual_count": len(new_manual_rows),
        "moved_to_manual": moved_to_manual,
        "moved_to_verified": moved_to_verified,
        "sheet_url": sh.url,
    }


def sync_all_to_sheets(
    df_markets: pd.DataFrame,
    df_buyers: pd.DataFrame,
    df_sources: pd.DataFrame,
    df_insights: Optional[pd.DataFrame] = None,
    history_entry: Optional[dict] = None,
) -> Tuple[str, pd.DataFrame]:
    """Writes all tabs to Google Sheets, appends run history, formats nicely, returns (sheet_url, df_history)."""
    gc = get_gspread_client()
    sh = open_spreadsheet(gc)

    # Read existing history so previous runs are preserved across restarts
    df_history = pd.DataFrame(columns=HISTORY_HEADERS)
    try:
        ws_hist = sh.worksheet(TAB_HISTORY)
        existing_vals = ws_hist.get_all_values()
        if len(existing_vals) > 1 and existing_vals[0]:
            df_history = pd.DataFrame(existing_vals[1:], columns=existing_vals[0])
    except gspread.WorksheetNotFound:
        pass

    if history_entry:
        row_df = pd.DataFrame([[history_entry.get(h, "") for h in HISTORY_HEADERS]], columns=HISTORY_HEADERS)
        df_history = pd.concat([row_df, df_history], ignore_index=True).head(30)

    capped_buyers = df_buyers.head(1000) if len(df_buyers) > 1000 else df_buyers
    df_verified, df_manual = _split_verified_vs_manual(capped_buyers)

    tab_configs = [
        (TAB_MARKETS, df_markets, [130, 185, 310, 260, 320, 165], "1B365D", True),
        (TAB_BUYERS, df_verified, BUYER_COL_WIDTHS, "0F766E", False),
        (TAB_SOURCES, df_sources, [240, 290, 190, 420], "475569", False),
    ]
    if df_insights is not None and not df_insights.empty:
        tab_configs.append((TAB_INSIGHTS, df_insights, [190, 165, 620], "6D28D9", False))
    if not df_history.empty:
        tab_configs.append((TAB_HISTORY, df_history, [120, 155, 220, 75, 130, 210, 145, 105, 120, 95, 95], "B45309", False))
    if not df_manual.empty:
        tab_configs.append((TAB_MANUAL_CHECK, df_manual, MANUAL_COL_WIDTHS, "D97706", False))

    tab_meta = []
    for tab_name, df, widths, tab_hex, has_total in tab_configs:
        meta = _write_tab_values(sh, tab_name, df, widths, tab_hex, has_total)
        if meta:
            tab_meta.append(meta)

    try:
        default_ws = sh.worksheet("Sheet1")
        if len(sh.worksheets()) > 1:
            sh.del_worksheet(default_ws)
    except Exception:
        pass

    if tab_meta:
        apply_google_sheets_formatting(sh, tab_meta)

    invalidate_snapshot_cache()
    return sh.url, df_history


def _rows_to_dicts(values: List[List]) -> List[dict]:
    if not values or len(values) < 2:
        return []
    headers = [str(h).strip() for h in values[0]]
    records = []
    for row in values[1:]:
        if not any(str(c).strip() for c in row):
            continue
        rec = {}
        for i, h in enumerate(headers):
            rec[h] = row[i] if i < len(row) else ""
        records.append(rec)
    return records


def _parse_insights_rows(rows: List[dict]) -> Optional[dict]:
    if not rows:
        return None
    out = {
        "meta": "",
        "executive_summary": "",
        "top_priority_market": "",
        "outreach_priority": [],
        "risks_and_gaps": [],
        "thirty_day_plan": [],
    }
    for r in rows:
        sec = strip_leading_sheet_quote(r.get("Section", "")).strip()
        det = strip_leading_sheet_quote(r.get("Details", "")).strip()
        if not det:
            continue
        if sec == "Meta":
            out["meta"] = det
        elif sec == "Executive Summary":
            out["executive_summary"] = det
        elif sec == "Top Priority Market":
            out["top_priority_market"] = det
        elif sec == "Outreach Sequence":
            out["outreach_priority"].append(det)
        elif sec == "Risks & Gaps":
            out["risks_and_gaps"].append(det)
        elif sec == "30-Day Execution Plan":
            out["thirty_day_plan"].append(det)
    return out


def read_snapshot_from_sheets(force_fresh: bool = False) -> dict:
    """Single batchGet read from Google Sheets — zero LLM, DDGS, or UN Comtrade calls."""
    global _snapshot_cache
    now = time.time()
    if not force_fresh:
        with _snapshot_lock:
            if _snapshot_cache and (now - _snapshot_cache[0]) < SNAPSHOT_CACHE_TTL_SEC:
                return _snapshot_cache[1]

    gc = get_gspread_client()
    sh = open_spreadsheet(gc)
    existing_titles = {ws.title for ws in sh.worksheets()}
    wanted_tabs = [t for t in (TAB_MARKETS, TAB_BUYERS, TAB_SOURCES, TAB_INSIGHTS, TAB_HISTORY) if t in existing_titles]

    if not wanted_tabs:
        return {
            "sheet_url": sh.url,
            "markets": [],
            "buyers": [],
            "sources": [],
            "insights": None,
            "history": [],
            "kpis": {},
        }

    resp = sh.values_batch_get(
        ranges=[f"'{t}'!A1:P1050" for t in wanted_tabs],
        params={"valueRenderOption": "FORMULA"},
    )
    by_tab: Dict[str, List[List]] = {}
    for title, vr in zip(wanted_tabs, resp.get("valueRanges", [])):
        by_tab[title] = vr.get("values", [])

    # Parse 1_Target_Markets (skip TOTAL summary row)
    markets = []
    for r in _rows_to_dicts(by_tab.get(TAB_MARKETS, [])):
        country = strip_leading_sheet_quote(r.get("Country", "")).strip()
        if not country or country.upper().startswith("TOTAL"):
            continue
        api_label, api_url = parse_hyperlink_formula(r.get("Primary API Endpoint", ""))
        sup_text = strip_leading_sheet_quote(r.get("Top 3 Supplying Countries (UN Comtrade 2024)", ""))
        suppliers = parse_top_suppliers_text(sup_text)
        india_share = next((s["share_pct"] for s in suppliers if s["name"].lower() == "india"), 0.0)
        markets.append({
            "country": country,
            "import_value_usd": round(parse_usd_value(r.get("2024 Total Import Value (USD)", 0)) or 0),
            "top_suppliers_text": sup_text,
            "top_suppliers": suppliers,
            "india_share_pct": india_share,
            "end_use": strip_leading_sheet_quote(r.get("Key End-Use Industries", "")),
            "market_fit": strip_leading_sheet_quote(r.get("Why Strong Market for Shubh Bhoomi", "")),
            "api_endpoint_url": api_url,
            "api_endpoint_label": api_label or "UN Comtrade JSON",
        })

    # Parse 2_Verified_Buyers (preserve clickable URLs from =HYPERLINK formulas)
    buyers = []
    for r in _rows_to_dicts(by_tab.get(TAB_BUYERS, [])):
        company = strip_leading_sheet_quote(r.get("Company Name", "")).strip()
        if not company:
            continue
        site_label, site_url = parse_hyperlink_formula(r.get("Official Website", ""))
        email_label, email_href = parse_hyperlink_formula(r.get("Email", ""))
        wa_label, wa_url = parse_hyperlink_formula(r.get("WhatsApp", ""))
        cp_label, cp_url = parse_hyperlink_formula(r.get("Contact Page", ""))
        src_label, src_url = parse_hyperlink_formula(r.get("Verification Source", ""))
        buyers.append({
            "company_name": company,
            "country": strip_leading_sheet_quote(r.get("Country", "")),
            "industry_sector": strip_leading_sheet_quote(r.get("Industry Sector", "")),
            "website_label": site_label,
            "website_url": site_url,
            "website_status": strip_leading_sheet_quote(r.get("Website Status", "")),
            "email": email_label.removeprefix("mailto:"),
            "email_href": email_href or (f"mailto:{email_label}" if is_valid_email(email_label) else ""),
            "phone": strip_leading_sheet_quote(r.get("Phone", "")),
            "whatsapp_label": wa_label,
            "whatsapp_url": wa_url,
            "contact_page_label": cp_label,
            "contact_page_url": cp_url,
            "buyer_fit_notes": strip_leading_sheet_quote(r.get("Buyer Fit / Notes", "")),
            "verification_source_label": src_label,
            "verification_source_url": src_url,
            "verified_at": strip_leading_sheet_quote(r.get("Verified At", "")),
        })

    # Parse 3_Sources_Methodology
    sources = []
    for r in _rows_to_dicts(by_tab.get(TAB_SOURCES, [])):
        label, url = parse_hyperlink_formula(r.get("URL", ""))
        sources.append({
            "dataset": strip_leading_sheet_quote(r.get("Dataset", "")),
            "source": strip_leading_sheet_quote(r.get("Source", "")),
            "url_label": label,
            "url": url,
            "notes": strip_leading_sheet_quote(r.get("Notes", "")),
        })

    insights = _parse_insights_rows(_rows_to_dicts(by_tab.get(TAB_INSIGHTS, [])))
    history = [
        {k: strip_leading_sheet_quote(v) for k, v in rec.items()}
        for rec in _rows_to_dicts(by_tab.get(TAB_HISTORY, []))
    ]

    total_usd = sum(m["import_value_usd"] for m in markets)
    total_buyers = len(buyers)
    verified_sites = sum(1 for b in buyers if "VERIFIED" in b["website_status"])
    with_email = sum(1 for b in buyers if b["email"])
    with_whatsapp = sum(1 for b in buyers if b["whatsapp_url"])
    with_direct = sum(1 for b in buyers if b["email"] or b["phone"] or b["whatsapp_url"])
    avg_india_share = round(
        sum(m["india_share_pct"] * m["import_value_usd"] for m in markets) / total_usd, 1
    ) if total_usd > 0 else 0.0
    last_updated = history[0].get("Timestamp (UTC)") if history else (buyers[0]["verified_at"] if buyers else "")

    payload = {
        "sheet_url": sh.url,
        "last_updated": last_updated,
        "active_product": history[0].get("Product / HS Code", "HS 281511 — Solid Caustic Soda Flakes") if history else "HS 281511 — Solid Caustic Soda Flakes",
        "kpis": {
            "total_import_usd": total_usd,
            "markets_count": len(markets),
            "weighted_india_share_pct": avg_india_share,
            "buyers_count": total_buyers,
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

    with _snapshot_lock:
        _snapshot_cache = (time.time(), payload)
    return payload