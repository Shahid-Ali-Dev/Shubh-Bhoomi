# backend/app/services/agent.py
import concurrent.futures
import json
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.config import (
    COUNTRY_META,
    GEMINI_FALLBACK_MODELS,
    GROQ_API_KEY,
    GROQ_FALLBACK_MODELS,
    USE_GROQ_FIRST,
)
from app.services.comtrade import (
    COMTRADE_PREVIEW_URL,
    fetch_partner_lookup,
    fetch_reporter_lookup,
)
from app.services.llm import (
    create_gemini_client,
    is_model_on_cooldown,
    mark_model_cooldown,
)
from app.services.scraper import (
    SiteContactParser,
    extract_contacts_from_plain_text,
    fetch_html_limited,
)
from app.services.search import search_web_snippets
from app.utils import (
    clean_and_validate_url,
    format_phone,
    get_with_backoff,
    is_safe_public_url,
    prioritize_emails,
    prioritize_phones,
)

MAX_TOOL_ROUNDS = 3
AGENT_LLM_TIMEOUT_SEC = 22.0

# Single source of truth for both Gemini & Groq tool schemas
AGENT_TOOLS_SPEC = [
    {
        "name": "verify_buyer_website",
        "description": (
            "Live-fetches a company's public website (and its contact page if found) to verify HTTP reachability, "
            "extract current emails, phone numbers, WhatsApp links, page title, and inspect product keywords on the site."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "company_name": {
                    "type": "string",
                    "description": "Company name being verified.",
                },
                "website_url": {
                    "type": "string",
                    "description": "Full https:// or http:// corporate URL to verify.",
                },
                "country": {
                    "type": "string",
                    "description": "Optional country name (e.g., Nigeria, Tanzania, South Africa) for phone normalization.",
                },
            },
            "required": ["company_name", "website_url"],
        },
    },
    {
        "name": "web_search_verify",
        "description": (
            "Runs a live web search (DuckDuckGo) to verify buyer existence, leadership/contact persons, "
            "port/logistics facts, import activity, or discover additional B2B companies."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Focused web search query.",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Number of search results to return (1 to 6, default 5).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "query_un_comtrade",
        "description": (
            "Queries live UN Comtrade Public API v1 annual import data for a specific country, HS code (4-6 digits), "
            "and year, returning total import value (USD), top 5 supplying countries, India's share, and API source URL."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "country_name": {
                    "type": "string",
                    "description": "Target importing country name (e.g., Nigeria, Kenya, Tanzania, Brazil, Indonesia).",
                },
                "hs_code": {
                    "type": "string",
                    "description": "4-to-6 digit HS commodity code (e.g., 281511 for caustic soda flakes, 2840 for borax).",
                },
                "period": {
                    "type": "string",
                    "description": "4-digit year (default 2024).",
                },
            },
            "required": ["country_name"],
        },
    },
]


def _resolve_m49_code(country_name: str) -> Optional[Tuple[str, str]]:
    needle = (country_name or "").strip().lower()
    if not needle:
        return None
    for name, meta in COUNTRY_META.items():
        if name.lower() == needle and meta.get("m49"):
            return name, meta["m49"]
    reporter_map = fetch_reporter_lookup()
    for code, label in reporter_map.items():
        if label.strip().lower() == needle:
            return label.strip(), code
    for code, label in reporter_map.items():
        if needle in label.strip().lower():
            return label.strip(), code
    return None


