/* ===========================================================================
   app.js — the research console view, plus routing and shell wiring.

   The console keeps every v1 capability intact — query planning, the relevance
   gate, per-source grounded/visual/inferred regions, self-critique badges, the
   cited cross-source synthesis, the computed evidence map and the local model
   roster. Only its presentation moved into the new design system; none of the
   analysis behaviour changed.
   =========================================================================== */

const { esc, num, relTime, typeBadge, pageHeader, panel, empty, errorState,
        loading, md, api } = UI;

const $ = id => document.getElementById(id);

/* ==========================================================================
   Research console
   ========================================================================== */
const Research = (() => {
  let timer = null;
  let rendered = 0;

  const SCR_STATE = {
    analysed: { cls: "s-analysed", mark: "✓", label: "analysed" },
    near:     { cls: "s-near",     mark: "≈", label: "near match" },
    spare:    { cls: "s-spare",    mark: "○", label: "on-topic · spare" },
    fallback: { cls: "s-fallback", mark: "!", label: "best available" },
    dropped:  { cls: "s-dropped",  mark: "×", label: "off-topic" },
  };

  function shell() {
    return pageHeader({
      title: "Research console",
      sub: "Ask a question in plain language. The engine plans its own search, screens sources, reasons over each, checks its own work, then answers across all of them.",
    }) + `
      <section class="panel">
        <div class="run-bar">
          <div class="field">
            <label class="lbl" for="q">Research directive</label>
            <input class="text" id="q" maxlength="300"
              value="India semiconductor mission progress and what happens next"
              placeholder="Ask in plain language — the engine works out what to search">
          </div>
          <div>
            <label class="lbl" for="n">Sources</label>
            <select class="select" id="n">
              <option>1</option><option selected>2</option><option>3</option>
              <option>4</option><option>5</option>
            </select>
          </div>
          <button class="btn btn-primary" id="go">Run engine</button>
        </div>
        <div class="progress"><i id="prog"></i></div>
        <div id="run-status" hidden></div>
      </section>

      <div id="plan"></div>
      <div id="screen"></div>
      <div id="synthesis"></div>
      <div id="evidence"></div>
      <div id="out"></div>
      <div id="roster"></div>`;
  }

  /* --- status ---------------------------------------------------------- */
  function renderStatus(run) {
    const el = $("run-status");
    if (!el) return;
    el.hidden = false;
    if (run.status === "running") {
      el.className = "run-status";
      el.innerHTML = `<span class="spin" aria-hidden="true"></span>
        <span>${esc(run.stage)}</span>
        <span class="detail">local CPU · roughly 1–2 min per source</span>`;
      return;
    }
    if (run.status === "done") {
      const n = (run.articles || []).length;
      const bits = [`${n} source${n === 1 ? "" : "s"}`];
      if (run.fetch_ms != null) bits.push(`retrieval ${Math.round(run.fetch_ms)} ms`);
      if (run.elapsed != null) bits.push(`total ${run.elapsed} s`);
      el.className = "run-status is-done";
      el.innerHTML = `<span class="status-dot ok"></span><span>${esc(run.stage)}</span>
        <span class="detail">${esc(bits.join(" · "))}</span>`;
      if (!n) {
        $("out").innerHTML = panel({ body: empty({
          title: "No sources were analysed",
          body: "Nothing matched closely enough to be worth reasoning over. Try broader wording, or name the organisation or place you mean.",
        })});
      }
      return;
    }
    el.className = "run-status is-error";
    el.innerHTML = `<span class="status-dot bad"></span>
      <span>${esc(run.stage || "Run failed")}</span>
      <span class="detail">${esc(run.error || "No further detail available.")}</span>`;
  }

  const progress = run => {
    if (run.status === "done" || run.status === "error") return 1;
    const total = run.total || 0, done = (run.articles || []).length;
    if (total && done >= total) return 0.92;
    if (total) return 0.2 + 0.72 * (done / total);
    if (run.relevance) return 0.2;
    if (run.plan) return 0.1;
    return 0.04;
  };
  const setProgress = p => { const i = $("prog"); if (i) i.style.setProperty("--p", p); };

  /* --- plan ------------------------------------------------------------ */
  function renderPlan(p) {
    $("plan").innerHTML = panel({
      title: "Understood as", note: "query planning · step 0",
      body: `
        <div class="plan-row"><span class="plan-key">Intent</span>
          <span>${esc(p.intent || "—")}</span></div>
        <div class="plan-row"><span class="plan-key">Searching</span>
          <span>${(p.queries || []).map(q => `<span class="term">${esc(q)}</span>`).join("")}</span></div>
        ${p.is_forecast ? `<div class="plan-row"><span class="plan-key">Mode</span>
          <span class="term">forecast · next steps</span></div>` : ""}`,
    });
  }

  /* --- relevance gate --------------------------------------------------- */
  function renderScreen(rel) {
    if (!rel || !rel.items || !rel.items.length) { $("screen").innerHTML = ""; return; }
    const rows = rel.items.map((it, i) => {
      const st = SCR_STATE[it.status] || SCR_STATE.dropped;
      const pct = Math.round((it.score || 0) * 100);
      const matched = (it.matched && it.matched.length)
        ? it.matched.join(", ") : "no signal terms";
      return `<div class="gate-row ${st.cls}" style="--i:${Math.min(i, 10)}"
                   title="matched: ${esc(matched)}">
        <span class="gate-mark" aria-hidden="true">${st.mark}</span>
        <span class="gate-title">${esc(it.title || "")}
          <span class="doc-meta">${esc(it.source || "source")}</span></span>
        <span class="gate-bar"><span class="gate-fill" style="--w:${pct}%"></span></span>
        <span class="gate-score">${pct}%</span>
        <span class="gate-state">${esc(st.label)}</span>
      </div>`;
    }).join("");

    const sum = rel.fallback
      ? `screened ${rel.evaluated} · none cleared the bar — kept best ${rel.analysed}`
      : `screened ${rel.evaluated} · analysing ${rel.analysed}` +
        (rel.near ? ` + ${rel.near} near` : "") +
        (rel.spare ? ` · ${rel.spare} spare` : "") + ` · dropped ${rel.dropped}`;

    $("screen").innerHTML = panel({
      title: "Relevance gate",
      note: `${sum} · threshold ${Math.round(rel.threshold * 100)}%`,
      flush: true,
      body: `<div class="filters">
          <span class="panel-note">weighted plan terms</span>
          ${(rel.signal_terms || []).map(t => `<span class="term">${esc(t)}</span>`).join("")}
          <span class="filter-spacer">common terms count less</span>
        </div>${rows}`,
    });
  }

  /* --- cross-source synthesis ------------------------------------------- */
  function renderSynthesis(text) {
    if (!text) { $("synthesis").innerHTML = ""; return; }
    const marked = text.replace(/\[\s*Source\s*(\d+)\s*\]/gi, "@@CITE$1@@");
    const html = md(marked).replace(/@@CITE(\d+)@@/g,
      '<button class="cite" data-idx="$1" title="Jump to source $1">S$1</button>');
    $("synthesis").innerHTML = panel({
      title: "Consolidated brief", note: "cross-source · every claim cited",
      body: `<div class="prose">${html}</div>`,
    });
    $("synthesis").querySelectorAll(".cite").forEach(b =>
      b.addEventListener("click", () => jumpToSource(b.dataset.idx)));
  }

  function jumpToSource(idx) {
    const card = $("src-" + idx);
    if (!card) return;
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    card.classList.remove("flash");
    void card.offsetWidth;
    card.classList.add("flash");
    card.addEventListener("animationend", () => card.classList.remove("flash"),
                          { once: true });
  }

  /* --- evidence map (computed, never generated) ------------------------- */
  const entityKey = n => String(n || "").toLowerCase()
    .replace(/[.,;:]+$/, "").replace(/\s+/g, " ").trim();
  const TLD = /\.(com|in|org|net|co\.in)$/;
  const reEscape = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  function isPublisherSelfReference(key, sourceName) {
    const src = entityKey(sourceName).replace(TLD, "");
    const bare = (key || "").replace(TLD, "");
    if (!src || !bare) return false;
    if (bare === src) return true;
    const [shorter, longer] = bare.length < src.length ? [bare, src] : [src, bare];
    if (shorter.length < 4) return false;
    return new RegExp("(^|\\s)" + reEscape(shorter) + "($|\\s)").test(longer);
  }

  function buildEvidence(articles) {
    const map = new Map();
    (articles || []).forEach(a => {
      if (a.error) return;
      const seen = new Set();
      ((a.notes || {}).involved_institutions || []).forEach(raw => {
        const key = entityKey(raw);
        if (key.length < 3 || seen.has(key)) return;
        if (isPublisherSelfReference(key, a.source)) return;
        seen.add(key);
        if (!map.has(key)) map.set(key, { sources: new Set(), forms: new Map() });
        const e = map.get(key);
        e.sources.add(a.index);
        e.forms.set(raw, (e.forms.get(raw) || 0) + 1);
      });
    });
    return [...map.entries()].map(([key, e]) => ({
      key,
      label: [...e.forms.entries()].sort((x, y) => y[1] - x[1])[0][0],
      sources: [...e.sources].sort((x, y) => x - y),
    })).sort((a, b) => b.sources.length - a.sources.length ||
                       a.label.localeCompare(b.label));
  }

  function renderEvidence(articles) {
    const good = (articles || []).filter(a => !a.error);
    const rows = buildEvidence(articles);
    if (good.length < 2 || !rows.length) { $("evidence").innerHTML = ""; return; }
    const shown = rows.slice(0, 12);
    const corroborated = rows.filter(r => r.sources.length >= 2).length;

    const head = good.map(a => `<span class="ev-col" title="${esc(a.source)}">S${a.index}${
      a.visual ? '<i class="ev-eye" title="also carried image evidence">●</i>' : ""}</span>`).join("");

    const body = shown.map((r, i) => `
      <div class="ev-row${r.sources.length >= 2 ? " corr" : ""}" style="--i:${Math.min(i, 10)}">
        <span class="ev-name">${esc(r.label)}</span>
        <span class="ev-cells">${good.map(a => {
          const hit = r.sources.includes(a.index);
          return `<span class="ev-cell${hit ? " on" : ""}"${hit
            ? ` role="button" tabindex="0" data-idx="${a.index}" title="Mentioned in source ${a.index}"`
            : ""}></span>`;
        }).join("")}</span>
        <span class="ev-n">${r.sources.length}</span>
      </div>`).join("");

    $("evidence").innerHTML = panel({
      title: "Evidence map",
      note: `${rows.length} actors · ${corroborated} corroborated across 2+ sources · computed, not generated`,
      flush: true,
      body: `<div class="ev-row ev-head-row"><span class="ev-name"></span>
          <span class="ev-cells">${head}</span><span class="ev-n">n</span></div>${body}
        ${rows.length > shown.length ? `<div class="filters" style="border-bottom:0">
          <span class="panel-note">+${rows.length - shown.length} more single-source actors</span>
        </div>` : ""}`,
    });

    $("evidence").querySelectorAll(".ev-cell.on").forEach(c => {
      const go = () => jumpToSource(c.dataset.idx);
      c.addEventListener("click", go);
      c.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); }
      });
    });
  }

  /* --- per-source card --------------------------------------------------- */
  const bullets = items => (items && items.length)
    ? `<ul class="list">${items.map(i => `<li>${esc(i)}</li>`).join("")}</ul>`
    : '<div class="none">None identified</div>';

  function review(a) {
    const cr = a.critique;
    if (!cr) return "";
    const rev = a.revisions || 0;
    if (cr.passed) {
      return `<span class="review rv-pass" title="The engine graded its own brief against the source">✓ ${
        rev ? `self-checked · revised ${rev}×` : "self-checked"}</span>`;
    }
    return '<span class="review rv-flag">⚠ flagged after review</span>';
  }

  function critFindings(a) {
    const cr = a.critique;
    if (!cr || cr.passed || !cr.issues || !cr.issues.length) return "";
    return `<div class="crit"><span class="crit-label">Self-review flagged</span>
      <ul class="list">${cr.issues.map(i => `<li>${esc(i)}</li>`).join("")}</ul>
      ${cr.guidance ? `<div class="doc-meta">${esc(cr.guidance)}</div>` : ""}</div>`;
  }

  function visualEvidence(a) {
    const v = a.visual;
    if (!v || !v.description) return "";
    const img = a.image_url
      ? `<img class="vis-img" src="${esc(a.image_url)}" alt="Lead image of this article"
           loading="lazy" referrerpolicy="no-referrer"
           onerror="this.classList.add('broken')">` : "";
    return `<section class="region visual">
      <div class="region-head"><span class="region-name">Read from the image</span>
        <span class="region-tag">vision model · ${v.seconds != null ? esc(v.seconds) + "s · " : ""}${
          esc((v.model || "").split(":").pop())}</span></div>
      <div class="vis-wrap">${img}<p class="vis-text">${esc(v.description)}</p></div>
    </section>`;
  }

  function card(a) {
    const el = document.createElement("article");
    el.className = "src";
    el.id = "src-" + a.index;
    let body;
    if (a.error) {
      body = `<div class="region">${errorState({
        title: "Cognitive engine unavailable for this source", body: a.error })}</div>`;
    } else {
      const n = a.notes || {};
      const unc = (n.uncertainty || "").trim();
      body =
        `<section class="region grounded">
          <div class="region-head"><span class="region-name">From the source</span>
            <span class="region-tag">grounded facts</span></div>
          <div class="cols">
            <div><h3 class="sect">Identified trends</h3>${bullets(n.identified_trends)}</div>
            <div><h3 class="sect">Key institutions</h3>${bullets(n.involved_institutions)}</div>
            <div><h3 class="sect">Hidden relationships</h3>${bullets(n.hidden_relationships)}</div>
            <div><h3 class="sect">Policy implications</h3>${
              n.policy_implications ? `<p style="font-size:var(--t-small)">${
                esc(n.policy_implications)}</p>` : '<div class="none">None identified</div>'}</div>
          </div>
          ${unc ? `<div class="uncertainty"><span class="unc-label">Uncertainty</span>${
            esc(unc)}</div>` : ""}
        </section>`
        + visualEvidence(a)
        + `<section class="region synthesis">
          <div class="region-head"><span class="region-name">Engine synthesis</span>
            <span class="region-tag">model interpretation</span>${review(a)}
            <span class="region-tag" style="margin-left:auto">${esc(String(a.seconds))}s</span></div>
          <div class="prose">${md(a.analysis)}</div>${critFindings(a)}
        </section>`;
    }
    el.innerHTML = `
      <div class="src-head">
        <div class="src-idx">SOURCE ${a.index}</div>
        <div class="src-title">${esc(a.title)}</div>
        <div class="src-meta">${esc(a.source)} · ${esc(a.published_at || "undated")}
          ${a.url ? `· <a href="${esc(a.url)}" target="_blank" rel="noopener">origin ↗</a>` : ""}
        </div>
      </div>${body}`;
    return el;
  }

  /* --- polling ---------------------------------------------------------- */
  function stop() {
    if (timer) { clearInterval(timer); timer = null; }
    const go = $("go"); if (go) go.disabled = false;
  }

  function poll(runId) {
    rendered = 0;
    timer = setInterval(async () => {
      let run;
      try { run = await (await fetch("/api/run/" + runId)).json(); }
      catch { return; }
      if (!$("run-status")) { stop(); return; }   // navigated away

      if (run.plan && !$("plan").dataset.filled) {
        renderPlan(run.plan); $("plan").dataset.filled = "1";
      }
      if (run.relevance && !$("screen").dataset.filled) {
        renderScreen(run.relevance); $("screen").dataset.filled = "1";
      }
      if (run.synthesis && !$("synthesis").dataset.filled) {
        renderSynthesis(run.synthesis); $("synthesis").dataset.filled = "1";
      }
      if (rendered < run.articles.length) {
        while (rendered < run.articles.length) {
          $("out").appendChild(card(run.articles[rendered++]));
        }
        renderEvidence(run.articles);
      }
      renderStatus(run);
      setProgress(progress(run));
      if (run.status !== "running") stop();
    }, 1200);
  }

  async function start() {
    $("go").disabled = true;
    ["out", "screen", "synthesis", "evidence", "plan"].forEach(id => {
      $(id).innerHTML = ""; delete $(id).dataset.filled;
    });
    setProgress(0);
    const el = $("run-status");
    el.hidden = false; el.className = "run-status";
    el.innerHTML = '<span class="spin"></span><span>Dispatching directive…</span>';
    try {
      const res = await fetch("/api/run", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: $("q").value, count: +$("n").value }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Request rejected.");
      poll(data.run_id);
    } catch (e) {
      el.className = "run-status is-error";
      el.innerHTML = `<span class="status-dot bad"></span><span>${esc(e.message)}</span>`;
      setProgress(1); stop();
    }
  }

  async function renderRoster() {
    try {
      const h = await api("/api/health");
      const roster = (h.models || {}).roster || [];
      if (!roster.length) return;
      $("roster").innerHTML = panel({
        title: "Local model stack",
        note: `${roster.length} roles · all on-device`,
        flush: true,
        body: roster.map(r => `<div class="roster-row">
          <span class="roster-cls cls-${esc((r["class"] || "").toLowerCase())}">${
            esc(r["class"])}</span>
          <span class="roster-model">${esc(r.model)}</span>
          <span class="roster-role">${esc(r.role)} — ${esc(r.note)}</span>
        </div>`).join(""),
      });
    } catch { /* the console works without the roster */ }
  }

  return {
    render(el) {
      el.innerHTML = shell();
      $("go").addEventListener("click", start);
      $("q").addEventListener("keydown", e => { if (e.key === "Enter") start(); });
      renderRoster();
    },
    teardown() { stop(); },
  };
})();

