# backend/app/services/outreach/draft_generator.py
import html
import re
from typing import Dict, List, Tuple

from pydantic import BaseModel, Field

from app.db.models import Buyer
from app.db.outreach_models import EmailCampaign, SenderProfile
from app.services.llm import _run_with_fallback, create_gemini_client
from app.services.outreach.personalization import (
    COUNTRY_MAIN_PORT,
    dedupe_notes,
    detect_product_form_cue,
    parse_contact_person,
)

PLACEHOLDER_RE = re.compile(r"(\[[A-Z][A-Z0-9_\s]{2,}\]|\{\{[^}]+\}\})")
SPAM_WORDS = (
    "act now", "100% free", "guaranteed profit", "risk-free", "urgent!!!",
    "buy now", "click here immediately", "limited time offer", "winner",
    "dear sir/madam", "dear sir or madam", "kindly revert",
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
    "excited to",
    "benchmark us against",
    "game-changer",
    "cutting-edge",
    "best-in-class",
    "one-stop shop",
)


class SingleTouchDraft(BaseModel):
    touch_number: int = Field(ge=1, le=5)
    subject: str = Field(description="Short human B2B subject (3-7 words, sentence case, no hype).")
    body_text: str = Field(description="Natural, conversational plain-text B2B email (45-100 words, zero fluff).")


class SequenceDraftPayload(BaseModel):
    touches: List[SingleTouchDraft] = Field(min_length=1, max_length=5)


class SingleRewritePayload(BaseModel):
    subject: str = Field(description="Rewritten short human subject line (3-7 words, sentence case).")
    body_text: str = Field(description="Rewritten plain-text email body (40-100 words, natural human tone).")


class SubjectVariantsPayload(BaseModel):
    subjects: List[str] = Field(min_length=3, max_length=5, description="Distinct concise B2B subject lines (3-7 words).")


class ReplyTriagePayload(BaseModel):
    intent: str = Field(description="One of: interested_rfq, specs_requested, wrong_contact, not_now, opt_out, general_question")
    confidence: float = Field(ge=0.0, le=1.0)
    summary: str = Field(description="One concise sentence explaining what the buyer is asking for.")
    recommended_crm_stage: str = Field(description="One of: Contacted, Quoted, Sample Sent, Closed/Opt-Out")
    suggested_subject: str = Field(description="Short reply subject keeping 'Re: ...'.")
    suggested_reply: str = Field(description="Natural 40-85 word human reply addressing the buyer's exact ask.")


def _format_email_paragraphs(text: str) -> str:
    """Normalizes LLM plain-text email formatting so greetings, paragraphs, bullets, and sign-offs always sit on clean lines."""
    if not text:
        return ""
    s = str(text)
    # Convert literal escaped newlines if an LLM double-escaped JSON output
    if "\\n" in s:
        s = s.replace("\\r\\n", "\n").replace("\\n", "\n")
    s = s.replace("\r\n", "\n").replace("\r", "\n").strip()

    # Put greeting on its own paragraph if glued to the first sentence (e.g., "Hi John, Came across...")
    s = re.sub(
        r"^((?:Hi|Hello|Dear)\s+[^,\n]{1,40},)[ \t]+(?=[A-Z0-9])",
        r"\1\n\n",
        s,
        count=1,
    )
    # Put sign-off on its own paragraph if glued to the previous sentence
    s = re.sub(
        r"([.?!])[ \t]+((?:Best(?: regards)?|Thanks|Regards|Warm regards|Cheers|Sincerely),)(?:[ \t]+|$)",
        r"\1\n\n\2\n",
        s,
    )
    # Put "Best, Name" on two lines when still on one line at the start of a line
    s = re.sub(
        r"(?m)^((?:Best(?: regards)?|Thanks|Regards|Warm regards|Cheers|Sincerely),)[ \t]+(?=\S)",
        r"\1\n",
        s,
    )
    # Ensure inline hyphen bullets break onto their own lines
    s = re.sub(r"(:)[ \t]+(-[ \t]+)", r"\1\n\2", s)
    # Clean trailing spaces and collapse excessive blank lines
    s = "\n".join(line.rstrip() for line in s.split("\n"))
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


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
    if subj.count("!") >= 1 or body.count("!") >= 3:
        warnings.append("Too many exclamation marks (feels promotional).")
    if PLACEHOLDER_RE.search(subj) or PLACEHOLDER_RE.search(body):
        warnings.append("Contains unreplaced placeholder token (e.g., [NAME] or {{var}}).")
    low_all = f"{subj} {body}".lower()
    found_spam = [w for w in SPAM_WORDS if w in low_all]
    if found_spam:
        warnings.append(f"Spam-trigger phrase(s): {', '.join(found_spam)}.")
    found_cliches = [p for p in AI_CLICHE_PHRASES if p in low_all]
    if found_cliches:
        warnings.append(f"Sounds AI/templated: {', '.join(found_cliches)}.")
    wc = len(body.split())
    if wc > 180:
        warnings.append(f"Body has {wc} words (shorter 50-110 word notes get better replies).")
    return warnings


