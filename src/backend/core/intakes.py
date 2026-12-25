"""Dynamic intake calendar. Never hardcode a season list: a past
intake in the picker (Fall 2026 shown in Dec 2026) destroys trust.
Intakes start Spring Jan, Summer May, Fall Sep. Only intakes at
least LEAD_MONTHS ahead are offered, applications need lead time."""
from __future__ import annotations
import re
from datetime import date

SEASONS = [("Spring", 1), ("Summer", 5), ("Fall", 9)]
LEAD_MONTHS = 4

def _add_months(d: date, months: int) -> date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    return date(y, m, 1)

def future_intakes(today: date | None = None, count: int = 6) -> list[str]:
    # Clamp: count<=0 returned [] (callers index [0]/[-1]) and a huge
    # count is an unbounded loop. The picker only ever needs a few.
    count = max(1, min(int(count or 6), 24))
    today = today or date.today()
    earliest = _add_months(date(today.year, today.month, 1), LEAD_MONTHS)
    out, year = [], earliest.year - 1
    while len(out) < count:
        year += 1
        for name, month in SEASONS:
            start = date(year, month, 1)
            if start >= earliest:
                out.append(f"{name} {year}")
                if len(out) == count:
                    return out
    return out

def parse_intake(value: str) -> date | None:
    if not isinstance(value, str):
        return None
    # ASCII digits only: \d also matches e.g. Arabic-Indic digits and
    # int() parses them, so "Fall <arabic 2027>" slipped through as a
    # real intake. Year 0000 crashed date() -> HTTP 500 on search
    # (lane A fuzz); bound the year to a plannable range instead.
    m = re.fullmatch(r"(Spring|Summer|Fall|Winter|Autumn)\s+([0-9]{4})",
                     value.strip(), re.I)
    if not m:
        return None
    year = int(m.group(2))
    if not 2000 <= year <= 2100:
        return None
    month = {"spring": 1, "summer": 5, "fall": 9, "autumn": 9, "winter": 1}[m.group(1).lower()]
    return date(year, month, 1)

def intake_error(value: str, today: date | None = None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return "Pick a target intake"
    start = parse_intake(value)
    if start is None:
        return "Pick a target intake from the list"
    today = today or date.today()
    if start <= date(today.year, today.month, 1):
        return f"{value} has already started. Pick a future intake."
    if start < _add_months(date(today.year, today.month, 1), LEAD_MONTHS):
        return f"{value} is too soon to apply for. Pick {future_intakes(today)[0]} or later."
    # Upper bound (live-test lane B): "Fall 2099" was accepted and
    # ranked. Only intakes inside the offered picker window are
    # plannable; anything past the last offered intake is rejected
    # with the same pick-from-list guidance.
    offered = future_intakes(today)
    last_offered = parse_intake(offered[-1])
    if last_offered is not None and start > last_offered:
        return (f"Pick a target intake from the list "
                f"({offered[0]} to {offered[-1]}).")
    return None
