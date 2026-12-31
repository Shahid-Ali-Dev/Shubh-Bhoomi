# backend/app/services/sheets.py
import hashlib
import json
import os
import re
import threading
import time
from typing import Dict, List, Optional, Tuple

import gspread
import pandas as pd

from app.config import (
    DEFAULT_HS_CODE,
    GOOGLE_SERVICE_ACCOUNT_JSON,
    GOOGLE_SHEET_ID,
    HS_PRESETS,
    SERVICE_ACCOUNT_FILE,
    SNAPSHOT_CACHE_TTL_SEC,
)
from app.utils import (
    clean_and_validate_url,
    domain_label,
    extract_sheet_id,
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

# Shared global tabs (Option A multi-HS master workbook)
SHEET_INDEX = "0_Index"
SHEET_SOURCES = "Sources_Methodology"
SHEET_HISTORY = "Run_History"

# Legacy v1 single-HS tab names (kept for backward-compatible reads & migration)
TAB_MARKETS = "1_Target_Markets"
TAB_BUYERS = "2_Verified_Buyers"
TAB_SOURCES = "3_Sources_Methodology"
TAB_INSIGHTS = "4_AI_Insights"
TAB_HISTORY = "5_Run_History"
TAB_MANUAL_CHECK = "6_Manual_Check_Issues"

INDEX_COL_WIDTHS = [90, 210, 85, 115, 110, 100, 155, 140, 140, 140, 140]
MARKET_COL_WIDTHS = [130, 185, 310, 260, 320, 165]
BUYER_COL_WIDTHS = [215, 105, 210, 175, 165, 215, 165, 155, 115, 245, 215, 150]
MANUAL_COL_WIDTHS = [215, 105, 210, 175, 165, 215, 165, 155, 115, 245, 215, 150, 210]
SOURCES_COL_WIDTHS = [95, 240, 290, 190, 420]
INSIGHTS_COL_WIDTHS = [190, 165, 620]
HISTORY_COL_WIDTHS = [120, 155, 220, 75, 130, 210, 145, 105, 120, 95, 95]

SOURCES_HEADERS = ["HS Code", "Dataset", "Source", "URL", "Notes"]
INDEX_HEADERS = [
    "HS Code",
    "Product",
    "Markets",
    "Verified Buyers",
    "Manual Review",
    "Latest Period",
    "Total Import USD",
    "Markets Tab",
    "Buyers Tab",
    "Review Tab",
    "Insights Tab",
]

HISTORY_HEADERS = [
    "Run ID", "Timestamp (UTC)", "Product / HS Code", "Period", "Mode",
    "Target Countries", "Total Import USD", "Buyers Saved",
    "Direct Contact %", "Status", "Runtime (s)",
]

_HS_SHORT_LABELS: Dict[str, str] = {
    "281511": "Caustic",
    "2840": "Borax",
    "130120": "Gum",
}

_HS_TAB_COLORS: Dict[str, str] = {
    "281511": "0F766E",  # Teal
    "2840": "D97706",    # Amber
    "130120": "7C3AED",  # Violet
}

_FALLBACK_TAB_PALETTE = [
    "0369A1",  # Sky
    "BE123C",  # Rose
    "15803D",  # Green
    "4338CA",  # Indigo
    "C2410C",  # Orange
    "0E7490",  # Cyan
    "A21CAF",  # Fuchsia
]

_HS_TAB_RE = re.compile(r"^(\d{4,6})_([A-Za-z0-9]+)_(Markets|Buyers|Insights|Review)$")
_INVALID_SHEET_CHARS_RE = re.compile(r"[:\\/\?\*\[\]]+")

_snapshot_lock = threading.Lock()
_snapshot_cache: Dict[Tuple[str, str], Tuple[float, dict]] = {}


def invalidate_snapshot_cache() -> None:
    with _snapshot_lock:
        _snapshot_cache.clear()


def get_hs_short_label(hs_code: str, product_name: str = "") -> str:
    """Produces a compact, Excel/Sheets-safe short label (<=10 alphanumeric chars) for an HS tab prefix."""
    code = str(hs_code or "").strip()
    if code in _HS_SHORT_LABELS:
        return _HS_SHORT_LABELS[code]
    candidate = product_name or HS_PRESETS.get(code, {}).get("label", "")
    cleaned = _INVALID_SHEET_CHARS_RE.sub(" ", candidate or "")
    words = [re.sub(r"[^A-Za-z0-9]", "", w) for w in cleaned.split()]
    words = [w for w in words if w]
    if not words:
        return "Prod"
    first = words[0][:10]
    if len(first) <= 4 and len(words) > 1:
        combined = (first + words[1])[:10]
        return combined.capitalize() if combined.islower() else combined
    return first.capitalize() if first.islower() else first


def get_hs_tab_names(hs_code: str, product_name: str = "") -> Dict[str, str]:
    """Returns Option A tab names for a commodity, guaranteed <=31 chars and Sheets-safe."""
    code = re.sub(r"[^0-9]", "", str(hs_code or DEFAULT_HS_CODE)) or DEFAULT_HS_CODE
    short = get_hs_short_label(code, product_name)
    # Longest suffix is "_Insights" (9 chars) -> max prefix length before suffix is 22 chars
    max_short = max(2, 31 - len(code) - 1 - len("_Insights"))
    safe_short = _INVALID_SHEET_CHARS_RE.sub("", short)[:max_short] or "Prod"
    prefix = f"{code}_{safe_short}"
    return {
        "markets": f"{prefix}_Markets"[:31],
        "buyers": f"{prefix}_Buyers"[:31],
        "insights": f"{prefix}_Insights"[:31],
        "review": f"{prefix}_Review"[:31],
    }


def get_hs_tab_color(hs_code: str) -> str:
    """Deterministic hex tab color per HS code so all tabs for a chemical visually match."""
    code = str(hs_code or "").strip()
    if code in _HS_TAB_COLORS:
        return _HS_TAB_COLORS[code]
    digest = int(hashlib.sha256(code.encode("utf-8")).hexdigest()[:8], 16)
    return _FALLBACK_TAB_PALETTE[digest % len(_FALLBACK_TAB_PALETTE)]


def discover_hs_tab_groups(worksheets: List[gspread.Worksheet]) -> Dict[str, dict]:
    """Scans worksheets for Option A per-HS tabs ({hs}_{short}_{Markets|Buyers|Insights|Review})."""
    groups: Dict[str, dict] = {}
    for ws in worksheets:
        m = _HS_TAB_RE.match(ws.title)
        if not m:
            continue
        code, short, kind = m.group(1), m.group(2), m.group(3).lower()
        grp = groups.setdefault(
            code,
            {
                "hs_code": code,
                "short": short,
                "markets": "",
                "buyers": "",
                "insights": "",
                "review": "",
                "gids": {},
            },
        )
        grp[kind] = ws.title
        grp["gids"][kind] = ws.id
    return groups


def _find_group_for_hs(groups: Dict[str, dict], hs_code: str, product_name: str = "") -> Dict[str, str]:
    """Returns existing tab names for hs_code if found on sheet, else generates canonical Option A names."""
    code = str(hs_code or DEFAULT_HS_CODE).strip()
    if code in groups:
        grp = groups[code]
        defaults = get_hs_tab_names(code, product_name or grp["short"])
        return {
            "markets": grp["markets"] or defaults["markets"],
            "buyers": grp["buyers"] or defaults["buyers"],
            "insights": grp["insights"] or defaults["insights"],
            "review": grp["review"] or defaults["review"],
        }
    return get_hs_tab_names(code, product_name)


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
    cols = df_buyers.columns.tolist()
    df_ver = pd.DataFrame(verified_rows, columns=cols) if verified_rows else pd.DataFrame(columns=cols)
    manual_cols = [c for c in cols if c != "Issue Reason"] + ["Issue Reason"]
    df_man = pd.DataFrame(manual_rows, columns=manual_cols) if manual_rows else pd.DataFrame(columns=manual_cols)
    return df_ver, df_man


def upsert_sources_df(
    existing_df: Optional[pd.DataFrame],
    new_df: Optional[pd.DataFrame],
    hs_code: str,
    legacy_default_hs: str = DEFAULT_HS_CODE,
) -> pd.DataFrame:
    """Upserts shared Sources_Methodology rows keyed by (HS Code, Dataset) without wiping other HS codes."""
    code = str(hs_code or DEFAULT_HS_CODE).strip()

    def _normalize(df: Optional[pd.DataFrame], default_hs: str) -> pd.DataFrame:
        if df is None or df.empty:
            return pd.DataFrame(columns=SOURCES_HEADERS)
        out = df.copy()
        if "HS Code" not in out.columns:
            out.insert(0, "HS Code", default_hs)
        else:
            out["HS Code"] = out["HS Code"].fillna("").astype(str).map(lambda v: strip_leading_sheet_quote(v).strip() or default_hs)
        for col in SOURCES_HEADERS:
            if col not in out.columns:
                out[col] = ""
        return out[SOURCES_HEADERS].copy()

    cur = _normalize(existing_df, legacy_default_hs)
    inc = _normalize(new_df, code)
    if inc.empty:
        return cur

    # Replace matching (HS Code, Dataset) entries cleanly; preserve all other HS codes
    inc_keys = {
        (strip_leading_sheet_quote(r["HS Code"]).strip(), strip_leading_sheet_quote(r["Dataset"]).strip().lower())
        for _, r in inc.iterrows()
    }
    if not cur.empty:
        keep_mask = [
            (strip_leading_sheet_quote(r["HS Code"]).strip(), strip_leading_sheet_quote(r["Dataset"]).strip().lower()) not in inc_keys
            for _, r in cur.iterrows()
        ]
        cur = cur.loc[keep_mask]
    combined = pd.concat([cur, inc], ignore_index=True)
    return combined[SOURCES_HEADERS]


def build_index_rows(
    summaries: List[dict],
) -> List[dict]:
    """Pure builder for 0_Index summary rows with clickable internal #gid= jump hyperlinks."""
    rows: List[dict] = []
    for s in sorted(summaries, key=lambda x: str(x.get("hs_code", ""))):
        gids = s.get("gids") or {}

        def _jump(kind: str, label: str) -> str:
            gid = gids.get(kind)
            if gid is None or gid == "":
                return ""
            return f'=HYPERLINK("#gid={gid}", "{label}")'

        rows.append({
            "HS Code": str(s.get("hs_code", "")),
            "Product": str(s.get("product", "")),
            "Markets": int(s.get("markets_count", 0)),
            "Verified Buyers": int(s.get("buyers_count", 0)),
            "Manual Review": int(s.get("review_count", 0)),
            "Latest Period": str(s.get("period", "")),
            "Total Import USD": round(float(s.get("total_import_usd", 0) or 0)),
            "Markets Tab": _jump("markets", "Open Markets →"),
            "Buyers Tab": _jump("buyers", "Open Buyers →"),
            "Review Tab": _jump("review", "Open Review →") if int(s.get("review_count", 0)) > 0 else "—",
            "Insights Tab": _jump("insights", "Open Insights →"),
        })
    return rows


def is_sheets_configured(sheet_id: str = "") -> bool:
    has_creds = bool(GOOGLE_SERVICE_ACCOUNT_JSON) or os.path.exists(SERVICE_ACCOUNT_FILE)
    eff_id = extract_sheet_id(sheet_id or GOOGLE_SHEET_ID)
    return has_creds and bool(eff_id)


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


def open_spreadsheet(gc: gspread.Client, sheet_id: str = "") -> gspread.Spreadsheet:
    target = (sheet_id or GOOGLE_SHEET_ID or "").strip()
    if not target:
        raise ValueError("GOOGLE_SHEET_ID is missing in environment.")
    if target.startswith("http"):
        return gc.open_by_url(target)
    return gc.open_by_key(extract_sheet_id(target))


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
        if s.startswith("=HYPERLINK("):
            lbl, u = parse_hyperlink_formula(s)
            if u:
                if col_name == "Email":
                    return sheets_mailto_formula(lbl.removeprefix("mailto:"))
                if col_name == "WhatsApp":
                    return sheets_whatsapp_formula(lbl.removeprefix("WA · "))
                return sheets_hyperlink(u, lbl)
            if s.upper().startswith('=HYPERLINK("#GID='):
                return s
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

    if col_name in ("Markets Tab", "Buyers Tab", "Review Tab", "Insights Tab"):
        return raw if raw.startswith('=HYPERLINK("#gid=') else raw
    if col_name in url_labels:
        clean_u = clean_and_validate_url(raw)
        return sheets_hyperlink(clean_u, url_labels[col_name](clean_u)) if clean_u else ""
    if col_name == "Email":
        return sheets_mailto_formula(raw)
    if col_name == "WhatsApp":
        return sheets_whatsapp_formula(raw)
    if col_name == "Phone":
        return _escape_phone_for_sheet(v)
    if col_name == "HS Code":
        return f"'{raw.lstrip(chr(39))}" if raw else ""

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
        "Markets Tab", "Buyers Tab", "Review Tab", "Insights Tab",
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

        header_bg = _rgb(tab_hex) if ws.title == SHEET_INDEX else navy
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
                        "backgroundColor": header_bg,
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

            if "import value" in col_name.lower() or col_name == "Total Import USD":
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

            if col_name in ("Markets", "Verified Buyers", "Manual Review") and data_rows:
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
                                "numberFormat": {"type": "NUMBER", "pattern": "#,##0"},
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


def _reorder_worksheets(sh: gspread.Spreadsheet) -> None:
    """Keeps 0_Index first, grouped HS tabs sorted cleanly in middle, and shared tabs at the end."""
    worksheets = sh.worksheets()
    groups = discover_hs_tab_groups(worksheets)
    ordered_titles: List[str] = []
    title_to_ws = {ws.title: ws for ws in worksheets}

    if SHEET_INDEX in title_to_ws:
        ordered_titles.append(SHEET_INDEX)
    for code in sorted(groups.keys()):
        grp = groups[code]
        for k in ("markets", "buyers", "review", "insights"):
            t = grp.get(k)
            if t and t in title_to_ws:
                ordered_titles.append(t)
    for shared in (SHEET_SOURCES, SHEET_HISTORY):
        if shared in title_to_ws:
            ordered_titles.append(shared)
    # Keep any legacy / extra tabs after shared tabs without deleting them
    for ws in worksheets:
        if ws.title not in ordered_titles:
            ordered_titles.append(ws.title)

    reqs = [
        {
            "updateSheetProperties": {
                "properties": {"sheetId": title_to_ws[t].id, "index": idx},
                "fields": "index",
            }
        }
        for idx, t in enumerate(ordered_titles)
    ]
    if reqs:
        sh.batch_update({"requests": reqs})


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
        ws = sh.add_worksheet(title=tab_name, rows=max(120, len(df) + 20), cols=max(16, len(df.columns) + 2))

    if df.empty:
        return None

    needed_rows = len(df) + 10
    if ws.row_count < needed_rows or ws.col_count < len(df.columns):
        ws.resize(rows=max(ws.row_count, needed_rows), cols=max(ws.col_count, len(df.columns) + 2))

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


def _extract_period_from_history(history_rows: List[dict], hs_code: str) -> str:
    for h in history_rows:
        prod = strip_leading_sheet_quote(h.get("Product / HS Code", ""))
        if f"HS {hs_code}" in prod:
            per = strip_leading_sheet_quote(h.get("Period", "")).strip()
            if per:
                return per
    return ""


def rebuild_index_tab(sh: gspread.Spreadsheet, history_rows: Optional[List[dict]] = None) -> Optional[Tuple]:
    """Rebuilds 0_Index navbar tab with live counts and clickable #gid= jump links for every HS group."""
    worksheets = sh.worksheets()
    groups = discover_hs_tab_groups(worksheets)
    if not groups:
        return None

    if history_rows is None:
        ws_map = {ws.title: ws for ws in worksheets}
        hist_title = SHEET_HISTORY if SHEET_HISTORY in ws_map else (TAB_HISTORY if TAB_HISTORY in ws_map else "")
        history_rows = []
        if hist_title:
            try:
                vals = ws_map[hist_title].get_all_values()
                history_rows = _rows_to_dicts(vals)
            except Exception:
                history_rows = []

    ranges: List[str] = []
    meta_map: List[Tuple[str, str]] = []
    for code in sorted(groups.keys()):
        grp = groups[code]
        for kind in ("markets", "buyers", "review"):
            if grp.get(kind):
                ranges.append(f"'{grp[kind]}'!A1:B1050")
                meta_map.append((code, kind))

    fetched_map: Dict[Tuple[str, str], List[List]] = {}
    if ranges:
        resp = sh.values_batch_get(ranges=ranges, params={"valueRenderOption": "UNFORMATTED_VALUE"})
        for key, vr in zip(meta_map, resp.get("valueRanges", [])):
            fetched_map[key] = vr.get("values", [])

    summaries: List[dict] = []
    for code in sorted(groups.keys()):
        grp = groups[code]
        mkt_vals = fetched_map.get((code, "markets"), [])
        buy_vals = fetched_map.get((code, "buyers"), [])
        rev_vals = fetched_map.get((code, "review"), [])

        mkt_count = 0
        total_usd = 0.0
        for row in mkt_vals[1:]:
            country = str(row[0] if row else "").strip()
            if not country or country.upper().startswith("TOTAL"):
                continue
            mkt_count += 1
            if len(row) > 1:
                total_usd += parse_usd_value(row[1]) or 0.0

        buyers_count = sum(1 for row in buy_vals[1:] if row and str(row[0]).strip())
        review_count = sum(1 for row in rev_vals[1:] if row and str(row[0]).strip())
        preset_name = HS_PRESETS.get(code, {}).get("product_name") or grp["short"]
        period = _extract_period_from_history(history_rows, code)

        summaries.append({
            "hs_code": code,
            "product": preset_name,
            "markets_count": mkt_count,
            "buyers_count": buyers_count,
            "review_count": review_count,
            "period": period,
            "total_import_usd": total_usd,
            "gids": grp["gids"],
        })

    idx_rows = build_index_rows(summaries)
    df_index = pd.DataFrame(idx_rows, columns=INDEX_HEADERS)
    meta = _write_tab_values(sh, SHEET_INDEX, df_index, INDEX_COL_WIDTHS, "0F172A", False)
    if meta:
        apply_google_sheets_formatting(sh, [meta])
    try:
        _reorder_worksheets(sh)
    except Exception:
        pass
    return meta


def _delete_empty_review_tab(sh: gspread.Spreadsheet, tab_name: str) -> None:
    try:
        ws = sh.worksheet(tab_name)
        if len(sh.worksheets()) > 1:
            sh.del_worksheet(ws)
    except gspread.WorksheetNotFound:
        pass
    except Exception:
        pass


def _read_existing_tab_df(sh: gspread.Spreadsheet, candidates: List[str]) -> Tuple[str, pd.DataFrame]:
    existing_titles = {ws.title for ws in sh.worksheets()}
    for name in candidates:
        if name in existing_titles:
            vals = sh.worksheet(name).get_values("A1:P1050", value_render_option="FORMULA")
            if len(vals) > 1 and vals[0]:
                headers = [str(h).strip() for h in vals[0]]
                rows = [
                    [r[i] if i < len(r) else "" for i in range(len(headers))]
                    for r in vals[1:]
                    if any(str(c).strip() for c in r)
                ]
                return name, pd.DataFrame(rows, columns=headers)
    return "", pd.DataFrame()


def update_insights_tab_in_sheets(
    df_insights: pd.DataFrame,
    hs_code: str = DEFAULT_HS_CODE,
    product_name: str = "",
    sheet_id: str = "",
) -> str:
    """Writes and formats only the target HS Insights tab without touching other chemicals."""
    gc = get_gspread_client()
    sh = open_spreadsheet(gc, sheet_id=sheet_id)
    groups = discover_hs_tab_groups(sh.worksheets())
    tabs = _find_group_for_hs(groups, hs_code, product_name)
    color = get_hs_tab_color(hs_code)

    target_tab = tabs["insights"]
    existing_titles = {ws.title for ws in sh.worksheets()}
    if hs_code not in groups and TAB_INSIGHTS in existing_titles and hs_code == DEFAULT_HS_CODE and not groups:
        target_tab = TAB_INSIGHTS

    meta = _write_tab_values(sh, target_tab, df_insights, INSIGHTS_COL_WIDTHS, color, False)
    if meta:
        apply_google_sheets_formatting(sh, [meta])
    if groups or target_tab != TAB_INSIGHTS:
        rebuild_index_tab(sh)
    invalidate_snapshot_cache()
    return sh.url


def update_buyer_rows_in_sheets(
    records: List[dict],
    hs_code: str = DEFAULT_HS_CODE,
    product_name: str = "",
    sheet_id: str = "",
) -> dict:
    """
    Updates ONLY matching rows in the target HS Buyers/Review tabs in place via batch_update.
    Never clears or wipes the sheet or other HS code tabs.
    Matches by (canonical_domain, country) first, then (normalized_name, country).
    """
    if not records:
        return {"updated_rows": 0, "unmatched": 0, "sheet_url": ""}
    if not is_sheets_configured(sheet_id=sheet_id):
        return {"updated_rows": 0, "unmatched": len(records), "sheet_url": "", "skipped": "Sheets not configured"}

    gc = get_gspread_client()
    sh = open_spreadsheet(gc, sheet_id=sheet_id)
    worksheets = sh.worksheets()
    existing_titles = {ws.title for ws in worksheets}
    groups = discover_hs_tab_groups(worksheets)

    if hs_code in groups:
        cand_tabs = [groups[hs_code]["buyers"], groups[hs_code]["review"]]
    elif not groups:
        cand_tabs = [TAB_BUYERS, TAB_MANUAL_CHECK]
    else:
        tabs = _find_group_for_hs(groups, hs_code, product_name)
        cand_tabs = [tabs["buyers"], tabs["review"]]

    target_tabs = [t for t in cand_tabs if t and t in existing_titles]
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
                existing_name = (
                    strip_leading_sheet_quote(vals[row_num - 1][col_idx["Company Name"]])
                    if ("Company Name" in col_idx and col_idx["Company Name"] < len(vals[row_num - 1]))
                    else ""
                )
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


def organize_sheet_buyers_tabs(
    hs_code: str = DEFAULT_HS_CODE,
    product_name: str = "",
    sheet_id: str = "",
) -> dict:
    """
    Moves manual-check / issue rows out of the target HS Buyers tab into its Review tab
    (and promotes now-VERIFIED rows back), preserving clickable =HYPERLINK/mailto/wa.me formulas.
    Only creates the Review tab when at least 1 issue row exists; deletes an empty Review tab.
    """
    if not is_sheets_configured(sheet_id=sheet_id):
        return {"skipped": "Google Sheets not configured", "verified_count": 0, "manual_count": 0}

    gc = get_gspread_client()
    sh = open_spreadsheet(gc, sheet_id=sheet_id)
    worksheets = sh.worksheets()
    existing_titles = {ws.title for ws in worksheets}
    groups = discover_hs_tab_groups(worksheets)

    if hs_code in groups or groups:
        tabs = _find_group_for_hs(groups, hs_code, product_name)
        buyers_tab = tabs["buyers"]
        review_tab = tabs["review"]
        tab_hex = get_hs_tab_color(hs_code)
    else:
        buyers_tab = TAB_BUYERS
        review_tab = TAB_MANUAL_CHECK
        tab_hex = "0F766E"

    def _read_formula_dicts(title: str) -> Tuple[List[str], List[dict]]:
        if not title or title not in existing_titles:
            return [], []
        ws = sh.worksheet(title)
        vals = ws.get_values("A1:P1050", value_render_option="FORMULA")
        if len(vals) < 2 or not vals[0]:
            return [], []
        hdrs = [str(h).replace("\ufeff", "").strip() for h in vals[0]]
        out = []
        for row in vals[1:]:
            if not any(str(c).strip() for c in row):
                continue
            out.append({hdrs[i]: (row[i] if i < len(row) else "") for i in range(len(hdrs)) if hdrs[i]})
        return [h for h in hdrs if h], out

    ver_headers, old_verified = _read_formula_dicts(buyers_tab)
    man_headers, old_manual = _read_formula_dicts(review_tab)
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
            if str(v or "").strip() or not str(merged_rec.get(k, "") or "").strip():
                merged_rec[k] = v
        return _ensure_company_name(merged_rec)

    def _raw_classify(rec: dict) -> str:
        em_label, _ = parse_hyperlink_formula(rec.get("Email", ""))
        wa_label, _ = parse_hyperlink_formula(rec.get("WhatsApp", ""))
        return _classify_manual_issue({
            "Website Status": rec.get("Website Status", ""),
            "Email": em_label,
            "Phone": rec.get("Phone", ""),
            "WhatsApp": wa_label,
            "Buyer Fit / Notes": rec.get("Buyer Fit / Notes", ""),
        })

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
            new_manual_rows.append([_preserve_sheet_cell(rec.get(h, ""), h) for h in base_headers] + [reason])
        else:
            if origin == "manual":
                moved_to_verified += 1
            new_verified_rows.append([_preserve_sheet_cell(rec.get(h, ""), h) for h in base_headers])

    def _write_raw_formula_tab(tab_name: str, headers: List[str], data_rows: List[List], widths: List[int], color_hex: str):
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
        return (ws, dummy_df, widths, color_hex, False)

    metas = [
        _write_raw_formula_tab(buyers_tab, base_headers, new_verified_rows, BUYER_COL_WIDTHS[: len(base_headers)], tab_hex),
    ]
    if new_manual_rows:
        metas.append(
            _write_raw_formula_tab(review_tab, manual_headers, new_manual_rows, MANUAL_COL_WIDTHS[: len(manual_headers)], tab_hex)
        )
    else:
        _delete_empty_review_tab(sh, review_tab)

    apply_google_sheets_formatting(sh, [m for m in metas if m and not m[1].empty])
    if groups or buyers_tab != TAB_BUYERS:
        rebuild_index_tab(sh)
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
    hs_code: str = DEFAULT_HS_CODE,
    product_name: str = "",
    period: str = "2024",
    sheet_id: str = "",
) -> Tuple[str, pd.DataFrame]:
    """
    Option A Multi-HS sync:
      - Writes ONLY {hs}_{short}_Markets, {hs}_{short}_Buyers, {hs}_{short}_Insights
        (plus {hs}_{short}_Review ONLY if valid manual-review rows exist).
      - Never overwrites other chemicals' tabs.
      - Upserts shared Sources_Methodology by (HS Code, Dataset).
      - Appends to shared Run_History (up to 100 runs across all chemicals).
      - Rebuilds 0_Index navbar tab with clickable #gid= links.
    """
    code = str(hs_code or DEFAULT_HS_CODE).strip()
    gc = get_gspread_client()
    sh = open_spreadsheet(gc, sheet_id=sheet_id)
    groups = discover_hs_tab_groups(sh.worksheets())
    tabs = _find_group_for_hs(groups, code, product_name)
    tab_color = get_hs_tab_color(code)

    # Read existing shared Run_History (fallback to legacy 5_Run_History if migrating incrementally)
    _, existing_hist_df = _read_existing_tab_df(sh, [SHEET_HISTORY, TAB_HISTORY])
    if not existing_hist_df.empty:
        for col in HISTORY_HEADERS:
            if col not in existing_hist_df.columns:
                existing_hist_df[col] = ""
        df_history = existing_hist_df[HISTORY_HEADERS].copy()
    else:
        df_history = pd.DataFrame(columns=HISTORY_HEADERS)

    if history_entry:
        row_df = pd.DataFrame([[history_entry.get(h, "") for h in HISTORY_HEADERS]], columns=HISTORY_HEADERS)
        df_history = pd.concat([row_df, df_history], ignore_index=True).head(100)

    # Read existing shared Sources_Methodology and upsert only this HS code's rows
    src_tab_found, existing_sources_df = _read_existing_tab_df(sh, [SHEET_SOURCES, TAB_SOURCES])
    if not existing_sources_df.empty and "URL" in existing_sources_df.columns:
        # Unwrap =HYPERLINK formulas back to raw URLs before upsert re-writes them cleanly
        existing_sources_df = existing_sources_df.copy()
        existing_sources_df["URL"] = existing_sources_df["URL"].map(
            lambda v: parse_hyperlink_formula(v)[1] or strip_leading_sheet_quote(v)
        )
    merged_sources_df = upsert_sources_df(
        existing_df=existing_sources_df if src_tab_found else None,
        new_df=df_sources,
        hs_code=code,
    )

    capped_buyers = df_buyers.head(1000) if len(df_buyers) > 1000 else df_buyers
    df_verified, df_manual = _split_verified_vs_manual(capped_buyers)

    tab_configs = [
        (tabs["markets"], df_markets, MARKET_COL_WIDTHS, tab_color, True),
        (tabs["buyers"], df_verified, BUYER_COL_WIDTHS, tab_color, False),
        (SHEET_SOURCES, merged_sources_df, SOURCES_COL_WIDTHS, "475569", False),
    ]
    if df_insights is not None and not df_insights.empty:
        tab_configs.append((tabs["insights"], df_insights, INSIGHTS_COL_WIDTHS, tab_color, False))
    if not df_history.empty:
        tab_configs.append((SHEET_HISTORY, df_history, HISTORY_COL_WIDTHS, "334155", False))
    if not df_manual.empty:
        tab_configs.append((tabs["review"], df_manual, MANUAL_COL_WIDTHS, tab_color, False))
    else:
        _delete_empty_review_tab(sh, tabs["review"])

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

    hist_dicts = [
        {k: strip_leading_sheet_quote(v) for k, v in rec.items()}
        for rec in df_history.to_dict(orient="records")
    ]
    rebuild_index_tab(sh, history_rows=hist_dicts)
    invalidate_snapshot_cache()
    return sh.url, df_history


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


