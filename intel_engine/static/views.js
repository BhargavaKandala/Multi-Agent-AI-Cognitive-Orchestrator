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
  const Findings = {
    async render(el) {
      el.innerHTML = pageHeader({
        title: "Findings",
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

  return { Overview, Corpus, Sources, Findings, Geography };
})();