def tool_verify_buyer_website(
    company_name: str,
    website_url: str,
    country: str = "",
) -> Tuple[dict, str, List[str]]:
    clean_url = clean_and_validate_url(website_url)
    if not clean_url or not is_safe_public_url(clean_url):
        return (
            {"ok": False, "error": f"Invalid or disallowed public URL: {website_url}"},
            f"Blocked invalid URL for {company_name}",
            [],
        )

    emails: List[str] = []
    phones: Dict[str, str] = {}
    text_parts: List[str] = []
    contact_page = ""
    title = ""
    status_label = ""

    try:
        code, final_url, html = fetch_html_limited(clean_url, timeout=8)
        status_label = f"HTTP {code}"
        if code < 400 and html:
            m_title = re.search(r"<title[^>]*>(.*?)</title>", html, flags=re.I | re.S)
            if m_title:
                title = re.sub(r"\s+", " ", m_title.group(1)).strip()[:160]

            parser = SiteContactParser(final_url, country)
            parser.feed(html)
            page_text = parser.get_clean_text()
            text_parts.append(page_text)
            emails.extend(parser.emails)
            phones.update(parser.phones)
            extract_contacts_from_plain_text(page_text, emails, phones, country)

            ordered_contacts = sorted(parser.contact_links, key=lambda x: x[0])
            if ordered_contacts:
                contact_page = ordered_contacts[0][1]
                if (not emails or not phones) and is_safe_public_url(contact_page):
                    try:
                        c_code, c_final, c_html = fetch_html_limited(contact_page, timeout=6)
                        if c_code < 400 and c_html:
                            cp = SiteContactParser(c_final, country)
                            cp.feed(c_html)
                            c_text = cp.get_clean_text()
                            text_parts.append(c_text)
                            emails.extend(cp.emails)
                            for d, tag in cp.phones.items():
                                phones[d] = "Tel/WA" if (d in phones and phones[d] != tag) else tag
                            extract_contacts_from_plain_text(c_text, emails, phones, country)
                    except Exception:
                        pass

        best_emails = prioritize_emails(emails, final_url or clean_url)
        best_phones = prioritize_phones(phones, country)
        tel_list = [format_phone(d) for d, tag in best_phones if "Tel" in tag and format_phone(d)]
        wa_list = [format_phone(d) for d, tag in best_phones if "WA" in tag and format_phone(d)]
        excerpt = " ".join(text_parts)[:1200]

        result = {
            "ok": code < 400,
            "company_name": company_name,
            "http_status": code,
            "final_url": final_url,
            "page_title": title,
            "emails": best_emails[:4],
            "phones": tel_list[:3],
            "whatsapp": wa_list[:2],
            "contact_page": contact_page,
            "site_text_excerpt": excerpt,
        }
        summary = (
            f"{company_name}: {status_label} · {len(best_emails)} email(s), "
            f"{len(tel_list)} phone(s)"
        )
        sources = [u for u in (final_url, contact_page) if u]
        return result, summary, sources
    except requests.exceptions.SSLError:
        return (
            {"ok": False, "company_name": company_name, "error": "SSL certificate verification failed", "url": clean_url},
            f"{company_name}: SSL error",
            [clean_url],
        )
    except requests.exceptions.Timeout:
        return (
            {"ok": False, "company_name": company_name, "error": "Request timed out", "url": clean_url},
            f"{company_name}: Timeout",
            [clean_url],
        )
    except Exception as e:
        return (
            {"ok": False, "company_name": company_name, "error": str(e)[:140], "url": clean_url},
            f"{company_name}: Unreachable",
            [clean_url],
        )


def tool_web_search_verify(query: str, max_results: int = 5) -> Tuple[dict, str, List[str]]:
    limit = max(1, min(int(max_results or 5), 6))
    hits = search_web_snippets([query], max_results=limit)
    sources = [h["url"] for h in hits if h.get("url")]
    return (
        {
            "ok": len(hits) > 0,
            "query": query,
            "count": len(hits),
            "results": hits,
        },
        f"Search '{query[:45]}' -> {len(hits)} result(s)",
        sources[:4],
    )