def score_email_draft(
    subject: str,
    body_text: str,
    buyer_company: str = "",
    buyer_country: str = "",
    buyer_email: str = "",
    product_form_cue: str = "",
) -> Dict[str, object]:
    """Computes a 0-100 human-quality & personalization score alongside spam risk."""
    warnings = lint_email_draft(subject, body_text)
    subj = (subject or "").strip()
    body = (body_text or "").strip()
    low_all = f"{subj} {body}".lower()
    words = len(body.split())

    score = 72
    hits: List[str] = []

    short_co = _short_company_name(buyer_company).lower() if buyer_company else ""
    if short_co and short_co in low_all:
        score += 8
        hits.append("Mentions buyer company")

    name_hint, role = parse_contact_person(buyer_email)
    if name_hint and name_hint.lower() in low_all:
        score += 10
        hits.append(f"Greets {name_hint} personally")
    elif role in ("procurement", "md", "trade_desk"):
        score += 3
        hits.append(f"Role-tailored ({role.replace('_', ' ')})")

    if buyer_country and (buyer_country.lower() in low_all or COUNTRY_MAIN_PORT.get(buyer_country, "").split("/")[0].strip().lower() in low_all):
        score += 6
        hits.append("References local market/port")

    if product_form_cue and product_form_cue.split()[0].lower() in low_all:
        score += 5
        hits.append(f"Specific form ({product_form_cue})")

    if 45 <= words <= 125:
        score += 4
        hits.append(f"Ideal length ({words} words)")

    if "?" in body:
        score += 3
        hits.append("Low-friction question CTA")

    # Penalties
    for w in warnings:
        if "placeholder" in w.lower():
            score -= 28
        elif "spam-trigger" in w.lower():
            score -= 18
        elif "sounds ai" in w.lower():
            score -= 14
        elif "all caps" in w.lower():
            score -= 12
        else:
            score -= 6

    final = max(0, min(100, score))
    risk = "low" if final >= 78 and not any("spam" in x.lower() or "placeholder" in x.lower() for x in warnings) else ("medium" if final >= 55 else "high")
    return {
        "score": final,
        "spam_risk": risk,
        "word_count": words,
        "personalization_hits": hits,
        "warnings": warnings,
    }


def _short_company_name(name: str) -> str:
    cleaned = re.sub(
        r"\b(?:limited|ltd\.?|plc|pty|inc\.?|corp\.?|company|group|nigeria|south africa|tanzania|private)\b",
        "",
        name or "",
        flags=re.I,
    )
    cleaned = re.sub(r"\s*[-|:•]\s*$", "", cleaned)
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


def _build_signature(sender: SenderProfile) -> str:
    """Builds a credible, real-human signature block using extended SenderProfile fields."""
    if sender.signature and sender.signature.strip() and "Export Sales Team\nShubh Bhoomi" not in sender.signature:
        return sender.signature.strip()
    lines = ["Best,"]
    title = getattr(sender, "sender_title", "") or "Export Manager"
    name = (sender.sender_name or "Export Team").strip()
    lines.append(f"{name}, {title}" if name and name != "Export Sales Team" else f"{name} · {sender.company_name}")
    if name and name != "Export Sales Team":
        lines.append(sender.company_name)
    meta: List[str] = []
    wa = getattr(sender, "phone_whatsapp", "") or ""
    web = getattr(sender, "website_url", "") or ""
    if wa:
        meta.append(f"WA: {wa}")
    if web:
        meta.append(web.replace("https://", "").replace("http://", "").rstrip("/"))
    if meta:
        lines.append(" · ".join(meta))
    return "\n".join(lines)


