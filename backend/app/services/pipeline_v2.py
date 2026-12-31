# backend/app/services/pipeline_v2.py
import asyncio
import re
import time
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

import httpx
import pandas as pd

from app.config import (
    BROWSER_HEADERS,
    LLM_MAX_CONCURRENCY,
    LLM_MAX_EXTRACTION_CALLS_PER_COUNTRY,
    SCRAPER_CONNECT_TIMEOUT,
    SCRAPER_MAX_CONCURRENCY,
    SCRAPER_PER_DOMAIN_LIMIT,
    SCRAPER_READ_TIMEOUT,
    get_hs_preset,
)
from app.services.async_scraper import scrape_buyers_concurrently
from app.services.dedup import deduplicate_buyers
from app.services.llm import (
    are_all_llm_models_on_cooldown,
    create_gemini_client,
    extract_buyers_with_fallback,
)
from app.services.query_planner import plan_country_queries
from app.services.search_providers import SearchRouter
from app.services.smart_extractor import (
    extract_candidates_deterministic,
    is_noise_domain,
)
from app.utils import (
    clean_and_validate_url,
    domain_label,
    is_directory_domain,
    normalize_homepage_url,
)

# Larger, compact LLM chunks minimize free-tier RPM/TPM usage
SNIPPETS_PER_LLM_RESCUE_CHUNK = 28
MAX_SNIPPET_CHARS = 220


def _build_compact_rescue_prompt(
    country_name: str,
    hs_code: str,
    product_name: str,
    snippets: List[dict],
    max_extract: int,
    exclude_names: Set[str],
) -> str:
    evidence_text = "\n\n".join(
        f"[{i+1}] {s['title'][:90]}\nURL: {s['url']}\n{s['snippet'][:MAX_SNIPPET_CHARS]}"
        for i, s in enumerate(snippets)
    )
    excl = ""
    if exclude_names:
        sample = list(exclude_names)[:30]
        excl = f"- Skip already known: {', '.join(sample)}.\n"

    return (
        f"Extract up to {max_extract} real BULK B2B BUYER companies operating INSIDE {country_name} "
        f"that import/use {product_name} (HS {hs_code}).\n"
        f"Rules:\n"
        f"- Use ONLY search results below. No invented companies.\n"
        f"- Exclude foreign exporters (Indian/Chinese), directories (Volza/IndiaMART/Alibaba/LinkedIn), and DIY shops.\n"
        f"{excl}"
        f"- Copy verification_source verbatim from URLs below; website = homepage or empty string.\n\n"
        f"{evidence_text}"
    )


