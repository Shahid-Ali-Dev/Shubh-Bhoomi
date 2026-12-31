# backend/app/services/comtrade.py
import time
from typing import Callable, Dict, List, Optional

import pandas as pd

from app.config import COUNTRY_META, DEFAULT_FOCUS_ORDER, get_hs_preset
from app.utils import (
    get_with_backoff,
    load_comtrade_cache,
    parse_usd_value,
    save_comtrade_cache,
)

COMTRADE_PREVIEW_URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
PARTNER_REF_URL = "https://comtradeapi.un.org/files/v1/app/reference/partnerAreas.json"
REPORTER_REF_URL = "https://comtradeapi.un.org/files/v1/app/reference/Reporters.json"

_partner_map_cache: Optional[Dict[str, str]] = None
_reporter_map_cache: Optional[Dict[str, str]] = None

SKIP_REPORTER_CODES = {"0", "356", "490", "899"}  # World, India (exporter base), Areas NES
SKIP_REPORTER_WORDS = ("world", "other", "areas", "nes", "total", "european union")


def fetch_partner_lookup() -> Dict[str, str]:
    global _partner_map_cache
    if _partner_map_cache:
        return _partner_map_cache
    try:
        resp = get_with_backoff(PARTNER_REF_URL, timeout=15, retries=2)
        results = resp.json().get("results", [])
        _partner_map_cache = {str(item["id"]): item["text"] for item in results}
        return _partner_map_cache
    except Exception:
        return {
            "356": "India", "156": "China", "634": "Qatar",
            "784": "United Arab Emirates", "586": "Pakistan", "792": "Türkiye", "842": "USA",
        }


def fetch_reporter_lookup() -> Dict[str, str]:
    global _reporter_map_cache
    if _reporter_map_cache:
        return _reporter_map_cache
    try:
        resp = get_with_backoff(REPORTER_REF_URL, timeout=15, retries=2)
        results = resp.json().get("results", [])
        _reporter_map_cache = {str(item["id"]): item["text"] for item in results}
        return _reporter_map_cache
    except Exception:
        return {m["m49"]: name for name, m in COUNTRY_META.items() if m.get("m49")}


def rank_top_importing_countries(
    hs_code: str,
    period: str,
    top_n: int,
    log_fn: Callable[[str], None] = print,
) -> List[Dict[str, str]]:
    """Queries UN Comtrade global imports (partnerCode=0) and picks top N non-India markets."""
    reporter_map = fetch_reporter_lookup()
    log_fn(f"[UN Comtrade] Ranking global top {top_n} importers for HS {hs_code} ({period})...")
    params = {
        "period": period,
        "cmdCode": hs_code,
        "flowCode": "M",
        "partnerCode": "0",
        "partner2Code": "0",
        "customsCode": "C00",
        "motCode": "0",
    }
    try:
        resp = get_with_backoff(COMTRADE_PREVIEW_URL, params=params, timeout=22, retries=3)
        records = resp.json().get("data", [])
        totals_by_rep: Dict[str, float] = {}
        for rec in records:
            r_code = str(rec.get("reporterCode", ""))
            if not r_code or r_code in SKIP_REPORTER_CODES:
                continue
            val = float(rec.get("primaryValue") or 0.0)
            if val > totals_by_rep.get(r_code, 0.0):
                totals_by_rep[r_code] = val

        ranked = []
        for r_code, val in sorted(totals_by_rep.items(), key=lambda x: x[1], reverse=True):
            name = reporter_map.get(r_code, "").strip()
            if not name or any(w in name.lower() for w in SKIP_REPORTER_WORDS):
                continue
            ranked.append({"name": name, "m49": r_code})
            if len(ranked) >= top_n:
                break

        if ranked:
            log_fn("   -> Global top markets: " + ", ".join(c["name"] for c in ranked))
            return ranked
    except Exception as e:
        log_fn(f"[WARN] Global ranking failed ({str(e)[:80]}); falling back to focus markets.")

    return [
        {"name": name, "m49": COUNTRY_META[name]["m49"]}
        for name in DEFAULT_FOCUS_ORDER[:top_n]
    ]


def _resolve_target_countries(
    hs_code: str,
    period: str,
    selection_mode: str,
    top_n: int,
    log_fn: Callable[[str], None],
) -> List[Dict[str, str]]:
    if selection_mode == "global_top_n":
        return rank_top_importing_countries(hs_code, period, top_n, log_fn=log_fn)
    return [
        {"name": name, "m49": COUNTRY_META[name]["m49"]}
        for name in DEFAULT_FOCUS_ORDER[:top_n]
    ]