def tool_query_un_comtrade(
    country_name: str,
    hs_code: str = "281511",
    period: str = "2024",
) -> Tuple[dict, str, List[str]]:
    code = (hs_code or "281511").strip()
    yr = (period or "2024").strip()
    if not code.isdigit() or not (4 <= len(code) <= 6):
        return (
            {"ok": False, "error": f"Invalid hs_code '{code}'. Must be 4-6 digits."},
            f"Invalid HS code: {code}",
            [],
        )
    if not yr.isdigit() or len(yr) != 4:
        return (
            {"ok": False, "error": f"Invalid period '{yr}'. Must be 4-digit year."},
            f"Invalid period: {yr}",
            [],
        )

    resolved = _resolve_m49_code(country_name)
    if not resolved:
        return (
            {"ok": False, "error": f"Could not resolve UN Comtrade country code for '{country_name}'."},
            f"Unknown country: {country_name}",
            [],
        )
    canon_name, m49 = resolved
    partner_map = fetch_partner_lookup()
    params = {
        "reporterCode": m49,
        "period": yr,
        "cmdCode": code,
        "flowCode": "M",
        "partner2Code": "0",
        "customsCode": "C00",
        "motCode": "0",
    }
    api_url = f"{COMTRADE_PREVIEW_URL}?reporterCode={m49}&period={yr}&cmdCode={code}&flowCode=M"
    try:
        resp = get_with_backoff(COMTRADE_PREVIEW_URL, params=params, timeout=18, retries=2)
        records = resp.json().get("data", [])
        world_total = 0.0
        partners: List[Tuple[str, float]] = []
        for rec in records:
            p_code = str(rec.get("partnerCode", ""))
            val = float(rec.get("primaryValue") or 0.0)
            if p_code == "0":
                world_total = max(world_total, val)
            elif val > 0:
                partners.append((partner_map.get(p_code, f"Partner-{p_code}"), val))
        if world_total == 0.0 and partners:
            world_total = sum(v for _, v in partners)
        partners.sort(key=lambda x: x[1], reverse=True)

        top_suppliers = [
            {
                "country": p_name,
                "value_usd": round(val),
                "share_pct": round((val / world_total) * 100, 1) if world_total > 0 else 0.0,
            }
            for p_name, val in partners[:5]
        ]
        india_entry = next((s for s in top_suppliers if s["country"].lower() == "india"), None)
        if not india_entry and world_total > 0:
            india_raw = next(((n, v) for n, v in partners if n.lower() == "india"), None)
            if india_raw:
                india_entry = {
                    "country": "India",
                    "value_usd": round(india_raw[1]),
                    "share_pct": round((india_raw[1] / world_total) * 100, 1),
                }

        result = {
            "ok": True,
            "country": canon_name,
            "m49": m49,
            "hs_code": code,
            "period": yr,
            "total_import_usd": round(world_total),
            "top_suppliers": top_suppliers,
            "india_supply": india_entry,
            "api_url": api_url,
        }
        summary = f"UN Comtrade {canon_name} HS {code} ({yr}): ${round(world_total):,}"
        return result, summary, [api_url]
    except Exception as e:
        return (
            {"ok": False, "country": canon_name, "hs_code": code, "error": str(e)[:140], "api_url": api_url},
            f"UN Comtrade error for {canon_name}",
            [api_url],
        )


def _execute_tool(name: str, args: Dict[str, Any]) -> Tuple[dict, str, List[str]]:
    if name == "verify_buyer_website":
        return tool_verify_buyer_website(
            company_name=str(args.get("company_name") or "Target Company"),
            website_url=str(args.get("website_url") or ""),
            country=str(args.get("country") or ""),
        )
    if name == "web_search_verify":
        return tool_web_search_verify(
            query=str(args.get("query") or ""),
            max_results=int(args.get("max_results") or 5),
        )
    if name == "query_un_comtrade":
        return tool_query_un_comtrade(
            country_name=str(args.get("country_name") or ""),
            hs_code=str(args.get("hs_code") or "281511"),
            period=str(args.get("period") or "2024"),
        )
    return {"ok": False, "error": f"Unknown tool: {name}"}, f"Unknown tool {name}", []


