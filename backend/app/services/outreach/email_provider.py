# backend/app/services/outreach/email_provider.py
import uuid
from dataclasses import dataclass
from typing import Dict, List, Optional, Protocol

import httpx

from app.config import BREVO_API_KEY, BREVO_SENDER_EMAIL, BREVO_SENDER_NAME, EMAIL_DRY_RUN


@dataclass
class SendResult:
    ok: bool
    provider: str
    message_id: str = ""
    error: str = ""


class EmailProvider(Protocol):
    name: str

    def send_email(
        self,
        *,
        sender_name: str,
        sender_email: str,
        reply_to_email: str,
        to_email: str,
        to_name: str,
        subject: str,
        body_text: str,
        body_html: str,
        headers: Dict[str, str],
        tags: List[str],
    ) -> SendResult: ...


class DryRunEmailProvider:
    """Safe sandbox provider — logs synthetic message IDs without emailing external addresses."""
    name = "dry_run"

    def send_email(
        self,
        *,
        sender_name: str,
        sender_email: str,
        reply_to_email: str,
        to_email: str,
        to_name: str,
        subject: str,
        body_text: str,
        body_html: str,
        headers: Dict[str, str],
        tags: List[str],
    ) -> SendResult:
        msg_id = f"<dryrun-{uuid.uuid4().hex[:16]}@shubhbhoomi.local>"
        return SendResult(ok=True, provider="dry_run", message_id=msg_id)


class BrevoEmailProvider:
    """Brevo Transactional Email API v3 (free tier: 300 emails/day, webhooks + threading headers)."""
    name = "brevo"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def send_email(
        self,
        *,
        sender_name: str,
        sender_email: str,
        reply_to_email: str,
        to_email: str,
        to_name: str,
        subject: str,
        body_text: str,
        body_html: str,
        headers: Dict[str, str],
        tags: List[str],
    ) -> SendResult:
        if not self.api_key:
            return SendResult(ok=False, provider="brevo", error="BREVO_API_KEY not configured")

        eff_sender = (sender_email or BREVO_SENDER_EMAIL).strip()
        if not eff_sender:
            return SendResult(ok=False, provider="brevo", error="BREVO_SENDER_EMAIL not configured")

        payload: dict = {
            "sender": {"name": sender_name or BREVO_SENDER_NAME, "email": eff_sender},
            "to": [{"email": to_email, "name": to_name or to_email}],
            "subject": subject,
            "textContent": body_text,
            "htmlContent": body_html,
            "headers": headers,
            "tags": tags[:10],
        }
        if reply_to_email:
            payload["replyTo"] = {"email": reply_to_email}

        try:
            resp = httpx.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={
                    "api-key": self.api_key,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                json=payload,
                timeout=15.0,
            )
            if resp.status_code in (200, 201, 202):
                data = resp.json()
                return SendResult(ok=True, provider="brevo", message_id=str(data.get("messageId") or ""))
            return SendResult(ok=False, provider="brevo", error=f"HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as exc:
            return SendResult(ok=False, provider="brevo", error=str(exc)[:200])


def get_email_provider(campaign_dry_run: bool = True, override: Optional[EmailProvider] = None) -> EmailProvider:
    if override is not None:
        return override
    if campaign_dry_run or EMAIL_DRY_RUN or not BREVO_API_KEY:
        return DryRunEmailProvider()
    return BrevoEmailProvider(api_key=BREVO_API_KEY)
