# backend/tests/test_smart_extractor.py
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.smart_extractor import (  # noqa: E402
    classify_sector_deterministic,
    extract_candidates_deterministic,
    extract_clean_company_name,
)


def test_deterministic_extractor_filters_noise_and_extracts_buyers():
    snippets = [
        {
            "title": "Apex Soap & Chemicals Ltd | Industrial Caustic Soda Nigeria",
            "url": "https://www.apexsoap.com.ng/products/caustic-soda",
            "snippet": "Leading Lagos manufacturer importing caustic soda flakes 25kg. Email: procurement@apexsoap.com.ng",
        },
        {
            "title": "Top 10 Caustic Soda Importers in Nigeria 2024 Market Report",
            "url": "https://www.statista.com/caustic-soda-nigeria",
            "snippet": "Market size forecast and industry analysis for Nigeria.",
        },
        {
            "title": "Shandong Chemical Exporter - Bulk NaOH",
            "url": "https://www.shandongchem.cn/export-nigeria",
            "snippet": "Chinese manufacturer exporting caustic soda flakes to Nigeria.",
        },
        {
            "title": "Volza Nigeria Buyers Directory",
            "url": "https://www.volza.com/p/caustic-soda/buyers/nigeria/",
            "snippet": "Shipment data for Nigeria buyers.",
        },
        {
            "title": "Delta Industrial Supplies",
            "url": "https://deltaindustrial.ng/about",
            "snippet": "Water treatment and chemical distributor in Port Harcourt, Nigeria.",
        },
        {
            "title": "Delta Industrial - Contact Page",
            "url": "https://deltaindustrial.ng/contact",
            "snippet": "Duplicate domain should be skipped cleanly.",
        },
    ]

    confident, _ambig = extract_candidates_deterministic(
        snippets=snippets,
        country_name="Nigeria",
        product_keywords=("caustic soda", "sodium hydroxide", "naoh"),
        seen_domains=set(),
        seen_names=set(),
        timestamp="2026-12-29 12:00 UTC",
    )

    names = [c["Company Name"] for c in confident]
    assert len(confident) == 2
    assert any("Apex" in n for n in names)
    assert any("Delta" in n for n in names)
    apex = next(c for c in confident if "Apex" in c["Company Name"])
    assert apex["_seed_contact"] == "procurement@apexsoap.com.ng"
    assert apex["Industry Sector"] == "Soap & Detergent Manufacturer"
    assert apex["_extraction_method"] == "deterministic"


def test_clean_company_name_and_sector_classifier():
    assert extract_clean_company_name("Welcome to Kano Chemicals Ltd | Home", "https://kanochem.ng") == "Kano Chemicals Ltd"
    assert extract_clean_company_name("SAR Nigeria Limited &#8211; Home", "https://sarindustriesnigeria.com") == "SAR Nigeria Limited"
    assert extract_clean_company_name("Home", "https://beta-oils.co.tz") == "Beta Oils"
    assert classify_sector_deterministic("Edible oil refinery using palm oil and sunflower oil") == "Edible Oil Refinery"
    assert classify_sector_deterministic("Municipal water treatment and gold mining reagents") == "Water Treatment & Mining"
    # Chemical distributor mentioning soap/detergent end-use should stay Bulk Chemical Distributor
    assert classify_sector_deterministic("We sell caustic soda for soap and detergent", company_name="Richbay Chemicals", url="https://richbay.co.za") == "Bulk Chemical Distributor"


def test_real_world_qa_filters_and_phone_email_guards():
    from app.services.scraper import SiteContactParser
    from app.utils import is_valid_email, normalize_phone_digits

    # Placeholder emails blocked
    assert is_valid_email("musa@company.com") is False
    assert is_valid_email("procurement@acmesoap.co.za") is True

    # Garbage / concatenated phones blocked
    assert normalize_phone_digits("+9901010000888", "South Africa") == ""
    assert normalize_phone_digits("+27687675997224", "South Africa") == ""
    assert normalize_phone_digits("+91922700760024", "Tanzania") == ""
    assert normalize_phone_digits("+27 11 568 2632", "South Africa") == "27115682632"

    # non-contact product category must NOT be grabbed as Contact Page
    p = SiteContactParser("https://www.chemicalplus.co.za/", "South Africa")
    p.feed('<a href="/product-category/infrared-thermometers-non-contact/">Non-contact</a><a href="/contact-us/">Contact Us</a>')
    assert len(p.contact_links) == 1
    assert "contact-us" in p.contact_links[0][1]

    # Real noisy URLs rejected deterministically
    noisy = [
        {"title": "Caustic Soda Business Plan Nigeria", "url": "https://startuptipsdaily.com/caustic-soda-business-plan/", "snippet": "Nigeria caustic soda"},
        {"title": "Feasibility Report", "url": "https://foramfera.com/marketresearchreports/caustic-soda/", "snippet": "Nigeria caustic soda"},
        {"title": "Mandok Chemicals", "url": "https://directory.africa-business.com/business/e50f/MANDOK", "snippet": "Nigeria caustic soda"},
        {"title": "TrendEconomy Open Data Portal", "url": "https://trendeconomy.com/data/commodity_h2/281511", "snippet": "Tanzania 281511"},
        {"title": "Brenntag Malaysia Caustic Soda", "url": "https://www.brenntag.com/en-my/products/caustic-soda.html", "snippet": "Tanzania caustic soda"},
        {"title": "GEA Chemical Refining", "url": "https://www.gea.com/en/food/chemical-refining/", "snippet": "Tanzania edible oil"},
    ]
    conf, _ = extract_candidates_deterministic(
        noisy, "Tanzania", ("caustic soda", "sodium hydroxide"), set(), set(), "2026-12-29 17:00 UTC"
    )
    assert len(conf) == 0
