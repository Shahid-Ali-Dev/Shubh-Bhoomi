# Deliverability, Follow-Up Safety & Compliance Guide

Before flipping `EMAIL_DRY_RUN=false` to send real B2B outreach emails through **Brevo**, complete this checklist:

## 1. Domain Authentication (DNS)
- **SPF:** Add Brevo's `include:spf.brevo.com` record on your sending domain.
- **DKIM:** Add the DKIM TXT records provided under **Brevo → Senders, Domains & Dedicated IPs**.
- **DMARC:** Start with `v=DMARC1; p=none; rua=mailto:dmarc@yourdomain.com`, then tighten to `p=quarantine` after monitoring.

## 2. Warmup & Daily Send Caps
- Keep `daily_send_cap` conservative on new domains: **Week 1: 15–20/day → Week 2: 30/day → Week 3+: 50–100/day**.
- Keep `per_domain_daily_cap=2` so you never flood multiple inboxes at the same buyer company.

## 3. Built-In Stop Conditions (Enforced Immediately Before Every Send)
1. **Reply detected** (webhook, `In-Reply-To` header match, or sender email match) → sequence marked `replied`, all remaining drafts cancelled.
2. **5 emails sent with no response** → sequence automatically marked `completed_no_reply` (never sends a 6th email).
3. **Hard bounce / spam complaint** → email added to global `suppression_list`, sequence stopped.
4. **Unsubscribe click** (`GET/POST /api/unsubscribe/{token}`, RFC 8058 one-click headers) or **opt-out keywords in reply** (`unsubscribe`, `remove me`, `stop emailing`, `opt out`) → suppressed globally and halted immediately.
5. **Manual pause** per sequence or across an entire campaign.

## 4. Business-Day Gap Rules
- Follow-ups wait **2–3 business days** (`min_business_days=2, max_business_days=3`).
- Skips **Saturday–Sunday** globally and **Friday–Saturday** for MENA markets (Egypt, UAE, Saudi Arabia, etc.).
- Schedules sends inside target country business hours (`09:30–16:00` local time) with per-sequence minute jitter.

## 5. Legal / Regulatory Compliance
- Every outgoing email appends your **physical postal address** (configured in `SenderProfile`) and a **one-click unsubscribe link** (CAN-SPAM, GDPR B2B legitimate-interest transparency, India DPDP best practices).
- Always run a full campaign cycle with `EMAIL_DRY_RUN=true` and `/api/outreach/demo/simulate-reply` before switching to live sends.

## 6. Automating the Scheduler Tick (Free Tier)
Call `POST /api/outreach/tick` with `X-Demo-Passcode` every 30–60 minutes from **GitHub Actions Cron** or an external scheduler (e.g., cron-job.org / n8n).

## 7. Brevo Webhook Setup
Point Brevo's Transactional Webhook URL to:
`https://<your-render-api>/api/outreach/webhooks/brevo`
and set `BREVO_WEBHOOK_SECRET` in both `.env` and header `X-Webhook-Secret`.
