# backend/app/services/excel.py
import io
from typing import Dict, List, Optional, Tuple

import pandas as pd

from app.config import COUNTRY_META, EXCEL_FILE, get_hs_preset
from app.utils import (
    clean_and_validate_url,
    domain_label,
    is_valid_email,
    smart_source_label,
    wa_url_from_display,
)

def build_sources_df(
    hs_code: str,
    product_name: str,
    countries: List[str],
    period: str,
) -> pd.DataFrame:
    preset = get_hs_preset(hs_code, product_name)
    country_desc = ", ".join(
        f"{c} ({COUNTRY_META[c]['m49']})" if c in COUNTRY_META and COUNTRY_META[c].get("m49") else c
        for c in countries
    )
    return pd.DataFrame([
        {
            "HS Code": hs_code,
            "Dataset": f"Macro Import Values & Partner Shares ({period})",
            "Source": f"UN Comtrade Public API v1 (HS {hs_code})",
            "URL": "https://comtradeapi.un.org/public/v1/preview/C/A/HS",
            "Notes": f"Automated JSON query for {country_desc or 'target markets'} with retry/backoff and local cache.",
        },
        {
            "HS Code": hs_code,
            "Dataset": "Cross-Verification Trade Portal",
            "Source": "World Bank WITS & OEC Bilateral Trade",
            "URL": f"https://wits.worldbank.org/trade/comtrade/en/country/ALL/year/{period}/tradeflow/Imports/partner/WLD/product/{hs_code}",
            "Notes": preset["trade_note"],
        },
        {
            "HS Code": hs_code,
            "Dataset": "Buyer Discovery, Contact Scraping & Audit",
            "Source": "Multi-Provider Search + Deterministic Extractor + Async HTML Scraper",
            "URL": preset["volza_url"],
            "Notes": (
                "Refills weak markets via city/port queries, splits Email (clickable mailto), "
                "WhatsApp (clickable wa.me), and formatted Phone columns, flags foreign phone codes "
                "& small-pack cues, and checks HTTP status."
            ),
        },
    ])


def build_insights_df(insights_dict: Optional[Dict]) -> pd.DataFrame:
    if not insights_dict:
        return pd.DataFrame(columns=["Section", "Item", "Details"])
    rows = [
        {
            "Section": "Meta",
            "Item": "Generated Context",
            "Details": f"HS {insights_dict.get('hs_code', '')} — {insights_dict.get('product_name', '')} | Updated: {insights_dict.get('generated_at', '')}",
        },
        {
            "Section": "Executive Summary",
            "Item": "Overview",
            "Details": insights_dict.get("executive_summary", ""),
        },
        {
            "Section": "Top Priority Market",
            "Item": "Lead Recommendation",
            "Details": insights_dict.get("top_priority_market", ""),
        },
    ]
    for i, item in enumerate(insights_dict.get("outreach_priority", []), start=1):
        rows.append({"Section": "Outreach Sequence", "Item": f"Priority {i}", "Details": item})
    for i, item in enumerate(insights_dict.get("risks_and_gaps", []), start=1):
        rows.append({"Section": "Risks & Gaps", "Item": f"Flag {i}", "Details": item})
    for i, item in enumerate(insights_dict.get("thirty_day_plan", []), start=1):
        rows.append({"Section": "30-Day Execution Plan", "Item": f"Phase {i}", "Details": item})
    return pd.DataFrame(rows)


