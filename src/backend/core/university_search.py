"""Search your own university (phase 3): verified + discovery layers.

Trust order is explicit in every result's ``state``:
1. ``verified-programme`` — deep verified record, official info,
   cost breakup, eligible for a match score with a profile.
2. ``suspended`` — searchable by name so the student gets an honest
   answer, but no score, no cost facts, official link only.
3. ``discovery-only`` — identity listing from the curated seed
   catalogue (name, country, city, official site). No programme
   facts, no fees, no deadlines, no percentage, and no checked date
   is invented: the seed carries none, so ``checkedOn`` is None and
   the note says identity is not yet verified-depth.

Discovery rows for an institution that already has a verified or
suspended programme are suppressed so the same university never
appears twice wearing two trust levels. Same-name institutions in
different countries stay separate. Fuzzy hits are suggestions only,
never silently substituted for the searched name.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import verified as v
from .cost_breakup import cost_breakup
from .database import UNIVERSITY_SEED

_COUNTRY_ALIASES = {
    "uk": "United Kingdom", "u.k.": "United Kingdom",
    "britain": "United Kingdom", "great britain": "United Kingdom",
    "england": "United Kingdom", "us": "USA", "u.s.": "USA",
    "u.s.a.": "USA", "united states": "USA",
    "united states of america": "USA", "america": "USA",
    "holland": "Netherlands", "deutschland": "Germany",
    "nz": "New Zealand", "aotearoa": "New Zealand",
}
# Search-only city spellings (diacritic folding handles München ->
# munchen; the seed city is the English "Munich").
_CITY_ALIASES = {"munchen": "munich", "koln": "cologne",
                 "wien": "vienna", "zurich": "zurich"}
_STOP = {"the", "of", "and", "for", "in", "at", "a", "an"}


def norm(text: Any) -> str:
    folded = unicodedata.normalize("NFKD", str(text or "")) \
        .encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", folded)).strip()


def _tokens(text: Any) -> List[str]:
    return [t for t in norm(text).split() if t not in _STOP]


def _acronym(name: str) -> str:
    return "".join(t[0] for t in _tokens(name) if t)


def _institution_key(name: Any, country: Any) -> Tuple[str, str]:
    """Dedupe key: parenthetical acronyms do not make a new university
    ("Technical University of Munich (TUM)" == seed "...Munich")."""
    base = re.sub(r"\([^)]*\)", " ", str(name or ""))
    return norm(base), norm(country)


def canonical_country(value: Optional[str]) -> Optional[str]:
    if not value or not str(value).strip():
        return None
    text = str(value).strip()
    return _COUNTRY_ALIASES.get(text.lower(), text)


def _match_rank(query_norm: str, query_tokens: List[str],
                institution: str, programme: str, city: str,
                country: str) -> Optional[int]:
    """Lower is better; None = no match. Exact institution first, then
    prefix, then all-token institution, programme, city/country."""
    inst = norm(institution)
    if not query_tokens:
        return None
    if inst == query_norm:
        return 0
    if inst.startswith(query_norm):
        return 1
    inst_tokens = set(_tokens(institution))
    if query_norm == _acronym(institution) and len(query_norm) >= 2:
        return 2
    if all(t in inst_tokens for t in query_tokens):
        return 3
    if any(t in inst_tokens for t in query_tokens) \
            and len(query_tokens) == 1:
        return 4
    prog_tokens = set(_tokens(programme))
    if all(t in prog_tokens | inst_tokens for t in query_tokens):
        return 5
    city_norm = _CITY_ALIASES.get(norm(city), norm(city))
    query_city = _CITY_ALIASES.get(query_norm, query_norm)
    if query_city and query_city == city_norm:
        return 6
    if all(t in set(_tokens(f"{institution} {programme} {city} {country}"))
           for t in query_tokens):
        return 7
    return None


def _verified_result(rec: Dict[str, Any]) -> Dict[str, Any]:
    costs = v.programme_costs(rec)
    window = rec.get("application_window") or {}
    window_text = "; ".join(
        str(window[k]) for k in ("opens", "closes", "pattern_note")
        if isinstance(window, dict) and window.get(k))
    return {
        "state": "verified-programme",
        "programmeId": rec.get("programme_id"),
        "institutionName": rec.get("institution_name"),
        "programmeName": rec.get("programme_name"),
        "degree": rec.get("degree"), "field": v.canonical_field(rec),
        "city": rec.get("city"), "campus": rec.get("campus"),
        "country": rec.get("country"),
        "officialUrl": rec.get("official_programme_url"),
        "status": rec.get("status"),
        "checkedOn": rec.get("last_verified_on"),
        "nextRecheckDue": rec.get("next_recheck_due"),
        "languageOfInstruction": rec.get("language_of_instruction"),
        "ieltsOverall": rec.get("ielts_overall"),
        "ieltsSubscoreMin": rec.get("ielts_subscore_min"),
        "englishCefr": rec.get("english_cefr"),
        "durationMonths": rec.get("duration_months"),
        "durationSemesters": rec.get("duration_semesters"),
        "intakes": list(rec.get("intakes") or []),
        "applicationWindow": window_text or None,
        "applicationRoute": rec.get("application_route"),
        "tuitionDisplay": costs["tuitionDisplay"],
        "livingDisplay": costs["livingDisplay"],
        "totalDisplay": costs["totalProgrammeDisplay"],
        "costBreakup": cost_breakup(rec),
        "matchScore": None,
        "matchNote": ("Fill your profile and request the match score "
                      "for this programme; search alone never invents "
                      "a percentage."),
        "note": ("Verified programme checked on official pages. "
                 "Confirm fees and requirements on the official page "
                 "before applying."),
    }


def _suspended_result(rec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "state": "suspended",
        "programmeId": rec.get("programme_id"),
        "institutionName": rec.get("institution_name"),
        "programmeName": rec.get("programme_name"),
        "degree": rec.get("degree"), "field": v.canonical_field(rec),
        "city": rec.get("city"), "campus": rec.get("campus"),
        "country": rec.get("country"),
        "officialUrl": rec.get("official_programme_url"),
        "status": rec.get("status"),
        "checkedOn": rec.get("last_verified_on"),
        "nextRecheckDue": rec.get("next_recheck_due"),
        "matchScore": None, "costBreakup": None,
        "note": ("This record is suspended in UniQ and is not ranked "
                 "as verified, so no fees, entry rules or match score "
                 "are shown. Use the official programme page."),
    }


def _discovery_result(row: Sequence[Any]) -> Dict[str, Any]:
    name, country, city, url, institution_type = row[:5]
    return {
        "state": "discovery-only",
        "programmeId": None,
        "institutionName": name,
        "programmeName": None, "degree": None, "field": None,
        "city": city, "campus": None, "country": country,
        "officialUrl": url, "institutionType": institution_type,
        "status": "discovery-only",
        "checkedOn": None, "nextRecheckDue": None,
        "matchScore": None, "costBreakup": None,
        "note": ("Discovery listing only: UniQ has this university in "
                 "its catalogue with its official site, but has not "
                 "verified its programmes, fees or entry rules yet, "
                 "so there is no match score. Visit the official "
                 "site or request verification."),
    }


def search_universities(query: str, country: Optional[str] = None,
                        limit: int = 20,
                        records: Optional[List[Dict[str, Any]]] = None,
                        seed: Optional[Sequence[Sequence[Any]]] = None,
                        ) -> Dict[str, Any]:
    """Search verified programmes, suspended records and the discovery
    catalogue by university/programme/city name."""
    q = str(query or "").strip()[:100]
    query_norm = norm(q)
    query_tokens = _tokens(q)
    limit = max(1, min(int(limit or 20), 50))
    wanted_country = canonical_country(country)
    if records is None:
        try:
            records = v.load_verified_programmes()
        except v.VerifiedDataError:
            records = []
    if seed is None:
        seed = UNIVERSITY_SEED

    def country_ok(value: Any) -> bool:
        return wanted_country is None or norm(value) == norm(wanted_country)

    ranked: List[Tuple[int, int, str, Dict[str, Any]]] = []
    represented = set()
    for rec in records:
        represented.add(_institution_key(rec.get("institution_name"),
                                         rec.get("country")))
        if not country_ok(rec.get("country")):
            continue
        rank = _match_rank(query_norm, query_tokens,
                           str(rec.get("institution_name") or ""),
                           f"{rec.get('programme_name') or ''} "
                           f"{v.canonical_field(rec)}",
                           str(rec.get("city") or ""),
                           str(rec.get("country") or ""))
        if rank is None:
            continue
        if rec.get("status") == "verified":
            ranked.append((0, rank, str(rec.get("institution_name")),
                           _verified_result(rec)))
        else:
            ranked.append((1, rank, str(rec.get("institution_name")),
                           _suspended_result(rec)))

    for row in seed:
        name, row_country, city = row[0], row[1], row[2]
        if _institution_key(name, row_country) in represented:
            continue
        if not country_ok(row_country):
            continue
        rank = _match_rank(query_norm, query_tokens, str(name), "",
                           str(city), str(row_country))
        if rank is None:
            continue
        ranked.append((2, rank, str(name), _discovery_result(row)))

    ranked.sort(key=lambda item: (item[0], item[1], item[2].lower()))
    results = [item[3] for item in ranked[:limit]]
    counts = {
        "verified": sum(1 for r in results
                        if r["state"] == "verified-programme"),
        "suspended": sum(1 for r in results if r["state"] == "suspended"),
        "discoveryOnly": sum(1 for r in results
                             if r["state"] == "discovery-only"),
        "total": len(results),
        "totalMatched": len(ranked),
    }

    suggestions: List[Dict[str, Any]] = []
    if not results and query_norm:
        names: Dict[str, Dict[str, Any]] = {}
        for rec in records:
            if country_ok(rec.get("country")):
                names.setdefault(norm(rec.get("institution_name")), {
                    "institutionName": rec.get("institution_name"),
                    "country": rec.get("country"),
                    "city": rec.get("city")})
        for row in seed:
            if country_ok(row[1]):
                names.setdefault(norm(row[0]), {
                    "institutionName": row[0], "country": row[1],
                    "city": row[2]})
        # Compare against the full name and each name token: a slip
        # like "Passu" is close to the token "passau" but not to the
        # full "university of passau" string.
        scored_names = []
        for name_norm, info in names.items():
            candidates = [name_norm] + name_norm.split()
            ratio = max(difflib.SequenceMatcher(
                None, query_norm, candidate).ratio()
                for candidate in candidates)
            if ratio >= 0.72:
                scored_names.append((-ratio, name_norm, info))
        scored_names.sort(key=lambda item: (item[0], item[1]))
        suggestions = [info for _, _, info in scored_names[:5]]

    if results:
        note = ("Verified programmes first, then suspended records, "
                "then discovery-only listings. Only verified "
                "programmes carry fees, entry rules and a match score.")
    elif suggestions:
        note = ("We could not find that exact university in UniQ yet. "
                "Did you mean one of these? Suggestions are never "
                "substituted silently.")
    else:
        note = ("We could not find this university in UniQ yet. Check "
                "the spelling, or request verification with the "
                "university's official website; nothing is added "
                "publicly until it is checked.")
    return {
        "query": q, "country": wanted_country, "results": results,
        "suggestions": suggestions, "counts": counts, "note": note,
    }
