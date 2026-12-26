"""Full cost breakup for one verified programme (phase 3).

Every line is labelled ``verified`` (published figure in the verified
record), ``estimate`` (derived: annualised, range midpoint, university
living estimate, or planning-rate conversion) or ``unknown`` (not in
the verified record; amount is None, never a guessed number).

The verified store today carries tuition, semester/mandatory fee,
a living/visa-proof basis and sometimes a deposit. It does not carry
rent/food/transport splits, insurance, visa/application fees or
flights, so those lines are honestly ``unknown`` until a verification
batch sources them. The known-cost subtotals therefore exclude those
lines and say so; they are not a full cost-of-attendance quote.
Deposits are shown but excluded from subtotals (they usually offset
tuition; counting both would double-count).

Conversions use the dated planning rates already in ``verified.py``
(EUR/GBP/CAD/AUD to INR, checked 24-25 Dec 2026; USD at the approx
budget rate). A converted figure is always an estimate carrying the
rate note. Unsupported currencies are not converted and never fall
back silently to INR.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import verified as v

# INR per one unit of currency. EUR/GBP/CAD/AUD are the verified
# planning rates; USD is the approx budget-comparison rate.
_RATES_INR: Dict[str, float] = {
    "INR": 1.0,
    "EUR": v.EUR_INR,
    "GBP": v.GBP_INR,
    "CAD": v.CAD_INR,
    "AUD": v.AUD_INR,
    "USD": v.USD_INR_BUDGET,
}
SUPPORTED_CURRENCIES = frozenset(_RATES_INR)
RATE_CHECKED_ON = "2026-12-25"
CONVERSION_NOTE = (
    "Converted at UniQ planning rates checked 24-25 Dec 2026 "
    "(EUR 1 = Rs 99, GBP 1 = Rs 119, CAD 1 = Rs 65, AUD 1 = Rs 60, "
    "USD 1 = about Rs 86). Estimate only; confirm the live rate "
    "before paying."
)


def convert(amount: float, from_currency: str,
            to_currency: str) -> Optional[float]:
    """Planning-rate conversion, or None for unsupported currencies."""
    src = (from_currency or "").upper()
    dst = (to_currency or "").upper()
    if src not in _RATES_INR or dst not in _RATES_INR:
        return None
    if src == dst:
        return float(amount)
    return float(amount) * _RATES_INR[src] / _RATES_INR[dst]


def _source_for(rec: Dict[str, Any], *keywords: str) -> Dict[str, Any]:
    for source in rec.get("sources") or []:
        group = str(source.get("field_group") or "").lower()
        if any(k in group for k in keywords) and source.get("url"):
            return {"sourceUrl": source["url"],
                    "checkedOn": source.get("checked_on")}
    return {"sourceUrl": rec.get("official_programme_url"),
            "checkedOn": rec.get("last_verified_on")}


def _line(key: str, label: str, amount: Optional[float], currency: str,
          period: Optional[str], basis: str, display: str, note: str,
          source: Dict[str, Any],
          student_currency: Optional[str]) -> Dict[str, Any]:
    line: Dict[str, Any] = {
        "key": key, "label": label, "amount": amount,
        "currency": currency if amount is not None else None,
        "period": period, "basis": basis, "display": display,
        "note": note, **source, "converted": None,
    }
    if amount is not None and student_currency \
            and student_currency.upper() != currency.upper():
        converted = convert(amount, currency, student_currency)
        if converted is not None:
            line["converted"] = {
                "amount": round(converted, 2),
                "currency": student_currency.upper(),
                "basis": "estimate", "note": CONVERSION_NOTE,
            }
    return line


def _unknown(key: str, label: str, note: str, rec: Dict[str, Any],
             student_currency: Optional[str]) -> Dict[str, Any]:
    return _line(key, label, None, "", None, "unknown",
                 "Unknown — not published in the verified record",
                 note, _source_for(rec), student_currency)


def cost_breakup(rec: Dict[str, Any],
                 student_currency: Optional[str] = None) -> Dict[str, Any]:
    """Labelled cost lines + known-cost subtotals for a verified record.

    Caller must only pass verified-status records; suspended records
    get no cost facts anywhere in phase 3.
    """
    currency = str(rec.get("tuition_currency")
                   or v._COUNTRY_CURRENCY.get(rec.get("country"), "")
                   or "").upper()
    costs = v.programme_costs(rec)
    lines: List[Dict[str, Any]] = []

    # Tuition ------------------------------------------------------------
    if v._is_number(rec.get("tuition_amount")):
        amount = float(rec["tuition_amount"])
        period = str(rec.get("tuition_period") or "")
        entry = rec.get("tuition_entry_year")
        applies = rec.get("tuition_applies_to")
        display = f"{currency} {amount:,.0f} {period.replace('-', ' ')}".strip()
        note = "Published tuition"
        if entry:
            note += f", entry {entry}"
        else:
            note += ", entry year not stated"
        if applies:
            note += f", applies to {applies}"
        note += ". Fees usually rise each year; confirm your intake fee."
        lines.append(_line("tuition", "Tuition", amount, currency,
                           period or None, "verified", display, note,
                           _source_for(rec, "fee"), student_currency))
    else:
        lines.append(_unknown(
            "tuition", "Tuition",
            "Tuition was not published on the official pages checked; "
            "confirm on the programme page. Never read as zero.",
            rec, student_currency))

    # Living basis + splits ---------------------------------------------
    living = rec.get("living_basis") if isinstance(
        rec.get("living_basis"), dict) else None
    parsed = v._living_amount(living.get("amount")) if living else None
    if living and parsed:
        amount, was_range = parsed
        living_currency = str(living.get("currency") or currency).upper()
        period = str(living.get("period") or "")
        kind = str(living.get("type") or "living basis")
        is_estimate = was_range or "estimate" in kind
        display = (f"{living_currency} {living.get('amount')} "
                   f"{period.replace('-', ' ')}").strip()
        if "visa" in kind or "blocked" in kind:
            note = ("Visa-proof / blocked-account floor published for "
                    "this programme. It is a proof floor, not actual "
                    "living cost in the city.")
        elif "estimate" in kind:
            note = "University/city living estimate, not a fixed charge."
        else:
            note = f"Living basis published as: {kind}."
        if was_range:
            note += (f" Published as a range; midpoint "
                     f"{living_currency} {amount:,.0f} used in subtotals.")
        lines.append(_line("living", "Living basis (total)", amount,
                           living_currency, period or None,
                           "estimate" if is_estimate else "verified",
                           display, note, _source_for(rec, "living"),
                           student_currency))
    else:
        lines.append(_unknown(
            "living", "Living basis (total)",
            "No living or visa-proof basis was published on the "
            "official pages checked; confirm on the programme page.",
            rec, student_currency))
    for key, label in (("living_rent", "Rent"),
                       ("living_food", "Food"),
                       ("living_transport", "Transport")):
        split = living.get(key.replace("living_", "")) if living else None
        if v._is_number(split):
            lines.append(_line(
                key, label, float(split),
                str(living.get("currency") or currency).upper(),
                str(living.get("period") or "") or None, "estimate",
                f"{currency} {float(split):,.0f}",
                "Part of the published living basis above; do not add "
                "it again to the living total.",
                _source_for(rec, "living"), student_currency))
        else:
            lines.append(_unknown(
                key, label,
                "No separate figure in the verified record; the living "
                "basis above is the only published living number.",
                rec, student_currency))

    # Insurance / visa / flight: not in the verified store yet ----------
    lines.append(_unknown(
        "insurance", "Health / travel insurance",
        "Not in the verified record. Insurance is usually mandatory; "
        "confirm the required cover and price on official pages.",
        rec, student_currency))
    lines.append(_unknown(
        "visa_application", "Visa and application fees",
        "Not in the verified record. Confirm current government and "
        "application fees on official pages before budgeting.",
        rec, student_currency))
    lines.append(_unknown(
        "flight", "Flight",
        "Not in the verified record; depends on your home city and "
        "travel date, so UniQ does not guess a fare.",
        rec, student_currency))

    # Deposit ------------------------------------------------------------
    if v._is_number(rec.get("deposit_amount")):
        amount = float(rec["deposit_amount"])
        dep_currency = str(rec.get("deposit_currency") or currency).upper()
        rule = str(rec.get("deposit_rule") or "").strip()
        lines.append(_line(
            "deposit", "Deposit", amount, dep_currency, "one-off",
            "verified", f"{dep_currency} {amount:,.0f} one-off",
            (f"Published deposit rule: {rule}. " if rule else "")
            + "Excluded from the subtotals below because deposits "
              "usually offset tuition; confirm the amount that "
              "applies to you before paying.",
            _source_for(rec, "fee"), student_currency))
    else:
        lines.append(_unknown(
            "deposit", "Deposit",
            "No deposit figure was published on the official pages "
            "checked; a deposit may still be asked for at offer stage.",
            rec, student_currency))

    # Semester / mandatory fee ------------------------------------------
    semester_fee = rec.get("semester_fee_amount")
    if not v._is_number(semester_fee) \
            and isinstance(rec.get("semester_fee"), dict):
        semester_fee = rec["semester_fee"].get("amount")
    if v._is_number(semester_fee):
        amount = float(semester_fee)
        fee_currency = str(rec.get("semester_fee_currency")
                           or currency).upper()
        lines.append(_line(
            "semester_fee", "Semester / mandatory fee", amount,
            fee_currency, "per-semester", "verified",
            f"{fee_currency} {amount:,.0f} per semester",
            "Mandatory fee published beside tuition; included in the "
            "subtotals below.",
            _source_for(rec, "fee"), student_currency))
    else:
        lines.append(_unknown(
            "semester_fee", "Semester / mandatory fee",
            "No semester/mandatory fee was published on the official "
            "pages checked"
            + ("; for Germany the subtotals stay unknown until it is "
               "confirmed, so they never understate cost."
               if rec.get("country") == "Germany" else "."),
            rec, student_currency))

    # Known-cost subtotals (tuition + semester fee + living only) -------
    unknown_keys = [line["key"] for line in lines
                    if line["basis"] == "unknown"]
    rate = _RATES_INR.get(currency)

    def _subtotal(inr_value: Optional[float], period: str,
                  ) -> Optional[Dict[str, Any]]:
        if inr_value is None or not rate:
            return None
        amount = inr_value / rate
        out: Dict[str, Any] = {
            "amount": round(amount, 2), "currency": currency,
            "period": period, "basis": "estimate",
            "includes": ["tuition", "semester_fee", "living"],
            "excludesUnknown": [k for k in unknown_keys
                                if k not in ("living_rent", "living_food",
                                             "living_transport")],
            "note": ("Known-cost subtotal from verified tuition, "
                     "semester fee and living basis only. Unknown "
                     "lines above (insurance, visa/application, "
                     "flight, deposit) are excluded, so this is not "
                     "a full cost-of-attendance quote."),
            "converted": None,
        }
        if student_currency and student_currency.upper() != currency:
            converted = convert(amount, currency, student_currency)
            if converted is not None:
                out["converted"] = {
                    "amount": round(converted, 2),
                    "currency": student_currency.upper(),
                    "basis": "estimate", "note": CONVERSION_NOTE,
                }
        return out

    return {
        "currency": currency,
        "lines": lines,
        "knownPerYear": _subtotal(costs["perYearInr"], "per-year"),
        "knownTotal": _subtotal(costs["totalProgrammeInr"], "total"),
        "durationYears": costs["durationYears"],
        "unknownKeys": unknown_keys,
        "rateNote": v.RATE_NOTE,
        "note": ("Each line is labelled verified, estimate or unknown. "
                 "Unknown means not published in the verified record, "
                 "never zero. Confirm every figure on the official "
                 "programme page before applying or paying."),
    }