def _write_workbook(
    writer: pd.ExcelWriter,
    df_markets: pd.DataFrame,
    df_buyers: pd.DataFrame,
    df_sources: pd.DataFrame,
    df_insights: Optional[pd.DataFrame] = None,
    df_history: Optional[pd.DataFrame] = None,
) -> None:
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    header_fill = PatternFill("solid", fgColor="1B365D")
    zebra_fill = PatternFill("solid", fgColor="F4F7FA")
    total_fill = PatternFill("solid", fgColor="E2E8F0")
    green_fill = PatternFill("solid", fgColor="DCFCE7")
    amber_fill = PatternFill("solid", fgColor="FEF3C7")
    red_fill = PatternFill("solid", fgColor="FEE2E2")

    header_font = Font(color="FFFFFF", bold=True, size=10)
    body_font = Font(color="111827", size=10)
    link_font = Font(color="1D4ED8", underline="single", size=10)
    bold_font = Font(color="111827", bold=True, size=10)
    green_font = Font(color="166534", bold=True, size=10)
    amber_font = Font(color="92400E", bold=True, size=10)
    red_font = Font(color="991B1B", bold=True, size=10)

    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    url_labels = {
        "Primary API Endpoint": lambda u: "UN Comtrade JSON",
        "Contact Page": lambda u: "Contact Page",
        "Official Website": domain_label,
        "Verification Source": smart_source_label,
        "URL": domain_label,
    }

    tab_specs: Dict[str, Tuple[pd.DataFrame, List[int], bool]] = {
        "1_Target_Markets": (df_markets, [15, 24, 44, 34, 46, 22], True),
        "2_Verified_Buyers": (df_buyers, [26, 13, 26, 23, 22, 27, 22, 20, 14, 32, 28, 19], False),
        "3_Sources_Methodology": (df_sources, [12, 34, 42, 26, 58], False),
    }
    if df_insights is not None and not df_insights.empty:
        tab_specs["4_AI_Insights"] = (df_insights, [24, 22, 74], False)
    if df_history is not None and not df_history.empty:
        tab_specs["5_Run_History"] = (df_history, [16, 20, 26, 10, 16, 26, 18, 13, 15, 12, 12], False)

    for tab_name, (df, widths, add_total) in tab_specs.items():
        df.to_excel(writer, sheet_name=tab_name, index=False)
        ws = writer.sheets[tab_name]
        ws.freeze_panes = "A2"
        if not df.empty:
            ws.auto_filter.ref = ws.dimensions
        ws.views.sheetView[0].showGridLines = True

        for c_idx, width in enumerate(widths[: len(df.columns)], start=1):
            ws.column_dimensions[get_column_letter(c_idx)].width = width

        ws.row_dimensions[1].height = 30
        for c_idx in range(1, len(df.columns) + 1):
            cell = ws.cell(row=1, column=c_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            cell.border = border

        for r_idx in range(2, len(df) + 2):
            max_lines = 2
            for c_idx, col_name in enumerate(df.columns, start=1):
                cell = ws.cell(row=r_idx, column=c_idx)
                val_str = "" if cell.value is None else str(cell.value)
                cell.font = body_font
                cell.border = border
                if r_idx % 2 == 1:
                    cell.fill = zebra_fill

                if col_name in url_labels:
                    clean_u = clean_and_validate_url(val_str)
                    if clean_u:
                        cell.value = url_labels[col_name](clean_u)
                        cell.hyperlink = clean_u
                        cell.font = link_font
                    else:
                        cell.value = ""
                    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
                elif col_name == "Email" and is_valid_email(val_str):
                    cell.hyperlink = f"mailto:{val_str.strip()}"
                    cell.font = link_font
                    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
                elif col_name == "WhatsApp" and wa_url_from_display(val_str):
                    cell.value = f"WA · {val_str.strip()}"
                    cell.hyperlink = wa_url_from_display(val_str)
                    cell.font = link_font
                    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
                else:
                    is_usd = "import value" in col_name.lower() or col_name == "Total Import USD"
                    cell.alignment = Alignment(
                        horizontal="right" if is_usd else "left",
                        vertical="center",
                        wrap_text=True,
                    )
                    if is_usd:
                        cell.number_format = "$#,##0"
                    max_lines = max(max_lines, val_str.count("\n") + 1, (len(val_str) // 34) + 1)

                if col_name == "Website Status":
                    if "VERIFIED" in val_str:
                        cell.fill, cell.font = green_fill, green_font
                    elif "Bot-Protected" in val_str or "403" in val_str:
                        cell.fill, cell.font = amber_fill, amber_font
                    elif "Not Found" in val_str or "Unreachable" in val_str or "SSL" in val_str:
                        cell.fill, cell.font = red_fill, red_font

            ws.row_dimensions[r_idx].height = max(28, min(88, max_lines * 15 + 8))

        if add_total and not df.empty:
            tot_row = len(df) + 2
            ws.row_dimensions[tot_row].height = 26
            ws.cell(row=tot_row, column=1, value=f"TOTAL ({len(df)} Markets)")
            sum_cell = ws.cell(row=tot_row, column=2, value=f"=SUM(B2:B{tot_row-1})")
            sum_cell.number_format = "$#,##0"
            ws.cell(row=tot_row, column=3, value="Combined addressable imports across target markets")
            for c_idx in range(1, len(df.columns) + 1):
                c = ws.cell(row=tot_row, column=c_idx)
                c.fill = total_fill
                c.font = bold_font
                c.border = border
                c.alignment = Alignment(
                    horizontal="right" if c_idx == 2 else "left",
                    vertical="center",
                )


def save_formatted_excel(
    df_markets: pd.DataFrame,
    df_buyers: pd.DataFrame,
    df_sources: pd.DataFrame,
    df_insights: Optional[pd.DataFrame] = None,
    df_history: Optional[pd.DataFrame] = None,
    output_path: str = EXCEL_FILE,
) -> None:
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        _write_workbook(writer, df_markets, df_buyers, df_sources, df_insights, df_history)


def build_excel_bytes(
    df_markets: pd.DataFrame,
    df_buyers: pd.DataFrame,
    df_sources: pd.DataFrame,
    df_insights: Optional[pd.DataFrame] = None,
    df_history: Optional[pd.DataFrame] = None,
) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        _write_workbook(writer, df_markets, df_buyers, df_sources, df_insights, df_history)
    buf.seek(0)
    return buf.read()