# backend/scripts/migrate_to_db.py
"""Imports existing JSON caches (and optionally Google Sheets snapshot) into Neon Postgres / SQLite."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from app.config import DATABASE_URL, DEFAULT_HS_CODE, DEFAULT_PERIOD  # noqa: E402
from app.db.repository import (  # noqa: E402
    migrate_legacy_caches_to_db,
    save_ai_insight,
    upsert_buyers_batch,
    upsert_hs_product,
    upsert_market_rows,
)
from app.db.session import SessionLocal, init_db  # noqa: E402
from app.services.sheets import is_sheets_configured, read_snapshot_from_sheets  # noqa: E402


def main() -> None:
    print(f"Target DB: {DATABASE_URL.split('@')[-1] if '@' in DATABASE_URL else DATABASE_URL}")
    init_db()
    with SessionLocal() as db:
        upsert_hs_product(db, DEFAULT_HS_CODE)
        cache_stats = migrate_legacy_caches_to_db(db, hs_code=DEFAULT_HS_CODE)
        print(f"Legacy JSON cache import: {cache_stats}")

        if "--from-sheets" in sys.argv and is_sheets_configured():
            print("Reading current Google Sheet snapshot...")
            snap = read_snapshot_from_sheets(force_fresh=True)
            markets = snap.get("markets", [])
            buyers = snap.get("buyers", [])
            if markets:
                df_m = pd.DataFrame([
                    {
                        "Country": m["country"],
                        "import_value_usd": m["import_value_usd"],
                        "top_suppliers_text": m["top_suppliers_text"],
                        "Key End-Use Industries": m["end_use"],
                        "Why Strong Market for Shubh Bhoomi": m["market_fit"],
                        "Primary API Endpoint": m["api_endpoint_url"],
                    }
                    for m in markets
                ])
                m_cnt = len(upsert_market_rows(db, DEFAULT_HS_CODE, DEFAULT_PERIOD, df_m))
                print(f"Imported {m_cnt} market(s) from Google Sheets.")
            if buyers:
                b_cnt, b_new = upsert_buyers_batch(db, buyers, hs_code=DEFAULT_HS_CODE)
                print(f"Imported {b_cnt} buyer(s) ({b_new} new) from Google Sheets.")
            if snap.get("insights"):
                ins = dict(snap["insights"])
                ins["hs_code"] = DEFAULT_HS_CODE
                ins["period"] = DEFAULT_PERIOD
                save_ai_insight(db, ins, model_used="sheets-migrated")
                print("Imported AI insights from Google Sheets.")


if __name__ == "__main__":
    main()