def _hydrate_market_narrative(df: pd.DataFrame, hs_code: str, product_name: str) -> pd.DataFrame:
    if df.empty or "Country" not in df.columns:
        return df
    # Normalize legacy '2024 Total Import Value (USD)' or dynamic period column into neutral 'Total Import Value (USD)'
    val_col = next((c for c in df.columns if "import value" in str(c).lower()), None)
    if val_col and val_col != "Total Import Value (USD)":
        df = df.rename(columns={val_col: "Total Import Value (USD)"})
    sup_col = next((c for c in df.columns if "supplying countries" in str(c).lower()), None)
    if sup_col and sup_col != "Top 3 Supplying Countries":
        df = df.rename(columns={sup_col: "Top 3 Supplying Countries"})
    if "Total Import Value (USD)" in df.columns:
        df["Total Import Value (USD)"] = df["Total Import Value (USD)"].apply(lambda x: round(parse_usd_value(x) or 0))
    # Only overwrite narratives with preset prose for HS 281511 focus markets
    if hs_code == "281511":
        def fill_end_use(row):
            meta = COUNTRY_META.get(row["Country"], {})
            return meta.get("end_use") or row.get("Key End-Use Industries") or "Industrial & manufacturing uses"
        def fill_fit(row):
            meta = COUNTRY_META.get(row["Country"], {})
            return meta.get("market_fit") or row.get("Why Strong Market for Shubh Bhoomi") or f"Active importer of {product_name}."
        df["Key End-Use Industries"] = df.apply(fill_end_use, axis=1)
        df["Why Strong Market for Shubh Bhoomi"] = df.apply(fill_fit, axis=1)
    return df


def load_or_fetch_markets(
    hs_code: str,
    product_name: str,
    period: str,
    selection_mode: str,
    top_n_countries: int,
    force_refresh: bool = False,
    log_fn: Callable[[str], None] = print,
) -> pd.DataFrame:
    cache_key = f"{hs_code}:{period}:{selection_mode}"
    if not force_refresh:
        cached = load_comtrade_cache(cache_key)
        if cached and len(cached) >= top_n_countries:
            df = pd.DataFrame(cached[:top_n_countries])
            df = _hydrate_market_narrative(df, hs_code, product_name)
            log_fn(f"[CACHE] Loaded {len(df)} market(s) from comtrade_cache.json ({cache_key})")
            return df

    preset = get_hs_preset(hs_code, product_name)
    partner_map = fetch_partner_lookup()
    targets = _resolve_target_countries(hs_code, period, selection_mode, top_n_countries, log_fn)
    rows: List[dict] = []

    for idx, target in enumerate(targets):
        if idx > 0:
            time.sleep(2.0)
        name, m49 = target["name"], target["m49"]
        log_fn(f"[UN Comtrade] Fetching {period} imports for {name} (HS {hs_code})...")
        params = {
            "reporterCode": m49,
            "period": period,
            "cmdCode": hs_code,
            "flowCode": "M",
            "partner2Code": "0",
            "customsCode": "C00",
            "motCode": "0",
        }
        try:
            resp = get_with_backoff(COMTRADE_PREVIEW_URL, params=params, timeout=22, retries=3)
            records = resp.json().get("data", [])

            world_total = 0.0
            partners = []
            for rec in records:
                p_code = str(rec.get("partnerCode", ""))
                val = float(rec.get("primaryValue") or 0.0)
                if p_code == "0":
                    world_total = max(world_total, val)
                elif val > 0:
                    p_name = partner_map.get(p_code, f"Partner-{p_code}")
                    partners.append((p_name, val))

            if world_total == 0.0 and partners:
                world_total = sum(v for _, v in partners)

            partners.sort(key=lambda x: x[1], reverse=True)
            top_3_str = (
                "; ".join(
                    f"{i+1}. {p_name} (${val/1e6:.2f}M / {(val/world_total*100):.1f}%)"
                    for i, (p_name, val) in enumerate(partners[:3])
                )
                if world_total > 0
                else "Data pending"
            )

            meta = COUNTRY_META.get(name, {})
            if hs_code == "281511" and meta.get("end_use"):
                end_use = meta["end_use"]
                market_fit = meta["market_fit"]
            else:
                end_use = preset["sector_terms"].replace(" ", ", ").title()
                top_supplier = partners[0][0] if partners else "global exporters"
                india_entry = next(((n, v) for n, v in partners if n.lower() == "india"), None)
                if india_entry and world_total > 0:
                    market_fit = (
                        f"Active HS {hs_code} demand; India holds "
                        f"{(india_entry[1]/world_total*100):.1f}% share alongside {top_supplier}."
                    )
                else:
                    market_fit = f"Active {period} HS {hs_code} import demand led by {top_supplier}."

            rows.append({
                "Country": name,
                "Total Import Value (USD)": round(world_total),
                "Top 3 Supplying Countries": top_3_str,
                "Key End-Use Industries": end_use,
                "Why Strong Market for Shubh Bhoomi": market_fit,
                "Primary API Endpoint": (
                    f"{COMTRADE_PREVIEW_URL}?reporterCode={m49}"
                    f"&period={period}&cmdCode={hs_code}&flowCode=M"
                ),
            })
            log_fn(f"   -> {name}: ${world_total:,.0f}")
        except Exception as e:
            log_fn(f"[ERROR] UN Comtrade failed for {name}: {str(e)[:90]}")

    df = pd.DataFrame(rows)
    if len(df) == len(targets) and not df.empty:
        # Preserve larger cached list if user only queried top 2
        existing = load_comtrade_cache(cache_key) or []
        if len(rows) >= len(existing) or force_refresh:
            save_comtrade_cache(cache_key, df.to_dict(orient="records"))
            log_fn(f"[CACHE] Saved {len(df)} market(s) to comtrade_cache.json ({cache_key})")
    return df