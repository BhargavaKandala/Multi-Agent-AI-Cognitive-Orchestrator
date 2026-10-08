"""Sprint 9 — turn accumulated research into a versioned, train-ready dataset.

    quality.py   the declared quality floor, every threshold with its reason
    export.py    build examples from stored rows (no model called)
    split.py     dedupe, and split BY DOCUMENT so nothing leaks
    card.py      the dataset card, including what the data is NOT fit for
    build.py     the CLI

Two rules carry the most weight here.

**Split by document, never by example.** Several examples derive from one
document; splitting at the example level puts the same source text on both sides
and the resulting score means nothing.

**Refuse a split that cannot mean anything.** Below the declared floor the
exporter writes one unsplit pool and says why, rather than producing a 2/1 split
and calling it a dataset.
"""
from .quality import criteria  # noqa: F401

# `build` is deliberately NOT imported here: it is also run as
# `python -m dataset.build`, and importing it at package level makes
# runpy warn that the module was already in sys.modules.

__all__ = ["criteria"]
