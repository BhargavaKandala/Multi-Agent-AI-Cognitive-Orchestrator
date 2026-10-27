"""A gazetteer for India: place name -> coordinates.

**NO MODEL, NO NETWORK, NO DEPENDENCY.** Static reference data compiled into the
project. Geography has to be deterministic for the same reason entity identity
does — if "Tamil Nadu" landed at different coordinates on different runs, every
map built from it would be fiction.

WHY THIS EXISTS

Before this, `finding_locations.extraction_method` was `'model'` for every row:
place names were whatever a language model inferred, with no coordinates at all.
That is fine as a label and useless as geography. A model asked for a latitude
will produce a plausible number, which is the worst possible outcome — wrong and
confident. Coordinates must come from a lookup table, not from inference.

WHAT THESE COORDINATES ARE

**Approximate centroids**, suitable for placing one marker per state. They are
NOT boundaries. A true choropleth needs polygons, which this project does not
have and will not invent, so what the data supports is a point or bubble map —
and that distinction is recorded here rather than discovered later by someone
wondering why the shapes look wrong.

Resolution is `gazetteer`, recorded as such, so any statistic can exclude
model-inferred geography when rigour matters.
"""
from __future__ import annotations

from dataclasses import dataclass

LEVEL_COUNTRY = "country"
LEVEL_STATE = "state"


@dataclass(frozen=True)
class Place:
    name: str
    level: str
    lat: float
    lon: float

    def as_dict(self) -> dict:
        return {"name": self.name, "level": self.level,
                "lat": self.lat, "lon": self.lon,
                "resolution": "gazetteer",
                "note": "approximate centroid, not a boundary"}


# 28 states + 8 union territories + the country itself.
# Centroids rounded to 2 decimals: about a kilometre of precision, which is far
# more than a state-level marker needs and avoids implying survey accuracy.
_PLACES: tuple[Place, ...] = (
    Place("India", LEVEL_COUNTRY, 22.59, 78.96),
    # --- states ---
    Place("Andhra Pradesh", LEVEL_STATE, 15.91, 79.74),
    Place("Arunachal Pradesh", LEVEL_STATE, 28.22, 94.73),
    Place("Assam", LEVEL_STATE, 26.20, 92.94),
    Place("Bihar", LEVEL_STATE, 25.10, 85.31),
    Place("Chhattisgarh", LEVEL_STATE, 21.28, 81.87),
    Place("Goa", LEVEL_STATE, 15.30, 74.12),
    Place("Gujarat", LEVEL_STATE, 22.26, 71.19),
    Place("Haryana", LEVEL_STATE, 29.06, 76.09),
    Place("Himachal Pradesh", LEVEL_STATE, 31.11, 77.17),
    Place("Jharkhand", LEVEL_STATE, 23.61, 85.28),
    Place("Karnataka", LEVEL_STATE, 15.32, 75.71),
    Place("Kerala", LEVEL_STATE, 10.85, 76.27),
    Place("Madhya Pradesh", LEVEL_STATE, 22.97, 78.66),
    Place("Maharashtra", LEVEL_STATE, 19.75, 75.71),
    Place("Manipur", LEVEL_STATE, 24.66, 93.91),
    Place("Meghalaya", LEVEL_STATE, 25.47, 91.37),
    Place("Mizoram", LEVEL_STATE, 23.16, 92.94),
    Place("Nagaland", LEVEL_STATE, 26.16, 94.56),
    Place("Odisha", LEVEL_STATE, 20.95, 85.10),
    Place("Punjab", LEVEL_STATE, 31.15, 75.34),
    Place("Rajasthan", LEVEL_STATE, 27.02, 74.22),
    Place("Sikkim", LEVEL_STATE, 27.53, 88.51),
    Place("Tamil Nadu", LEVEL_STATE, 11.13, 78.66),
    Place("Telangana", LEVEL_STATE, 18.11, 79.02),
    Place("Tripura", LEVEL_STATE, 23.94, 91.99),
    Place("Uttar Pradesh", LEVEL_STATE, 26.85, 80.95),
    Place("Uttarakhand", LEVEL_STATE, 30.07, 79.02),
    Place("West Bengal", LEVEL_STATE, 22.99, 87.85),
    # --- union territories ---
    Place("Andaman and Nicobar Islands", LEVEL_STATE, 11.74, 92.66),
    Place("Chandigarh", LEVEL_STATE, 30.73, 76.78),
    Place("Dadra and Nagar Haveli and Daman and Diu", LEVEL_STATE, 20.40, 72.83),
    Place("Delhi", LEVEL_STATE, 28.70, 77.10),
    Place("Jammu and Kashmir", LEVEL_STATE, 33.78, 76.58),
    Place("Ladakh", LEVEL_STATE, 34.15, 77.58),
    Place("Lakshadweep", LEVEL_STATE, 10.57, 72.64),
    Place("Puducherry", LEVEL_STATE, 11.94, 79.81),
)

