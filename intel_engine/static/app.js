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

// Build one result card from a single source's finished data (`a`). Pure
// display: takes the notes + brief the server sent back and turns them into HTML.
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

    // Draw any newly-finished sources. The server appends each source to
    // run.articles as its brief completes, so we only draw the ones we haven't
    // drawn yet — this is what makes results appear one at a time, live.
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

// ===== THE START OF EVERYTHING: the "Run Engine" button =====
// This is the exact point where your typed question leaves the browser and
// travels to our server. If asked "how does the UI talk to the LLM?", this is
// the line to point at: fetch("/api/run", ...) below.
$("go").onclick = async () => {
  $("go").disabled = true;                  // stop double-clicks while a run is going
  $("out").innerHTML = "";                  // clear old result cards
  $("plan").innerHTML = "";                 // clear the old "understood as" panel
  delete $("plan").dataset.filled;
  const st = $("status");
  st.className = "status show";
  st.innerHTML = '<span class="spin">◐</span>Dispatching directive…';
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
}).catch(() => { $("prov").textContent = "engine offline"; });