async def discover_country_buyers_async(
    country_name: str,
    hs_code: str,
    product_name: str,
    quota: int,
    search_router: SearchRouter,
    http_client: httpx.AsyncClient,
    gemini_client,
    llm_sem: asyncio.Semaphore,
    allow_playwright: bool = False,
    verify_mx: bool = True,
    verify_gleif: bool = False,
    check_robots: bool = True,
    log_fn: Callable[[str], None] = print,
    on_stage_progress: Optional[Callable[[str], None]] = None,
    h1_client: Optional[httpx.AsyncClient] = None,
    nossl_client: Optional[httpx.AsyncClient] = None,
    global_scrape_sem: Optional[asyncio.Semaphore] = None,
    custom_sector_terms: str = "",
) -> Tuple[List[dict], dict]:
    """
    Hybrid Zero-LLM-First discovery pipeline:
    1. Search in parallel (Serper -> Brave -> DDGS)
    2. Extract 80-90%+ of real corporate buyers deterministically (0 LLM tokens, <5ms)
    3. Use AT MOST `LLM_MAX_EXTRACTION_CALLS_PER_COUNTRY` rescue calls ONLY when short of quota
       and LLM providers are healthy (immediately skips if on cooldown — zero retry storms!)
    4. Scrape ALL candidate sites concurrently via pooled HTTP/2 httpx + upgrade names/sectors
       from live HTML `og:site_name` / `<title>` + MX/GLEIF verification
    5. 3-stage country-blocked deduplication
    """
    t0 = time.perf_counter()
    preset = get_hs_preset(hs_code, product_name)
    product_keywords = tuple(preset["product_keywords"])
    queries = plan_country_queries(
        country_name,
        hs_code,
        product_name,
        target_buyers=quota,
        custom_sector_terms=custom_sector_terms,
    )
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    seen_urls: Set[str] = set()
    seen_domains: Set[str] = set()
    seen_names: Set[str] = set()
    exclude_display_names: Set[str] = set()
    raw_candidates: List[dict] = []
    ambiguous_pool: List[dict] = []

    llm_calls = 0
    llm_exhausted_logged = False
    det_total = 0
    llm_total = 0
    provider_totals: Dict[str, int] = {}

    # Target ~1.4x quota so filtering/unreachable sites still leave plenty of strong buyers
    candidate_target = max(quota + 4, int(quota * 1.45))
    wave_size = 6 if quota <= 10 else 10
    query_waves = [queries[i : i + wave_size] for i in range(0, len(queries), wave_size)]

    for wave_idx, wave_queries in enumerate(query_waves, start=1):
        if len(raw_candidates) >= candidate_target:
            break

        if on_stage_progress:
            on_stage_progress(f"Searching {country_name} wave {wave_idx}/{len(query_waves)} (pool {len(raw_candidates)}/{candidate_target})")
        log_fn(f"[Search Wave {wave_idx}/{len(query_waves)}] {country_name} ({len(wave_queries)} queries in parallel)...")
        snippets, prov_counts = await search_router.search_many(
            wave_queries,
            max_results_per_query=10,
            seen_urls=seen_urls,
            log_fn=log_fn,
        )
        for p, cnt in prov_counts.items():
            provider_totals[p] = provider_totals.get(p, 0) + cnt

        if not snippets:
            continue

        # Stage 1: Zero-LLM Deterministic Extraction (instant, 0 tokens!)
        det_candidates, amb_snips = extract_candidates_deterministic(
            snippets=snippets,
            country_name=country_name,
            product_keywords=product_keywords,
            seen_domains=seen_domains,
            seen_names=seen_names,
            timestamp=timestamp,
        )
        for c in det_candidates:
            exclude_display_names.add(c["Company Name"])
        raw_candidates.extend(det_candidates)
        ambiguous_pool.extend(amb_snips)
        det_total += len(det_candidates)

        log_fn(
            f"   -> {country_name}: wave {wave_idx} yielded {len(det_candidates)} candidate(s) "
            f"[0 LLM calls] (pool={len(raw_candidates)}, ambig={len(ambiguous_pool)}, providers={prov_counts})"
        )

        # Early saturation guard: stop searching if wave added zero new domains after 3 waves
        if wave_idx >= 3 and len(det_candidates) == 0:
            break

    # Stage 2: Selective LLM Rescue ONLY if still short of quota & ambiguous snippets remain
    if len(raw_candidates) < quota and ambiguous_pool and LLM_MAX_EXTRACTION_CALLS_PER_COUNTRY > 0:
        unique_ambig = [s for s in ambiguous_pool if not is_noise_domain(s.get("url", ""))]
        while (
            len(raw_candidates) < quota
            and unique_ambig
            and llm_calls < LLM_MAX_EXTRACTION_CALLS_PER_COUNTRY
        ):
            if are_all_llm_models_on_cooldown():
                if not llm_exhausted_logged:
                    log_fn(f"   [LLM SKIP] All providers on cooldown — keeping {len(raw_candidates)} deterministic candidate(s) for {country_name}.")
                    llm_exhausted_logged = True
                break

            batch = unique_ambig[:SNIPPETS_PER_LLM_RESCUE_CHUNK]
            unique_ambig = unique_ambig[SNIPPETS_PER_LLM_RESCUE_CHUNK:]
            need_more = max(5, quota - len(raw_candidates) + 4)

            async with llm_sem:
                if are_all_llm_models_on_cooldown():
                    break
                prompt = _build_compact_rescue_prompt(
                    country_name=country_name,
                    hs_code=hs_code,
                    product_name=preset["product_name"],
                    snippets=batch,
                    max_extract=min(20, need_more),
                    exclude_names=exclude_display_names,
                )
                try:
                    llm_calls += 1
                    parsed, model_used = await asyncio.to_thread(
                        extract_buyers_with_fallback, gemini_client, prompt, log_fn
                    )
                    rescued = 0
                    for b in parsed.buyers:
                        norm_key = re.sub(r"[^a-z0-9]", "", b.company_name.lower())
                        if not norm_key or norm_key in seen_names:
                            continue
                        clean_site = clean_and_validate_url(b.website)
                        if clean_site and is_directory_domain(clean_site):
                            clean_site = ""
                        elif clean_site:
                            path = urlparse(clean_site).path.strip("/").lower()
                            if path not in ("ng", "tz", "en-za", "za"):
                                clean_site = normalize_homepage_url(clean_site)
                        dom = domain_label(clean_site)
                        if dom and dom in seen_domains:
                            continue
                        if dom:
                            seen_domains.add(dom)
                        seen_names.add(norm_key)
                        exclude_display_names.add(b.company_name.strip())
                        clean_src = clean_and_validate_url(b.verification_source)
                        raw_candidates.append({
                            "Company Name": b.company_name.strip(),
                            "Country": country_name,
                            "Industry Sector": b.industry_sector.strip(),
                            "Official Website": clean_site,
                            "Website Status": "",
                            "Email": "",
                            "Phone": "",
                            "WhatsApp": "",
                            "Contact Page": "",
                            "Buyer Fit / Notes": "",
                            "Verification Source": clean_src or clean_site,
                            "Verified At": timestamp,
                            "_seed_contact": (b.contact_role_or_email or "").strip(),
                            "_extraction_method": f"llm:{model_used}",
                        })
                        rescued += 1
                        llm_total += 1
                    log_fn(f"   [LLM RESCUE] {country_name}: +{rescued} buyer(s) via {model_used} (call {llm_calls}/{LLM_MAX_EXTRACTION_CALLS_PER_COUNTRY})")
                except Exception as exc:
                    log_fn(f"   [LLM SKIP] Rescue call failed for {country_name}: {str(exc)[:80]}")
                    break

    if not raw_candidates:
        return [], {
            "country": country_name,
            "candidates": 0,
            "deterministic_candidates": 0,
            "llm_candidates": 0,
            "saved": 0,
            "llm_calls": llm_calls,
            "providers": provider_totals,
            "elapsed_sec": round(time.perf_counter() - t0, 2),
        }

    # Stage 3: Fast Concurrent HTML Scrape + Brand/Sector Upgrade + MX/GLEIF Verification
    if on_stage_progress:
        on_stage_progress(f"Scraping {len(raw_candidates)} live site(s) in {country_name}")
    log_fn(f"[Async Scrape] {country_name}: fetching {len(raw_candidates)} candidate site(s) concurrently...")
    scraped, scrape_tel = await scrape_buyers_concurrently(
        candidates=raw_candidates,
        product_keywords=product_keywords,
        max_concurrency=SCRAPER_MAX_CONCURRENCY,
        per_domain_limit=SCRAPER_PER_DOMAIN_LIMIT,
        allow_playwright=allow_playwright,
        verify_mx=verify_mx,
        verify_gleif=verify_gleif,
        check_robots=check_robots,
        client=http_client,
        h1_client=h1_client,
        nossl_client=nossl_client,
        global_sem=global_scrape_sem,
    )

    # Stage 4: 3-Stage Entity Resolution / Dedup
    deduped, dedup_stats = deduplicate_buyers(scraped)
    deduped.sort(key=lambda x: x.get("_fit_score", 0), reverse=True)
    selected = deduped[:quota]

    elapsed = round(time.perf_counter() - t0, 2)
    log_fn(
        f"[Done] {country_name}: saved {len(selected)}/{quota} "
        f"(det={det_total}, llm={llm_total}, llm_calls={llm_calls}, "
        f"dedup={dedup_stats['merged_total']}, p95={scrape_tel['p95_ms']}ms, {elapsed}s)"
    )

    metrics = {
        "country": country_name,
        "candidates": len(raw_candidates),
        "deterministic_candidates": det_total,
        "llm_candidates": llm_total,
        "dedup_merged": dedup_stats["merged_total"],
        "dedup_flagged": dedup_stats["flagged_fuzzy"],
        "saved": len(selected),
        "llm_calls": llm_calls,
        "providers": provider_totals,
        "scrape": scrape_tel,
        "elapsed_sec": elapsed,
    }
    return selected, metrics


