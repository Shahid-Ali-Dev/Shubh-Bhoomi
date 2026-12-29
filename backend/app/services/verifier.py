# backend/app/services/verifier.py
import asyncio
import time
from typing import Dict, List, Optional, Tuple

import dns.resolver
import httpx

from app.utils import is_valid_email

DISPOSABLE_DOMAINS = {
    "mailinator.com", "guerrillamail.com", "10minutemail.com", "tempmail.com",
    "throwaway.email", "yopmail.com", "trashmail.com", "sharklasers.com",
    "fakeinbox.com", "dispostable.com", "getnada.com",
}

FREE_WEBMAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "live.com",
    "icloud.com", "aol.com", "protonmail.com", "yandex.com", "zoho.com",
}

ROLE_CONFIDENCE = {
    "procurement": 0.96,
    "import": 0.95,
    "sourcing": 0.94,
    "supply": 0.93,
    "purchase": 0.93,
    "sales": 0.90,
    "export": 0.88,
    "trade": 0.88,
    "commercial": 0.86,
    "enquiry": 0.82,
    "inquiry": 0.82,
    "info": 0.78,
}

# In-memory TTL cache so repeated domains across 1,000 leads resolve in <1ms
_mx_cache: Dict[str, Tuple[float, dict]] = {}
_MX_TTL_SEC = 3600 * 6
_gleif_cache: Dict[str, Tuple[float, Optional[str]]] = {}
_GLEIF_TTL_SEC = 3600 * 24


def _resolve_mx_sync(domain: str, timeout: float = 3.0) -> dict:
    resolver = dns.resolver.Resolver()
    resolver.timeout = timeout
    resolver.lifetime = timeout
    try:
        answers = resolver.resolve(domain, "MX")
        hosts = sorted((r.preference, str(r.exchange).rstrip(".")) for r in answers)
        return {"mx_valid": len(hosts) > 0, "mx_hosts": [h for _, h in hosts[:3]]}
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        return {"mx_valid": False, "mx_hosts": []}
    except Exception:
        # Network/timeout ambiguity — don't falsely mark invalid
        return {"mx_valid": None, "mx_hosts": []}


async def verify_email_address(email: str, check_mx: bool = True) -> dict:
    """
    Validates syntax, disposable status, free-webmail penalty, role weighting, and DNS MX record.
    No paid API keys required.
    """
    em = (email or "").strip().lower()
    if not is_valid_email(em):
        return {
            "email": em,
            "syntax_valid": False,
            "mx_valid": False,
            "mx_hosts": [],
            "is_disposable": False,
            "is_free_webmail": False,
            "confidence": 0.0,
        }

    local, domain = em.split("@", 1)
    is_disposable = domain in DISPOSABLE_DOMAINS
    is_free = domain in FREE_WEBMAIL_DOMAINS

    mx_valid: Optional[bool] = None
    mx_hosts: List[str] = []

    if is_disposable:
        mx_valid = False
    elif check_mx:
        now = time.time()
        cached = _mx_cache.get(domain)
        if cached and cached[0] > now:
            mx_valid = cached[1]["mx_valid"]
            mx_hosts = cached[1]["mx_hosts"]
        else:
            res = await asyncio.to_thread(_resolve_mx_sync, domain)
            _mx_cache[domain] = (now + _MX_TTL_SEC, res)
            mx_valid = res["mx_valid"]
            mx_hosts = res["mx_hosts"]

    conf = 0.72
    for prefix, weight in ROLE_CONFIDENCE.items():
        if local.startswith(prefix):
            conf = weight
            break
    if is_free:
        conf -= 0.18
    if is_disposable:
        conf = 0.0
    elif mx_valid is False:
        conf = 0.1
    elif mx_valid is True:
        conf = min(0.99, conf + 0.04)

    return {
        "email": em,
        "syntax_valid": True,
        "mx_valid": mx_valid,
        "mx_hosts": mx_hosts,
        "is_disposable": is_disposable,
        "is_free_webmail": is_free,
        "confidence": round(max(0.0, conf), 2),
    }


async def verify_emails_batch(emails: List[str], check_mx: bool = True, max_concurrency: int = 20) -> Dict[str, dict]:
    unique = list(dict.fromkeys(e.strip().lower() for e in emails if e and e.strip()))
    if not unique:
        return {}
    sem = asyncio.Semaphore(max(1, max_concurrency))

    async def _one(em: str) -> Tuple[str, dict]:
        async with sem:
            return em, await verify_email_address(em, check_mx=check_mx)

    pairs = await asyncio.gather(*(_one(e) for e in unique))
    return dict(pairs)


async def lookup_gleif_lei(
    client: httpx.AsyncClient,
    company_name: str,
    timeout: float = 4.0,
) -> Optional[str]:
    """
    Checks the free, public Global Legal Entity Identifier Foundation (GLEIF) API
    to confirm whether a buyer is a registered corporate entity (no API key needed).
    """
    key = (company_name or "").strip().lower()
    if len(key) < 4:
        return None
    now = time.time()
    cached = _gleif_cache.get(key)
    if cached and cached[0] > now:
        return cached[1]

    try:
        resp = await client.get(
            "https://api.gleif.org/api/v1/lei-records",
            params={"filter[entity.legalName]": company_name, "page[size]": 1},
            timeout=timeout,
        )
        if resp.status_code != 200:
            _gleif_cache[key] = (now + _GLEIF_TTL_SEC, None)
            return None
        items = resp.json().get("data") or []
        lei = items[0].get("id") if items else None
        _gleif_cache[key] = (now + _GLEIF_TTL_SEC, lei)
        return lei
    except Exception:
        _gleif_cache[key] = (now + 600, None)
        return None
