# backend/app/services/llm.py
import json
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple, Type, TypeVar

import pandas as pd
import requests
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel

from app.config import (
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODELS,
    GROQ_API_KEY,
    GROQ_FALLBACK_MODELS,
    LLM_MIN_INTERVAL_SEC,
    MODEL_COOLDOWN_SECONDS,
    USE_GROQ_FIRST,
)
from app.schemas import AIInsightsPayload, BuyerList
from app.utils import strip_json_fences

T = TypeVar("T", bound=BaseModel)

# Thread-safe TTL cooldown + gentle rate pacing so free tiers don't burst into 429/503
_cooldown_lock = threading.Lock()
_unavailable_until: Dict[str, float] = {}
_pace_lock = threading.Lock()
_last_llm_call_ts: float = 0.0


def _pace_llm_call() -> None:
    global _last_llm_call_ts
    if LLM_MIN_INTERVAL_SEC <= 0:
        return
    with _pace_lock:
        elapsed = time.time() - _last_llm_call_ts
        if elapsed < LLM_MIN_INTERVAL_SEC:
            time.sleep(LLM_MIN_INTERVAL_SEC - elapsed)
        _last_llm_call_ts = time.time()


def are_all_llm_models_on_cooldown() -> bool:
    """Fast O(n) check so pipelines skip LLM immediately when every provider is exhausted."""
    candidates: List[str] = []
    if GEMINI_API_KEY:
        candidates.extend(f"gemini/{m}" for m in GEMINI_FALLBACK_MODELS)
    if GROQ_API_KEY:
        candidates.extend(f"groq/{m}" for m in GROQ_FALLBACK_MODELS)
    if not candidates:
        return True
    return all(is_model_on_cooldown(label) for label in candidates)


def is_model_on_cooldown(label: str) -> bool:
    with _cooldown_lock:
        until = _unavailable_until.get(label, 0.0)
        if until <= time.time():
            _unavailable_until.pop(label, None)
            return False
        return True


def mark_model_cooldown(label: str, seconds: int = MODEL_COOLDOWN_SECONDS) -> None:
    with _cooldown_lock:
        _unavailable_until[label] = time.time() + seconds


def create_gemini_client(timeout_ms: int = 22_000) -> Optional[genai.Client]:
    if not GEMINI_API_KEY:
        return None
    try:
        return genai.Client(
            api_key=GEMINI_API_KEY,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
    except Exception:
        return genai.Client(api_key=GEMINI_API_KEY)


def _call_gemini_structured(
    client: genai.Client,
    model: str,
    prompt: str,
    schema_cls: Type[T],
) -> T:
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=schema_cls,
            temperature=0.1,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        ),
    )
    if not response.text:
        raise ValueError(f"{model} returned empty text.")
    return schema_cls.model_validate_json(strip_json_fences(response.text))


def _call_groq_structured(
    model: str,
    prompt: str,
    schema_cls: Type[T],
    system_role: str,
) -> T:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set")

    schema_json = json.dumps(schema_cls.model_json_schema(), indent=2)
    full_prompt = (
        f"{prompt}\n\n"
        f"Return ONLY a valid json object matching this exact JSON schema:\n{schema_json}"
    )
    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system_role},
                {"role": "user", "content": full_prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
        },
        timeout=40,
    )
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")

    content = resp.json()["choices"][0]["message"]["content"]
    if not content:
        raise ValueError(f"{model} returned empty content.")
    return schema_cls.model_validate_json(strip_json_fences(content))


