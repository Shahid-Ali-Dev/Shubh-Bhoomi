# backend/app/services/outreach/draft_generator.py
import html
import re
from typing import List, Tuple

from pydantic import BaseModel, Field

from app.db.models import Buyer
from app.db.outreach_models import EmailCampaign, SenderProfile
from app.services.llm import _run_with_fallback, create_gemini_client

PLACEHOLDER_RE = re.compile(r"(\[[A-Z][A-Z0-9_\s]{2,}\]|\{\{[^}]+\}\})")
SPAM_WORDS = (
    "act now", "100% free", "guaranteed profit", "risk-free", "urgent!!!",
    "buy now", "click here immediately", "limited time offer", "winner",
)
# Flags robotic AI clichés so reviewers immediately spot stiff copy
AI_CLICHE_PHRASES = (
    "hope this email finds you well",
    "i am writing to introduce",
    "look no further",
    "seamlessly",
    "unlock your",
    "leverage our",
    "synergy",
    "delighted to",
    "benchmark us against",
)

COUNTRY_MAIN_PORT = {
    "Nigeria": "Apapa / Tin Can",
    "Tanzania": "Dar es Salaam",
    "South Africa": "Durban",
    "Kenya": "Mombasa",
    "Egypt": "Alexandria",
    "Ghana": "Tema",
    "Morocco": "Casablanca",
    "Brazil": "Santos",
    "Indonesia": "Jakarta",
}


class SingleTouchDraft(BaseModel):
    touch_number: int = Field(ge=1, le=5)
    subject: str = Field(description="Short human B2B subject (3-7 words, sentence case, no hype).")
    body_text: str = Field(description="Natural, conversational plain-text B2B email (45-100 words, zero fluff).")


class SequenceDraftPayload(BaseModel):
    touches: List[SingleTouchDraft] = Field(min_length=1, max_length=5)


def lint_email_draft(subject: str, body_text: str) -> List[str]:
    warnings: List[str] = []
    subj = (subject or "").strip()
    body = (body_text or "").strip()
    if len(subj) < 5:
        warnings.append("Subject is too short (< 5 chars).")
    if len(subj) > 78:
        warnings.append("Subject exceeds 78 chars (may truncate in inbox).")
    if subj.isupper() and len(subj) > 8:
        warnings.append("Subject is ALL CAPS (spam filter risk).")
    if PLACEHOLDER_RE.search(subj) or PLACEHOLDER_RE.search(body):
        warnings.append("Contains unreplaced placeholder token (e.g., [NAME] or {{var}}).")
    low_all = f"{subj} {body}".lower()
    found_spam = [w for w in SPAM_WORDS if w in low_all]
    if found_spam:
        warnings.append(f"Spam-trigger phrase(s): {', '.join(found_spam)}.")
    found_cliches = [p for p in AI_CLICHE_PHRASES if p in low_all]
    if found_cliches:
        warnings.append(f"Sounds AI/templated: {', '.join(found_cliches)}.")
    if len(body.split()) > 180:
        warnings.append("Body exceeds 180 words (shorter notes get better B2B replies).")
    return warnings