def _greeting_for_buyer(buyer: Buyer) -> Tuple[str, str, str]:
    """Returns (greeting_line, first_name_hint, role_tag)."""
    email = getattr(buyer, "primary_email", "") or ""
    first_name, role = parse_contact_person(email)
    short_co = _short_company_name(buyer.company_name)
    if first_name:
        return f"Hi {first_name},", first_name, role
    if role == "md":
        return f"Hi {short_co} leadership,", "", role
    if role == "procurement":
        return f"Hi {short_co} procurement team,", "", role
    if role == "trade_desk":
        return f"Hi {short_co} trade desk,", "", role
    return f"Hi {short_co} team,", "", role


def _buyer_context_block(buyer: Buyer) -> Dict[str, str]:
    """Extracts crisp buyer-specific evidence from DB columns + cached enrichment."""
    meta = getattr(buyer, "scrape_meta_json", None) or {}
    enrich = meta.get("enrichment") if isinstance(meta, dict) else {}
    enrich = enrich if isinstance(enrich, dict) else {}
    form_cue = (
        enrich.get("product_form_cue")
        or detect_product_form_cue(
            getattr(buyer, "verification_source_url", "") or "",
            dedupe_notes(getattr(buyer, "buyer_fit_notes", "") or ""),
            getattr(buyer, "company_name", "") or "",
        )
        or "caustic soda flakes"
    )
    icebreaker = enrich.get("icebreaker") or ""
    site_desc = enrich.get("site_description") or ""
    product_snippet = enrich.get("product_page_snippet") or ""
    return {
        "form_cue": form_cue,
        "icebreaker": icebreaker,
        "site_desc": site_desc[:180],
        "product_snippet": product_snippet[:180],
    }


