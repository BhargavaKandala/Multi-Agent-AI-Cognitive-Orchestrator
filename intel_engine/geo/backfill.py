"""Resolve stored place names to coordinates, and record how it was done.

Rows that resolve get a real PostGIS point and their `extraction_method`
changes from `model` to `gazetteer`. Rows that do not resolve are **left
exactly as they were** — still model-derived, still without coordinates, and
still counted, so the gap stays visible instead of being quietly filled in.

That asymmetry is the design. Half-resolved geography honestly labelled is
useful; fully-resolved geography where some of it was guessed is not.

Run it with:
    venv\\Scripts\\python.exe -m geo.backfill --dry-run
    venv\\Scripts\\python.exe -m geo.backfill
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import select, text, update

import storage as store                                     # noqa: F401
from storage.db import engine
from storage.models import finding_locations

from . import gazetteer


def plan() -> dict:
    """What would change, without changing it."""
    with engine().connect() as conn:
        rows = conn.execute(
            select(finding_locations.c.location_id,
                   finding_locations.c.country, finding_locations.c.state,
                   finding_locations.c.district, finding_locations.c.city,
                   finding_locations.c.extraction_method,
                   finding_locations.c.point)).mappings().all()

    resolved, unresolved, already = [], [], 0
    for r in rows:
        if r["point"] is not None:
            already += 1
            continue
        place = gazetteer.resolve_row(country=r["country"], state=r["state"],
                                      district=r["district"], city=r["city"])
        label = r["state"] or r["city"] or r["district"] or r["country"] or "?"
        if place is None:
            unresolved.append({"location_id": r["location_id"], "name": label})
        else:
            resolved.append({"location_id": r["location_id"], "name": label,
                             "place": place.name, "level": place.level,
                             "lat": place.lat, "lon": place.lon})
    return {"total": len(rows), "already_placed": already,
            "resolvable": resolved, "unresolvable": unresolved}


def apply() -> dict:
    """Write the points. Returns the same report plus what was written."""
    p = plan()
    if not p["resolvable"]:
        p["written"] = 0
        return p

    with engine().begin() as conn:
        for item in p["resolvable"]:
            # ST_MakePoint takes (lon, lat) in that order. Reversing them is the
            # classic silent geography bug: everything still plots, just in the
            # wrong hemisphere, so it is spelled out here rather than implied.
            conn.execute(
                update(finding_locations)
                .where(finding_locations.c.location_id == item["location_id"])
                .values(
                    point=text(
                        f"ST_SetSRID(ST_MakePoint({item['lon']}, "
                        f"{item['lat']}), 4326)::geography"),
                    extraction_method="gazetteer",
                ))
    p["written"] = len(p["resolvable"])
    return p


def coverage() -> dict:
    """How much of the stored geography is actually placeable."""
    with engine().connect() as conn:
        total = conn.execute(
            text("SELECT count(*) FROM finding_locations")).scalar() or 0
        placed = conn.execute(
            text("SELECT count(*) FROM finding_locations "
                 "WHERE point IS NOT NULL")).scalar() or 0
        by_method = dict(conn.execute(
            text("SELECT extraction_method, count(*) FROM finding_locations "
                 "GROUP BY 1")).all())
        # How specific the stored names actually are. This is the number that
        # matters for a map: country-only rows all land on one marker.
        levels = dict(conn.execute(text("""
            SELECT CASE WHEN city IS NOT NULL THEN 'city'
                        WHEN district IS NOT NULL THEN 'district'
                        WHEN state IS NOT NULL THEN 'state'
                        WHEN country IS NOT NULL THEN 'country'
                        ELSE 'none' END AS lvl, count(*)
            FROM finding_locations GROUP BY 1""")).all())
    return {
        "locations": total,
        "with_coordinates": placed,
        "by_extraction_method": by_method,
        "by_specificity": levels,
        # Stated plainly: a map of country-only rows is one dot.
        "distinct_plottable_places": sum(
            v for k, v in levels.items() if k in ("state", "district", "city")),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would change, write nothing")
    args = ap.parse_args(argv)

    print("gazetteer:", gazetteer.stats()["places"], "places,",
          gazetteer.stats()["states_and_uts"], "states/UTs,",
          gazetteer.stats()["aliases"], "aliases")
    print()

    report = plan() if args.dry_run else apply()
    print(f"stored locations      : {report['total']}")
    print(f"already had a point   : {report['already_placed']}")
    print(f"{'resolvable' if args.dry_run else 'written'}            "
          f": {len(report['resolvable'])}")
    print(f"could NOT be resolved : {len(report['unresolvable'])}")

    for item in report["resolvable"][:10]:
        print(f"   {item['name'][:28]:<28} -> {item['place']} "
              f"({item['lat']}, {item['lon']})")
    for item in report["unresolvable"][:10]:
        print(f"   {item['name'][:28]:<28} -> UNRESOLVED (left as model-derived)")

    print()
    cov = coverage()
    print("coverage now:", cov["with_coordinates"], "of", cov["locations"],
          "locations have coordinates")
    print("specificity :", cov["by_specificity"])
    if cov["distinct_plottable_places"] == 0:
        print()
        print("NOTE: every stored location is country-level, so a map would show")
        print("      exactly one marker. The gazetteer is ready; the extraction")
        print("      is what needs to start capturing states.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