def _select_relevant_buyers(buyers: List[dict], query_text: str, max_items: int = 22) -> List[dict]:
    """
    Ranks buyers relevant to the user's message first (e.g. 'Fortel' -> exact match!)
    so prompts stay ~2-3K tokens even when the database holds 1,000+ leads.
    """
    q_low = (query_text or "").lower()
    q_tokens = {t for t in re.findall(r"[a-z0-9]{3,}", q_low) if t not in {"the", "and", "for", "with", "check", "verify", "website", "live", "email", "phone", "active", "their", "that", "this", "from", "about"}}

    scored: List[Tuple[int, int, dict]] = []
    for idx, b in enumerate(buyers):
        name = str(b.get("company_name") or "").lower()
        country = str(b.get("country") or "").lower()
        sector = str(b.get("industry_sector") or "").lower()
        email = str(b.get("email") or "").lower()
        dom = str(b.get("website_label") or "").lower()

        score = 0
        if name and len(name) >= 3 and name in q_low:
            score += 50
        for tok in q_tokens:
            if tok in name:
                score += 18
            elif tok in dom or tok in email:
                score += 12
            elif tok == country:
                score += 6
            elif tok in sector:
                score += 3
        scored.append((score, -idx, b))

    scored.sort(reverse=True)
    return [item[2] for item in scored[:max_items]]


def build_snapshot_context(snapshot: dict, user_message: str = "") -> str:
    all_buyers = list(snapshot.get("buyers") or [])
    selected_buyers = _select_relevant_buyers(all_buyers, user_message, max_items=22)

    compact = {
        "active_product": snapshot.get("active_product", ""),
        "last_updated": snapshot.get("last_updated", ""),
        "total_buyers_in_snapshot": len(all_buyers),
        "buyers_included_note": f"Showing top {len(selected_buyers)} relevant/prioritized buyers out of {len(all_buyers)} total.",
        "kpis": snapshot.get("kpis", {}),
        "markets": [
            {
                "country": m.get("country"),
                "import_value_usd": m.get("import_value_usd"),
                "india_share_pct": m.get("india_share_pct"),
                "top_suppliers_text": m.get("top_suppliers_text"),
                "end_use": m.get("end_use"),
            }
            for m in snapshot.get("markets", [])
        ],
        "buyers": [
            {
                "company_name": b.get("company_name"),
                "country": b.get("country"),
                "industry_sector": b.get("industry_sector"),
                "website_url": b.get("website_url"),
                "website_status": b.get("website_status"),
                "email": b.get("email"),
                "phone": b.get("phone"),
                "whatsapp_url": b.get("whatsapp_url"),
                "buyer_fit_notes": b.get("buyer_fit_notes"),
                "verified_at": b.get("verified_at"),
            }
            for b in selected_buyers
        ],
        "insights_summary": (snapshot.get("insights") or {}).get("executive_summary", ""),
    }
    # Compact JSON (no indent) dramatically reduces token count & latency
    return json.dumps(compact, ensure_ascii=False, separators=(",", ":"))


def _system_instruction(snapshot_json: str) -> str:
    return (
        "You are the Shubh Bhoomi Trade Intelligence Copilot — an analytical, verification-first B2B export agent "
        "advising Shubh Bhoomi (a Delhi-based business group expanding into Indian industrial chemical and gum powder exports).\n\n"
        "Operating Rules:\n"
        "1. You have the complete active dashboard dataset below (UN Comtrade market stats, verified buyer leads, "
        "outreach contacts, sources, AI recommendations, and run history). Cite exact figures, companies, and URLs from it.\n"
        "2. When the user asks to verify, double-check, or inspect a buyer's live website, email, phone, product fit, "
        "or contact person — or asks about another country/HS code not in the active snapshot — CALL your live tools "
        "(`verify_buyer_website`, `web_search_verify`, `query_un_comtrade`) instead of guessing.\n"
        "3. Never fabricate company names, emails, phone numbers, URLs, or trade figures. If a live check fails or "
        "finds nothing, state what failed and suggest the exact manual check.\n"
        "4. Be concise, structured (bullet points or short sections), and practical for export sales & business development.\n\n"
        f"ACTIVE DASHBOARD DATASET:\n{snapshot_json}"
    )