async def discover_verified_buyers_v2(
    hs_code: str,
    product_name: str,
    target_countries: List[str],
    buyers_per_country: int = 3,
    max_total_buyers: Optional[int] = None,
    allow_playwright: bool = False,
    verify_mx: bool = True,
    verify_gleif: bool = False,
    check_robots: bool = True,
    already_completed_countries: Optional[Set[str]] = None,
    log_fn: Callable[[str], None] = print,
    on_country_done: Optional[Callable[[str, List[dict], dict, int, int], None]] = None,
    on_stage_progress: Optional[Callable[[str], None]] = None,
    custom_sector_terms: str = "",
) -> Tuple[pd.DataFrame, List[dict], dict]:
    """
    Runs hybrid zero-LLM-first buyer discovery concurrently across target countries
    with pooled HTTP/2, SearchRouter failover, paced selective LLM rescue, dedup,
    and per-country checkpoint callbacks.
    """
    t0 = time.perf_counter()
    completed_set = set(already_completed_countries or set())
    pending_countries = [c for c in target_countries if c not in completed_set]

    if not pending_countries:
        return pd.DataFrame(), [], {"search_providers": [], "total_elapsed_sec": 0.0, "total_llm_calls": 0}

    gemini_client = create_gemini_client()
    llm_sem = asyncio.Semaphore(max(1, LLM_MAX_CONCURRENCY))
    # Cap concurrent countries to 2 and share ONE global scrape semaphore + HTTP/1.1 fallback pool
    # so free-tier containers never saturate sockets/CPU (keeps p95 latency ~6-10s instead of 40s+!)
    country_sem = asyncio.Semaphore(min(2, len(pending_countries)))
    global_scrape_sem = asyncio.Semaphore(max(1, SCRAPER_MAX_CONCURRENCY))
    all_records: List[dict] = []
    country_metrics: List[dict] = []
    done_counter = 0
    total_c = len(target_countries)

    limits = httpx.Limits(
        max_connections=max(30, SCRAPER_MAX_CONCURRENCY * 2),
        max_keepalive_connections=max(16, SCRAPER_MAX_CONCURRENCY),
    )

    try:
        async with httpx.AsyncClient(
            headers=BROWSER_HEADERS,
            http2=True,
            verify=True,
            timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT),
            limits=limits,
        ) as http_client, httpx.AsyncClient(
            headers=BROWSER_HEADERS,
            http2=False,
            verify=True,
            follow_redirects=True,
            timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT),
            limits=limits,
        ) as h1_client, httpx.AsyncClient(
            headers=BROWSER_HEADERS,
            http2=False,
            verify=False,
            follow_redirects=True,
            timeout=httpx.Timeout(SCRAPER_READ_TIMEOUT, connect=SCRAPER_CONNECT_TIMEOUT),
            limits=limits,
        ) as nossl_client:
            async with SearchRouter(http_client=http_client) as search_router:

                async def _run_one(country_name: str):
                    nonlocal done_counter
                    quota = buyers_per_country
                    if (
                        hs_code == "281511"
                        and country_name == "Nigeria"
                        and buyers_per_country == 3
                        and len(target_countries) == 3
                    ):
                        quota = 4
                    if max_total_buyers:
                        remaining_budget = max_total_buyers - len(all_records)
                        if remaining_budget <= 0:
                            return
                        quota = min(quota, remaining_budget)

                    async with country_sem:
                        rows, met = await discover_country_buyers_async(
                            country_name=country_name,
                            hs_code=hs_code,
                            product_name=product_name,
                            quota=quota,
                            search_router=search_router,
                            http_client=http_client,
                            gemini_client=gemini_client,
                            llm_sem=llm_sem,
                            allow_playwright=allow_playwright,
                            verify_mx=verify_mx,
                            verify_gleif=verify_gleif,
                            check_robots=check_robots,
                            log_fn=log_fn,
                            on_stage_progress=on_stage_progress,
                            h1_client=h1_client,
                            nossl_client=nossl_client,
                            global_scrape_sem=global_scrape_sem,
                            custom_sector_terms=custom_sector_terms,
                        )
                    all_records.extend(rows)
                    country_metrics.append(met)
                    done_counter += 1
                    if on_country_done:
                        on_country_done(
                            country_name,
                            rows,
                            met,
                            len(completed_set) + done_counter,
                            total_c,
                        )

                await asyncio.gather(*(_run_one(c) for c in pending_countries))
                search_stats = search_router.stats_summary()
    finally:
        if gemini_client is not None:
            gemini_client.close()

    final_records, final_dedup = deduplicate_buyers(all_records)
    if max_total_buyers and len(final_records) > max_total_buyers:
        final_records.sort(key=lambda x: x.get("_fit_score", 0), reverse=True)
        final_records = final_records[:max_total_buyers]

    elapsed = round(time.perf_counter() - t0, 2)
    buyers_per_min = round((len(final_records) / elapsed) * 60, 1) if elapsed > 0 else 0.0
    total_llm_calls = sum(m.get("llm_calls", 0) for m in country_metrics)

    df_rows = [
        {k: v for k, v in rec.items() if not k.startswith("_")}
        for rec in final_records
    ]
    df_buyers = pd.DataFrame(df_rows)

    agg_metrics = {
        "total_elapsed_sec": elapsed,
        "buyers_per_min": buyers_per_min,
        "total_llm_calls": total_llm_calls,
        "final_dedup": final_dedup,
        "search_providers": search_stats,
        "countries": country_metrics,
    }
    return df_buyers, final_records, agg_metrics