/* ==========================================================================
   Router + shell
   ========================================================================== */
const ROUTES = {
  ask:           Views.Ask,
  overview:      Views.Overview,
  corpus:        Views.Corpus,
  sources:       Views.Sources,
  analyses:      Views.Analyses,
  // Sprint 3 — the persistent intelligence layer
  findings:      Views.Findings,
  entities:      Views.Entities,
  relationships: Views.Relationships,
  decisions:     Views.Decisions,
  retrieval:     Views.Retrieval,
  geography:     Views.Geography,
  research:      Research,
};

let current = null;

function routeName() {
  const raw = (location.hash || "#/overview").replace(/^#\/?/, "").split("?")[0];
  return ROUTES[raw] ? raw : "overview";
}

async function navigate(ctx) {
  const name = routeName();
  if (current && current.teardown) current.teardown();
  current = ROUTES[name];

  document.querySelectorAll(".nav-item").forEach(a => {
    if (a.dataset.route === name) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });

  const view = $("view");
  view.innerHTML = "";
  try {
    await current.render(view, ctx);
  } catch (e) {
    view.innerHTML = panel({ body: errorState({
      title: "This view failed to render", body: e.message }) });
  }
  view.focus({ preventScroll: true });
}

/* Shell chrome: db status, counts, theme, global search. */
async function refreshShell() {
  try {
    const h = await api("/api/health");
    const db = h.database || {};
    const dot = $("db-dot"), text = $("db-text");
    dot.className = "status-dot " + (db.connected ? "ok" : "bad");
    text.textContent = db.connected
      ? `PostgreSQL${db.postgis ? " + PostGIS" : ""} · v${h.version || ""}`.trim()
      : "database offline";
    text.title = db.connected ? (db.server_version || "") : (db.error || "");
    const ds = h.dataset || {};
    if (ds.documents != null) $("count-docs").textContent = num(ds.documents);
    if (ds.findings != null) $("count-findings").textContent = num(ds.findings);
    const corpus = h.corpus || {};
    const sources = Object.values(corpus.by_source || {}).filter(v => v > 0).length;
    if (sources) $("count-sources").textContent = num(sources);
    // Sprint 3 counts. Fetched separately so a failure here cannot blank the
    // rest of the shell.
    try {
      const intel = await api("/api/intelligence/summary");
      const st = intel.stats || {};
      if (st.findings != null) $("count-claims").textContent = num(st.findings);
      if (st.entities != null) $("count-entities").textContent = num(st.entities);
    } catch { /* the shell works without them */ }
    if (h.domain_name) $("brand-domain").textContent = h.domain_name;
  } catch {
    $("db-dot").className = "status-dot bad";
    $("db-text").textContent = "engine unreachable";
  }
}

function initTheme() {
  const saved = localStorage.getItem("theme");
  if (saved) document.documentElement.setAttribute("data-theme", saved);
  $("theme-toggle").addEventListener("click", () => {
    const now = document.documentElement.getAttribute("data-theme");
    const next = now === "dark" ? "light"
      : now === "light" ? "dark"
      : (matchMedia("(prefers-color-scheme: dark)").matches ? "light" : "dark");
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("theme", next);
  });
}

function initSearch() {
  const input = $("q-global");
  let debounce;
  input.addEventListener("input", () => {
    clearTimeout(debounce);
    debounce = setTimeout(() => {
      const q = input.value.trim();
      if (location.hash !== "#/corpus") {
        Views.Corpus.state.q = q;
        location.hash = "#/corpus";
      } else {
        Views.Corpus.state.q = q;
        Views.Corpus.state.offset = 0;
        Views.Corpus.load();
      }
    }, 280);
  });
  // "/" focuses search, the convention in every tool of this kind.
  document.addEventListener("keydown", e => {
    if (e.key === "/" && document.activeElement !== input &&
        !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) {
      e.preventDefault(); input.focus();
    }
  });
}

addEventListener("hashchange", () => navigate());
addEventListener("DOMContentLoaded", () => {
  initTheme();
  initSearch();
  refreshShell();
  navigate();
  setInterval(refreshShell, 30000);
});
