/* ===========================================================================
   views.js — one function per route.

   Each view exposes { render(el, ctx) } and owns its own data loading. Views
   never reach into each other; shared presentation lives in ui.js.

   DATA INTEGRITY RULE, enforced throughout: every number rendered here comes
   from an API response. Features whose data does not exist yet (geography,
   entities, embeddings, quality scores) render an empty state naming the sprint
   that will fill them. Nothing is mocked to make a screen look complete.
   =========================================================================== */

const Views = (() => {
  const { esc, num, relTime, fmtDate, typeBadge, tierBadge, pageHeader, panel,
          metrics, empty, errorState, loading, bars, sparkBars, docTable, md,
          api, docType } = UI;

  /* ======================================================================
     OVERVIEW — what is happening in my corpus?
     ====================================================================== */
  const Overview = {
    async render(el) {
      el.innerHTML = pageHeader({
        title: "Corpus overview",
        sub: "Continuous multi-source ingestion for the monitored domain. Every figure below is counted from the database.",
      }) + loading(5);

      let data, findings;
      try {
        [data, findings] = await Promise.all([
          api("/api/corpus/summary"),
          api("/api/corpus/findings?limit=6").catch(() => ({ findings: [] })),
        ]);
      } catch (e) {
        el.innerHTML = pageHeader({ title: "Corpus overview" }) +
          panel({ body: errorState({ title: "Cannot reach the corpus", body: e.message }) });
        return;
      }

      const c = data.corpus, ds = data.dataset, ing = data.ingestion || {};
      const types = Object.entries(c.by_doc_type || {})
        .map(([k, v]) => ({ key: k, label: docType(k).label, value: v }))
        .sort((a, b) => b.value - a.value);
      const srcs = Object.entries(c.by_source || {})
        .map(([k, v]) => ({ key: k, label: k, value: v }))
        .sort((a, b) => b.value - a.value);

      const span = (c.date_span || []).filter(Boolean);
      const dated = c.with_parsed_date || 0;

      el.innerHTML =
        pageHeader({
          title: "Corpus overview",
          sub: `Continuous multi-source ingestion for ${data.domain}. Every figure is counted from the database.`,
          actions: `<span class="panel-note">${ing.enabled
            ? `scheduled · every ${esc(ing.interval_minutes)}m`
            : "scheduler off"}</span>`,
        }) +
        metrics([
          { label: "Documents", value: num(c.total) },
          { label: "Source types", value: num(types.length),
            note: types.map(t => t.label.toLowerCase()).slice(0, 3).join(", ") },
          { label: "Findings", value: num(ds.findings) },
          { label: "Research runs", value: num(ds.runs) },
          { label: "Indexed chunks", value: ds.chunks ? num(ds.chunks) : "—",
            muted: !ds.chunks, note: ds.chunks ? "" : "Sprint 4" },
        ]) +
        `<div class="grid grid-main" style="margin-top:var(--s4)">
          <div class="grid">
            ${panel({
              title: "Ingestion activity",
              note: "documents retrieved per day · last 14 days",
              body: sparkBars(data.activity, 14),
            })}
            ${panel({
              title: "Recent findings",
              note: `${findings.findings.length} shown`,
              flush: true,
              body: findings.findings.length ? renderFindingList(findings.findings)
                : empty({ title: "No findings yet",
                          body: "Run a research task from the console to produce analysed findings." }),
            })}
          </div>
          <div class="grid">
            ${panel({
              title: "Composition by type",
              note: "of " + num(c.total),
              body: bars(types, { colourBy: true }),
            })}
            ${panel({
              title: "Composition by source",
              body: bars(srcs.filter(s => s.value > 0)),
            })}
            ${panel({
              title: "Coverage",
              body: `<div class="bars">
                <div class="bar-row">
                  <span class="bar-label">Dated</span>
                  <span class="bar-track"><span class="bar-fill" style="width:${
                    c.total ? Math.round(dated / c.total * 100) : 0}%"></span></span>
                  <span class="bar-value">${num(dated)}</span>
                </div></div>
                <div class="doc-meta" style="margin-top:var(--s3)">
                  ${dated} of ${num(c.total)} documents carry a parsed publication date${
                    span.length === 2 ? ` · ${esc(span[0])} → ${esc(span[1])}` : ""}.
                </div>`,
            })}
          </div>
        </div>`;
    },
  };

  function renderFindingList(items) {
    return `<div class="activity">${items.map(f => {
      const notes = f.notes || {};
      const inst = (notes.involved_institutions || []).slice(0, 3);
      return `<div class="activity-item">
        <div class="activity-rail">${typeBadge(f.doc_type).replace(/class="badge[^"]*"/,
          m => m)}</div>
        <div>
          <div class="activity-text"><strong>${esc(f.title || "(untitled)")}</strong></div>
          ${inst.length ? `<div class="doc-meta">${inst.map(i =>
            `<span class="term">${esc(i)}</span>`).join("")}</div>` : ""}
          <div class="activity-time">${esc(relTime(f.created_at))}
            ${f.model ? "· " + esc(f.model) : ""}
            ${f.url ? `· <a href="${esc(f.url)}" target="_blank" rel="noopener">source ↗</a>` : ""}
          </div>
        </div>
      </div>`;
    }).join("")}</div>`;
  }

  /* ======================================================================
     CORPUS — the document explorer
     ====================================================================== */
  const Corpus = {
    state: { doc_type: "", source: "", q: "", offset: 0, limit: 50 },

    async render(el, ctx) {
      if (ctx && ctx.q != null) { this.state.q = ctx.q; this.state.offset = 0; }
      el.innerHTML = pageHeader({
        title: "Documents",
        sub: "Every document the platform has ingested, with its provenance.",
      }) + `<section class="panel"><div id="corpus-panel">${loading(6)}</div></section>`;
      await this.load();
    },

    async load() {
      const host = document.getElementById("corpus-panel");
      if (!host) return;
      const s = this.state;
      const qs = new URLSearchParams();
      if (s.doc_type) qs.set("doc_type", s.doc_type);
      if (s.source) qs.set("source", s.source);
      if (s.q) qs.set("q", s.q);
      qs.set("limit", s.limit); qs.set("offset", s.offset);

      let data, summary;
      try {
        [data, summary] = await Promise.all([
          api("/api/corpus/documents?" + qs.toString()),
          api("/api/corpus/summary"),
        ]);
      } catch (e) {
        host.innerHTML = errorState({ title: "Cannot load documents", body: e.message });
        return;
      }

      const typeKeys = Object.keys(summary.corpus.by_doc_type || {});
      const srcKeys = Object.entries(summary.corpus.by_source || {})
        .filter(([, v]) => v > 0).map(([k]) => k);
      const shown = data.items.length;
      const from = data.total ? s.offset + 1 : 0;

      host.innerHTML = `
        <div class="filters">
          <button class="chip" data-type="" aria-pressed="${!s.doc_type}">All types</button>
          ${typeKeys.map(t => `<button class="chip" data-type="${esc(t)}"
             aria-pressed="${s.doc_type === t}">${esc(docType(t).label)}</button>`).join("")}
          <span style="width:1px;height:18px;background:var(--line)"></span>
          <button class="chip" data-src="" aria-pressed="${!s.source}">All sources</button>
          ${srcKeys.map(n => `<button class="chip" data-src="${esc(n)}"
             aria-pressed="${s.source === n}">${esc(n)}</button>`).join("")}
          <span class="filter-spacer">${data.total
            ? `showing ${from}–${s.offset + shown} of ${num(data.total)}`
            : "no matches"}${s.q ? ` · “${esc(s.q)}”` : ""}</span>
        </div>
        ${docTable(data.items, {
          emptyTitle: s.q ? `No documents match “${s.q}”` : "No documents match these filters",
          emptyBody: "Clear the filters, or run `python -m ingest` to add material.",
        })}
        ${data.total > s.limit ? `<div class="filters" style="border-top:1px solid var(--line);border-bottom:0">
          <button class="btn btn-sm" id="prev" ${s.offset ? "" : "disabled"}>← Newer</button>
          <button class="btn btn-sm" id="next"
            ${s.offset + s.limit >= data.total ? "disabled" : ""}>Older →</button>
          <span class="filter-spacer">page ${Math.floor(s.offset / s.limit) + 1}
            of ${Math.ceil(data.total / s.limit)}</span>
        </div>` : ""}`;

      host.querySelectorAll("[data-type]").forEach(b => b.addEventListener("click", () => {
        this.state.doc_type = b.dataset.type; this.state.offset = 0; this.load();
      }));
      host.querySelectorAll("[data-src]").forEach(b => b.addEventListener("click", () => {
        this.state.source = b.dataset.src; this.state.offset = 0; this.load();
      }));
      const prev = host.querySelector("#prev"), next = host.querySelector("#next");
      if (prev) prev.addEventListener("click", () => {
        this.state.offset = Math.max(0, this.state.offset - this.state.limit); this.load();
      });
      if (next) next.addEventListener("click", () => {
        this.state.offset += this.state.limit; this.load();
      });
    },
  };

  /* ======================================================================
     SOURCES — the provenance ledger
     ====================================================================== */
  const Sources = {
    async render(el) {
      el.innerHTML = pageHeader({
        title: "Sources",
        sub: "Where the corpus comes from, under what licence, and how it is fetched.",
      }) + `<section class="panel" id="src-panel">${loading(5)}</section>`;

      let data;
      try { data = await api("/api/corpus/sources"); }
      catch (e) {
        document.getElementById("src-panel").innerHTML =
          errorState({ title: "Cannot load sources", body: e.message });
        return;
      }

      const rows = data.sources.map(s => `
        <tr>
          <td>
            <span class="doc-title">${esc(s.name)}</span>
            <span class="doc-meta">
              ${s.base_url ? `<a href="${esc(s.base_url)}" target="_blank" rel="noopener">${
                esc(s.base_url.replace(/^https?:\/\//, ""))} ↗</a>` : "no base url"}
            </span>
          </td>
          <td class="shrink">${tierBadge(s.authority_tier)}</td>
          <td class="shrink">${typeBadge(s.doc_type)}</td>
          <td class="num shrink">${num(s.documents)}</td>
          <td class="shrink"><span class="doc-meta">${esc(relTime(s.last_ingested))}</span></td>
          <td><span class="doc-meta">${esc(s.licence || "unspecified")}</span></td>
        </tr>`).join("");

      document.getElementById("src-panel").innerHTML = `
        <div class="panel-head">
          <h2 class="panel-title">Registered sources</h2>
          <span class="panel-note">${data.sources.length} registered · ordered by authority</span>
        </div>
        <div class="table-wrap"><table>
          <thead><tr>
            <th>Source</th><th title="Authority tier">Tier</th><th>Type</th>
            <th class="num">Docs</th><th>Last ingested</th><th>Licence</th>
          </tr></thead><tbody>${rows}</tbody>
        </table></div>
        <div class="filters" style="border-bottom:0;border-top:1px solid var(--line)">
          <span class="panel-note">
            Tier 1 primary government · 2 official reports and statistics ·
            3 peer-reviewed · 4 news · 5 other
          </span>
        </div>`;
    },
  };

  /* ======================================================================
     FINDINGS
     ====================================================================== */
  const Analyses = {
    async render(el) {
      el.innerHTML = pageHeader({
        title: "Source analyses",
        sub: "Analysed sources, each linked to the document it was drawn from.",
      }) + `<section class="panel" id="f-panel">${loading(6)}</section>`;
      let data;
      try { data = await api("/api/corpus/findings?limit=40"); }
      catch (e) {
        document.getElementById("f-panel").innerHTML =
          errorState({ title: "Cannot load findings", body: e.message });
        return;
      }
      const host = document.getElementById("f-panel");
      if (!data.findings.length) {
        host.innerHTML = empty({
          title: "No findings yet",
          body: "Findings are produced when a research run analyses a document. Open the research console to start one.",
        });
        return;
      }
      host.innerHTML = `
        <div class="panel-head">
          <h2 class="panel-title">Analysed findings</h2>
          <span class="panel-note">${data.findings.length} most recent</span>
        </div>
        ${data.findings.map(f => {
          const n = f.notes || {};
          return `<div class="region">
            <div class="region-head">
              ${typeBadge(f.doc_type)}
              <span class="region-tag">${esc(relTime(f.created_at))}
                ${f.model ? "· " + esc(f.model) : ""}</span>
            </div>
            <div class="doc-title" style="margin-bottom:var(--s2)">
              ${f.url ? `<a href="${esc(f.url)}" target="_blank" rel="noopener">${
                esc(f.title || "(untitled)")} ↗</a>` : esc(f.title || "(untitled)")}
            </div>
            ${(n.involved_institutions || []).length ? `<div style="margin-bottom:var(--s2)">${
              n.involved_institutions.map(i => `<span class="term">${esc(i)}</span>`).join("")
            }</div>` : ""}
            ${f.brief ? `<div class="prose">${md(f.brief.slice(0, 700))}</div>` : ""}
            ${n.uncertainty ? `<div class="uncertainty">
              <span class="unc-label">Uncertainty</span>${esc(n.uncertainty)}</div>` : ""}
          </div>`;
        }).join("")}`;
    },
  };

  /* ======================================================================
     GEOGRAPHY — deliberately empty until Sprint 3
     ====================================================================== */
  const Geography = {
    async render(el) {
      el.innerHTML = pageHeader({
        title: "Regions",
        sub: "Geographic distribution of policy attention across Indian states and districts.",
      }) + panel({
        body: empty({
          title: "Geographic data not yet modelled",
          body: "Documents are not yet resolved to regions, so there is nothing truthful to map. This view will show state and district coverage once the gazetteer and region tables exist.",
          sprint: "Sprint 3 — geographic metadata & entity modelling",
        }),
      });
    },
  };


  /* ======================================================================
     SPRINT 3 — the intelligence layer
     Findings, entities, relationships and the decision layer, each rendered
     from real API data. Provenance is navigable: a finding opens its own
     trail, and every trail ends at a source URL.
     ====================================================================== */

  const TYPE_LABEL = t => String(t || "unknown").replace(/_/g, " ");

  /* Corroboration status is the one place colour carries a judgement, so it
     gets its own vocabulary rather than reusing the document-type palette. */
  const CORROB = {
    independently_corroborated: { cls: "badge-gov",     label: "INDEPENDENT" },
    multi_source:               { cls: "badge-dataset", label: "MULTI-SOURCE" },
    single_source:              { cls: "badge-unknown", label: "SINGLE SOURCE" },
    contradicted:               { cls: "badge-news",    label: "CONTRADICTED" },
  };
  const corrobBadge = s => {
    const c = CORROB[s] || CORROB.single_source;
    return `<span class="badge ${c.cls}">${esc(c.label)}</span>`;
  };

  const Findings = {
    state: { finding_type: "", q: "", offset: 0, limit: 25 },

    async render(el) {
      el.innerHTML = pageHeader({
        title: "Findings",
        sub: "Structured claims extracted from evidence. Every claim links to the document it came from.",
      }) + `<section class="panel"><div id="f3-panel">${loading(6)}</div></section>`;
      await this.load();
    },

    async load() {
      const host = document.getElementById("f3-panel");
      if (!host) return;
      const s = this.state;
      const qs = new URLSearchParams();
      if (s.finding_type) qs.set("finding_type", s.finding_type);
      if (s.q) qs.set("q", s.q);
      qs.set("limit", s.limit); qs.set("offset", s.offset);

      let data, summary;
      try {
        [data, summary] = await Promise.all([
          api("/api/intelligence/findings?" + qs.toString()),
          api("/api/intelligence/summary"),
        ]);
      } catch (e) {
        host.innerHTML = errorState({ title: "Cannot load findings", body: e.message });
        return;
      }

      if (!summary.stats.findings) {
        host.innerHTML = empty({
          title: "No findings extracted yet",
          body: "Findings are produced when a research run analyses a source. Open the research console and run a question.",
        });
        return;
      }

      const types = summary.stats.findings_by_type || {};
      host.innerHTML = `
        <div class="filters">
          <button class="chip" data-t="" aria-pressed="${!s.finding_type}">All types</button>
          ${Object.entries(types).map(([t, n]) => `<button class="chip" data-t="${esc(t)}"
             aria-pressed="${s.finding_type === t}">${esc(TYPE_LABEL(t))} ${n}</button>`).join("")}
          <span class="filter-spacer">${data.total
            ? `${s.offset + 1}–${s.offset + data.items.length} of ${num(data.total)}`
            : "no matches"}</span>
        </div>
        ${data.items.length ? data.items.map(f => `
          <div class="region">
            <div class="region-head">
              <span class="badge badge-${UI.docType(f.doc_type).cls}">${
                esc(TYPE_LABEL(f.finding_type))}</span>
              ${f.confidence != null ? `<span class="region-tag">confidence ${
                f.confidence.toFixed(2)}</span>` : ""}
              ${f.event_date ? `<span class="region-tag">${esc(f.event_date)}</span>` : ""}
              <span class="region-tag" style="margin-left:auto">${
                esc(f.extraction_model || "")}</span>
            </div>
            <div class="claim">${esc(f.statement)}</div>
            ${f.entities.length ? `<div style="margin-bottom:var(--s2)">${
              f.entities.map(en => `<span class="term">${esc(en.name)}</span>`).join("")
            }</div>` : ""}
            <div class="doc-meta">
              ${tierBadge(f.authority_tier)}
              ${esc(f.source_name || "unattributed")} ·
              ${f.url ? `<a href="${esc(f.url)}" target="_blank" rel="noopener">${
                esc((f.document_title || "source").slice(0, 60))} ↗</a>` : "no url"}
              · <button class="btn btn-sm btn-ghost" data-prov="${f.finding_id}"
                  style="padding:1px 6px">why?</button>
            </div>
            <div id="prov-${f.finding_id}"></div>
          </div>`).join("")
          : empty({ title: "No findings match", body: "Clear the filters to see all." })}
        ${data.total > s.limit ? `<div class="filters" style="border-bottom:0;border-top:1px solid var(--line)">
          <button class="btn btn-sm" id="f3-prev" ${s.offset ? "" : "disabled"}>← Newer</button>
          <button class="btn btn-sm" id="f3-next"
            ${s.offset + s.limit >= data.total ? "disabled" : ""}>Older →</button>
        </div>` : ""}`;

      host.querySelectorAll("[data-t]").forEach(b => b.addEventListener("click", () => {
        this.state.finding_type = b.dataset.t; this.state.offset = 0; this.load();
      }));
      host.querySelectorAll("[data-prov]").forEach(b =>
        b.addEventListener("click", () => showProvenance(b.dataset.prov)));
      const prev = host.querySelector("#f3-prev"), next = host.querySelector("#f3-next");
      if (prev) prev.addEventListener("click", () => {
        this.state.offset = Math.max(0, this.state.offset - this.state.limit); this.load();
      });
      if (next) next.addEventListener("click", () => {
        this.state.offset += this.state.limit; this.load();
      });
    },
  };

  /* The provenance trail — the answer to "why does the system believe this?".
     Rendered inline beneath the claim so the question and answer stay together. */
  async function showProvenance(findingId) {
    const host = document.getElementById("prov-" + findingId);
    if (!host) return;
    if (host.dataset.open) { host.innerHTML = ""; delete host.dataset.open; return; }
    host.dataset.open = "1";
    host.innerHTML = loading(2);
    let p;
    try { p = await api("/api/intelligence/findings/" + findingId); }
    catch (e) { host.innerHTML = errorState({ title: "Cannot load provenance", body: e.message }); return; }

    const chain = [
      ["Claim", esc(p.statement)],
      ["Document", p.url
        ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title || "(untitled)")} ↗</a>`
        : esc(p.title || "(untitled)")],
      ["Source", `${tierBadge(p.authority_tier)} ${esc(p.source_name || "unattributed")}${
        p.publisher && p.publisher !== p.source_name ? " · " + esc(p.publisher) : ""}`],
      ["Published", esc(p.published_date || "undated")],
      ["Retrieved", esc(relTime(p.retrieved_at))],
      ["Licence", esc(p.licence || "unspecified")],
      ["Extraction", `${esc(p.extraction_method)} · ${esc(p.extraction_model || "?")}`],
    ];

    host.innerHTML = `
      <div style="margin-top:var(--s3);border-left:2px solid var(--accent-line);
                  padding-left:var(--s3)">
        <div class="panel-note" style="margin-bottom:var(--s2)">PROVENANCE TRAIL</div>
        ${chain.map(([k, v]) => `<div class="plan-row">
          <span class="plan-key">${esc(k)}</span><span>${v}</span></div>`).join("")}
        ${p.entities.length ? `<div class="plan-row"><span class="plan-key">Entities</span>
          <span>${p.entities.map(e => `<span class="term">${esc(e.canonical_name)}
            <span style="color:var(--ink-4)">${esc(e.entity_type)}</span></span>`).join("")}</span>
        </div>` : ""}
        ${p.locations.length ? `<div class="plan-row"><span class="plan-key">Locations</span>
          <span>${p.locations.map(l => `<span class="term">${
            esc([l.city, l.district, l.state, l.country].filter(Boolean).join(", "))}
            <span style="color:var(--ink-4)">${esc(l.extraction_method)}</span></span>`).join("")}</span>
        </div>` : ""}
        <div class="plan-row"><span class="plan-key">Corroboration</span><span>${
          p.corroborating.length
            ? `${p.corroborating.length} other finding${p.corroborating.length === 1 ? "" : "s"} make the same claim:<br>`
              + p.corroborating.map(c => `<span class="doc-meta">· ${
                  esc(c.source_name || "unattributed")}${c.url
                  ? ` — <a href="${esc(c.url)}" target="_blank" rel="noopener">source ↗</a>` : ""}</span>`).join("<br>")
            : `<span class="doc-meta">single source — no other document in the corpus makes this claim</span>`
        }</span></div>
        ${p.contradictions.length ? `<div class="plan-row">
          <span class="plan-key">Conflicts</span><span>${p.contradictions.map(c =>
            `<span class="badge badge-news">${esc(c.kind.replace(/_/g, " "))}</span>
             <span class="doc-meta">${esc(c.detail || "")}</span>`).join("<br>")}</span></div>` : ""}
        ${p.decisions.length ? `<div class="plan-row"><span class="plan-key">Decisions</span>
          <span>${p.decisions.map(dd => `<span class="doc-meta">${esc(dd.decision_type)} =
            <b>${esc(dd.label)}</b> ${dd.confidence != null ? "(" + dd.confidence.toFixed(2) + ")" : ""}
            · ${esc(dd.provider)}/${esc(dd.model || "?")}${
              dd.latency_ms ? " · " + dd.latency_ms + "ms" : ""}</span>`).join("<br>")}</span>
        </div>` : ""}
      </div>`;
  }

  const Entities = {
    async render(el) {
      el.innerHTML = pageHeader({
        title: "Entities",
        sub: "Canonical actors. Multiple spellings of one organisation are collapsed into a single record.",
      }) + `<section class="panel" id="e3-panel">${loading(5)}</section>`;
      let data, summary;
      try {
        [data, summary] = await Promise.all([
          api("/api/intelligence/entities?limit=100"),
          api("/api/intelligence/summary"),
        ]);
      } catch (e) {
        document.getElementById("e3-panel").innerHTML =
          errorState({ title: "Cannot load entities", body: e.message });
        return;
      }
      const host = document.getElementById("e3-panel");
      if (!data.entities.length) {
        host.innerHTML = empty({
          title: "No entities yet",
          body: "Entities are created when findings are extracted. Run a research question first.",
        });
        return;
      }
      const merged = summary.stats.entities_with_multiple_aliases || 0;
      host.innerHTML = `
        <div class="panel-head">
          <h2 class="panel-title">Canonical entities</h2>
          <span class="panel-note">${num(summary.stats.entities)} entities ·
            ${num(summary.stats.aliases)} aliases ·
            <b>${num(merged)}</b> with more than one spelling collapsed</span>
        </div>
        <div class="table-wrap"><table>
          <thead><tr><th>Entity</th><th>Type</th><th class="num">Findings</th>
            <th>Known spellings</th></tr></thead>
          <tbody>${data.entities.map(e => `<tr>
            <td><span class="doc-title">${esc(e.canonical_name)}</span></td>
            <td class="shrink"><span class="badge">${esc(TYPE_LABEL(e.entity_type))}</span></td>
            <td class="num shrink">${num(e.finding_count)}</td>
            <td>${e.aliases.length > 1
              ? e.aliases.map(a => `<span class="term">${esc(a)}</span>`).join("")
              : `<span class="doc-meta">one spelling</span>`}</td>
          </tr>`).join("")}</tbody>
        </table></div>`;
    },
  };

  const Relationships = {
    async render(el) {
      el.innerHTML = pageHeader({
        title: "Relationships",
        sub: "Typed connections between entities. Each one is backed by the documents that support it — none exists because a model asserted it.",
      }) + `<section class="panel" id="r3-panel">${loading(5)}</section>`;
      let data;
      try { data = await api("/api/intelligence/relationships?limit=100"); }
      catch (e) {
        document.getElementById("r3-panel").innerHTML =
          errorState({ title: "Cannot load relationships", body: e.message });
        return;
      }
      const host = document.getElementById("r3-panel");
      if (!data.relationships.length) {
        host.innerHTML = empty({
          title: "No relationships yet",
          body: "Relationships are extracted alongside findings, and are only stored when both endpoints appear in the same evidence.",
        });
        return;
      }
      host.innerHTML = `
        <div class="panel-head">
          <h2 class="panel-title">Evidence-backed relationships</h2>
          <span class="panel-note">${data.relationships.length} shown · ordered by supporting documents</span>
        </div>
        <div class="table-wrap"><table>
          <thead><tr><th>Subject</th><th>Predicate</th><th>Object</th>
            <th class="num">Documents</th><th class="num">Findings</th></tr></thead>
          <tbody>${data.relationships.map(r => `<tr>
            <td><span class="doc-title">${esc(r.subject)}</span>
              <span class="doc-meta">${esc(TYPE_LABEL(r.subject_type))}</span></td>
            <td class="shrink"><span class="badge badge-dataset">${
              esc(TYPE_LABEL(r.predicate))}</span></td>
            <td><span class="doc-title">${esc(r.object)}</span>
              <span class="doc-meta">${esc(TYPE_LABEL(r.object_type))}</span></td>
            <td class="num shrink">${num(r.evidence_documents)}</td>
            <td class="num shrink">${num(r.evidence_findings)}</td>
          </tr>`).join("")}</tbody>
        </table></div>`;
    },
  };

  const Decisions = {
    async render(el) {
      el.innerHTML = pageHeader({
        title: "Decision layer",
        sub: "Cheap bounded classification in front of expensive reasoning, and the corroboration computed over what it let through.",
      }) + `<div class="grid grid-2" id="d3-panel">${loading(5)}</div>`;
      let dec, corr;
      try {
        [dec, corr] = await Promise.all([
          api("/api/intelligence/decisions"),
          api("/api/intelligence/corroboration?limit=20"),
        ]);
      } catch (e) {
        document.getElementById("d3-panel").innerHTML =
          panel({ body: errorState({ title: "Cannot load the decision layer", body: e.message }) });
        return;
      }
      const p = dec.provider;
      const routes = dec.observed_routes || {};
      const rt = p.routing || {};

      document.getElementById("d3-panel").innerHTML =
        panel({
          title: "Provider",
          note: p.enabled ? "enabled" : "disabled",
          body: `
            <div class="plan-row"><span class="plan-key">Provider</span>
              <span>${esc(p.provider)} — ${p.available
                ? '<span style="color:var(--ok)">available</span>'
                : '<span style="color:var(--bad)">unavailable</span>'}</span></div>
            <div class="plan-row"><span class="plan-key">Model</span>
              <span class="doc-meta">${esc(p.model)}</span></div>
            <div class="plan-row"><span class="plan-key">Mechanism</span>
              <span>Constrains the model to one token and reads the probability
                distribution over the allowed labels. Not prose, and not a
                confidence the model states about itself.</span></div>
            <div class="plan-row"><span class="plan-key">Thresholds</span>
              <span class="doc-meta">high ${rt.high_confidence} · low ${rt.low_confidence}
                · min margin ${rt.min_margin}</span></div>
            <div class="plan-row"><span class="plan-key">Decisions</span>
              <span class="doc-meta">${num(dec.decisions_recorded)} recorded${
                dec.avg_latency_ms ? " · mean " + dec.avg_latency_ms + " ms" : ""}</span></div>
            <div class="plan-row"><span class="plan-key">Jev</span>
              <span class="doc-meta">${p.jev.implemented ? "implemented" : "not implemented"} ·
                credentials ${p.jev.credentials_configured ? "configured" : "absent"}.
                Jev is a hosted API; this provider is a local logit-based
                equivalent and is not Jev.</span></div>`,
        }) +
        panel({
          title: "Routing",
          note: Object.keys(routes).length ? "observed" : "no runs recorded yet",
          body: Object.keys(routes).length
            ? bars(Object.entries(routes).map(([k, v]) => ({
                key: k, label: k, value: v })))
              + `<div class="doc-meta" style="margin-top:var(--s3)">${
                  Object.entries(rt.routes || {}).map(([k, v]) =>
                    `<b>${esc(k)}</b> — ${esc(v)}`).join("<br>")}</div>`
            : empty({ title: "No routing recorded", body: "Run a research question to populate this." }),
        }) +
        panel({
          title: "Corroboration",
          // The bars below count CLAIMS, so the note must too — labelling them
          // "findings" made the totals disagree with the chart beneath them.
          note: `${num(corr.distinct_claims)} claims · ${num(corr.total_findings)} findings`,
          body: corr.total_findings ? `
            ${bars([
              { key: "independent", label: "Independent", value: corr.independently_corroborated },
              { key: "multi", label: "Multi-source", value: corr.multi_source },
              { key: "single", label: "Single source", value: corr.single_source },
            ])}
            <div class="doc-meta" style="margin-top:var(--s3)">
              Counted in claims, not findings: two findings that normalise to the
              same statement are one claim with two pieces of support.
              Independent means distinct sources with distinct text. Several
              documents carrying one syndicated release count as multi-source,
              not as confirmation.
            </div>` : empty({ title: "Nothing to corroborate yet" }),
        }) +
        panel({
          title: "Most corroborated claims",
          flush: true,
          body: (corr.groups || []).filter(g => g.supporting_source_count > 1).length
            ? (corr.groups || []).filter(g => g.supporting_source_count > 1)
                .slice(0, 10).map(g => `<div class="ev-row">
                  <span class="ev-name">${corrobBadge(g.status)}
                    ${esc(g.supporting_source_names.join(", ") || "unattributed")}</span>
                  <span class="ev-n">${g.supporting_source_count}</span>
                </div>`).join("")
            : empty({
                title: "No claim yet has more than one source",
                body: "Corroboration needs the same claim to appear in documents from different sources. Run more research on one topic.",
              }),
        });
    },
  };

  /* ======================================================================
     SPRINT 3 (addendum) — retrieval metadata and measurement

     What was fetched, how it scored, and what became of it — INCLUDING the
     candidates the gate rejected. Those discards are the half that makes gate
     precision measurable, and they were previously scored in memory and
     forgotten. This view also states plainly what the numbers do NOT yet
     support, because a trend across runs asking different questions is not a
     controlled comparison.
     ====================================================================== */

  const GATE_BADGE = {
    analysed: "badge-gov", near: "badge-dataset", spare: "badge-unknown",
    fallback: "badge-news", dropped: "badge-unknown",
  };

  const Retrieval = {
    state: { gate_status: "" },

    async render(el) {
      el.innerHTML = pageHeader({
        title: "Retrieval",
        sub: "What the engine fetched, how each candidate scored, and what became of it — including the ones it refused.",
      }) + `<div id="rt-panel">${loading(6)}</div>`;
      await this.load();
    },

    async load() {
      const host = document.getElementById("rt-panel");
      if (!host) return;
      const qs = new URLSearchParams({ limit: "60" });
      if (this.state.gate_status) qs.set("gate_status", this.state.gate_status);
      let data, runs;
      try {
        [data, runs] = await Promise.all([
          api("/api/retrievals?" + qs.toString()),
          api("/api/runs?limit=40"),
        ]);
      } catch (e) {
        host.innerHTML = panel({
          body: errorState({ title: "Cannot load retrieval metadata", body: e.message }) });
        return;
      }

      const s = data.summary || {};
      const byStatus = s.by_gate_status || {};
      const enriched = (data.items || []).filter(r => r.outcome === "enriched");
      // A document analysed on a handful of characters means extraction failed
      // silently. Worth surfacing, not burying — it costs a full reasoning pass
      // and yields near-worthless findings.
      const thin = enriched.filter(r => (r.content_chars || 0) < 400);

      host.innerHTML =
        metrics([
          { label: "Candidates recorded", value: num(s.total_retrievals) },
          { label: "Rejected by the gate", value: num(byStatus.dropped || 0),
            note: "kept on purpose — precision is unmeasurable without them" },
          { label: "Runs with metrics", value: `${num(s.runs_with_metrics)} / ${num(s.runs_total)}`,
            note: "earlier runs predate measurement" },
          { label: "Thin extractions", value: num(thin.length),
            muted: thin.length === 0,
            note: "analysed on under 400 characters" },
        ]) +
        (thin.length ? panel({
          title: "Extraction may have failed silently",
          note: `${thin.length} analysed on very little text`,
          body: `<div class="doc-meta" style="margin-bottom:var(--s3)">
              These were fetched and reasoned over, but almost no text was
              extracted. Each costs a full reasoning pass and produces findings
              worth little. This is visible only because retrieval metadata is
              now recorded.
            </div>` + thin.map(r => `<div class="ev-row">
              <span class="ev-name">${esc(r.title || r.url || "untitled")}</span>
              <span class="ev-n">${num(r.content_chars)} chars</span>
            </div>`).join(""),
        }) : "") +
        panel({
          title: "Candidates",
          note: `${num((data.items || []).length)} shown`,
          flush: true,
          body: `<div class="filters">
              ${["", "analysed", "near", "spare", "dropped"].map(v => `
                <button class="chip${this.state.gate_status === v ? " on" : ""}"
                        data-gate="${v}">${v ? esc(v) : "all"}</button>`).join("")}
              <span class="filter-spacer">score is the deterministic gate, not a model</span>
            </div>
            <div class="table-wrap"><table>
              <thead><tr>
                <th class="num">#</th><th>Title</th><th>Source</th>
                <th class="num">Score</th><th>Gate</th>
                <th class="num">Chars</th><th>Query</th>
              </tr></thead>
              <tbody>${(data.items || []).map(r => `<tr>
                <td class="num shrink">${r.rank ?? "—"}</td>
                <td><span class="doc-title">${esc(r.title || "untitled")}</span></td>
                <td class="shrink">${esc(r.source_name || "—")}</td>
                <td class="num shrink">${r.gate_score == null ? "—" : r.gate_score.toFixed(2)}</td>
                <td class="shrink"><span class="badge ${
                  GATE_BADGE[r.gate_status] || "badge-unknown"}">${
                  esc(r.gate_status || "—")}</span></td>
                <td class="num shrink">${r.content_chars == null
                  ? '<span class="none">not fetched</span>' : num(r.content_chars)}</td>
                <td class="shrink"><span class="doc-meta">${esc(r.query || "—")}</span></td>
              </tr>`).join("") || `<tr><td colspan="7">${
                empty({ title: "No retrievals recorded yet",
                        body: "Run a research question. Candidates are recorded as they are fetched, before analysis begins." })
              }</td></tr>`}</tbody>
            </table></div>`,
        }) +
        panel({
          title: "Run history",
          note: "the trend substrate",
          body: `<div class="doc-meta" style="margin-bottom:var(--s3)">
              Per-run metrics are retained from this sprint onward. Runs showing
              <b>not measured</b> predate that — reported as absent rather than
              as zero, because "not measured" and "measured as none" are
              different claims. <b>This is instrumentation, not evidence:</b>
              these runs asked different questions over a changing corpus, so the
              series is descriptive. A frozen evaluation set is what would license
              a claim of improvement.
            </div>` +
            ((runs.runs || []).slice(0, 12).map(r => `<div class="ev-row">
              <span class="ev-name">${esc((r.query || r.run_id).slice(0, 70))}</span>
              <span class="ev-n">${r.metrics
                ? `${num(r.metrics.analysed ?? 0)} analysed`
                : '<span class="none">not measured</span>'}</span>
            </div>`).join("") || empty({ title: "No runs recorded" })),
        });

      host.querySelectorAll("[data-gate]").forEach(b => {
        b.addEventListener("click", () => {
          this.state.gate_status = b.dataset.gate;
          this.load();
        });
      });
    },
  };

  return { Overview, Corpus, Sources, Analyses, Geography,
           Findings, Entities, Relationships, Decisions, Retrieval };
})();
