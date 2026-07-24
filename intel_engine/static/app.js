/* Autonomous Research Engine — console behaviour.
   A pure HTTP client: it POSTs a run, polls for progress, and renders each
   source as it lands. It holds no engine logic, so the backend can change
   (or this file be replaced by React) without the other knowing. */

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

const bullets = items => (items && items.length)
  ? "<ul>" + items.map(i => "<li>" + esc(i) + "</li>").join("") + "</ul>"
  : '<div class="none">None identified</div>';

function card(a){
  const el = document.createElement("article");
  let body;
  if (a.error){
    body = '<div class="err">⚠ Cognitive engine unavailable for this source<br>'
         + '<span style="color:var(--dim)">' + esc(a.error) + "</span></div>";
  } else {
    const n = a.notes || {};
    body =
      '<div class="grid">'
      + '<div><h3 class="sect">Identified Trends</h3>' + bullets(n.identified_trends) + "</div>"
      + '<div><h3 class="sect">Key Institutions</h3>' + bullets(n.involved_institutions) + "</div>"
      + '<div><h3 class="sect">Hidden Relationships</h3>' + bullets(n.hidden_relationships) + "</div>"
      + '<div><h3 class="sect">Policy Implications</h3>'
      + (n.policy_implications ? "<p>" + esc(n.policy_implications) + "</p>"
                              : '<div class="none">None identified</div>') + "</div>"
      + "</div>"
      + '<div class="brief"><h3 class="sect">Strategic Intelligence Brief'
      + '<span class="tag">' + a.seconds + "s</span></h3>" + md(a.analysis) + "</div>";
  }
  el.innerHTML =
      '<div class="a-head"><div class="a-idx">SOURCE ' + a.index + "</div>"
    + '<div class="a-title">' + esc(a.title) + "</div>"
    + '<div class="a-meta">' + esc(a.source) + " &middot; " + esc(a.published_at)
    + ' &middot; <a href="' + esc(a.url) + '" target="_blank" rel="noopener">origin</a></div></div>'
    + '<div class="a-body">' + body + "</div>";
  return el;
}

let timer = null;

function stop(){ if(timer){clearInterval(timer); timer=null;} $("go").disabled = false; }

function poll(runId){
  let rendered = 0;
  timer = setInterval(async () => {
    let run;
    try { run = await (await fetch("/api/run/" + runId)).json(); }
    catch { return; }                       // transient; next tick retries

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

    while (rendered < run.articles.length){
      $("out").appendChild(card(run.articles[rendered++]));
    }

    const st = $("status");
    if (run.status === "running"){
      st.className = "status show";
      st.innerHTML = '<span class="spin">◐</span>' + esc(run.stage)
        + '<div class="meta">Analysis runs about 10–15s per source — '
        + 'results appear as each one completes.</div>';
    } else if (run.status === "done"){
      st.className = "status show done";
      st.innerHTML = "✔ " + esc(run.stage)
        + '<div class="meta">' + run.articles.length + " sources · retrieval "
        + run.fetch_ms + " ms · total " + run.elapsed + " s</div>";
      stop();
    } else {
      st.className = "status show error";
      st.textContent = "⚠ " + (run.error || "Run failed.");
      stop();
    }
  }, 1200);
}

$("go").onclick = async () => {
  $("go").disabled = true;
  $("out").innerHTML = "";
  $("plan").innerHTML = "";
  delete $("plan").dataset.filled;
  const st = $("status");
  st.className = "status show";
  st.innerHTML = '<span class="spin">◐</span>Dispatching directive…';
  try {
    const res = await fetch("/api/run", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ query: $("q").value, count: +$("n").value })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Request rejected.");
    poll(data.run_id);
  } catch (e) {
    st.className = "status show error";
    st.textContent = "⚠ " + e.message;
    stop();
  }
};

$("q").addEventListener("keydown", e => { if (e.key === "Enter") $("go").click(); });

fetch("/api/health").then(r => r.json()).then(h => {
  $("dot").className = "dot on";
  $("prov").textContent = h.provider + " · " + h.model;
}).catch(() => { $("prov").textContent = "engine offline"; });
