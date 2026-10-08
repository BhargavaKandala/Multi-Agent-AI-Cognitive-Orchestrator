"""Sprint 8 — gazetteer, geography backfill, and analytics.

NO TEST CALLS A MODEL. The gazetteer is a static table and the analytics are SQL
aggregates, so everything here is checkable exactly.

The gazetteer section is the important one: it is the only place in this project
that asserts where somewhere IS, and a wrong coordinate is worse than a missing
one because a map gives no hint that it is wrong.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import analytics  # noqa: E402
import geo  # noqa: E402
import geo.gazetteer as gz  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
    if detail:
        print(f"        {detail}")


def main() -> int:
    print("=== 1. The gazetteer is complete and self-consistent ===")
    places = geo.all_places()
    check("28 states + 8 UTs + the country are present", len(places) == 37,
          f"{len(places)}")
    check("every canonical name resolves to itself",
          all(geo.resolve(p["name"]).name == p["name"] for p in places))
    check("EVERY alias resolves to a real place",
          all(gz.resolve(k) is not None for k in gz._ALIAS_KEYS),
          "an alias that never fires is dead code pretending to be coverage")
    names = [p["name"] for p in places]
    check("no duplicate place names", len(names) == len(set(names)))

    print("\n=== 2. Coordinates are inside India ===")
    # The cheap check that catches the classic silent bug: swapped lat/lon.
    # India spans roughly 6-38 N and 68-98 E.
    bad = [p for p in places
           if not (6.0 <= p["lat"] <= 38.0 and 68.0 <= p["lon"] <= 98.0)]
    check("every coordinate is within India's bounding box", not bad,
          f"outliers: {[p['name'] for p in bad]}" if bad
          else "a swapped lat/lon would fail here")
    check("latitude is never confused with longitude",
          all(p["lat"] < p["lon"] for p in places),
          "every Indian latitude is smaller than its longitude")
    check("coordinates are rounded, not falsely precise",
          all(round(p["lat"], 2) == p["lat"] for p in places),
          "2dp implies about a kilometre, which is honest for a centroid")

    print("\n=== 3. Name folding ===")
    for variant in ("Tamil Nadu", "tamil nadu", "  TAMIL  NADU  ",
                    "Tamil Nadu.", "Tamil Nadu state"):
        check(f"{variant!r} resolves to Tamil Nadu",
              geo.resolve(variant) is not None
              and geo.resolve(variant).name == "Tamil Nadu")
    check("'J&K' resolves", geo.resolve("J&K") is not None,
          "the ampersand once broke this: the key was never folded")
    check("'J & K' resolves too", geo.resolve("J & K") is not None)
    check("a former name still resolves",
          geo.resolve("Orissa").name == "Odisha",
          "documents span years; dropping old names loses old evidence")

    print("\n=== 4. Unknown places are NOT guessed ===")
    for unknown in ("Atlantis", "", "   ", "Nowhere County", "xyz"):
        check(f"{unknown!r} stays unresolved", geo.resolve(unknown) is None,
              "a wrong coordinate is worse than a missing one")

    print("\n=== 5. Most-specific-first resolution ===")
    r = geo.resolve_row(country="India", state="Kerala")
    check("a state beats the country", r.name == "Kerala")
    r = geo.resolve_row(country="India", city="Chennai")
    check("a city resolves to its state", r.name == "Tamil Nadu")
    check("...and is labelled state level, not city level",
          r.level == "state",
          "claiming city precision from a state centroid would be a lie")
    r = geo.resolve_row(country="India")
    check("country-only still resolves", r.name == "India")
    check("an all-empty row resolves to nothing",
          geo.resolve_row() is None)
    check("an unknown state falls back to the country",
          geo.resolve_row(country="India", state="Atlantis").name == "India",
          "better to place it in the right country than nowhere")

    print("\n=== 6. The gazetteer states its own limits ===")
    st = geo.stats()
    check("it says the geometry is centroids only",
          "centroid" in st["geometry"].lower())
    check("it says a choropleth is NOT supportable",
          "choropleth is not" in st["implication"])
    check("resolution is labelled 'gazetteer'", st["resolution"] == "gazetteer",
          "so a statistic can exclude model-inferred geography")

    print("\n=== 7. Analytics are SQL over stored rows ===")
    ov = analytics.domain_overview()
    for key in ("documents", "claims", "entities", "relationships",
                "claims_with_multiple_sources"):
        check(f"overview reports {key}", key in ov, str(ov.get(key)))
    check("every overview number is an integer count",
          all(isinstance(v, int) for v in ov.values()),
          "no proportions without their denominator")

    mix = analytics.authority_mix()
    check("authority mix covers every document",
          sum(r["documents"] for r in mix) == ov["documents"],
          f"{sum(r['documents'] for r in mix)} vs {ov['documents']}")
    check("authority mix reports distinct sources per tier",
          all("distinct_sources" in r for r in mix))

    g = analytics.geography()
    check("geography reports coordinate coverage",
          g["with_coordinates"] <= g["locations"])
    check("geography reports how specific the data is",
          isinstance(g["by_specificity"], list))
    check("geography says whether it is mappable at all",
          isinstance(g["mappable"], bool),
          f"mappable={g['mappable']} - false means one marker")
    check("geography explains where coordinates came from",
          "gazetteer" in g["note"].lower() or not g["with_coordinates"])

    q = analytics.quality_over_time()
    check("quality refuses to be read as a trend below 10 points",
          q["interpretable"] == (q["points"] >= 10),
          f"{q['points']} points")

    d = analytics.documents_over_time()
    check("undated documents are counted, not silently dropped",
          "undated_documents" in d,
          f"{d['undated_documents']} undated")

    src = analytics.source_explorer()
    check("source explorer reports average content length",
          all("avg_chars" in r for r in src),
          "a source averaging a few hundred chars is fetched but not read")

    eg = analytics.entity_graph()
    check("the entity graph returns nodes and edges",
          "nodes" in eg and "edges" in eg,
          f"{len(eg['nodes'])} nodes, {len(eg['edges'])} edges")
    check("every edge carries evidence",
          all(e["evidence_documents"] >= 1 for e in eg["edges"]),
          "an edge with no evidence cannot exist")

    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 62)
    print(f"SPRINT 8: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    for label, _ok, detail in failed:
        print(f"  FAILED: {label}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
