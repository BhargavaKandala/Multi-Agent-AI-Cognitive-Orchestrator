/* Autonomous Research Engine — the browser side (what runs on the web page).
 *
 * IMPORTANT (the question "how does the UI reach the LLM?"):
 * This file runs INSIDE THE BROWSER. It never talks to the LLM directly.
 * It only talks to OUR server (api.py) over HTTP, on localhost:8000.
 *
 * The full round trip is:
 *   1. You type a question and click "Run Engine" (this file).
 *   2. This file sends that question to our server:   POST /api/run   (see bottom of file).
 *   3. Our server (api.py) is the one that calls the Sarvam LLM over the internet.
 *   4. Our server saves the results as they finish.
 *   5. This file keeps asking the server "ready yet?"  GET /api/run/{id}  (the poll() loop),
 *      and draws each source's brief on screen the moment it arrives.
 *
 * So the browser and the LLM never speak to each other. The server sits in the
 * middle: browser <-HTTP-> our server <-HTTPS-> Sarvam LLM.
 * This file holds NO engine logic, so the backend could change (or this file be
 * swapped for React) without the other side knowing. */

const $ = id => document.getElementById(id);
const esc = s => (s ?? "").replace(/[&<>"]/g, c =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

// Minimal markdown: headings, **bold**, bullets, paragraphs.
function md(text){
  const out = [];
  let list = false;
  for (let raw of (text || "").split("\n")){
    const line = raw.trim();
    if (!line){ if(list){out.push("</ul>");list=false;} continue; }
    // Setext underline (==== / ----) or a horizontal rule: the heading above it
    // has already been emitted, so the rule line itself is noise. Drop it.
    if (/^[=_]{3,}$/.test(line) || /^-{3,}$/.test(line)) continue;
    const bold = s => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    if (/^#{1,6}\s/.test(line)){
      if(list){out.push("</ul>");list=false;}
      out.push("<h4>" + bold(line.replace(/^#{1,6}\s*/,"")) + "</h4>");
    } else if (/^[-*]\s+/.test(line)){
      if(!list){out.push("<ul>");list=true;}
      out.push("<li>" + bold(line.replace(/^[-*]\s+/,"")) + "</li>");
    } else if (/^\*\*[^*]+\*\*:?$/.test(line)){
      if(list){out.push("</ul>");list=false;}
      out.push("<h4>" + bold(line).replace(/<\/?strong>/g,"") + "</h4>");
    } else {
      if(list){out.push("</ul>");list=false;}
      out.push("<p>" + bold(line) + "</p>");
    }
  }
  if(list) out.push("</ul>");
  return out.join("");
}

// Jump to a source card and acknowledge the arrival. Without the flash, clicking
// a citation moves the page and leaves the reader to re-find their place — the
// jump is the whole point of a citation, so the destination has to announce
// itself. The class is removed on animationend so it can fire again.
function jumpToSource(idx){
  const card = $("src-" + idx);
  if (!card) return;
  card.scrollIntoView({ behavior: "smooth", block: "center" });
  card.classList.remove("flash");
  void card.offsetWidth;                  // force reflow so a repeat click replays it
  card.classList.add("flash");
  card.addEventListener("animationend", () => card.classList.remove("flash"),
                        { once: true });
}

const bullets = items => (items && items.length)
  ? "<ul>" + items.map(i => "<li>" + esc(i) + "</li>").join("") + "</ul>"
  : '<div class="none">None identified</div>';

// Self-review badge for the synthesis header: shows the engine graded its own
// brief, and whether it had to revise it. This is the visible sign of the
// critic→analysis cycle (the "script → agent" upgrade).
function review(a){
  const cr = a.critique;
  if (!cr) return "";
  const rev = a.revisions || 0;
  if (cr.passed){
    const label = rev ? "self-checked · revised " + rev + "×" : "self-checked";
    return '<span class="review rv-pass" title="The engine graded its own brief against the source">✓ ' + esc(label) + "</span>";
  }
  return '<span class="review rv-flag" title="The critic still flagged the brief after revising">⚠ flagged after review</span>';
}

// If the self-critic rejected the brief (caught a fabricated claim), show what it
// flagged — the anti-hallucination check, made visible.
function critFindings(a){
  const cr = a.critique;
  if (!cr || cr.passed || !cr.issues || !cr.issues.length) return "";
  return '<div class="crit"><span class="crit-label">Self-review flagged</span><ul>'
    + cr.issues.map(i => "<li>" + esc(i) + "</li>").join("") + "</ul>"
    + (cr.guidance ? '<div class="crit-guide">' + esc(cr.guidance) + "</div>" : "")
    + "</div>";
}

// Visual evidence: what the local vision model (VLM) read off the article's lead
// image. Shown as its own region — the thumbnail beside the model's reading —
// because it is a SECOND evidence channel, not decoration. Rendered only when the
// VLM actually returned something informative; a missing or uninformative image
// leaves the card exactly as it was before the vision layer existed.
function visualEvidence(a){
  const v = a.visual;
  if (!v || !v.description) return "";
  const img = a.image_url
    ? '<img class="vis-img" src="' + esc(a.image_url) + '" alt="Lead image of this article"'
      + ' loading="lazy" referrerpolicy="no-referrer"'
      + ' onerror="this.classList.add(\'vis-broken\')">'
    : "";
  const secs = v.seconds != null ? esc(String(v.seconds)) + "s · " : "";
  return '<section class="region visual">'
    + '<div class="region-head"><span class="region-name">Read from the image</span>'
    + '<span class="region-tag">vision model</span>'
    + '<span class="tag">' + secs + esc((v.model || "").split(":").pop()) + "</span></div>"
    + '<div class="vis-wrap">' + img
    + '<p class="vis-text">' + esc(v.description) + "</p></div>"
    + "</section>";
}

// Build one result card from a single source's finished data (`a`). Pure
// display: takes the notes + brief the server sent back and turns them into HTML.
//
// The card enforces the engine's core principle VISUALLY: two clearly separated
// regions. "From the source" holds the GROUNDED facts the extractor pulled out of
// the article (cyan — the data/retrieval accent). "Engine synthesis" holds the
// reasoner's INTERPRETATION (magenta — the cognition accent). The reader can
// always tell what the source supports from what the model inferred.
function card(a){
  const el = document.createElement("article");
  el.id = "src-" + a.index;
  let body;
  if (a.error){
    body = '<div class="err"><span class="err-mark" aria-hidden="true"></span>'
         + 'Cognitive engine unavailable for this source'
         + '<span class="err-detail">' + esc(a.error) + "</span></div>";
  } else {
    const n = a.notes || {};
    const uncertainty = (n.uncertainty || "").trim();
    body =
      // ---- Region 1: grounded facts, straight from the source ----
      '<section class="region grounded">'
      + '<div class="region-head"><span class="region-name">From the source</span>'
      + '<span class="region-tag">grounded facts</span></div>'
      + '<div class="grid">'
      + '<div><h3 class="sect">Identified Trends</h3>' + bullets(n.identified_trends) + "</div>"
      + '<div><h3 class="sect">Key Institutions</h3>' + bullets(n.involved_institutions) + "</div>"
      + '<div><h3 class="sect">Hidden Relationships</h3>' + bullets(n.hidden_relationships) + "</div>"
      + '<div><h3 class="sect">Policy Implications</h3>'
      + (n.policy_implications ? "<p>" + esc(n.policy_implications) + "</p>"
                              : '<div class="none">None identified</div>') + "</div>"
      + "</div>"
      // Honest caveat about how much the facts above can bear (amber = caution).
      + (uncertainty
          ? '<div class="uncertainty"><span class="unc-label">Uncertainty</span>'
            + esc(uncertainty) + "</div>"
          : "")
      + "</section>"
      // ---- Region 1b: what the vision model read off the lead image ----
      + visualEvidence(a)
      // ---- Region 2: the model's interpretation, marked as such ----
      + '<section class="region synthesis">'
      + '<div class="region-head"><span class="region-name">Engine synthesis</span>'
      + '<span class="region-tag">model interpretation</span>'
      + review(a)
      + '<span class="tag">' + esc(String(a.seconds)) + "s</span></div>"
      + '<div class="brief">' + md(a.analysis) + "</div>"
      + critFindings(a)
      + "</section>";
  }
  el.innerHTML =
      '<div class="a-head"><div class="a-idx">SOURCE ' + a.index + "</div>"
    + '<div class="a-title">' + esc(a.title) + "</div>"
    + '<div class="a-meta">' + esc(a.source) + " &middot; " + esc(a.published_at)
    + ' &middot; <a href="' + esc(a.url) + '" target="_blank" rel="noopener">origin &#8599;</a></div></div>'
    + '<div class="a-body">' + body + "</div>";
  return el;
}

// Draw a corpus-level timeline: every analysed source placed on one horizontal
// time axis by its publish date. Pure inline SVG (viewBox-scaled, no library, no
// network). It answers "how fresh, and how spread out, is what we read?" at a
// glance. Sources with an unparseable date cluster at the right, marked hollow.
const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
function fmtDate(ms){ const d = new Date(ms); return MONTHS[d.getMonth()] + " " + d.getDate(); }

function renderTimeline(articles){
  const box = $("timeline");
  if (!articles || !articles.length){ box.innerHTML = ""; return; }

  // Parse each source's date; keep the ones we could read.
  const items = articles.map(a => {
    const t = Date.parse(a.published_at);
    return { index: a.index, source: a.source || "source",
             ms: isNaN(t) ? null : t };
  });
  const dated = items.filter(i => i.ms !== null).sort((a,b) => a.ms - b.ms);
  const undated = items.filter(i => i.ms === null);
  const tMin = dated.length ? dated[0].ms : 0;
  const tMax = dated.length ? dated[dated.length - 1].ms : 0;
  const span = tMax - tMin;

  const W = 1000, H = 104, L = 70, R = 930, axisY = 60;
  // Undated sources get their own band at the right so they never stack on top of
  // the latest-dated source; dated sources map into the space before that band.
  const Rd = undated.length ? R - 150 : R;
  dated.forEach((it, j) => {
    it.x = span > 0 ? L + (it.ms - tMin) / span * (Rd - L)
         : (dated.length > 1 ? L + j / (dated.length - 1) * (Rd - L) : (L + Rd) / 2);
  });
  undated.forEach((it, j) => {
    it.x = undated.length > 1 ? (R - 110) + j / (undated.length - 1) * 110 : R - 40;
  });
  const ordered = dated.concat(undated);

  let marks = "";
  ordered.forEach((it, i) => {
    const x = it.x;
    const up = i % 2 === 0;                 // alternate labels above / below the axis
    const labelY = up ? 30 : 90, tickY1 = up ? 38 : 60, tickY2 = up ? 60 : 82;
    const name = it.source.length > 15 ? it.source.slice(0, 14) + "…" : it.source;
    const when = it.ms === null ? "date unknown" : fmtDate(it.ms);
    marks +=
      '<g class="tl-node" tabindex="0" role="button" data-idx="' + it.index + '">'
      + '<title>SOURCE ' + it.index + " · " + esc(it.source) + " · " + when + "</title>"
      + '<line class="tl-conn" x1="' + x + '" y1="' + tickY1 + '" x2="' + x + '" y2="' + tickY2 + '"/>'
      + '<circle class="tl-dot' + (it.ms === null ? " undated" : "") + '" cx="' + x + '" cy="'
        + axisY + '" r="5"/>'
      + '<text class="tl-name" x="' + x + '" y="' + labelY + '">' + esc(name) + "</text>"
      + '<text class="tl-when" x="' + x + '" y="' + (up ? labelY + 13 : labelY + 13) + '">'
        + esc(when) + "</text>"
      + "</g>";
  });

  const range = dated.length
    ? (span > 0 ? fmtDate(tMin) + " → " + fmtDate(tMax) : fmtDate(tMin))
    : "no dated sources";
  box.innerHTML =
    '<div class="tl-head"><span class="tl-title">Source timeline</span>'
    + '<span class="tl-range">' + esc(range) + "</span></div>"
    + '<svg viewBox="0 0 ' + W + " " + H + '" class="tl-svg" role="img" '
    + 'aria-label="Timeline of analysed sources by publish date">'
    + '<line class="tl-axis" x1="' + L + '" y1="' + axisY + '" x2="' + R + '" y2="' + axisY + '"/>'
    + marks + "</svg>";

  // Click / Enter a node to jump to its result card.
  box.querySelectorAll(".tl-node").forEach(node => {
    const go = () => jumpToSource(node.dataset.idx);
    node.addEventListener("click", go);
    node.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
  });
}

// Show the deterministic relevance gate at work: which retrieved sources were
// kept as on-topic and which were dropped before analysis, with each source's
// score and the plan terms it matched. This makes the "stop analysing off-topic
// articles" step visible rather than silent — the reader can see the engine
// reject a loosely-related result instead of wasting a cognition cycle on it.
// Each row carries one of four honest states so no two identical situations get
// different colours: analysed (kept for cognition), spare (on-topic but beyond the
// requested source count), fallback (kept only because nothing cleared the bar —
// low confidence), dropped (below threshold, off-topic).
const SCR_STATE = {
  analysed: { cls: "s-analysed", mark: "✓", label: "analysed" },
  // Below the absolute bar, but close enough to the best result to fill a
  // shortfall in the requested source count. Analysed, and marked as such.
  near:     { cls: "s-near",     mark: "≈", label: "near match · analysed" },
  spare:    { cls: "s-spare",    mark: "○", label: "on-topic · spare" },
  fallback: { cls: "s-fallback", mark: "⚠", label: "best available" },
  dropped:  { cls: "s-dropped",  mark: "✕", label: "off-topic" },
};

function renderScreen(rel){
  const box = $("screen");
  if (!rel || !rel.items || !rel.items.length){ box.innerHTML = ""; return; }
  const terms = (rel.signal_terms || []).map(t => '<span class="chip">' + esc(t) + "</span>").join(" ");
  const rows = rel.items.map((it, i) => {
    const st = SCR_STATE[it.status] || SCR_STATE.dropped;
    const pct = Math.round((it.score || 0) * 100);
    const matched = (it.matched && it.matched.length) ? it.matched.join(", ") : "no signal terms";
    // `--i` is the stagger index: rows are already sorted best-first, so the
    // cascade reads as the ranking being applied. `--w` is the bar's resting
    // width, which the fill animation scales up to from zero. Capped at 10 so a
    // long candidate list can't grow an unbounded tail of delays.
    return '<div class="scr-row ' + st.cls + '" style="--i:' + Math.min(i, 10) + '">'
      + '<span class="scr-mark" aria-hidden="true">' + st.mark + "</span>"
      + '<span class="scr-src">' + esc(it.source || "source") + "</span>"
      + '<span class="scr-title">' + esc(it.title || "") + "</span>"
      + '<span class="scr-bar"><span class="scr-fill" style="--w:' + pct + '%"></span></span>'
      + '<span class="scr-score">' + pct + "%</span>"
      + '<span class="scr-state">' + st.label + "</span>"
      + '<span class="scr-matched" title="matched plan terms">matched: ' + esc(matched) + "</span>"
      + "</div>";
  }).join("");
  // Summary reflects the real outcome. Flag the fallback case honestly so a green
  // row at a low score is explained rather than looking arbitrary.
  const sum = rel.fallback
    ? "screened " + rel.evaluated + " · <b>none cleared the bar</b> — kept best "
      + rel.analysed + " (low confidence)"
    : "screened " + rel.evaluated + " · analysing <b>" + rel.analysed + "</b>"
      + (rel.spare ? " · " + rel.spare + " spare" : "")
      + " · dropped " + rel.dropped;
  box.innerHTML =
    '<div class="scr-head"><span class="scr-title-main">Relevance gate</span>'
    + '<span class="scr-sum">' + sum + " · threshold " + Math.round(rel.threshold * 100) + "%</span></div>"
    + (terms ? '<div class="scr-terms"><span class="plabel">Weighted plan terms</span>' + terms
        + '<span class="scr-note">common terms count less</span></div>' : "")
    + '<div class="scr-list">' + rows + "</div>";
}

// Consolidated cross-source brief: one answer synthesised from every analysed
// source, with inline [Source N] citations. Citations are turned into clickable
// chips that jump to the matching source card, so every claim stays traceable.
function renderSynthesis(text){
  const box = $("synthesis");
  if (!text){ box.innerHTML = ""; return; }
  // Linkify [Source N] AFTER markdown rendering, on the HTML string. A unique
  // placeholder avoids the citation being mangled by the markdown pass.
  const marked = text.replace(/\[\s*Source\s*(\d+)\s*\]/gi, "@@CITE$1@@");
  const html = md(marked).replace(/@@CITE(\d+)@@/g,
    '<button class="cite" data-idx="$1" title="Jump to source $1">S$1</button>');
  box.innerHTML =
    '<div class="syn-head"><span class="syn-title">Consolidated brief</span>'
    + '<span class="syn-tag">cross-source · cited</span></div>'
    + '<div class="syn-body">' + html + "</div>";
  // Wire each citation chip to scroll to its source card.
  box.querySelectorAll(".cite").forEach(b => {
    b.addEventListener("click", () => jumpToSource(b.dataset.idx));
  });
}

// Determinate progress, drawn on the header's existing brand rail rather than as
// new chrome. A run on CPU takes minutes, so "how much is left" is real
// information, not decoration — the rail fills as the pipeline advances and the
// audience can see the end coming. Milestones are weighted by how long each
// phase actually takes: understanding and retrieval are quick, per-source
// cognition dominates, synthesis is one more call.
function runProgress(run){
  if (run.status === "done" || run.status === "error") return 1;
  const total = run.total || 0;
  const done = (run.articles || []).length;
  if (total && done >= total) return 0.92;        // into cross-source synthesis
  if (total) return 0.20 + 0.72 * (done / total);
  if (run.relevance) return 0.20;
  if (run.plan) return 0.10;
  return 0.04;
}

function setProgress(fraction){
  document.querySelector("header").style.setProperty("--prog", fraction);
}

// The one-line verdict above the results: in progress, finished, or failed.
// Kept as its own function (rather than inline in the poll loop) because these
// three states are exactly what a demo is judged on when something goes wrong,
// and they need to be checkable on their own.
function renderStatus(run){
  const st = $("status");
  if (run.status === "running"){
    st.className = "status show";
    st.innerHTML = '<span class="spin">◐</span>' + esc(run.stage)
      + '<div class="meta">Cognition runs locally on CPU — roughly 1–2 min per '
      + 'source. Results appear as each one completes.</div>';
    return;
  }
  if (run.status === "done"){
    st.className = "status show done";
    // Every figure is optional: a run served from the offline store, or one that
    // ended early, can legitimately lack any of them. Omit rather than print
    // "null ms" at an audience.
    const n = (run.articles || []).length;
    const bits = [n + (n === 1 ? " source" : " sources")];
    if (run.fetch_ms != null) bits.push("retrieval " + Math.round(run.fetch_ms) + " ms");
    if (run.elapsed != null) bits.push("total " + run.elapsed + " s");
    st.innerHTML = "✔ " + esc(run.stage) + '<div class="meta">' + bits.join(" · ") + "</div>";
    // A completed run with nothing to show needs saying out loud, not a blank page.
    if (!n){
      $("out").innerHTML = '<div class="empty">No sources were analysed.'
        + '<div class="empty-hint">Nothing matched closely enough to be worth '
        + 'reasoning over. Try broader wording, or name the place or organisation '
        + 'you mean.</div></div>';
    }
    return;
  }
  // Failed. The stage names what broke; the detail line says what to do about it.
  st.className = "status show error";
  st.innerHTML = "⚠ " + esc(run.stage || "Run failed")
    + '<div class="meta">' + esc(run.error || "No further detail available.")
    + "</div>";
}

// ===== Evidence map: which actors are corroborated across sources =====
//
// A computed visual, not a generated one. Every mark is derived from entities the
// extractor already pulled out of the articles, so each cell traces back to a real
// source and is clickable. Nothing here is invented, and no model runs to draw it —
// which is the whole point: a synthetic picture in an intelligence product would be
// the one element on screen that cannot be cited.
//
// What it answers: "who appears in more than one source?" — corroboration is the
// thing a per-source summary structurally cannot show.

// Fold case and punctuation variants together ("Indian government" / "Indian
// Government") so the same actor is not counted as two.
function entityKey(name){
  return (name || "").toLowerCase().replace(/[.,;:]+$/, "").replace(/\s+/g, " ").trim();
}

// The extractor sometimes returns the PUBLISHER as an involved institution
// ("ET CIO", "YourStory.com"). Reporting the outlet as an actor in its own story
// would be a false claim, so publisher self-references are dropped.
//
// The matching is deliberately conservative. A bare substring test looks correct
// and is not: a source abbreviated "ET" would silently swallow "budget", "fleet"
// and "internet", quietly deleting real actors from the map — a far worse error
// than leaving one publisher in. So containment must fall on word boundaries, and
// the matched part must be long enough that it cannot be a coincidence.
const _TLD = /\.(com|in|org|net|co\.in)$/;
const _reEscape = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function isPublisherSelfReference(entityKeyStr, sourceName){
  const src = entityKey(sourceName).replace(_TLD, "");
  const bare = (entityKeyStr || "").replace(_TLD, "");
  if (!src || !bare) return false;
  if (bare === src) return true;
  const [shorter, longer] = bare.length < src.length ? [bare, src] : [src, bare];
  if (shorter.length < 4) return false;          // too short to be conclusive
  return new RegExp("(^|\\s)" + _reEscape(shorter) + "($|\\s)").test(longer);
}

function buildEvidence(articles){
  const map = new Map();          // key -> { label, sources:Set, forms:Map }
  (articles || []).forEach(a => {
    if (a.error) return;
    const seen = new Set();       // one vote per source, however often it repeats
    ((a.notes || {}).involved_institutions || []).forEach(raw => {
      const key = entityKey(raw);
      if (key.length < 3 || seen.has(key)) return;
      if (isPublisherSelfReference(key, a.source)) return;
      seen.add(key);
      if (!map.has(key)) map.set(key, { sources: new Set(), forms: new Map() });
      const e = map.get(key);
      e.sources.add(a.index);
      // Keep the most frequent surface form for display.
      e.forms.set(raw, (e.forms.get(raw) || 0) + 1);
    });
  });
  return [...map.entries()]
    .map(([key, e]) => ({
      key,
      label: [...e.forms.entries()].sort((x, y) => y[1] - x[1])[0][0],
      sources: [...e.sources].sort((x, y) => x - y)
    }))
    // Corroborated actors first, then by name — the ranking IS the finding.
    .sort((a, b) => b.sources.length - a.sources.length || a.label.localeCompare(b.label));
}

function renderEvidence(articles){
  const box = $("evidence");
  const good = (articles || []).filter(a => !a.error);
  const rows = buildEvidence(articles);
  // Needs at least two sources to say anything about corroboration at all.
  if (good.length < 2 || !rows.length){ box.innerHTML = ""; return; }

  const shown = rows.slice(0, 12);
  const corroborated = rows.filter(r => r.sources.length >= 2).length;

  const head = good.map(a =>
    '<span class="ev-col" title="' + esc(a.source) + '">S' + a.index
    + (a.visual ? '<i class="ev-eye" title="this source also carried image evidence">◉</i>' : "")
    + "</span>").join("");

  const body = shown.map((r, i) => {
    const cells = good.map(a => {
      const hit = r.sources.includes(a.index);
      return '<span class="ev-cell' + (hit ? " on" : "") + '"'
        + (hit ? ' role="button" tabindex="0" data-idx="' + a.index
                 + '" title="Mentioned in source ' + a.index + ' — click to jump"' : "")
        + "></span>";
    }).join("");
    return '<div class="ev-row' + (r.sources.length >= 2 ? " corr" : "")
      + '" style="--i:' + Math.min(i, 10) + '">'
      + '<span class="ev-name">' + esc(r.label) + "</span>"
      + '<span class="ev-cells">' + cells + "</span>"
      + '<span class="ev-n">' + r.sources.length + "</span></div>";
  }).join("");

  box.innerHTML =
    '<div class="ev-head"><span class="ev-title">Evidence map</span>'
    + '<span class="ev-tag">actors × sources · computed, not generated</span>'
    + '<span class="ev-sum">' + rows.length + " actors · <b>" + corroborated
    + "</b> corroborated across 2+ sources</span></div>"
    + '<div class="ev-grid"><div class="ev-row ev-hrow"><span class="ev-name"></span>'
    + '<span class="ev-cells">' + head + '</span><span class="ev-n">n</span></div>'
    + body + "</div>"
    + (rows.length > shown.length
        ? '<div class="ev-more">+' + (rows.length - shown.length)
          + " more single-source actors not shown</div>" : "");

  // Every filled cell is a link back to the source it came from.
  box.querySelectorAll(".ev-cell.on").forEach(c => {
    const go = () => jumpToSource(c.dataset.idx);
    c.addEventListener("click", go);
    c.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " "){ e.preventDefault(); go(); }
    });
  });
}

let timer = null;

function stop(){ if(timer){clearInterval(timer); timer=null;} $("go").disabled = false; }

// Ask the server for this run's progress every 1.2 seconds until it is done.
// We can't get everything in one reply because each source takes ~10-15s of LLM
// time, so we keep checking back and draw new results as they appear.
function poll(runId){
  let rendered = 0;                         // how many source cards we've drawn so far
  timer = setInterval(async () => {
    let run;
    // Ask our server: "what's the status of this run?"  (GET /api/run/{id})
    try { run = await (await fetch("/api/run/" + runId)).json(); }
    catch { return; }                       // transient network blip; next tick retries

    // Once the server has understood the question (Step 0), show what it
    // decided to search for — the intent, the search terms, forecast mode.
    if (run.plan && !$("plan").dataset.filled){
      const p = run.plan;
      $("plan").innerHTML = '<div class="planbox">'
        + '<div class="planrow"><span class="plabel">Understood</span>' + esc(p.intent) + "</div>"
        + '<div class="planrow"><span class="plabel">Searching</span>'
        + (p.queries || []).map(q => '<span class="chip">' + esc(q) + "</span>").join(" ") + "</div>"
        + (p.is_forecast ? '<div class="planrow"><span class="plabel">Mode</span>'
                          + '<span class="chip">forecast · next steps</span></div>' : "")
        + "</div>";
      $("plan").dataset.filled = "1";
    }

    // Once retrieval + screening is done, show which sources the relevance gate
    // kept vs dropped (drawn once, when the report first arrives).
    if (run.relevance && !$("screen").dataset.filled){
      renderScreen(run.relevance);
      $("screen").dataset.filled = "1";
    }

    // The consolidated cross-source brief lands last (after every source). Draw
    // it once, at the top of the results, with its clickable citations.
    if (run.synthesis && !$("synthesis").dataset.filled){
      renderSynthesis(run.synthesis);
      $("synthesis").dataset.filled = "1";
    }

    // Draw any newly-finished sources. The server appends each source to
    // run.articles as its brief completes, so we only draw the ones we haven't
    // drawn yet — this is what makes results appear one at a time, live.
    if (rendered < run.articles.length){
      while (rendered < run.articles.length){
        $("out").appendChild(card(run.articles[rendered++]));
      }
      renderTimeline(run.articles);        // refresh the timeline as sources land
      renderEvidence(run.articles);        // and recompute who is corroborated
    }

    renderStatus(run);
    setProgress(runProgress(run));
    if (run.status !== "running") stop();
  }, 1200);
}

// ===== THE START OF EVERYTHING: the "Run Engine" button =====
// This is the exact point where your typed question leaves the browser and
// travels to our server. If asked "how does the UI talk to the LLM?", this is
// the line to point at: fetch("/api/run", ...) below.
$("go").onclick = async () => {
  $("go").disabled = true;                  // stop double-clicks while a run is going
  $("out").innerHTML = "";                  // clear old result cards
  $("timeline").innerHTML = "";             // clear the old source timeline
  $("evidence").innerHTML = "";             // clear the old evidence map
  $("screen").innerHTML = "";               // clear the old relevance-gate panel
  delete $("screen").dataset.filled;
  $("synthesis").innerHTML = "";            // clear the old consolidated brief
  delete $("synthesis").dataset.filled;
  $("plan").innerHTML = "";                 // clear the old "understood as" panel
  delete $("plan").dataset.filled;
  const st = $("status");
  st.className = "status show";
  st.innerHTML = '<span class="spin">◐</span>Dispatching directive…';
  setProgress(0);                           // reset the header rail for this run
  try {
    // Send the question to OUR server (api.py). $("q").value is the text you
    // typed; $("n").value is how many sources to analyse. This is an HTTP POST
    // to localhost:8000 — NOT a call to the LLM. api.py takes it from here.
    const res = await fetch("/api/run", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ query: $("q").value, count: +$("n").value })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Request rejected.");
    // The server replied instantly with a run id (it does the slow work in the
    // background). Now we start polling that id for results.
    poll(data.run_id);
  } catch (e) {
    st.className = "status show error";
    st.textContent = "⚠ " + e.message;
    setProgress(1);                         // the run never started — restore the rail
    stop();
  }
};

// Pressing Enter in the text box is the same as clicking "Run Engine".
$("q").addEventListener("keydown", e => { if (e.key === "Enter") $("go").click(); });

// On page load, ask the server which local models it is wired to, and show them
// in the header (the little status dot + e.g. "ollama:llama3-cpu" + dataset size).
fetch("/api/health").then(r => r.json()).then(h => {
  $("dot").className = "dot on";
  var m = h.models || {};
  var ds = h.dataset || {};
  $("prov").textContent = (m.reasoner || "?") + "  ·  dataset: "
    + (ds.documents || 0) + " docs";
  renderRoster(m.roster);
}).catch(() => { $("prov").textContent = "engine offline"; });

// The local model stack, one row per cognitive role. The engine runs a MIXED
// roster — a small model (SLM) for the high-frequency extraction, a larger one
// (LLM) for the judgement roles, and a vision model (VLM) for the images — so
// showing it makes that architecture verifiable rather than merely claimed.
// Collapsed by default: it is evidence, not the main event.
function renderRoster(roster){
  const box = $("roster");
  if (!box || !roster || !roster.length) return;
  const rows = roster.map(r =>
    '<div class="ros-row">'
    + '<span class="ros-class ros-' + esc((r["class"] || "").toLowerCase()) + '">'
    + esc(r["class"]) + "</span>"
    + '<span class="ros-model">' + esc(r.model) + "</span>"
    + '<span class="ros-role">' + esc(r.role) + "</span>"
    + '<span class="ros-note">' + esc(r.note) + "</span>"
    + "</div>").join("");
  box.innerHTML =
    "<summary>Local model stack &middot; <b>" + roster.length + " roles</b>, "
    + "all on-device</summary>"
    + '<div class="ros-list">' + rows + "</div>";
}
