# Design Spec — Milestone 4: Structured Brief + Visual Dashboard

**Date:** 2026-08-30
**Status:** Approved for build
**Version target:** v0.6

## Goal

Make the engine's output demonstrate the one principle the architecture is built
on: **source grounding is distinguished from model synthesis.** Today the console
mixes extracted facts and the model's interpretation into one visual block. This
milestone separates them on screen, adds an honest uncertainty signal, and gives
a corpus-level source timeline — all on a fully-local, zero-dependency console.

## Design decision (and why)

Two ways to produce a "structured brief" were considered:

- **A (chosen):** Reuse the two cognitive stages the pipeline already has.
  `ResearchNotes` (from the *extractor*) are the **grounded facts**; the brief
  (from the *reasoner*) is the **synthesis**. Add ONE `uncertainty` field to the
  extractor's existing `json_schema` call.
- **B (rejected):** A second LLM call producing `key_points[{text, source}]`.

A was chosen because it maps the on-screen boundary onto the *existing*
extraction-vs-reasoning boundary in the code, adds **zero new LLM failure
surface** (critical on a small local model + broken GPU), keeps the fine-tuning
dataset clean (structured facts + prose synthesis, no duplication), and sources
the uncertainty note from the step that reads the article directly. B's only real
advantage — claim-level cross-source tagging — only pays off once cross-source
synthesis exists (a later milestone), and A sets that up cleanly.

## Scope

1. **Backend (minimal):** add `uncertainty: Optional[str]` to `ResearchNotes`
   (`schema.py`) and a one-line instruction in the extractor prompt (`engine.py`).
   No new call, no new dependency, no provider change. Fully local by default.
2. **Frontend (the dashboard):** restructure each result card into two clearly
   separated regions —
   - **"From the source"** — the grounded facts (trends, institutions, hidden
     relationships, policy) + the uncertainty note, with the origin link. Marked
     visually as *what the source supports*.
   - **"Engine synthesis"** — the existing brief, marked visually as
     *model interpretation, not fact*.
3. **Source timeline:** an inline SVG strip plotting every analysed source by its
   publish date on one horizontal axis — pure JS/SVG, no library (`dataviz` +
   `css-native` guidance).
4. **Polish pass:** visual hierarchy, spacing, colour discipline, and a
   reduced-motion-safe entrance animation across the whole console
   (`impeccable` + `genjutsu:motion-principles`).

## Data flow (unchanged except one field)

```
extractor → ResearchNotes{trends, institutions, relationships, policy, uncertainty}
                     │  (grounded facts)                          ▲ new field
reasoner  → brief (prose)                                         │
                     │  (synthesis)
api.py    → per-source record {notes, analysis, doc_id, url, published_at, seconds}
static/   → card: [From the source | Engine synthesis]  +  page-level timeline
```

## Reliability / graceful degradation

- `uncertainty` is optional; if the model omits it, the panel simply hides it.
- The existing `research_notes is None` degrade path is unchanged — a card still
  renders with the brief alone if extraction fails.
- The reasoner's local→Sarvam fallback (`_reason_invoke`) is unchanged.
- Timeline handles unparseable/missing dates by placing the source at the axis
  end with a "date unknown" marker rather than breaking.

## Explicitly out of scope (YAGNI)

- No second LLM call. No key-point-level source tagging (waits for cross-source
  synthesis). No new model default (llama3-cpu stays; hermes3:8b remains an
  `.env`-switchable option). No charting dependency. No backend framework change.

## Success criteria

- A run visibly separates grounded facts from synthesis on every card.
- The uncertainty note appears when the model provides one, hides when it doesn't.
- The timeline renders all sources by date with no external request.
- The console looks materially more polished, works in a narrow window, and
  respects `prefers-reduced-motion`.
- Full local run still completes correctly; `/api/health` unchanged.
