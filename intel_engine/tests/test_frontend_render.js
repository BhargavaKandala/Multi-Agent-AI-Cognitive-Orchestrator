/* Render-path tests for the dashboard — the only frontend tests in the project.
 *
 *     node tests/test_frontend_render.js        (run from intel_engine/)
 *
 * NOT PART OF THE 806. The eleven Python suites need no Node, and this one
 * does, so it is deliberately not folded into that headline figure — a test
 * count that silently depends on a toolchain some clones will not have is a
 * number that lies. Run it when you touch static/.
 *
 * Why it exists: the Ask view decides whether a refusal looks like a result or
 * like an error, whether a fabricated citation is surfaced, and whether an
 * untrusted source title can inject markup. All three are easy to regress and
 * invisible until someone is watching. There was no browser available when
 * this was written — the automation Chrome could not reach loopback — so the
 * view is exercised by loading the REAL ui.js and views.js in a VM context and
 * calling the render function with the shapes /api/ask actually returns.
 *
 * No model, no network, no database. Same rule as the Python suites.
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const DIR = path.join(__dirname, "..", "static");

const sandbox = {
  console,
  document: { getElementById: () => null, addEventListener: () => {} },
  addEventListener: () => {},
  location: { hash: "#/ask" },
  fetch: async () => ({ ok: true, json: async () => ({}) }),
  AbortController: function () { this.signal = {}; this.abort = () => {}; },
  setTimeout, clearTimeout, setInterval, clearInterval,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);

// Load the REAL ui.js and views.js — not reimplementations.
vm.runInContext(fs.readFileSync(path.join(DIR, "ui.js"), "utf8"), ctx);
vm.runInContext(fs.readFileSync(path.join(DIR, "views.js"), "utf8"), ctx);

const Views = vm.runInContext("Views", ctx);
const UI = vm.runInContext("UI", ctx);

let pass = 0, fail = 0;
function check(label, cond, why) {
  if (cond) { pass++; console.log(`  ok   ${label}`); }
  else { fail++; console.log(`  FAIL ${label}${why ? "  — " + why : ""}`); }
}

console.log("=== the module loads and exports what app.js expects ===");
check("UI exposes postJSON", typeof UI.postJSON === "function");
check("Views.Ask exists", Views.Ask && typeof Views.Ask.render === "function");
check("Views.Ask.result is pure-callable",
      typeof Views.Ask.result === "function");
check("Views.Geography still exists",
      Views.Geography && typeof Views.Geography.render === "function");

console.log("\n=== an ANSWER renders ===");
const answered = Views.Ask.result({
  question: "What has happened to the UGC equity regulations?",
  answer: "The Centre has told the Supreme Court that it is reconsidering the "
        + "UGC (Promotion of Equity in Higher Educational Institutions) "
        + "Regulations, 2026. [1] [2] [4]",
  refused: false,
  retrieved: 6,
  citations: [
    { title: "Centre to reconsider UGC equity rules", url: "https://example.org/a", source_name: "News aggregate" },
    { title: "UGC Rollback", url: "https://example.org/b", source_name: "News aggregate" },
  ],
  invalid_citations: [],
}, 41.3);
check("shows the answer text", answered.includes("reconsidering"));
check("shows the citation count", answered.includes("2 citation"));
check("shows elapsed seconds", answered.includes("41.3s"));
check("renders a numbered citation list", answered.includes("<ol class=\"cites\""));
check("citation links open safely",
      answered.includes('rel="noopener"') && answered.includes('target="_blank"'));
check("does NOT show a fabricated-citation warning",
      !answered.includes("fabricated"));

console.log("\n=== a REFUSAL renders as a result, not an error ===");
const refused = Views.Ask.result({
  question: "Which private universities had their accreditation revoked in 2025?",
  answer: "NOT_IN_CORPUS", refused: true, retrieved: 6,
  citations: [], invalid_citations: [],
}, 30.5);
check("says it declined", refused.includes("Declined"));
check("explains that declining is correct",
      refused.includes("correct outcome"));
check("uses the NEUTRAL state, not the error state",
      refused.includes('class="state"') && !refused.includes('class="state error"'),
      "a red error would teach the reader the opposite of the design");
check("does not leak the NOT_IN_CORPUS marker to the reader",
      !refused.includes("NOT_IN_CORPUS"),
      "that string is an internal protocol token");

console.log("\n=== a FABRICATED citation is surfaced ===");
const bad = Views.Ask.result({
  answer: "Something with a bad cite [7]", refused: false, retrieved: 3,
  citations: [{ title: "Real doc", url: "https://example.org/c" }],
  invalid_citations: [7],
}, 22.0);
check("warns about the fabricated citation", bad.includes("fabricated citation"));
check("names which number was invented", bad.includes("7"));
check("uses the error state for it", bad.includes('class="state error"'));

console.log("\n=== an uncited answer is flagged, not presented as solid ===");
const uncited = Views.Ask.result({
  answer: "Schools in Madhya Pradesh were reviewed.", refused: false,
  retrieved: 4, citations: [], invalid_citations: [],
}, 46.2);
check("says there are no citations", uncited.includes("No citations"));
check("tells the reader to be suspicious", uncited.includes("suspicion"));

console.log("\n=== escaping: a hostile source title cannot inject markup ===");
const hostile = Views.Ask.result({
  answer: "ok", refused: false, retrieved: 1,
  citations: [{ title: '<img src=x onerror="alert(1)">', url: 'javascript:alert(2)' }],
  invalid_citations: [],
}, 1.0);
check("script-ish title is escaped",
      !hostile.includes("<img src=x") && hostile.includes("&lt;img"),
      "titles come from fetched web pages and are untrusted");

console.log(`\n  ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
