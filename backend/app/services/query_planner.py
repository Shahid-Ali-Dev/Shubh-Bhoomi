# backend/app/services/query_planner.py
from typing import Dict, List

from app.config import COUNTRY_META, get_hs_preset

# Expanded industrial sectors & port hubs so 100-1,000+ unique domains can be discovered
SECTOR_EXPANSIONS: Dict[str, List[str]] = {
    "281511": [
        "soap detergent manufacturer",
        "edible oil refinery",
        "industrial chemical distributor",
        "water treatment chemical supplier",
        "textile dyeing bleaching mill",
        "pulp paper packaging mill",
        "mining mineral processing",
        "cleaning products FMCG manufacturer",
        "bulk raw materials importer",
        "alumina petrochemical industrial plant",
    ],
    "2840": [
        "glass container manufacturer",
        "ceramic tile sanitaryware factory",
        "fiberglass insulation manufacturer",
        "detergent laundry powder plant",
        "specialty fertilizer micronutrient supplier",
        "metallurgy foundry flux supplier",
        "industrial chemical distributor",
    ],
    "130120": [
        "food beverage ingredients distributor",
        "confectionery candy manufacturer",
        "soft drink flavor emulsion supplier",
        "pharmaceutical excipient importer",
        "printing ink adhesive manufacturer",
        "textile sizing chemical supplier",
    ],
}

COUNTRY_CITY_HUBS: Dict[str, List[str]] = {
    "Nigeria": ["Lagos", "Kano", "Ibadan", "Port Harcourt", "Aba", "Ogun", "Kaduna"],
    "Tanzania": ["Dar es Salaam", "Mwanza", "Arusha", "Tanga", "Dodoma", "Mbeya"],
    "South Africa": ["Johannesburg", "Durban", "Cape Town", "Pretoria", "Port Elizabeth"],
    "Kenya": ["Nairobi", "Mombasa", "Kisumu", "Nakuru", "Thika", "Eldoret"],
    "Egypt": ["Cairo", "Alexandria", "10th of Ramadan City", "Suez", "Port Said", "Giza"],
    "Ghana": ["Accra", "Tema", "Kumasi", "Takoradi"],
    "Morocco": ["Casablanca", "Tangier", "Rabat", "Agadir"],
    "Ethiopia": ["Addis Ababa", "Hawassa", "Adama", "Dire Dawa"],
    "Uganda": ["Kampala", "Jinja", "Entebbe"],
    "Brazil": ["Sao Paulo", "Santos", "Campinas", "Curitiba", "Rio de Janeiro"],
    "Indonesia": ["Jakarta", "Surabaya", "Bandung", "Medan", "Semarang"],
    "Viet Nam": ["Ho Chi Minh", "Hanoi", "Hai Phong", "Da Nang"],
    "Vietnam": ["Ho Chi Minh", "Hanoi", "Hai Phong", "Da Nang"],
    "Türkiye": ["Istanbul", "Izmir", "Bursa", "Gaziantep", "Kocaeli"],
    "Turkey": ["Istanbul", "Izmir", "Bursa", "Gaziantep", "Kocaeli"],
    "Malaysia": ["Kuala Lumpur", "Penang", "Johor Bahru", "Klang"],
    "Thailand": ["Bangkok", "Chonburi", "Rayong", "Samut Prakan"],
    "United Arab Emirates": ["Dubai", "Sharjah", "Abu Dhabi", "Jebel Ali"],
    "Bangladesh": ["Dhaka", "Chattogram", "Narayanganj", "Gazipur"],
    "Pakistan": ["Karachi", "Lahore", "Faisalabad", "Rawalpindi"],
    "Saudi Arabia": ["Riyadh", "Jeddah", "Dammam", "Jubail"],
    "Mexico": ["Mexico City", "Monterrey", "Guadalajara", "Queretaro"],
    "Colombia": ["Bogota", "Medellin", "Cali", "Barranquilla"],
    "Poland": ["Warsaw", "Krakow", "Gdansk", "Wroclaw"],
    "Germany": ["Hamburg", "Frankfurt", "Dusseldorf", "Munich"],
    "USA": ["Houston", "Chicago", "Newark", "Los Angeles", "Atlanta"],
}

