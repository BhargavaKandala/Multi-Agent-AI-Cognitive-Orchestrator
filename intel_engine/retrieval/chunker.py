"""Deterministic document chunking.

NO MODEL. Chunk boundaries must be reproducible: re-chunking the same document
must produce byte-identical chunks with identical uids, or every embedding built
before the change silently stops corresponding to the text it claims to
represent. That is the same reasoning that keeps identity, corroboration and
contradiction deterministic elsewhere in this system.

Strategy: pack whole paragraphs up to a target size, and only split *within* a
paragraph when a single paragraph exceeds the ceiling — then on sentence
boundaries, and only mid-sentence as a last resort. A chunk that ends
mid-sentence embeds badly: the vector describes a fragment whose meaning depends
on words that are not in it.

Overlap exists so a fact spanning a boundary is still wholly present in one
chunk. It costs storage and buys recall.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

# Sized against the embedding model's context, not chosen arbitrarily.
# nomic-embed-cpu is pinned to num_ctx 2048 tokens; ~4 chars/token gives roughly
# 8000 characters of headroom, so 1200 sits far inside it. A chunk longer than
# the context window is SILENTLY TRUNCATED before embedding — the vector would
# describe only the beginning, with no error raised anywhere.
TARGET_CHARS = 1200
OVERLAP_CHARS = 200
MIN_CHARS = 120          # below this a chunk carries too little to embed usefully

# How far into a chunk a furniture preamble may reach. Past this it is not a
# preamble any more, it is part of the text, and cutting there removes prose.
_PREFIX_WINDOW = 220

_PARA = re.compile(r"\n\s*\n")
# Split after . ! ? followed by whitespace. Deliberately simple: a cleverer
# splitter is a dependency, and this runs on already-extracted prose.
_SENT = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    text: str
    char_start: int
    char_end: int

    @property
    def token_estimate(self) -> int:
        """Rough, and labelled rough. The real tokeniser lives in the model; we
        do not import one, so this is only ever used for reporting."""
        return max(1, len(self.text) // 4)

    def uid(self, document_id: int) -> str:
        """Stable identity: same document, same position, same text -> same uid.

        Includes the text, so re-chunking after a content change produces a NEW
        uid rather than silently reusing one whose embedding no longer matches.
        This is the key ChromaDB would share if it is adopted as an index.
        """
        h = hashlib.sha1(
            f"{document_id}:{self.ordinal}:{self.text}".encode("utf-8")
        ).hexdigest()
        return h[:40]


# How far back to look for a space before giving up and cutting mid-word. A
# window rather than unbounded, because text with no spaces at all (a long URL,
# a base64 blob) must still make progress rather than loop or collapse a chunk
# to nothing.
_WORD_LOOKBACK = 120


def _word_boundary(text: str, position: int) -> int:
    """The nearest word boundary at or before `position`.

    Returns `position` unchanged when no space is within `_WORD_LOOKBACK`, so a
    pathological run of non-space characters still advances.
    """
    if position >= len(text):
        return len(text)
    window = text.rfind(" ", max(0, position - _WORD_LOOKBACK), position + 1)
    return window + 1 if window > 0 else position


def _split_long(text: str, start: int) -> list[tuple[str, int, int]]:
    """Break one over-long paragraph on sentence boundaries."""
    out: list[tuple[str, int, int]] = []
    sentences = _SENT.split(text)
    buf, buf_start = "", start
    cursor = start
    for s in sentences:
        if not s:
            continue
        if buf and len(buf) + 1 + len(s) > TARGET_CHARS:
            out.append((buf, buf_start, buf_start + len(buf)))
            # Start the next chunk with the tail of this one.
            #
            # THE tail must begin at a word. `buf[-OVERLAP_CHARS:]` took
            # exactly the last 200 characters, which lands mid-word almost
            # every time, and the next chunk then STARTS with that fragment:
            # "istricts including Pherzawl", "wareness and attitude towards
            # inclusion". See the note below for why that is not cosmetic.
            # Word-aligning costs at most `_WORD_LOOKBACK` extra characters of
            # overlap, far inside the context budget at the top of this file.
            tail = (buf[_word_boundary(buf, len(buf) - OVERLAP_CHARS):]
                    if len(buf) > OVERLAP_CHARS else buf)
            buf = (tail + " " + s).strip()
            buf_start = max(start, cursor - len(tail))
        else:
            buf = (buf + " " + s).strip() if buf else s
        cursor += len(s) + 1
    if buf:
        out.append((buf, buf_start, buf_start + len(buf)))

    # A single sentence longer than the ceiling: cut it. Recorded rather than
    # hidden, because it is the one case where a chunk can end mid-thought.
    #
    # WHY MID-WORD CUTS ARE NOT COSMETIC. A chunk beginning "tion of questions
    # to be determined until the process is over" still matches on keywords, so
    # it RANKS TOP, and the model is handed what reads as garbled text and
    # declines. Measured: `/api/ask` was given six relevant passages about the
    # UGC equity regulations and answered NOT_IN_CORPUS — the material was
    # retrieved and unreadable, not absent. The frozen evaluation set found
    # this on its first run.
    #
    # THERE WERE TWO CUT SITES, AND THE FIRST FIX ONLY ADDRESSED THIS ONE.
    # This branch is the rare path: it needs a single "sentence" longer than
    # twice the ceiling, which in practice means text with no sentence
    # punctuation at all. The common path is the overlap tail above, taken by
    # any over-long paragraph with ordinary punctuation. Fixing only this one
    # and re-indexing the whole corpus left the mid-word count at exactly 39 of
    # 138, unchanged — which is how the second site was found. A fix that
    # cannot be measured end to end is a fix that has not been verified.
    final: list[tuple[str, int, int]] = []
    for t, a, b in out:
        while len(t) > TARGET_CHARS * 2:
            end = _word_boundary(t, TARGET_CHARS)
            final.append((t[:end], a, a + end))
            resume = _word_boundary(t, max(1, end - OVERLAP_CHARS))
            t = t[resume:]
            a = a + resume
        final.append((t, a, b))
    return final


# Phrases that appear only in page furniture — navigation, paywalls, cookie
# banners, share bars. Boring and literal on purpose: a classifier here would
# be a model call per chunk, and this has to be free and reproducible.
_FURNITURE_PHRASES = (
    "subscribe", "e-paper", "epaper", "unlimited access", "sign in",
    "newsletter", "cookie", "privacy policy", "terms of use",
    "all rights reserved", "follow us", "download app", "whatsapp channel",
    "most read", "advertisement", "sponsored", "share this",
    "skip to content", "toggle navigation", "menu menu",
)

# Script payloads. These are not prose at all and must never be retrievable.
_SCRIPT_TELLS = (
    "window.wiz_global_data", "window._", "function(){", "var _g=", "<script",
    "googletag", "dataLayer.push", "!function(", "self.__next_f",
)

# A word repeated three or more times running — "Menu Menu Menu", "Home Home".
_REPEATED_RUN = re.compile(r"\b(\w+)\b(?:\s+\1\b){2,}", re.I)

# Six or more consecutive capitalised words with nothing lowercase between
# them. This is the nav-bar signature: "Home UPSC Exam Vajiram Toppers CSE
# Toppers IFoS Toppers".
#
# The token is [A-Z][A-Za-z]+ rather than [A-Z][a-z]+ because real menus mix
# acronyms with words, and requiring title case broke the run at the first
# "UPSC" — which is exactly how the first version of this missed a menu it was
# written to catch.
#
# Safe against prose because prose glues proper nouns together with lowercase
# function words, which end the run: "the Ministry of Education and the
# University Grants Commission" never reaches six consecutive, and punctuation
# (the separator here is spaces and tabs only) ends it too — so a dateline
# like "NEW DELHI: The Supreme Court" is broken by the colon.
_NAV_RUN = re.compile(r"(?:\b[A-Z][A-Za-z]+\b[ \t]+){5,}\b[A-Z][A-Za-z]+\b")


def looks_like_furniture(text: str) -> bool:
    """Is this chunk website plumbing rather than something worth retrieving?

    WHY THIS EXISTS, measured rather than supposed. Asked a question it had the
    material to answer, `/api/ask` declined. Reading what retrieval actually
    handed the model explained it: four of the six passages were a paywall
    prompt, a navigation menu and a byline. The model was not being obtuse — it
    was given mostly furniture and correctly refused to answer from it.

    Surveying the index then found **27 of 139 chunks (19%) were furniture**,
    and 11 of those were Google's minified JavaScript (`window.WIZ_global_data`)
    stored as article text, fetched from `news.google.com/rss/articles/...`
    redirect URLs that never contain the article.

    `looks_like_prose` already detects this correctly. The gap was WHERE it ran:
    `ingest.py` applies a full admission battery, but the `/api/run` path used
    its own duplicate copy only as a RELATIVE test — "is this fetched body
    better than the snippet I have" — never as an absolute reject. So this
    guard sits at chunk time instead, the one choke point every path passes
    through, rather than being patched into each path and missed by the next.

    Script tells are decisive on their own. Furniture phrases are not: a real
    article's header mentions "min read" too, so a phrase only counts alongside
    a structural tell — no sentence punctuation, or a repeated token run.
    """
    body = (text or "").strip()
    if not body:
        return True
    low = body.lower()

    if any(t in low for t in _SCRIPT_TELLS):
        return True

    words = re.findall(r"\w+", body)
    if not words:
        return True

    sentences = len(re.findall(r"[.!?](?:\s|$)", body))
    no_prose = sentences == 0 and len(words) > 20
    repeated = bool(_REPEATED_RUN.search(body))
    nav_run = bool(_NAV_RUN.search(body))
    phrase_hits = sum(1 for p in _FURNITURE_PHRASES if p in low)

    # A DROP ALWAYS NEEDS A FURNITURE PHRASE (script tells returned above).
    # Structural tells alone are not enough, and that is a correction: an
    # earlier version dropped anything unpunctuated with a repeated token run,
    # which a test caught by handing it a long run-on paragraph. Real documents
    # contain unpunctuated repetitive text that is still content — a flattened
    # table, a list of district names — and losing it silently is the failure
    # this whole filter exists to avoid. Furniture announces itself in words;
    # structure only corroborates.
    #
    # The cost, accepted: a bare nav bar carrying no stock phrase at all
    # ("Home About Contact Careers Sitemap Archive") survives. It is short,
    # ranks weakly, and is worth far less than the risk of deleting prose.
    if phrase_hits and (no_prose or repeated or nav_run):
        return True
    if phrase_hits >= 3 and sentences <= 1:
        return True
    return False


def strip_furniture_prefix(text: str) -> str:
    """Remove a leading run of page furniture, keeping the prose after it.

    The case that forced this is the most important chunk in the corpus for one
    of the evaluation questions:

        "E-Paper Subscribe Subscribe Enjoy unlimited access Subscribe Now! Get
         features like The Centre on Thursday told the Supreme Court that it is
         reconsidering the University Grants Commission's (UGC) 2026 regulations
         on promoting equity..."

    `looks_like_furniture` correctly refuses to flag it — seven sentences of
    real prose dominate — and dropping it would have deleted the answer. But
    its embedding still carries "Subscribe Subscribe Subscribe", which is noise
    competing with the meaning, and the chunk ranked below weaker passages
    because of it.

    So the junk is cut off the front instead. Deliberately conservative:

      * only a LEADING run is touched, never the middle or end, because
        furniture in the middle of prose is usually a pull-quote or caption
        that belongs to the article;
      * it stops at the first sentence-shaped boundary, so at most a short
        preamble goes;
      * it gives up entirely if what remains is shorter than MIN_CHARS,
        because a chunk stripped to nothing is worse than a chunk with a
        paywall notice on it.

    KNOWN RESIDUE, stated rather than glossed. It cuts after the LAST furniture
    phrase in the window, so connective filler between that phrase and the
    article survives: the example above becomes "Now! Get features like The
    Centre on Thursday told...". That is 61 of 83 junk characters removed, not
    83. Chasing the last 22 would mean guessing where a sentence "really"
    starts, and a wrong guess there eats prose — so the residue stays and the
    prose is safe. Measured by what retrieval returns, not by how tidy the
    string looks.
    """
    body = (text or "").lstrip()
    if not body:
        return text or ""

    window = body[:_PREFIX_WINDOW]
    low = window.lower()
    if not any(p in low for p in _FURNITURE_PHRASES):
        return text or ""

    # Find the last furniture phrase inside the window, then cut from the end
    # of it — everything before is preamble, everything after is the article.
    cut = 0
    for p in _FURNITURE_PHRASES:
        i = low.rfind(p)
        if i >= 0:
            cut = max(cut, i + len(p))
    if not cut:
        return text or ""

    rest = body[cut:]
    # Advance to something that reads like the start of a sentence: a capital
    # letter following a space. Without this the cut can land mid-phrase ("Get
    # features like") and leave a dangling fragment.
    m = re.search(r"\s(?=[A-Z])", rest)
    if m:
        rest = rest[m.start():]
    rest = rest.lstrip()

    if len(rest) < MIN_CHARS:
        return text or ""
    return rest


def chunk_text(text: str) -> list[Chunk]:
    """Split document text into embeddable chunks. Pure function.

    Chunks that are page furniture are dropped rather than embedded: a
    paywall prompt is not evidence, and letting it compete for a place in the
    model's context pushes out something that is. See `looks_like_furniture`.
    A chunk that is MOSTLY prose but carries a furniture preamble keeps its
    prose and loses the preamble — see `strip_furniture_prefix`.
    """
    if not text or not text.strip():
        return []

    pieces: list[tuple[str, int, int]] = []
    cursor = 0
    for para in _PARA.split(text):
        raw_len = len(para)
        para_stripped = para.strip()
        if para_stripped:
            offset = cursor + (len(para) - len(para.lstrip()))
            if len(para_stripped) > TARGET_CHARS:
                pieces.extend(_split_long(para_stripped, offset))
            else:
                pieces.append((para_stripped, offset, offset + len(para_stripped)))
        cursor += raw_len + 2      # the separator consumed by the split

    # Pack small adjacent paragraphs together, so a document of one-line
    # paragraphs does not become dozens of near-empty vectors.
    packed: list[tuple[str, int, int]] = []
    for t, a, b in pieces:
        if packed and len(packed[-1][0]) + len(t) + 1 <= TARGET_CHARS:
            pt, pa, _pb = packed[-1]
            packed[-1] = (pt + "\n" + t, pa, b)
        else:
            packed.append((t, a, b))

    chunks: list[Chunk] = []
    for i, (t, a, b) in enumerate(packed):
        # Drop trailing scraps, but never drop the ONLY chunk: a short document
        # is still a document, and silently indexing nothing would make it
        # unfindable with no error anywhere.
        if len(t) < MIN_CHARS and len(packed) > 1:
            continue
        # Furniture is dropped the same way, and with the same exception: if a
        # document is ENTIRELY furniture there is nothing worth retrieving in
        # it, and returning its menu would be worse than returning nothing —
        # the caller sees an empty list and the document simply never competes
        # for context. `index_corpus` already reports a document that yields
        # no chunks, so this does not vanish silently.
        if looks_like_furniture(t) and len(packed) > 1:
            continue
        t = strip_furniture_prefix(t)
        chunks.append(Chunk(ordinal=len(chunks), text=t, char_start=a, char_end=b))

    # A single-chunk document that is pure furniture: drop it outright. The
    # len(packed) > 1 guard above exists to protect genuinely short PROSE, not
    # to smuggle a lone paywall notice into the index.
    if len(chunks) == 1 and looks_like_furniture(chunks[0].text):
        return []
    return chunks