def _build_gemini_tools() -> types.Tool:
    declarations = [
        types.FunctionDeclaration(
            name=spec["name"],
            description=spec["description"],
            parameters_json_schema=spec["parameters"],
        )
        for spec in AGENT_TOOLS_SPEC
    ]
    return types.Tool(function_declarations=declarations)


def _build_groq_tools() -> List[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": spec["name"],
                "description": spec["description"],
                "parameters": spec["parameters"],
            },
        }
        for spec in AGENT_TOOLS_SPEC
    ]


def _call_gemini_with_timeout(client: genai.Client, model: str, contents, config):
    """Hard wall-clock timeout wrapper so a stalled Gemini model fails fast into fallback."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(client.models.generate_content, model=model, contents=contents, config=config)
        try:
            return fut.result(timeout=AGENT_LLM_TIMEOUT_SEC)
        except concurrent.futures.TimeoutError as exc:
            raise TimeoutError(f"{model} timed out after {AGENT_LLM_TIMEOUT_SEC:.0f}s") from exc


def _run_gemini_agent(
    client: genai.Client,
    model: str,
    system_prompt: str,
    history: List[dict],
    message: str,
    log_fn: Callable[[str], None] = print,
) -> Tuple[str, List[dict], List[str]]:
    contents: List[types.Content] = []
    for item in history[-10:]:
        role = "model" if item["role"] == "assistant" else "user"
        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=item["content"])]))
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))

    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        tools=[_build_gemini_tools()],
        temperature=0.2,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )

    tool_steps: List[dict] = []
    sources_used: List[str] = []

    for round_idx in range(MAX_TOOL_ROUNDS + 1):
        t0 = time.perf_counter()
        resp = _call_gemini_with_timeout(client, model, contents, config)
        candidate_content = resp.candidates[0].content if resp.candidates else None
        fn_calls = list(resp.function_calls or [])

        if not fn_calls:
            reply_text = (resp.text or "").strip()
            if not reply_text:
                raise ValueError(f"{model} returned empty text.")
            log_fn(f"   [Agent Chat] {model} replied in {time.perf_counter() - t0:.1f}s (round {round_idx + 1})")
            return reply_text, tool_steps, list(dict.fromkeys(sources_used))

        if candidate_content is not None:
            contents.append(candidate_content)

        response_parts: List[types.Part] = []
        for fc in fn_calls:
            fn_name = fc.name or ""
            fn_args = dict(fc.args or {})
            log_fn(f"   [Agent Tool] {fn_name}({json.dumps(fn_args)[:90]})")
            result, summary, srcs = _execute_tool(fn_name, fn_args)
            tool_steps.append({
                "tool": fn_name,
                "args": fn_args,
                "summary": summary,
                "ok": bool(result.get("ok", True)),
            })
            sources_used.extend(srcs)
            response_parts.append(
                types.Part.from_function_response(name=fn_name, response={"result": result})
            )
        contents.append(types.Content(role="user", parts=response_parts))

    raise RuntimeError("Agent exceeded maximum verification rounds without producing a final reply.")


def _run_groq_agent(
    model: str,
    system_prompt: str,
    history: List[dict],
    message: str,
) -> Tuple[str, List[dict], List[str]]:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set")

    messages: List[dict] = [{"role": "system", "content": system_prompt}]
    for item in history[-12:]:
        messages.append({"role": item["role"], "content": item["content"]})
    messages.append({"role": "user", "content": message})

    tools = _build_groq_tools()
    tool_steps: List[dict] = []
    sources_used: List[str] = []

    for round_idx in range(MAX_TOOL_ROUNDS + 1):
        payload: dict = {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
        }
        if round_idx < MAX_TOOL_ROUNDS:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=45,
        )
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")

        msg = resp.json()["choices"][0]["message"]
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            content = (msg.get("content") or "").strip()
            if not content:
                raise ValueError(f"{model} returned empty content.")
            return content, tool_steps, list(dict.fromkeys(sources_used))

        messages.append(msg)
        for tc in tool_calls:
            fn_info = tc.get("function") or {}
            fn_name = fn_info.get("name") or ""
            raw_args = fn_info.get("arguments") or "{}"
            try:
                fn_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                fn_args = {}

            result, summary, srcs = _execute_tool(fn_name, fn_args)
            tool_steps.append({
                "tool": fn_name,
                "args": fn_args,
                "summary": summary,
                "ok": bool(result.get("ok", True)),
            })
            sources_used.extend(srcs)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id", ""),
                "content": json.dumps(result, ensure_ascii=False),
            })

    raise RuntimeError("Groq agent exceeded maximum verification rounds.")


def run_agent_chat(
    message: str,
    history: List[dict],
    snapshot: dict,
    log_fn: Callable[[str], None] = print,
) -> Tuple[str, str, List[dict], List[str]]:
    snapshot_json = build_snapshot_context(snapshot, user_message=message)
    system_prompt = _system_instruction(snapshot_json)
    gemini_client = create_gemini_client(timeout_ms=int(AGENT_LLM_TIMEOUT_SEC * 1000))
    errors_seen: List[str] = []

    def try_gemini() -> Optional[Tuple[str, str, List[dict], List[str]]]:
        if gemini_client is None:
            errors_seen.append("gemini: GEMINI_API_KEY not configured")
            return None
        for model in GEMINI_FALLBACK_MODELS:
            label = f"gemini/{model}"
            if is_model_on_cooldown(label):
                continue
            try:
                log_fn(f"[Agent Chat] Trying Gemini: {model} (~{len(snapshot_json)//4} ctx tokens)...")
                reply, steps, srcs = _run_gemini_agent(gemini_client, model, system_prompt, history, message, log_fn=log_fn)
                return reply, label, steps, srcs
            except genai_errors.APIError as e:
                code = getattr(e, "code", None)
                if code in (404, 429, 500, 503, 504):
                    mark_model_cooldown(label)
                errors_seen.append(f"{label}: HTTP {code} ({str(e)[:80]})")
                log_fn(f"   [FALLBACK] {model} failed -> {str(e)[:90]}")
            except Exception as e:
                errors_seen.append(f"{label}: {type(e).__name__} ({str(e)[:80]})")
                log_fn(f"   [FALLBACK] {model} failed -> {str(e)[:90]}")
        return None

    def try_groq() -> Optional[Tuple[str, str, List[dict], List[str]]]:
        if not GROQ_API_KEY:
            errors_seen.append("groq: GROQ_API_KEY not configured")
            return None
        for model in GROQ_FALLBACK_MODELS:
            label = f"groq/{model}"
            if is_model_on_cooldown(label):
                continue
            try:
                log_fn(f"[Agent Chat] Trying Groq: {model}...")
                reply, steps, srcs = _run_groq_agent(model, system_prompt, history, message)
                return reply, label, steps, srcs
            except Exception as e:
                mark_model_cooldown(label)
                errors_seen.append(f"{label}: {type(e).__name__} ({str(e)[:80]})")
                log_fn(f"   [FALLBACK] groq/{model} failed -> {str(e)[:90]}")
        return None

    try:
        order = [try_groq, try_gemini] if USE_GROQ_FIRST else [try_gemini, try_groq]
        for provider_fn in order:
            result = provider_fn()
            if result is not None:
                return result
        raise RuntimeError("All LLM providers failed:\n- " + "\n- ".join(errors_seen))
    finally:
        if gemini_client is not None:
            gemini_client.close()