# Alternative spellings, former names and common abbreviations.
#
# Former names are included deliberately: documents in this corpus span years,
# and a 2016 circular saying "Orissa" refers to the same place as a 2024 one
# saying "Odisha". Dropping the old name would silently lose the older evidence,
# which is the same failure the entity-alias table exists to prevent.
_ALIASES: dict[str, str] = {
    "bharat": "India",
    "republic of india": "India",
    "govt of india": "India",
    "government of india": "India",
    "goi": "India",
    # ISO codes. Live data produced "IN" as a location, which is India.
    "in": "India",
    "ind": "India",
    # "J-K" now folds to "j k" once hyphens are separators, so both spellings
    # of the abbreviation need an entry.
    "j k": "Jammu and Kashmir",
    "centre": "India",
    "orissa": "Odisha",
    "pondicherry": "Puducherry",
    "puduchery": "Puducherry",
    "uttaranchal": "Uttarakhand",
    "j&k": "Jammu and Kashmir",
    "jk": "Jammu and Kashmir",
    "ncr": "Delhi",
    "new delhi": "Delhi",
    "delhi ncr": "Delhi",
    "national capital territory of delhi": "Delhi",
    "nct of delhi": "Delhi",
    "tn": "Tamil Nadu",
    "up": "Uttar Pradesh",
    "mp": "Madhya Pradesh",
    "ap": "Andhra Pradesh",
    "wb": "West Bengal",
    "hp": "Himachal Pradesh",
    "bangalore": "Karnataka",
    "bengaluru": "Karnataka",
    "mumbai": "Maharashtra",
    "bombay": "Maharashtra",
    "pune": "Maharashtra",
    "chennai": "Tamil Nadu",
    "madras": "Tamil Nadu",
    "kolkata": "West Bengal",
    "calcutta": "West Bengal",
    "hyderabad": "Telangana",
    "ahmedabad": "Gujarat",
    "lucknow": "Uttar Pradesh",
    "jaipur": "Rajasthan",
    "bhopal": "Madhya Pradesh",
    "patna": "Bihar",
    "kochi": "Kerala",
    "thiruvananthapuram": "Kerala",
    "trivandrum": "Kerala",
    "guwahati": "Assam",
    "andaman": "Andaman and Nicobar Islands",
    "dadra and nagar haveli": "Dadra and Nagar Haveli and Daman and Diu",
    "daman and diu": "Dadra and Nagar Haveli and Daman and Diu",
}

# Cities map to their state above, so a city mention still places the finding
# somewhere real. The level returned is the STATE level, never a pretend city
# level — claiming city precision from a state centroid would be a lie about
# the data.

def _fold(raw: str) -> str:
    """Normalise a place name for lookup. Deterministic."""
    s = (raw or "").strip().lower()
    # Hyphens and slashes separate parts of a place name rather than belonging
    # to it. Live data produced "J-K", which failed to resolve because the
    # hyphen survived folding while the alias was written "j&k" -> "j and k".
    for ch in ".,'\"()-/":
        s = s.replace(ch, " ")
    s = s.replace("&", " and ")
    return " ".join(s.split())


