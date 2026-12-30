import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.async_scraper import (  # noqa: E402
    DomainRateLimiter,
    _is_path_disallowed_by_robots,
    _is_soft_403,
)
from app.services.scraper import (  # noqa: E402
    extract_contacts_from_plain_text,
    extract_structured_contacts,
)
from app.services.smart_extractor import JUNK_LIVE_BRAND_RE, is_noise_domain  # noqa: E402
from app.utils import check_public_url_safety, clean_extracted_email  # noqa: E402


def test_clean_extracted_email_strips_glued_digits():
    assert clean_extracted_email("555info@countrymaterial.com") == "info@countrymaterial.com"
    assert clean_extracted_email("255712345678sales@chemco.co.tz") == "sales@chemco.co.tz"
    assert clean_extracted_email("john.doe@examplecorp.com") == "john.doe@examplecorp.com"


def test_extract_contacts_from_plain_text_cleans_glued_email():
    ems = []
    phs = {}
    extract_contacts_from_plain_text("Call 555info@countrymaterial.com today", ems, phs, "Tanzania")
    assert "info@countrymaterial.com" in ems


def test_extract_structured_contacts_json_ld_and_escaped_next_json():
    html = (
        '<script type="application/ld+json">'
        '{"@type":"ContactPoint","email":"info@nakuruedibleoil.com","telephone":"+254-704-142-909"}'
        "</script>"
        '<script>self.__next_f.push([1,"{\\"email\\":\\"sales@jemaafrica.co.tz\\",\\"telephone\\":\\"+255719583299\\"}"])</script>'
        '<a href="https://wa.me/254722111222">WA</a>'
    )
    ems = []
    phs = {}
    extract_structured_contacts(html, ems, phs, "Kenya")
    assert "info@nakuruedibleoil.com" in ems
    assert "sales@jemaafrica.co.tz" in ems
    assert "254704142909" in phs
    assert "255719583299" in phs
    assert phs.get("254722111222") == "WA"


def test_robots_parser_rfc9309_fixes():
    # No User-agent: * group (only Googlebot) -> allowed per RFC 9309
    google_only = "User-agent: Googlebot\nAllow: /tanzania/\n"
    assert _is_path_disallowed_by_robots(google_only, "/") is False

    # Disallow: /? must NOT block root "/"
    wp_rules = "User-agent: *\nDisallow: /wp-admin/\nDisallow: /?\nDisallow: /?s=\n"
    assert _is_path_disallowed_by_robots(wp_rules, "/") is False
    assert _is_path_disallowed_by_robots(wp_rules, "/wp-admin/") is True

    # Explicit Disallow: / MUST block root "/"
    block_all = "User-agent: *\nDisallow: /\n"
    assert _is_path_disallowed_by_robots(block_all, "/") is True

    # Allow: / overrides Disallow: / on equal length
    allow_root = "User-agent: *\nDisallow: /\nAllow: /\n"
    assert _is_path_disallowed_by_robots(allow_root, "/") is False


def test_soft_403_catches_unicode_ellipsis_and_cf_challenge():
    assert _is_soft_403("<html><title>Just a moment\u2026</title></html>") is True
    assert _is_soft_403("<html><title>403 Access denied</title></html>") is True
    assert _is_soft_403("<html><body>Enable JavaScript and cookies to continue</body></html>") is True
    assert _is_soft_403("<html><title>Chemical Plus Ltd</title><body>Welcome</body></html>") is False


def test_domain_limiter_is_origin_scoped():
    limiter = DomainRateLimiter()
    limiter.mark_dead("https://example.co.ke/", ttl_sec=60.0)
    assert limiter.is_dead("https://example.co.ke/contact") is True
    assert limiter.is_dead("http://example.co.ke/") is False


