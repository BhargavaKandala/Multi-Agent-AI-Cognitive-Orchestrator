/* ===========================================================================
   ui.js — shared primitives.

   Everything here returns an HTML STRING rather than a DOM node. The views are
   template-driven and re-render whole regions, so strings compose cleanly and
   there is exactly one escaping discipline to enforce: esc() at the boundary,
   always. A mixed string/node API is where XSS holes live.

   No component in this file fabricates a value. Where data is absent it renders
   an empty state that says so.
   =========================================================================== */

const UI = (() => {

  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /* --- formatting ------------------------------------------------------- */

  const num = n => (n == null ? "—" : Number(n).toLocaleString("en-IN"));

  function relTime(iso) {
    if (!iso) return "—";
    const then = new Date(iso);
    if (isNaN(then)) return "—";
    const secs = Math.round((Date.now() - then.getTime()) / 1000);
    if (secs < 60) return "just now";
    const mins = Math.round(secs / 60);
    if (mins < 60) return mins + "m ago";
    const hrs = Math.round(mins / 60);
    if (hrs < 24) return hrs + "h ago";
    const days = Math.round(hrs / 24);
    if (days < 30) return days + "d ago";
    return then.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  }

  const fmtDate = d => {
    if (!d) return "—";
    const dt = new Date(d);
    return isNaN(dt) ? esc(d)
      : dt.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  };

  /* --- the semantic vocabulary ------------------------------------------
     doc_type -> colour family + human label. One place, so a new document type
     cannot end up styled differently in two views. */
  const DOC_TYPES = {
    gov_notice:     { cls: "gov",     label: "GOV NOTICE" },
    gov_report:     { cls: "gov",     label: "GOV REPORT" },
    gov_page:       { cls: "gov",     label: "GOV PAGE" },
    gov_release:    { cls: "gov",     label: "GOV RELEASE" },
    gov_statistics: { cls: "gov",     label: "STATISTICS" },
    paper:          { cls: "paper",   label: "PAPER" },
    news:           { cls: "news",    label: "NEWS" },
    dataset:        { cls: "dataset", label: "DATASET" },
  };
  const docType = t => DOC_TYPES[t] || { cls: "unknown", label: (t || "unknown").toUpperCase() };

  const typeBadge = t => {
    const d = docType(t);
    return `<span class="badge badge-${d.cls}">${esc(d.label)}</span>`;
  };

  const TIER_TITLE = {
    1: "Tier 1 — primary government or legal instrument",
    2: "Tier 2 — government report or official statistics",
    3: "Tier 3 — peer-reviewed research",
    4: "Tier 4 — established news organisation",
    5: "Tier 5 — other web source",
  };
  const tierBadge = t => t == null ? "" :
    `<span class="tier tier-${esc(t)}" title="${esc(TIER_TITLE[t] || "")}">T${esc(t)}</span>`;

  /* --- layout primitives ------------------------------------------------- */

  const pageHeader = ({ title, sub, actions }) => `
    <div class="page-head">
      <div>
        <h1 class="page-title">${esc(title)}</h1>
        ${sub ? `<div class="page-sub">${esc(sub)}</div>` : ""}
      </div>
      ${actions ? `<div class="page-actions">${actions}</div>` : ""}
    </div>`;

  const panel = ({ title, note, actions, body, flush }) => `
    <section class="panel">
      ${title ? `<div class="panel-head">
        <h2 class="panel-title">${esc(title)}</h2>
        ${note ? `<span class="panel-note">${esc(note)}</span>` : ""}
        ${actions ? `<div class="panel-actions">${actions}</div>` : ""}
      </div>` : ""}
      <div class="panel-body${flush ? " flush" : ""}">${body}</div>
    </section>`;

  const metric = ({ label, value, note, muted }) => `
    <div class="metric">
      <div class="metric-label">${esc(label)}</div>
      <div class="metric-value${muted ? " muted" : ""}">${value}</div>
      ${note ? `<div class="metric-note">${esc(note)}</div>` : ""}
    </div>`;

  const metrics = items => `<div class="metrics">${items.map(metric).join("")}</div>`;

  /* --- states -----------------------------------------------------------
     `sprint` names the sprint that will populate a genuinely-empty feature. It
     is the difference between "this is broken" and "this does not exist yet",
     and it is why no view here has to invent data to look finished. */
  const empty = ({ title, body, sprint }) => `
    <div class="state">
      <div class="state-title">${esc(title)}</div>
      ${body ? `<div class="state-body">${esc(body)}</div>` : ""}
      ${sprint ? `<div class="state-sprint">${esc(sprint)}</div>` : ""}
    </div>`;

  const errorState = ({ title, body }) => `
    <div class="state error">
      <div class="state-title">${esc(title)}</div>
      ${body ? `<div class="state-body">${esc(body)}</div>` : ""}
    </div>`;

  const loading = (rows = 4) => `<div aria-busy="true" aria-live="polite">${
    Array.from({ length: rows }, (_, i) =>
      `<div class="skel skel-row" style="width:${92 - i * 11}%"></div>`).join("")
  }</div>`;

  /* --- charts -----------------------------------------------------------
     Drawn only when the data supports them. `bars` returns an empty state
     rather than an axis with nothing on it. */

  function bars(rows, { max, colourBy } = {}) {
    const items = (rows || []).filter(r => r.value > 0);
    if (!items.length) return empty({ title: "No data yet" });
    const top = max || Math.max(...items.map(r => r.value));
    return `<div class="bars">${items.map(r => {
      const pct = top ? Math.max(2, Math.round((r.value / top) * 100)) : 0;
      const cls = colourBy ? " " + docType(r.key).cls : "";
      return `<div class="bar-row">
        <span class="bar-label" title="${esc(r.label)}">${esc(r.label)}</span>
        <span class="bar-track"><span class="bar-fill${cls}" style="width:${pct}%"></span></span>
        <span class="bar-value">${num(r.value)}</span>
      </div>`;
    }).join("")}</div>`;
  }

  /* Ingestion activity. The server returns only days it observed, so gaps are
     filled here with explicit zeroes — the client is allowed to say "nothing
     happened on this day"; the server is not allowed to invent the row. */
  function sparkBars(activity, days = 14) {
    const series = [];
    const byDay = Object.fromEntries((activity || []).map(a => [a.day, a.count]));
    for (let i = days - 1; i >= 0; i--) {
      const d = new Date();
      d.setDate(d.getDate() - i);
      const key = d.toISOString().slice(0, 10);
      series.push({ day: key, count: byDay[key] || 0 });
    }
    const max = Math.max(1, ...series.map(s => s.count));
    if (!series.some(s => s.count > 0)) {
      return empty({ title: "No ingestion in the last " + days + " days",
                     body: "Run a sweep with `python -m ingest` to populate the corpus." });
    }
    const W = 100, H = 40, gap = 1.4;
    const bw = (W - gap * (series.length - 1)) / series.length;
    const rects = series.map((s, i) => {
      const h = s.count ? Math.max(1.5, (s.count / max) * H) : 0;
      const x = i * (bw + gap);
      return `<rect x="${x.toFixed(2)}" y="${(H - h).toFixed(2)}"
        width="${bw.toFixed(2)}" height="${h.toFixed(2)}" rx="0.6">
        <title>${esc(s.day)}: ${s.count} document${s.count === 1 ? "" : "s"}</title></rect>`;
    }).join("");
    return `<svg class="spark" viewBox="0 0 ${W} ${H + 1}" preserveAspectRatio="none"
              role="img" aria-label="Documents ingested per day over the last ${days} days">
        ${rects}<line class="axis" x1="0" y1="${H + 0.5}" x2="${W}" y2="${H + 0.5}"/>
      </svg>
      <div class="spark-labels"><span>${esc(series[0].day)}</span>
        <span>peak ${max}/day</span><span>${esc(series[series.length - 1].day)}</span></div>`;
  }

  /* --- document row (shared by overview and the corpus explorer) --------- */

  const docRow = d => `
    <tr>
      <td>
        <span class="doc-title">${esc(d.title || "(untitled)")}</span>
        <span class="doc-meta">
          ${d.source_name ? esc(d.source_name) : "unattributed"}
          ${d.publisher && d.publisher !== d.source_name ? "· " + esc(d.publisher) : ""}
          ${d.url ? `· <a href="${esc(d.url)}" target="_blank" rel="noopener">source ↗</a>` : ""}
        </span>
      </td>
      <td class="shrink">${typeBadge(d.doc_type)}</td>
      <td class="shrink">${tierBadge(d.authority_tier)}</td>
      <td class="num shrink">${d.chars == null ? "—" : num(d.chars)}</td>
      <td class="shrink"><span class="doc-meta">${esc(fmtDate(d.published_date))}</span></td>
      <td class="shrink"><span class="doc-meta">${esc(relTime(d.retrieved_at))}</span></td>
    </tr>`;

  const docTable = (items, { emptyTitle, emptyBody } = {}) => {
    if (!items || !items.length) {
      return empty({ title: emptyTitle || "No documents match",
                     body: emptyBody || "Adjust the filters, or run an ingestion sweep." });
    }
    return `<div class="table-wrap"><table>
      <thead><tr>
        <th>Document</th><th>Type</th><th title="Authority tier">Tier</th>
        <th class="num">Chars</th><th>Published</th><th>Retrieved</th>
      </tr></thead>
      <tbody>${items.map(docRow).join("")}</tbody>
    </table></div>`;
  };

  /* --- minimal markdown, for model-written prose ------------------------- */

  function md(text) {
    const out = [];
    let list = false;
    for (const raw of String(text || "").split("\n")) {
      const line = raw.trim();
      if (!line) { if (list) { out.push("</ul>"); list = false; } continue; }
      if (/^[=_]{3,}$/.test(line) || /^-{3,}$/.test(line)) continue;
      const bold = s => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
      if (/^#{1,6}\s/.test(line)) {
        if (list) { out.push("</ul>"); list = false; }
        out.push("<h4>" + bold(line.replace(/^#{1,6}\s*/, "")) + "</h4>");
      } else if (/^[-*]\s+/.test(line)) {
        if (!list) { out.push("<ul>"); list = true; }
        out.push("<li>" + bold(line.replace(/^[-*]\s+/, "")) + "</li>");
      } else if (/^\*\*[^*]+\*\*:?$/.test(line)) {
        if (list) { out.push("</ul>"); list = false; }
        out.push("<h4>" + bold(line).replace(/<\/?strong>/g, "") + "</h4>");
      } else {
        if (list) { out.push("</ul>"); list = false; }
        out.push("<p>" + bold(line) + "</p>");
      }
    }
    if (list) out.push("</ul>");
    return out.join("");
  }

  /* --- fetch with a single, honest failure shape ------------------------- */

  async function api(path) {
    const res = await fetch(path);
    let body = null;
    try { body = await res.json(); } catch { /* non-JSON error page */ }
    if (!res.ok) {
      const detail = (body && body.detail) || `Request failed (${res.status})`;
      throw new Error(detail);
    }
    return body;
  }

  /* POST, with the same failure shape as `api`.
     Kept separate rather than overloading `api` with an options bag, because
     every GET in this dashboard is cacheable and idempotent and every POST is
     not — the distinction is worth keeping visible at the call site.

     The long default timeout is deliberate: answering a question on this
     machine takes 30-110 seconds because the models are pinned to the CPU, and
     a browser's default has no mercy for that. An AbortController gives the
     caller a real error instead of a request that silently never settles. */
  async function postJSON(path, payload, { timeoutMs = 240000 } = {}) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    try {
      const res = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: ctl.signal,
      });
      let body = null;
      try { body = await res.json(); } catch { /* non-JSON error page */ }
      if (!res.ok) {
        const detail = (body && body.detail) || `Request failed (${res.status})`;
        throw new Error(typeof detail === "string" ? detail
                                                  : JSON.stringify(detail));
      }
      return body;
    } catch (err) {
      if (err.name === "AbortError") {
        throw new Error(
          `No answer after ${Math.round(timeoutMs / 1000)}s. The models run on ` +
          `the processor here, so the first question of the day is the slowest ` +
          `— try once more before assuming something is broken.`);
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  return { esc, num, relTime, fmtDate, docType, typeBadge, tierBadge,
           pageHeader, panel, metric, metrics, empty, errorState, loading,
           bars, sparkBars, docRow, docTable, md, api, postJSON };
})();
