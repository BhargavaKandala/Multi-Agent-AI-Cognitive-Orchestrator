"""Sprint 8 — geography.

`gazetteer.py` maps place names to coordinates from a static table. No model, no
network, no dependency: coordinates must come from a lookup, because a model
asked for a latitude returns a plausible number, which is wrong and confident —
the worst combination available.

`backfill.py` resolves already-stored place names against it and writes real
PostGIS points, relabelling those rows from `model` to `gazetteer` so a
statistic can exclude inferred geography when rigour matters.
"""
from .gazetteer import (LEVEL_COUNTRY, LEVEL_STATE, Place,  # noqa: F401
                        all_places, resolve, resolve_row, stats)

__all__ = ["resolve", "resolve_row", "all_places", "stats", "Place",
           "LEVEL_COUNTRY", "LEVEL_STATE"]