def test_junk_live_brands_and_new_noise_domains():
    assert JUNK_LIVE_BRAND_RE.search("Create Next App")
    assert JUNK_LIVE_BRAND_RE.search("My Store")
    assert JUNK_LIVE_BRAND_RE.search("7factory- Responsive industry")
    assert not JUNK_LIVE_BRAND_RE.search("Shreeji Chemicals Ltd")
    assert is_noise_domain("https://www.furtherafrica.com/2024/test")
    assert is_noise_domain("https://www.zoomtanzania.net/dir/co")
    assert is_noise_domain("https://www.chemdmart.com/company")


def test_ssrf_guard_blocks_loopback_and_private():
    ok, reason = check_public_url_safety("http://127.0.0.1:8000/test")
    assert ok is False and reason == "ssrf_blocked"
    ok2, reason2 = check_public_url_safety("http://169.254.169.254/latest/meta-data/")
    assert ok2 is False and reason2 == "ssrf_blocked"
    ok3, reason3 = check_public_url_safety("http://localhost/admin")
    assert ok3 is False and reason3 in ("ssrf_blocked", "invalid_url")


def test_sheet_phone_escaping_and_hyperlink_sanitize():
    from app.services.sheets import _escape_phone_for_sheet, _preserve_sheet_cell
    from app.utils import sheets_hyperlink

    assert _escape_phone_for_sheet("+27 71 988 4161") == "'+27 71 988 4161"
    assert _escape_phone_for_sheet(2035305663) == "'+2035305663"
    assert _escape_phone_for_sheet("+20 103 443 1073\n+2035305663") == "'+20 103 443 1073\n+2035305663"
    assert _preserve_sheet_cell("+255 614 521 967", "Phone") == "'+255 614 521 967"
    assert _preserve_sheet_cell("+foo bar", "Buyer Fit / Notes") == "'+foo bar"
    hl = sheets_hyperlink("https://example.com/contact\n", "Contact\nPage")
    assert "\n" not in hl
    assert hl == '=HYPERLINK("https://example.com/contact", "Contact Page")'


def test_format_email_paragraphs_and_quick_draft_shape():
    from app.services.outreach.draft_generator import _format_email_paragraphs

    raw = "Hi John, Came across your chemical line.\\n\\nHappy to send specs and CFR quote? Best, Rahul Sharma"
    formatted = _format_email_paragraphs(raw)
    assert formatted.startswith("Hi John,\n\nCame across")
    assert "\n\nHappy to send specs" in formatted
    assert "\n\nBest,\nRahul Sharma" in formatted

    squashed = "Hi Sarah, We ship caustic soda flakes to Durban. Worth sending pricing? Best, Export Team"
    f2 = _format_email_paragraphs(squashed)
    assert f2.startswith("Hi Sarah,\n\nWe ship")
    assert "\n\nBest,\nExport Team" in f2


def test_send_passcode_strictly_required(monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.routers import outreach as outreach_router

    monkeypatch.setattr(outreach_router, "DEMO_RUN_PASSCODE", "secret-123")
    with pytest.raises(HTTPException) as exc1:
        outreach_router._verify_send_passcode("")
    assert exc1.value.status_code == 401

    with pytest.raises(HTTPException) as exc2:
        outreach_router._verify_send_passcode("wrong")
    assert exc2.value.status_code == 401

    # Matching password succeeds
    outreach_router._verify_send_passcode("secret-123")

    # Missing server password fails closed (503)
    monkeypatch.setattr(outreach_router, "DEMO_RUN_PASSCODE", "")
    with pytest.raises(HTTPException) as exc3:
        outreach_router._verify_send_passcode("anything")
    assert exc3.value.status_code == 503


def test_resolve_sender_email_ignores_example_placeholder(monkeypatch):
    from app.services.outreach import sequence_engine as se

    monkeypatch.setattr(se, "BREVO_SENDER_EMAIL", "real-sender@company.com")
    assert se.resolve_sender_email("exports@example.com") == "real-sender@company.com"
    assert se.resolve_sender_email("") == "real-sender@company.com"
    assert se.resolve_sender_email("custom@mybrand.com") == "custom@mybrand.com"