def _build_industry_human_drafts(
    buyer: Buyer,
    campaign: EmailCampaign,
    sender: SenderProfile,
    india_share_pct: float,
) -> List[dict]:
    """
    Human-written, buyer-specific 5-touch outreach sequences.
    Uses extracted person name, verified product form, site evidence, and credible sender details.
    """
    short_co = _short_company_name(buyer.company_name)
    country = buyer.country
    port = COUNTRY_MAIN_PORT.get(country, country)
    ctx = _buyer_context_block(buyer)
    product = ctx["form_cue"] if "caustic" in ctx["form_cue"].lower() or "gum" in ctx["form_cue"].lower() else (
        campaign.product_name.replace("Solid ", "").split("(")[0].strip() or f"HS {campaign.hs_code}"
    )
    product_cap = product[0].upper() + product[1:] if product else f"HS {campaign.hs_code}"
    hs = campaign.hs_code
    bucket = _detect_industry_bucket(buyer.industry_sector or "", buyer.company_name or "")
    greeting, first_name, role = _greeting_for_buyer(buyer)
    sig = _build_signature(sender)
    load_port = (sender.ports_of_loading or "Mundra").split(",")[0].strip()
    moq = getattr(sender, "moq", "") or "1 × 20-ft FCL"
    lead_time = getattr(sender, "lead_time", "") or "7–10 days to vessel loading"
    payment = getattr(sender, "payment_terms", "") or "T/T or LC at sight"
    clean_notes = dedupe_notes(buyer.buyer_fit_notes or "").lower()

    gum_note = (
        "\n\nAlso saw you overlap with gum powder lines — happy to consolidate both if useful."
        if "gum powder overlap" in clean_notes
        else ""
    )
    evidence_hook = (
        f"Came across {short_co} in {country} — {ctx['icebreaker'][0].lower() + ctx['icebreaker'][1:]}"
        if ctx["icebreaker"]
        else f"Came across {short_co}'s listing for {product} in {country}."
    )
    role_ask = (
        "Not trying to replace your main supplier — worth sending our latest spec sheet and CFR quote so you have a direct backup on file?"
        if role in ("md", "trade_desk")
        else f"Are you importing {product} directly from India right now, or buying locally in {country}?"
    )

    if bucket == "soap_detergent":
        subj = f"{product_cap} — {port} supply"
        t1 = (
            f"{greeting}\n\n"
            f"{evidence_hook} {role_ask}\n\n"
            f"We ship low-dust {product} (HS {hs}) out of {load_port} in moisture-lined bags so soap & detergent lines avoid caking in humid storage. "
            f"MOQ starts at {moq}, with batch COA + SGS ready before dispatch.\n\n"
            f"Happy to share this week's indicative CFR {port} rate if helpful?\n\n{sig}"
        )
        t2_angle = (
            f"Two practical points soap makers check first on {product}:\n"
            f"- Low carbonate & moisture (consistent batching, less waste)\n"
            f"- Loading window: {lead_time} ({payment})\n\n"
            f"Reply with your rough monthly tonnage and I'll send one clean landed CFR {port} number."
        )
    elif bucket == "edible_oil":
        subj = f"Refining-grade {product} — {port}"
        t1 = (
            f"{greeting}\n\n"
            f"{evidence_hook}\n\n"
            f"In edible oil refining, high iron or chloride readings or a late vessel become expensive fast. "
            f"We ship {product} (HS {hs}) from {load_port} to {port} with batch-wise COA and pre-loading SGS inspection.{gum_note}\n\n"
            f"Should I send our current lab spec sheet for your QA team to keep on file?\n\n{sig}"
        )
        t2_angle = (
            f"Happy to share purity, Na2CO3, NaCl, and Fe readings plus our next sailing from {load_port} to {port} ({lead_time}).\n\n"
            f"Who handles raw material spec approvals on your side — this inbox or someone in plant QA?"
        )
    elif bucket == "water_mining":
        subj = f"Bulk {product} — {port}"
        t1 = (
            f"{greeting}\n\n"
            f"{evidence_hook}\n\n"
            f"We export fast-dissolving, low-insoluble {product} (HS {hs}) in {sender.packaging_specs} out of {load_port}, "
            f"with full SDS/COA paperwork ready for port clearance.{gum_note}\n\n"
            f"Are you taking quotes for upcoming monthly or quarterly requirements?\n\n{sig}"
        )
        t2_angle = (
            f"For water treatment and mining buyers we usually lock predictable {moq} slots with optional SGS before loading ({payment}).\n\n"
            f"If you're covered this month, I'm happy to quote ahead of your next tender window."
        )
    elif bucket == "textile_paper":
        subj = f"{product_cap} for {short_co}"
        t1 = (
            f"{greeting}\n\n"
            f"{evidence_hook}\n\n"
            f"Consistent alkali quality shows up right away in scouring, bleaching, and pulping. "
            f"We ship directly from {load_port} to {port} in double-lined bags built for coastal transit ({lead_time}).\n\n"
            f"Would a one-page spec sheet + indicative CFR {port} rate be useful as a secondary quote?\n\n{sig}"
        )
        t2_angle = (
            f"Even when mills have a steady supplier, most keep one direct Indian backup rate on file for {product} in case local stock or freight swings.\n\n"
            f"Okay to send this week's CFR {port} snapshot?"
        )
    elif bucket == "distributor":
        share_hint = (
            f"India supplies roughly {india_share_pct:.0f}% of {country}'s HS {hs} imports, "
            if india_share_pct >= 20
            else ""
        )
        subj = f"{product_cap} — direct India quote"
        t1 = (
            f"{greeting}\n\n"
            f"{evidence_hook} {share_hint}{role_ask}{gum_note}\n\n"
            f"We ship direct from {load_port} ({sender.packaging_specs}, {moq}) with clean CFR {port} pricing — no extra broker layers taking margin.\n\n"
            f"Worth sending over our latest spec sheet and indicative number?\n\n{sig}"
        )
        t2_angle = (
            f"For distributors in {country}, turnaround usually matters as much as price. "
            f"Share your preferred bag spec (25 kg vs 50 kg) and target port, and I'll reply with a firm quote + vessel ETD within 24 hours ({payment})."
        )
    else:
        subj = f"Quick question on {product}"
        t1 = (
            f"{greeting}\n\n"
            f"{evidence_hook} {role_ask}\n\n"
            f"We export out of {load_port} with {sender.certifications}, {sender.packaging_specs}, and {lead_time}.\n\n"
            f"Happy to send a one-page spec sheet and indicative CFR {port} rate if useful.\n\n{sig}"
        )
        t2_angle = (
            f"Keeping this brief — if you'd like a direct Indian benchmark rate for {product}, "
            f"just reply with your monthly tonnage or preferred port and I'll send numbers over."
        )

    touches = [
        (1, subj, t1),
        (2, f"Re: {subj}", f"{greeting}\n\n{t2_angle}\n\n{sig}"),
        (
            3,
            f"Re: {subj}",
            f"{greeting}\n\n"
            f"Quick offer that usually saves time: I can send our latest COA, MSDS, and container loading photos "
            f"so you can check grade and packing before we talk pricing.\n\n"
            f"Okay to send those here?\n\n{sig}",
        ),
        (
            4,
            f"Re: {subj}",
            f"{greeting}\n\n"
            f"Timing might just be off if you're already stocked for the quarter. "
            f"When do you normally open quotes for {product} so I can check back then instead?\n\n{sig}",
        ),
        (
            5,
            f"Re: {subj}",
            f"{greeting}\n\n"
            f"Last note from me so I don't clutter your inbox. "
            f"If someone else handles {product} sourcing at {short_co}, could you point me to their email? "
            f"Otherwise, thanks for reading and wishing you a solid quarter.\n\n{sig}",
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
    Generates natural, human-sounding 5-touch outreach sequence tailored to buyer's people,
    verified product form, and company evidence. Falls back cleanly to smart templates.
    """
    if not use_llm:
        drafts = _build_industry_human_drafts(buyer, campaign, sender, india_share_pct)
        return drafts, drafts[0]["model_used"] if drafts else "human_template"

    gemini_client = create_gemini_client()
    try:
        bucket = _detect_industry_bucket(buyer.industry_sector or "", buyer.company_name or "")
        port = COUNTRY_MAIN_PORT.get(buyer.country, buyer.country)
        greeting, first_name, role = _greeting_for_buyer(buyer)
        ctx = _buyer_context_block(buyer)
        sig = _build_signature(sender)
        moq = getattr(sender, "moq", "") or "1 x 20-ft FCL"
        lead_time = getattr(sender, "lead_time", "") or "7-10 days"
        payment = getattr(sender, "payment_terms", "") or "T/T or LC at sight"
        sample_policy = getattr(sender, "sample_policy", "") or "Batch COA & lab sample"

        prompt = (
            f"Write {campaign.max_touches} SHORT, HUMAN, conversational cold B2B export emails "
            f"that sound like a real Indian export manager writing to one specific buyer — NOT marketing copy.\n\n"
            f"Sender: {sender.company_name} ({sender.sender_name}, {getattr(sender, 'sender_title', 'Export Manager')}). "
            f"Ports: {sender.ports_of_loading}. Packing: {sender.packaging_specs}. Docs: {sender.certifications}. "
            f"MOQ: {moq}. Lead time: {lead_time}. Terms: {payment}. Samples: {sample_policy}.\n"
            f"Product: {campaign.product_name} (HS {campaign.hs_code}). Language: {campaign.language}. Tone: {campaign.tone}.\n\n"
            f"BUYER SPECIFICS (use these naturally!):\n"
            f"- Company: {buyer.company_name} | Country: {buyer.country} (port: {port}) | Sector: {buyer.industry_sector or bucket}\n"
            f"- Greeting to use verbatim: '{greeting}' (detected person='{first_name}', role='{role}')\n"
            f"- Verified product form cue: {ctx['form_cue']}\n"
            f"- Buyer site / product snippet: {ctx['product_snippet'] or ctx['site_desc'] or ctx['icebreaker']}\n"
            f"- Audit notes: {dedupe_notes(buyer.buyer_fit_notes or 'Bulk buyer')}\n"
            f"- India market share: {india_share_pct:.1f}%\n\n"
            f"Strict Anti-Spam & Anti-AI Rules:\n"
            f"- NEVER use: 'I hope this email finds you well', 'I am writing to introduce', 'look no further', "
            f"'seamlessly', 'leverage', 'synergy', 'unlock', 'delighted', 'excited', 'kindly revert', 'dear sir/madam'.\n"
            f"- Subject: 3-6 natural words (sentence case, NO ALL CAPS, NO exclamation marks). Touches 2-5 reuse 'Re: <Touch 1 subject>'.\n"
            f"- Body: 45-95 words ONLY. Touch 1 must reference the buyer's actual product form/site detail naturally.\n"
            f"- End each email with ONE low-friction question and this exact signature:\n{sig}\n"
            f"- FORMATTING: Use real newline characters (\\n\\n) for clean B2B paragraphs: greeting on line 1, blank line, 1-2 short paragraphs separated by blank lines, blank line, then the sign-off/signature on separate lines. NEVER return a single wall of text.\n"
            f"- ZERO placeholders like [Name] or {{var}}."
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
                "body_text": _format_email_paragraphs(t.body_text),
                "model_used": model_used,
                "lint_warnings": lint_email_draft(t.subject, _format_email_paragraphs(t.body_text)),
            })
        return out, model_used
    except Exception:
        drafts = _build_industry_human_drafts(buyer, campaign, sender, india_share_pct)
        return drafts, drafts[0]["model_used"] if drafts else "human_template"
    finally:
        if gemini_client is not None:
            gemini_client.close()


def regenerate_single_touch(
    buyer: Buyer,
    campaign: EmailCampaign,
    sender: SenderProfile,
    current_subject: str,
    current_body: str,
    touch_number: int,
    mode: str = "regenerate",
    angle: str = "backup_quote",
    target_language: str = "en",
) -> Dict[str, object]:
    """
    Rewrites a single touch or produces 3 subject variants.
    mode: regenerate | shorter | casual | formal | subjects | angle | translate
    """
    greeting, first_name, role = _greeting_for_buyer(buyer)
    ctx = _buyer_context_block(buyer)
    port = COUNTRY_MAIN_PORT.get(buyer.country, buyer.country)
    sig = _build_signature(sender)

    if mode == "subjects":
        gemini_client = create_gemini_client()
        try:
            prompt = (
                f"Generate 4 natural, non-spammy B2B email subject lines (3-6 words, sentence case, NO hype, NO exclamation marks) "
                f"for exporting {ctx['form_cue']} (HS {campaign.hs_code}) to {buyer.company_name} in {buyer.country} (port: {port}). "
                f"Current subject: {current_subject}"
            )
            res, model_used = _run_with_fallback(
                gemini_client=gemini_client,
                prompt=prompt,
                schema_cls=SubjectVariantsPayload,
                system_role="Return concise human B2B email subjects as valid json only.",
            )
            return {"subjects": [s.strip() for s in res.subjects], "model_used": model_used}
        except Exception:
            short_co = _short_company_name(buyer.company_name)
            return {
                "subjects": [
                    f"{ctx['form_cue'].capitalize()} — {port}",
                    f"Direct India quote for {short_co}?",
                    f"{short_co} · HS {campaign.hs_code} backup",
                    f"Quick question on {ctx['form_cue']}",
                ],
                "model_used": "human_template:subjects",
            }
        finally:
            if gemini_client is not None:
                gemini_client.close()

    instruction_map = {
        "regenerate": f"Write a fresh, sharper Touch {touch_number} version with a different opening line.",
        "shorter": "Cut this to 40-58 words max. Keep the personal detail, one value line, and one question.",
        "casual": "Make this warmer and more conversational, like a brief founder-to-buyer note.",
        "formal": "Make this crisp, respectful, procurement-ready without sounding stiff or robotic.",
        "angle": f"Reframe around the '{angle}' angle (backup_quote=secondary Indian backup, coa_specs=lab specs & SGS quality, price_margin=direct-from-port CFR savings, sample_pack=lab sample & packing photos).",
        "translate": f"Translate naturally into business language '{target_language}' (keep company/port names accurate and tone natural).",
    }
    mode_instruction = instruction_map.get(mode, instruction_map["regenerate"])

    gemini_client = create_gemini_client()
    try:
        prompt = (
            f"Rewrite ONE cold B2B export email (Touch {touch_number}) following this instruction: {mode_instruction}\n\n"
            f"Buyer: {buyer.company_name} ({buyer.country}, port {port}, sector {buyer.industry_sector})\n"
            f"Greeting: {greeting} | Product cue: {ctx['form_cue']}\n"
            f"Current Subject: {current_subject}\n"
            f"Current Body:\n{current_body}\n\n"
            f"Keep signature:\n{sig}\n"
            f"FORMATTING: Use real blank lines (\\n\\n) after the greeting, between short 1-2 sentence paragraphs, and before the sign-off/signature on separate lines. NEVER output one single block paragraph.\n"
            f"Rules: Zero AI clichés, zero placeholders, 35-100 words, one clear question."
        )
        res, model_used = _run_with_fallback(
            gemini_client=gemini_client,
            prompt=prompt,
            schema_cls=SingleRewritePayload,
            system_role="You are a practical Indian export manager editing cold B2B emails. Return valid json only.",
        )
        subj = res.subject.strip()
        body = _format_email_paragraphs(res.body_text)
        return {
            "subject": subj,
            "body_text": body,
            "model_used": model_used,
            "lint_warnings": lint_email_draft(subj, body),
        }
    except Exception:
        # Clean deterministic fallback rewrite
        subj = current_subject
        body = current_body
        if mode == "shorter":
            body = (
                f"{greeting}\n\n"
                f"Checking in quickly — we ship {ctx['form_cue']} (HS {campaign.hs_code}) from {sender.ports_of_loading.split(',')[0].strip()} to {port} with COA & SGS.\n\n"
                f"Worth sending this week's CFR {port} rate?\n\n{sig}"
            )
        elif mode == "angle" and angle == "coa_specs":
            subj = f"COA & specs — {ctx['form_cue']}"
            body = (
                f"{greeting}\n\n"
                f"Happy to send our latest batch COA, Na2CO3/NaCl/Fe specs, and MSDS for {ctx['form_cue']} so your QA team can verify grade before any pricing talk.\n\n"
                f"Okay to send those here?\n\n{sig}"
            )
        elif mode == "angle" and angle == "sample_pack":
            subj = f"Packing photos & sample — {port}"
            body = (
                f"{greeting}\n\n"
                f"We can share container loading photos (25 kg moisture-lined bags) and arrange a lab sample alongside our batch COA before you consider a trial FCL.\n\n"
                f"Would that help evaluate us?\n\n{sig}"
            )
        elif mode == "casual":
            body = (
                f"{greeting}\n\n"
                f"No long pitch — we export {ctx['form_cue']} direct out of India into {port}. "
                f"Just checking if you're open to seeing a backup quote next time you restock?\n\n{sig}"
            )
        return {
            "subject": subj,
            "body_text": body,
            "model_used": f"human_rewrite:{mode}",
            "lint_warnings": lint_email_draft(subj, body),
        }
    finally:
        if gemini_client is not None:
            gemini_client.close()


def classify_and_draft_reply(
    company_name: str,
    country: str,
    recipient_email: str,
    inbound_subject: str,
    inbound_body: str,
    sender: SenderProfile,
    product_name: str = "Caustic Soda Flakes",
) -> Dict[str, object]:
    """Classifies an inbound buyer reply and produces a crisp human draft response."""
    low = (inbound_body or "").lower()
    first_name, _ = parse_contact_person(recipient_email)
    greeting = f"Hi {first_name}," if first_name else f"Hi { _short_company_name(company_name) } team,"
    port = COUNTRY_MAIN_PORT.get(country, country)
    sig = _build_signature(sender)

    # Fast deterministic opt-out safety check
    if re.search(r"\b(?:unsubscribe|remove\s+me|stop\s+emailing|do\s+not\s+contact|opt[\s-]?out|take\s+us\s+off)\b", low):
        return {
            "intent": "opt_out",
            "confidence": 0.99,
            "summary": "Buyer requested removal from future outreach.",
            "recommended_crm_stage": "Closed/Opt-Out",
            "suggested_subject": f"Re: {inbound_subject}".replace("Re: Re: ", "Re: "),
            "suggested_reply": f"{greeting}\n\nUnderstood — I've removed you from our follow-up list immediately. Thanks for letting me know.\n\n{sig}",
            "model_used": "rule:opt_out",
        }

    gemini_client = create_gemini_client()
    try:
        prompt = (
            f"Classify this B2B export reply and write a brief, helpful human response.\n"
            f"Buyer: {company_name} ({country}, port {port}, email {recipient_email})\n"
            f"Product: {product_name}\n"
            f"Inbound Subject: {inbound_subject}\n"
            f"Inbound Body:\n{inbound_body}\n\n"
            f"Sender Signature:\n{sig}\n"
            f"Sender Terms: MOQ {getattr(sender, 'moq', '1x20ft FCL')}, {getattr(sender, 'lead_time', '7-10 days')}, {getattr(sender, 'payment_terms', 'T/T or LC at sight')}.\n"
            f"FORMATTING: Format suggested_reply with real blank lines (\\n\\n) after the greeting, between short paragraphs, and before the signature lines. Never write one giant paragraph."
        )
        res, model_used = _run_with_fallback(
            gemini_client=gemini_client,
            prompt=prompt,
            schema_cls=ReplyTriagePayload,
            system_role="You are an experienced export sales manager triaging buyer replies. Return valid json only.",
        )
        return {
            "intent": res.intent,
            "confidence": res.confidence,
            "summary": res.summary,
            "recommended_crm_stage": res.recommended_crm_stage,
            "suggested_subject": res.suggested_subject.strip(),
            "suggested_reply": _format_email_paragraphs(res.suggested_reply),
            "model_used": model_used,
        }
    except Exception:
        if any(k in low for k in ("quote", "price", "cfr", "cif", "fob", "fcl", "container", "ton", "moq")):
            return {
                "intent": "interested_rfq",
                "confidence": 0.88,
                "summary": "Buyer is requesting pricing / commercial quote or container details.",
                "recommended_crm_stage": "Quoted",
                "suggested_subject": f"Re: {inbound_subject}".replace("Re: Re: ", "Re: "),
                "suggested_reply": (
                    f"{greeting}\n\n"
                    f"Thanks for getting back! Glad to share our latest batch COA and an indicative CFR {port} offer for {product_name}.\n\n"
                    f"Could you confirm your target packing (25 kg vs 50 kg bags) and monthly/trial volume (MOQ {getattr(sender, 'moq', '1 × 20-ft FCL')}) so I quote the sharpest number?\n\n{sig}"
                ),
                "model_used": "rule:interested_rfq",
            }
        if any(k in low for k in ("coa", "msds", "sds", "spec", "sample", "certificate")):
            return {
                "intent": "specs_requested",
                "confidence": 0.85,
                "summary": "Buyer wants technical documentation (COA/MSDS/specs) or samples.",
                "recommended_crm_stage": "Sample Sent",
                "suggested_subject": f"Re: {inbound_subject}".replace("Re: Re: ", "Re: "),
                "suggested_reply": (
                    f"{greeting}\n\n"
                    f"Sending over our latest COA, MSDS/SDS, and packing details shortly. "
                    f"Once your QA team reviews, let me know if you'd like a lab sample or an indicative CFR {port} quote.\n\n{sig}"
                ),
                "model_used": "rule:specs_requested",
            }
        if any(k in low for k in ("wrong", "contact", "forward", "colleague", "handle")):
            return {
                "intent": "wrong_contact",
                "confidence": 0.82,
                "summary": "Buyer is redirecting to the right procurement contact.",
                "recommended_crm_stage": "Contacted",
                "suggested_subject": f"Re: {inbound_subject}".replace("Re: Re: ", "Re: "),
                "suggested_reply": f"{greeting}\n\nAppreciate the quick reply — I'll reach out to the colleague you mentioned and keep you off future follow-ups.\n\n{sig}",
                "model_used": "rule:wrong_contact",
            }
        return {
            "intent": "general_question",
            "confidence": 0.65,
            "summary": "Buyer replied with a general inquiry — review and respond directly.",
            "recommended_crm_stage": "Contacted",
            "suggested_subject": f"Re: {inbound_subject}".replace("Re: Re: ", "Re: "),
            "suggested_reply": f"{greeting}\n\nThanks for your reply! Happy to share our specs, next vessel window to {port}, or answer anything specific about {product_name}.\n\n{sig}",
            "model_used": "rule:general_question",
        }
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