# Both lookup tables are keyed by the FOLDED form, built by passing every key
# through `_fold` rather than trusting it to have been written pre-folded.
#
# This was a real bug: the alias `"j&k"` could never match, because `_fold`
# turns an incoming "J&K" into "j and k" while the stored key kept its
# ampersand. Folding the keys here makes the table and the lookup agree by
# construction, so no future alias can be added in a form that silently never
# fires. The same applied to "Dadra and Nagar Haveli..." style names.
_BY_KEY: dict[str, Place] = {_fold(p.name): p for p in _PLACES}
_ALIAS_KEYS: dict[str, str] = {_fold(k): v for k, v in _ALIASES.items()}


def resolve(name: str) -> Place | None:
    """Look up one place name. Returns None rather than guessing.

    Returning None is the point: an unresolvable name must stay unresolved, not
    be approximated to the nearest thing that looked similar. A finding placed
    at the wrong coordinates is worse than one placed nowhere, because the map
    gives no hint that it is wrong.
    """
    key = _fold(name)
    if not key:
        return None
    if key in _BY_KEY:
        return _BY_KEY[key]
    if key in _ALIAS_KEYS:
        return _BY_KEY[_fold(_ALIAS_KEYS[key])]
    # One narrow fallback: a trailing "state" or "union territory".
    for suffix in (" state", " union territory", " ut"):
        if key.endswith(suffix):
            trimmed = key[: -len(suffix)].strip()
            if trimmed in _BY_KEY:
                return _BY_KEY[trimmed]
            if trimmed in _ALIAS_KEYS:
                return _BY_KEY[_fold(_ALIAS_KEYS[trimmed])]
    return None


def resolve_row(*, country: str | None = None, state: str | None = None,
                district: str | None = None, city: str | None = None
                ) -> Place | None:
    """Resolve a stored location row to its most specific known place.

    Most specific first: a row naming both a city and the country should be
    placed at the city's state, not in the middle of the country.

    A COUNTRY NAME IN A CITY OR STATE SLOT IS NOT A CITY OR A STATE. The
    extraction model writes `city="India"` and `state="India"` — 19 rows did —
    and the old loop happily resolved that to the country centroid and then
    reported the row as CITY-level precision. Two consequences, both measured:
    the dashboard showed a row of identical "India" entries where specific
    places were expected, and `by_specificity` claimed 106 city-level
    locations when many of them were the country with no finer detail at all.

    So a candidate is skipped when it resolves to something broader than the
    slot it was found in. "India" in the city field is an absence of a city,
    and the honest result is to fall through to the country — which is then
    reported as country-level, which is what it is.
    """
    # Slot -> the levels that are acceptable answers for that slot. A city slot
    # may legitimately hold a name the gazetteer knows only as a state (an
    # extraction calling Delhi a city is not wrong), but never the country.
    acceptable = {
        "city": ("city", "district", "state"),
        "district": ("city", "district", "state"),
        "state": ("state",),
        "country": ("country", "state", "city", "district"),
    }
    for slot, candidate in (("city", city), ("district", district),
                            ("state", state), ("country", country)):
        if not candidate:
            continue
        place = resolve(candidate)
        if place is None:
            continue
        if place.level not in acceptable[slot]:
            # e.g. "India" found in the city slot. Not a city; keep looking.
            continue
        return place
    return None


def all_places() -> list[dict]:
    """Everything the gazetteer knows. For the dashboard's map base layer."""
    return [p.as_dict() for p in _PLACES]


def stats() -> dict:
    states = sum(1 for p in _PLACES if p.level == LEVEL_STATE)
    return {
        "places": len(_PLACES),
        "states_and_uts": states,
        "aliases": len(_ALIAS_KEYS),
        "resolution": "gazetteer",
        "geometry": "approximate centroids only - no boundary polygons",
        "implication": ("a point or bubble map is supportable; a true choropleth "
                        "is not, because that needs polygons this project does "
                        "not have"),
    }