# Lightweight local-language hints for higher recall in non-English trade hubs
LOCAL_LANG_TERMS: Dict[str, List[str]] = {
    "Brazil": ["distribuidora quimica", "importadora soda caustica"],
    "Mexico": ["distribuidor quimico", "importador productos quimicos"],
    "Colombia": ["distribuidor quimico", "importador materias primas"],
    "Morocco": ["distributeur produits chimiques", "importateur industriel"],
    "Egypt": ["chemical trading company", "industrial raw materials"],
    "Türkiye": ["kimya ithalat dagitim", "endustriyel kimyasal"],
    "Turkey": ["kimya ithalat dagitim", "endustriyel kimyasal"],
    "Indonesia": ["distributor bahan kimia industri", "importir bahan baku"],
}


def plan_country_queries(
    country_name: str,
    hs_code: str,
    product_name: str,
    target_buyers: int = 10,
    custom_sector_terms: str = "",
) -> List[str]:
    """
    Generates diverse, non-overlapping search queries scaled to target_buyers.
    For 3 buyers -> ~4 queries.
    For 50-200 buyers -> 20-50+ diverse sector × city × language × B2B doc queries.
    """
    preset = get_hs_preset(hs_code, product_name)
    search_term = preset["search_term"]
    short_term = preset["label"]
    if custom_sector_terms and custom_sector_terms.strip():
        raw_parts = (
            custom_sector_terms.split(",")
            if "," in custom_sector_terms
            else custom_sector_terms.split(";") if ";" in custom_sector_terms else [custom_sector_terms]
        )
        sectors = [p.strip() for p in raw_parts if p.strip()] + ["industrial chemical distributor", "bulk raw materials importer"]
    else:
        sectors = SECTOR_EXPANSIONS.get(
            hs_code,
            [s.strip() for s in preset["sector_terms"].split() if s.strip()] + ["industrial chemical distributor", "bulk raw materials importer"],
        )
    cities = COUNTRY_CITY_HUBS.get(country_name) or [
        c.strip() for c in COUNTRY_META.get(country_name, {}).get("cities", country_name).split("OR") if c.strip()
    ]

    # Estimate how many queries we need (~2-4 usable unique domains per query)
    desired_queries = max(4, min(60, int(target_buyers * 1.4) + 2))

    queries: List[str] = [
        f'{country_name} chemical distributor {search_term} bulk 25kg',
        f'{country_name} {sectors[0]} {short_term} official website',
        f'{country_name} bulk importer {short_term} contact email',
        f'{short_term} importers buyers {country_name} HS {hs_code}',
    ]

    # Sector × Country matrix
    for sec in sectors:
        queries.append(f'{country_name} {sec} {short_term} OR "{preset["product_keywords"][0]}"')
        queries.append(f'{country_name} {sec} raw materials contact "sales@" OR "info@"')

    # City × Sector matrix for large discovery runs (50-200 per country)
    for city in cities:
        queries.append(f'"{city}" {country_name} chemical supplier distributor {short_term}')
        queries.append(f'"{city}" {country_name} soap OR detergent OR industrial manufacturer')
        if len(cities) >= 4:
            for sec in sectors[:3]:
                queries.append(f'"{city}" {country_name} {sec}')

    # Trade & B2B document cues
    queries.extend([
        f'{country_name} {short_term} importer "procurement" OR "purchasing" -alibaba -indiamart',
        f'{country_name} industrial chemical importer "SDS" OR "COA" OR "25kg" -alibaba',
        f'{country_name} "{preset["product_keywords"][0]}" manufacturer factory contact -volza',
        f'{country_name} "sodium hydroxide" OR "caustic" supplier directory' if hs_code == "281511" else f'{country_name} "{short_term}" bulk supplier directory',
    ])

    # Local language expansion
    for local_term in LOCAL_LANG_TERMS.get(country_name, []):
        queries.append(f'{country_name} {local_term} {short_term}')

    # Deduplicate preserving order & cap to desired_queries
    seen = set()
    final: List[str] = []
    for q in queries:
        norm = " ".join(q.lower().split())
        if norm not in seen:
            seen.add(norm)
            final.append(q)
        if len(final) >= desired_queries:
            break
    return final