def _pick_col(row: dict, *candidates: str, default=""):
    for c in candidates:
        if c in row and row[c] not in (None, ""):
            return row[c]
    return default


def read_snapshot_from_sheets(
    force_fresh: bool = False,
    hs_code: str = "",
    sheet_id: str = "",
) -> dict:
    """Single batchGet read from Google Sheets — supports Option A multi-HS tabs & legacy fallback."""
    eff_sheet_id = extract_sheet_id(sheet_id or GOOGLE_SHEET_ID)
    req_hs = str(hs_code or "").strip()
    cache_key = (eff_sheet_id, req_hs)
    now = time.time()

    if not force_fresh:
        with _snapshot_lock:
            hit = _snapshot_cache.get(cache_key)
            if hit and (now - hit[0]) < SNAPSHOT_CACHE_TTL_SEC:
                return hit[1]

    gc = get_gspread_client()
    sh = open_spreadsheet(gc, sheet_id=sheet_id)
    worksheets = sh.worksheets()
    existing_titles = {ws.title for ws in worksheets}
    groups = discover_hs_tab_groups(worksheets)

    # Resolve which tab set to read strictly without cross-chemical leaking
    active_hs = req_hs
    use_option_a = False
    if groups:
        if req_hs and req_hs in groups:
            active_hs = req_hs
            use_option_a = True
        elif not req_hs:
            active_hs = DEFAULT_HS_CODE if DEFAULT_HS_CODE in groups else sorted(groups.keys())[0]
            use_option_a = True
        else:
            # Explicit HS requested that does not exist on Sheet yet -> return clean empty snapshot
            return {
                "sheet_url": sh.url,
                "last_updated": "",
                "hs_code": req_hs,
                "period": "2024",
                "active_product": f"HS {req_hs} — {HS_PRESETS.get(req_hs, {}).get('product_name', f'HS {req_hs}')}",
                "available_products": [],
                "kpis": {
                    "total_import_usd": 0,
                    "markets_count": 0,
                    "weighted_india_share_pct": 0.0,
                    "buyers_count": 0,
                    "verified_sites_count": 0,
                    "buyers_with_email": 0,
                    "buyers_with_whatsapp": 0,
                    "direct_contact_pct": 0.0,
                },
                "markets": [],
                "buyers": [],
                "sources": [],
                "insights": None,
                "history": [],
            }

    if use_option_a:
        grp = groups[active_hs]
        mkt_tab = grp["markets"]
        buy_tab = grp["buyers"]
        ins_tab = grp["insights"]
        src_tab = SHEET_SOURCES if SHEET_SOURCES in existing_titles else TAB_SOURCES
        hist_tab = SHEET_HISTORY if SHEET_HISTORY in existing_titles else TAB_HISTORY
    else:
        if req_hs and req_hs != DEFAULT_HS_CODE:
            return {
                "sheet_url": sh.url,
                "last_updated": "",
                "hs_code": req_hs,
                "period": "2024",
                "active_product": f"HS {req_hs}",
                "available_products": [],
                "kpis": {},
                "markets": [],
                "buyers": [],
                "sources": [],
                "insights": None,
                "history": [],
            }
        active_hs = active_hs or DEFAULT_HS_CODE
        mkt_tab, buy_tab, ins_tab = TAB_MARKETS, TAB_BUYERS, TAB_INSIGHTS
        src_tab = TAB_SOURCES if TAB_SOURCES in existing_titles else SHEET_SOURCES
        hist_tab = TAB_HISTORY if TAB_HISTORY in existing_titles else SHEET_HISTORY

    wanted_tabs = [t for t in (mkt_tab, buy_tab, src_tab, ins_tab, hist_tab) if t and t in existing_titles]
    if not wanted_tabs:
        return {
            "sheet_url": sh.url,
            "hs_code": active_hs,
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

    markets = []
    for r in _rows_to_dicts(by_tab.get(mkt_tab, [])):
        country = strip_leading_sheet_quote(r.get("Country", "")).strip()
        if not country or country.upper().startswith("TOTAL"):
            continue
        api_label, api_url = parse_hyperlink_formula(r.get("Primary API Endpoint", ""))
        sup_text = strip_leading_sheet_quote(
            _pick_col(r, "Top 3 Supplying Countries", "Top 3 Supplying Countries (UN Comtrade 2024)")
        )
        usd_raw = _pick_col(r, "Total Import Value (USD)", "2024 Total Import Value (USD)", default=0)
        suppliers = parse_top_suppliers_text(sup_text)
        india_share = next((s["share_pct"] for s in suppliers if s["name"].lower() == "india"), 0.0)
        markets.append({
            "country": country,
            "import_value_usd": round(parse_usd_value(usd_raw) or 0),
            "top_suppliers_text": sup_text,
            "top_suppliers": suppliers,
            "india_share_pct": india_share,
            "end_use": strip_leading_sheet_quote(r.get("Key End-Use Industries", "")),
            "market_fit": strip_leading_sheet_quote(r.get("Why Strong Market for Shubh Bhoomi", "")),
            "api_endpoint_url": api_url,
            "api_endpoint_label": api_label or "UN Comtrade JSON",
        })

    buyers = []
    for r in _rows_to_dicts(by_tab.get(buy_tab, [])):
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

    sources = []
    for r in _rows_to_dicts(by_tab.get(src_tab, [])):
        row_hs = strip_leading_sheet_quote(r.get("HS Code", "")).strip()
        if row_hs and row_hs != active_hs:
            continue
        label, url = parse_hyperlink_formula(r.get("URL", ""))
        sources.append({
            "hs_code": row_hs or active_hs,
            "dataset": strip_leading_sheet_quote(r.get("Dataset", "")),
            "source": strip_leading_sheet_quote(r.get("Source", "")),
            "url_label": label,
            "url": url,
            "notes": strip_leading_sheet_quote(r.get("Notes", "")),
        })

    insights = _parse_insights_rows(_rows_to_dicts(by_tab.get(ins_tab, [])))
    all_history = [
        {k: strip_leading_sheet_quote(v) for k, v in rec.items()}
        for rec in _rows_to_dicts(by_tab.get(hist_tab, []))
    ]
    scoped_history = [
        h for h in all_history
        if (not use_option_a) or f"HS {active_hs}" in h.get("Product / HS Code", "")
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
    last_updated = scoped_history[0].get("Timestamp (UTC)") if scoped_history else (buyers[0]["verified_at"] if buyers else "")
    active_period = scoped_history[0].get("Period", "2024") if scoped_history else "2024"
    preset_prod = HS_PRESETS.get(active_hs, {}).get("product_name", f"HS {active_hs}")
    active_product = scoped_history[0].get("Product / HS Code", f"HS {active_hs} — {preset_prod}") if scoped_history else f"HS {active_hs} — {preset_prod}"

    payload = {
        "sheet_url": sh.url,
        "last_updated": last_updated,
        "hs_code": active_hs,
        "period": active_period,
        "active_product": active_product,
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
        "history": scoped_history,
    }

    with _snapshot_lock:
        _snapshot_cache[cache_key] = (time.time(), payload)
    return payload
