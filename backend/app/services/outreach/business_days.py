# backend/app/services/outreach/business_days.py
from datetime import datetime, timedelta, timezone

# Countries operating Sunday–Thursday workweek (weekend = Fri/Sat)
FRI_SAT_WEEKEND_COUNTRIES = {
    "egypt", "saudi arabia", "united arab emirates", "uae", "jordan", "kuwait", "qatar", "oman", "bahrain",
}

# Approximate standard UTC offsets for target export markets (keeps zero extra tz deps)
COUNTRY_UTC_OFFSET_HOURS = {
    "nigeria": 1.0,
    "tanzania": 3.0,
    "kenya": 3.0,
    "uganda": 3.0,
    "ethiopia": 3.0,
    "south africa": 2.0,
    "egypt": 2.0,
    "ghana": 0.0,
    "morocco": 1.0,
    "brazil": -3.0,
    "mexico": -6.0,
    "colombia": -5.0,
    "usa": -5.0,
    "germany": 1.0,
    "poland": 1.0,
    "türkiye": 3.0,
    "turkey": 3.0,
    "united arab emirates": 4.0,
    "saudi arabia": 3.0,
    "pakistan": 5.0,
    "bangladesh": 6.0,
    "indonesia": 7.0,
    "viet nam": 7.0,
    "vietnam": 7.0,
    "thailand": 7.0,
    "malaysia": 8.0,
    "india": 5.5,
}


def weekend_weekdays_for_country(country: str) -> set[int]:
    """Python weekday() ints: Mon=0 ... Fri=4, Sat=5, Sun=6."""
    if (country or "").strip().lower() in FRI_SAT_WEEKEND_COUNTRIES:
        return {4, 5}  # Friday & Saturday
    return {5, 6}  # Saturday & Sunday


def is_business_day(dt: datetime, country: str = "") -> bool:
    return dt.weekday() not in weekend_weekdays_for_country(country)


def choose_gap_days(min_days: int, max_days: int, seed_int: int = 0) -> int:
    """Deterministically picks a gap in [min_days, max_days] (default 2-3 business days)."""
    lo = max(1, int(min_days))
    hi = max(lo, int(max_days))
    if lo == hi:
        return lo
    span = hi - lo + 1
    return lo + (abs(int(seed_int)) % span)


def add_business_days(
    start_utc: datetime,
    business_days: int,
    country: str = "",
    snap_to_business_hours: bool = True,
    minute_jitter: int = 0,
) -> datetime:
    """
    Adds `business_days` skipping weekends (Sat/Sun or Fri/Sat for MENA markets),
    and optionally schedules within local 09:30–16:00 business hours converted back to UTC.
    """
    if start_utc.tzinfo is None:
        start_utc = start_utc.replace(tzinfo=timezone.utc)
    offset_hrs = COUNTRY_UTC_OFFSET_HOURS.get((country or "").strip().lower(), 0.0)
    local_tz = timezone(timedelta(hours=offset_hrs))
    curr = start_utc.astimezone(local_tz)
    weekends = weekend_weekdays_for_country(country)

    added = 0
    while added < max(0, business_days):
        curr = curr + timedelta(days=1)
        if curr.weekday() not in weekends:
            added += 1

    # Also ensure start itself lands on a business day when business_days == 0
    while curr.weekday() in weekends:
        curr = curr + timedelta(days=1)

    if snap_to_business_hours:
        # Spread cleanly inside 09:30–15:59 local time
        if curr.hour < 9 or (curr.hour == 9 and curr.minute < 30) or curr.hour >= 16:
            jitter_mins = abs(minute_jitter) % 240  # 4h window
            curr = curr.replace(hour=9, minute=30, second=0, microsecond=0) + timedelta(minutes=jitter_mins)
        elif minute_jitter:
            curr = curr + timedelta(minutes=(abs(minute_jitter) % 15))

    return curr.astimezone(timezone.utc)


def business_days_between(start_dt: datetime, end_dt: datetime, country: str = "") -> int:
    """Counts business days strictly after start_dt up to and including end_dt's date."""
    if end_dt <= start_dt:
        return 0
    weekends = weekend_weekdays_for_country(country)
    curr = start_dt.date()
    target = end_dt.date()
    count = 0
    while curr < target:
        curr = curr + timedelta(days=1)
        if curr.weekday() not in weekends:
            count += 1
    return count