def _short_company_name(name: str) -> str:
    cleaned = re.sub(
        r"\b(?:limited|ltd\.?|plc|pty|inc\.?|corp\.?|company|group|nigeria|south africa|tanzania)\b",
        "",
        name or "",
        flags=re.I,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,-|")
    return cleaned if len(cleaned) >= 3 else (name or "your team").strip()


def _detect_industry_bucket(sector: str, company: str = "") -> str:
    low = f"{sector} {company}".lower()
    if any(k in low for k in ("soap", "detergent", "laundry", "cleaning", "fmcg")):
        return "soap_detergent"
    if any(k in low for k in ("edible oil", "palm oil", "cooking oil", "sunflower", "oil refin")):
        return "edible_oil"
    if any(k in low for k in ("water", "mining", "mineral", "effluent", "wastewater")):
        return "water_mining"
    if any(k in low for k in ("textile", "dyeing", "pulp", "paper", "packaging")):
        return "textile_paper"
    if any(k in low for k in ("distribut", "trading", "import", "chemical", "supply", "commodit")):
        return "distributor"
    return "general"


def _build_industry_human_drafts(
    buyer: Buyer,
    campaign: EmailCampaign,
    sender: SenderProfile,
    india_share_pct: float,
) -> List[dict]:
    """
    Human-written, industry-specific 5-touch outreach sequences.
    Short, grounded in real plant/buyer pain points, zero fluff, zero AI clichés.
    """
    short_co = _short_company_name(buyer.company_name)
    country = buyer.country
    port = COUNTRY_MAIN_PORT.get(country, country)
    product = campaign.product_name.replace("Solid ", "").split("(")[0].strip() or f"HS {campaign.hs_code}"
    hs = campaign.hs_code
    bucket = _detect_industry_bucket(buyer.industry_sector or "", buyer.company_name or "")
    sig = sender.signature.strip()
    load_port = sender.ports_of_loading.split(",")[0].strip()
    gum_note = (
        "\n\nAlso saw you deal near gum powder lines — happy to quote both together if you consolidate."
        if "gum powder overlap" in (buyer.buyer_fit_notes or "").lower()
        else ""
    )

    # Industry-specific Touch 1 subject, opener & technical angle
    if bucket == "soap_detergent":
        subj = f"{product} for {short_co}'s production?"
        t1 = (
            f"Hi {short_co} team,\n\n"
            f"Quick question — do you import {product} (HS {hs}) directly, or buy locally in {country}?\n\n"
            f"We ship low-dust, uniform flakes out of {load_port} in moisture-lined 25 kg bags so soap and detergent lines don't deal with caking during humid storage. "
            f"Happy to send our latest COA and a realistic CFR {port} number to compare on your next restock.\n\n"
            f"Worth sending over?\n\n{sig}"
        )
        t2_angle = (
            f"Two things soap makers usually ask us first on {product}:\n"
            f"- Consistent flake thickness & low carbonate/moisture (less waste in batching)\n"
            f"- Tight palletized/bagged loading for 20-ft FCL into {port}\n\n"
            f"If you share a rough monthly volume, I'll put together one clean landed price — no back-and-forth."
        )
    elif bucket == "edible_oil":
        subj = f"Refining-grade {product} — {port}"
        t1 = (
            f"Hi {short_co} team,\n\n"
            f"Saw {short_co}'s edible oil refining work in {country}. When plants refine palm or sunflower oil, "
            f"a surprise batch delay or high iron/chloride reading in {product} becomes an expensive headache.\n\n"
            f"We ship from {load_port} into {port} with batch-wise COA and SGS inspection before loading. "
            f"Should I send our current spec sheet so your QA team has a backup Indian source on file?\n\n{sig}"
        )
        t2_angle = (
            f"Attaching our lab specs is usually the easiest first step for refineries. "
            f"We can share purity, Na2CO3, NaCl, and Fe levels plus our next vessel window from {load_port} to {port}.\n\n"
            f"Who handles technical approvals on your side — this inbox or someone in plant QA?"
        )
    elif bucket == "water_mining":
        subj = f"Bulk {product} supply into {port}"
        t1 = (
            f"Hi {short_co} team,\n\n"
            f"Reaching out because you work in water treatment / mining supply across {country}.\n\n"
            f"We export {product} (HS {hs}) in {sender.packaging_specs} out of {load_port} — fast dissolving, low insolubles, and full SDS/COA paperwork ready for port clearance.{gum_note}\n\n"
            f"Are you taking quotes for upcoming monthly or quarterly requirements?\n\n{sig}"
        )
        t2_angle = (
            "Just keeping this practical — for water and mining accounts we typically lock predictable 20-ft FCL slots "
            "with optional SGS inspection before dispatch.\n\n"
            "If you're covered for this month, happy to quote ahead of your next tender window."
        )
    elif bucket == "textile_paper":
        subj = f"{product} for {short_co}?"
        t1 = (
            f"Hi {short_co} team,\n\n"
            f"Textile and paper plants know how quickly {product} quality shows up in scouring, bleaching, or pulping.\n\n"
            f"We export directly from {load_port} to {port} with consistent purity across shipments and double-lined bags built for coastal transit. "
            f"Would a quick spec sheet + indicative CFR {port} rate be useful as a secondary quote?\n\n{sig}"
        )
        t2_angle = (
            f"Even if you already have a regular supplier, most mill buyers keep one verified Indian backup quote "
            f"for {product} in case freight or local stock swings.\n\n"
            f"Want me to send our latest CFR {port} snapshot?"
        )
    elif bucket == "distributor":
        share_hint = (
            f"India already accounts for roughly {india_share_pct:.0f}% of {country}'s HS {hs} imports, "
            if india_share_pct >= 20
            else ""
        )
        subj = f"Direct Indian {product} — {short_co}"
        t1 = (
            f"Hi {short_co} team,\n\n"
            f"{share_hint}so I figured it was worth checking if you're reviewing direct {product} quotes from India.{gum_note}\n\n"
            f"We ship straight from {load_port} in 20-ft containers ({sender.packaging_specs}) with clear CFR {port} pricing — no extra broker layers cutting into your margin.\n\n"
            f"Open to seeing this week's indicative rate?\n\n{sig}"
        )
        t2_angle = (
            f"For distributors in {country}, turnaround time usually matters as much as price. "
            f"Share your target port and bag spec (25 kg vs 50 kg), and I'll reply with a firm quote + vessel ETD inside 24 hours."
        )
    else:
        subj = f"Quick question on {product}"
        t1 = (
            f"Hi {short_co} team,\n\n"
            f"Are you currently sourcing {product} (HS {hs}) directly from India, or purchasing locally in {country}?\n\n"
            f"We export out of {load_port} with {sender.certifications} and {sender.packaging_specs}. "
            f"Happy to send a one-page spec sheet and indicative CFR {port} price if useful.\n\n{sig}"
        )
        t2_angle = (
            f"Keeping this brief — if you'd like to keep a direct Indian rate on file for {product}, "
            f"just reply with your monthly tonnage or preferred port and I'll send numbers over."
        )

    touches = [
        (1, subj, t1),
        (2, f"Re: {subj}", f"Hi {short_co} team,\n\n{t2_angle}\n\n{sig}"),
        (
            3,
            f"Re: {subj}",
            f"Hi {short_co} team,\n\n"
            f"One small thing that helps most buyers decide quickly: I can send our COA, MSDS, and sample packing photos "
            f"so you can check quality before we even talk orders.\n\n"
            f"Okay to send those here?\n\n{sig}",
        ),
        (
            4,
            f"Re: {subj}",
            f"Hi {short_co} team,\n\n"
            f"Timing might just be off right now if you're already stocked for the quarter. "
            f"When do you normally open quotes for {product} so I can check back then instead?\n\n{sig}",
        ),
        (
            5,
            f"Re: {subj}",
            f"Hi {short_co} team,\n\n"
            f"Last note from me so I don't clutter your inbox. "
            f"If someone else handles {product} imports at {short_co}, could you point me to the right email? "
            f"Otherwise, thanks for reading and wishing you a great quarter.\n\n{sig}",
        ),
    ]

    return [
        {
            "touch_number": t_num,
            "subject": s,
            "body_text": b,
            "model_used": f"human_template:{bucket}",
            "lint_warnings": lint_email_draft(s, b),
        }
        for t_num, s, b in touches[: campaign.max_touches]
    ]


def generate_sequence_drafts(
    buyer: Buyer,
    campaign: EmailCampaign,
    sender: SenderProfile,
    india_share_pct: float = 0.0,
    use_llm: bool = True,
) -> Tuple[List[dict], str]:
    """
    Generates natural, human-sounding 5-touch outreach sequence tailored to buyer's industry.
    Falls back cleanly to industry-specific human templates when LLM is disabled or rate-limited.
    """
    if not use_llm:
        drafts = _build_industry_human_drafts(buyer, campaign, sender, india_share_pct)
        return drafts, drafts[0]["model_used"] if drafts else "human_template"

    gemini_client = create_gemini_client()
    try:
        bucket = _detect_industry_bucket(buyer.industry_sector or "", buyer.company_name or "")
        port = COUNTRY_MAIN_PORT.get(buyer.country, buyer.country)
        prompt = (
            f"Write {campaign.max_touches} SHORT, HUMAN, conversational cold B2B export emails "
            f"that sound like a real Indian export manager — NOT marketing copy and NOT AI-generated.\n\n"
            f"Sender: {sender.company_name} ({sender.sender_name}), loading from {sender.ports_of_loading}, "
            f"packing: {sender.packaging_specs}, docs: {sender.certifications}.\n"
            f"Product: {campaign.product_name} (HS {campaign.hs_code}). Language: {campaign.language}.\n"
            f"Buyer: {buyer.company_name} | Country: {buyer.country} (port: {port}) | "
            f"Sector: {buyer.industry_sector or bucket} | Notes: {buyer.buyer_fit_notes or 'Bulk buyer'} | "
            f"India share: {india_share_pct:.1f}%.\n\n"
            f"Strict Anti-AI Rules:\n"
            f"- NEVER use: 'I hope this email finds you well', 'I am writing to introduce', 'look no further', "
            f"'seamlessly', 'leverage', 'synergy', 'unlock', 'delighted', 'excited', 'benchmark us'.\n"
            f"- Subject: 3-6 natural words (sentence case, no hype, no ALL CAPS). Touches 2-5 reuse 'Re: <Touch 1 subject>'.\n"
            f"- Body: 45-95 words ONLY. Speak to real {bucket.replace('_', ' ')} concerns (caking/moisture/purity/QA specs/port margin/vessel timing).\n"
            f"- End each email with ONE low-friction question and this exact signature:\n{sender.signature}\n"
            f"- ZERO placeholders like [Name], NO exaggerations."
        )
        payload, model_used = _run_with_fallback(
            gemini_client=gemini_client,
            prompt=prompt,
            schema_cls=SequenceDraftPayload,
            system_role="You are a practical Indian chemical export manager writing brief, human emails. Return valid json only.",
        )
        if len(payload.touches) < campaign.max_touches:
            raise ValueError(f"LLM returned {len(payload.touches)} touches instead of {campaign.max_touches}")
        out: List[dict] = []
        for idx, t in enumerate(payload.touches[: campaign.max_touches], start=1):
            out.append({
                "touch_number": idx,
                "subject": t.subject.strip(),
                "body_text": t.body_text.strip(),
                "model_used": model_used,
                "lint_warnings": lint_email_draft(t.subject, t.body_text),
            })
        return out, model_used
    except Exception:
        drafts = _build_industry_human_drafts(buyer, campaign, sender, india_share_pct)
        return drafts, drafts[0]["model_used"] if drafts else "human_template"
    finally:
        if gemini_client is not None:
            gemini_client.close()


def append_compliance_footer(body_text: str, sender: SenderProfile, unsubscribe_url: str) -> str:
    """Appends CAN-SPAM / B2B compliance physical address & one-click opt-out line."""
    footer = (
        f"\n\n---\n"
        f"{sender.company_name} · {sender.physical_address}\n"
        f"Not the right contact or prefer not to receive export inquiries? Unsubscribe: {unsubscribe_url}"
    )
    return body_text.rstrip() + footer


def format_plain_to_html(body_text: str) -> str:
    escaped = html.escape(body_text)
    paragraphs = [f"<p>{p.replace(chr(10), '<br>')}</p>" for p in escaped.split("\n\n") if p.strip()]
    return "".join(paragraphs)