def _run_with_fallback(
    gemini_client: Optional[genai.Client],
    prompt: str,
    schema_cls: Type[T],
    system_role: str,
    log_fn: Callable[[str], None] = print,
) -> Tuple[T, str]:
    errors_seen: List[str] = []

    def try_gemini() -> Optional[Tuple[T, str]]:
        if gemini_client is None:
            errors_seen.append("gemini: GEMINI_API_KEY not configured")
            return None
        for model in GEMINI_FALLBACK_MODELS:
            label = f"gemini/{model}"
            if is_model_on_cooldown(label):
                continue
            try:
                _pace_llm_call()
                log_fn(f"   [LLM] Trying Gemini: {model}...")
                parsed = _call_gemini_structured(gemini_client, model, prompt, schema_cls)
                return parsed, label
            except genai_errors.APIError as e:
                code = getattr(e, "code", None)
                if code in (404, 429, 500, 503, 504):
                    mark_model_cooldown(label)
                    log_fn(f"   [FALLBACK] {model} HTTP {code} (cooldown {MODEL_COOLDOWN_SECONDS}s)")
                else:
                    log_fn(f"   [FALLBACK] {model} failed -> {str(e)[:90]}")
                errors_seen.append(f"{label}: HTTP {code} ({str(e)[:80]})")
            except Exception as e:
                errors_seen.append(f"{label}: {type(e).__name__} ({str(e)[:80]})")
                log_fn(f"   [FALLBACK] {model} failed -> {str(e)[:90]}")
        return None

    def try_groq() -> Optional[Tuple[T, str]]:
        if not GROQ_API_KEY:
            errors_seen.append("groq: GROQ_API_KEY not configured")
            return None
        for model in GROQ_FALLBACK_MODELS:
            label = f"groq/{model}"
            if is_model_on_cooldown(label):
                continue
            try:
                _pace_llm_call()
                log_fn(f"   [LLM] Trying Groq: {model}...")
                parsed = _call_groq_structured(model, prompt, schema_cls, system_role)
                return parsed, label
            except Exception as e:
                # Cool down rate-limited / failing Groq model briefly to prevent retry storms
                cool = 45 if "HTTP 400" in str(e) else MODEL_COOLDOWN_SECONDS
                mark_model_cooldown(label, seconds=cool)
                errors_seen.append(f"{label}: {type(e).__name__} ({str(e)[:80]})")
                log_fn(f"   [FALLBACK] groq/{model} failed -> {str(e)[:90]}")
        return None

    order = [try_groq, try_gemini] if USE_GROQ_FIRST else [try_gemini, try_groq]
    for provider_fn in order:
        result = provider_fn()
        if result is not None:
            return result

    raise RuntimeError("All LLM providers failed:\n- " + "\n- ".join(errors_seen))


def extract_buyers_with_fallback(
    gemini_client: Optional[genai.Client],
    prompt: str,
    log_fn: Callable[[str], None] = print,
) -> Tuple[BuyerList, str]:
    return _run_with_fallback(
        gemini_client=gemini_client,
        prompt=prompt,
        schema_cls=BuyerList,
        system_role="You are a precise B2B trade data extractor. Respond with valid json only.",
        log_fn=log_fn,
    )


def generate_ai_insights_with_fallback(
    gemini_client: Optional[genai.Client],
    hs_code: str,
    product_name: str,
    df_markets: pd.DataFrame,
    df_buyers: pd.DataFrame,
    log_fn: Callable[[str], None] = print,
    focus_prompt: str = "",
) -> Tuple[AIInsightsPayload, str]:
    markets_json = df_markets.drop(columns=["Primary API Endpoint"], errors="ignore").to_dict(orient="records")
    buyer_cols = [
        "Company Name", "Country", "Industry Sector", "Website Status",
        "Email", "Phone", "WhatsApp", "Buyer Fit / Notes",
    ]
    available_cols = [c for c in buyer_cols if c in df_buyers.columns]
    buyers_json = df_buyers[available_cols].to_dict(orient="records") if not df_buyers.empty else []

    focus_clause = (
        f"\nAdditional strategic focus requested by user: {focus_prompt.strip()}\n"
        if focus_prompt and focus_prompt.strip()
        else ""
    )

    prompt = (
        f"You are advising Shubh Bhoomi (a Delhi-based business group expanding into Indian industrial chemical "
        f"and gum powder exports) on exporting {product_name} (HS {hs_code}).\n"
        f"Based STRICTLY on the verified market statistics and buyer list below, generate crisp, practical "
        f"go-to-market recommendations. Never invent numbers or companies absent from the data."
        f"{focus_clause}\n\n"
        f"MARKETS DATA:\n{json.dumps(markets_json, indent=2)}\n\n"
        f"VERIFIED BUYERS DATA:\n{json.dumps(buyers_json, indent=2)}"
    )

    return _run_with_fallback(
        gemini_client=gemini_client,
        prompt=prompt,
        schema_cls=AIInsightsPayload,
        system_role="You are a concise B2B export strategy analyst. Respond with valid json only.",
        log_fn=log_fn,
    )