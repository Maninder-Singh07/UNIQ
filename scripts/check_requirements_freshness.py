"""Quarterly requirement-freshness review queue (Gemini input, free win).

Deliberately NOT a scraper: portal/programme pages change layout, forbid
automated extraction in places, and a silently-wrong requirement is worse
than a stale-flagged one. Instead, every quarter this emits the review
queue a human (or a supervised browser pass) works through:

  1. Every system RequirementSet whose verified_at is older than
     --max-age-days (default 90 = quarterly), with its source_url.
  2. Optionally the top-N universities from a CSV
     (name,country,programme_url,last_checked) sorted oldest-checked
     first, capped at --top (default 200).

Output: markdown checklist (default) or JSON (--json). Exit code 1 when
anything is stale, so CI/cron can flag it; 0 when all fresh.

Usage:
  python scripts/check_requirements_freshness.py
  python scripts/check_requirements_freshness.py --csv top200.csv --top 200
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime
from pathlib import Path

# Load systems.py directly: importing the backend package pulls in FastAPI
# (src/backend/__init__ -> main -> routes), and this checker must run on a
# bare python3 in cron/CI. systems.py is stdlib-only by design.
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "uniq_systems",
    Path(__file__).resolve().parents[1]
    / "src/backend/modules/apply/domain/systems.py")
_systems = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _systems  # dataclasses resolve via sys.modules
_spec.loader.exec_module(_systems)
SYSTEM_PROFILES = _systems.SYSTEM_PROFILES


def _age_days(iso: str, today: date) -> int | None:
    try:
        return (today - datetime.strptime(iso, "%Y-%m-%d").date()).days
    except (ValueError, TypeError):
        return None


def system_queue(today: date, max_age_days: int) -> list[dict]:
    rows = []
    for p in SYSTEM_PROFILES.values():
        age = _age_days(p.verified_at, today)
        rows.append({
            "kind": "system", "key": p.key, "name": p.name,
            "source_url": p.source_url or p.portal_url,
            "last_checked": p.verified_at, "age_days": age,
            "stale": age is None or age > max_age_days,
            "version": p.version, "effective_intake": p.effective_intake,
        })
    return sorted(rows, key=lambda r: (r["age_days"] is not None,
                                       -(r["age_days"] or 0)))


def university_queue(csv_path: str, today: date, max_age_days: int,
                     top: int) -> list[dict]:
    rows = []
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            last = (row.get("last_checked") or "").strip()
            age = _age_days(last, today) if last else None
            rows.append({
                "kind": "university",
                "name": (row.get("name") or "").strip(),
                "country": (row.get("country") or "").strip(),
                "source_url": (row.get("programme_url") or "").strip(),
                "last_checked": last or None, "age_days": age,
                "stale": age is None or age > max_age_days,
            })
    rows.sort(key=lambda r: (r["age_days"] is not None, -(r["age_days"] or 0)))
    return rows[:top]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv", help="top-N universities CSV: name,country,programme_url,last_checked")
    ap.add_argument("--top", type=int, default=200)
    ap.add_argument("--max-age-days", type=int, default=90)
    ap.add_argument("--today", help="ISO date override (tests)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    today = (datetime.strptime(args.today, "%Y-%m-%d").date()
             if args.today else date.today())

    queue = system_queue(today, args.max_age_days)
    if args.csv:
        queue += university_queue(args.csv, today, args.max_age_days, args.top)
    stale = [r for r in queue if r["stale"]]

    if args.json:
        print(json.dumps({"today": today.isoformat(),
                          "max_age_days": args.max_age_days,
                          "stale_count": len(stale), "queue": queue}, indent=2))
    else:
        print(f"# Requirement freshness queue - {today.isoformat()} "
              f"(stale = >{args.max_age_days} days)\n")
        for r in queue:
            mark = "STALE" if r["stale"] else "ok"
            age = f"{r['age_days']}d" if r["age_days"] is not None else "never"
            print(f"- [{mark}] {r['name']} ({r['kind']}) - last checked "
                  f"{r['last_checked'] or 'never'} ({age}) - {r['source_url']}")
        print(f"\n{len(stale)} of {len(queue)} need re-verification. "
              "Check the official source, then bump verified_at / "
              "last_checked - never edit requirements from memory.")
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
