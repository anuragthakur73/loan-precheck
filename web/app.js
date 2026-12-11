// The demo page (Week 11 S2). Loads Pyodide and the pinned wheels from this site (no CDN), unpacks bundle.zip (the
// precheck code, rules snapshots, recorded 1A answers, example files) and calls demo.py. Everything runs in the page:
// no server, no model calls, nothing typed here leaves the browser.
import { loadPyodide } from "./pyodide/pyodide.mjs";

const $ = (s) => document.querySelector(s);
const inr = (v) => (v === null || v === undefined ? "blank" : Number(v).toLocaleString("en-IN"));
let demo, gid, figs = [], lastQuestions = [];

async function bytes(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return await r.arrayBuffer();
}

async function boot() {
  const py = await loadPyodide({ indexURL: new URL("./pyodide/", location.href).href });
  const site = py.runPython("import sysconfig; sysconfig.get_paths()['purelib']");
  const wheels = JSON.parse(new TextDecoder().decode(await bytes("wheels.json")));
  for (const w of wheels) py.unpackArchive(await bytes(`wheels/${w}`), "wheel", { extractDir: site });
  py.unpackArchive(await bytes("bundle.zip"), "zip", { extractDir: "/app" });
  py.runPython("import sys; sys.path.insert(0, '/app')");
  demo = py.pyimport("demo");
  const meta = JSON.parse(demo.meta());
  $("#recorded").textContent = meta.recorded;
  window.__maxNotes = meta.max_notes;
  const ex = JSON.parse(demo.examples());
  $("#example").innerHTML = ex.map((e) => `<option value="${e.id}">${e.id} · ${e.caption}</option>`).join("");
  $("#example").dataset.captions = JSON.stringify(Object.fromEntries(ex.map((e) => [e.id,
    `${e.product.replace("_", " ")} · checked on ${e.as_on}`])));
  for (const id of ["#example", "#recheck", "#reset"]) $(id).disabled = false;
  const want = new URLSearchParams(location.search).get("file");
  if (want && ex.some((e) => e.id === want)) $("#example").value = want;
  pick();
  window.__demoReady = true;                                   // for the browser test
}

function pick() {
  gid = $("#example").value;
  $("#caption").textContent = JSON.parse($("#example").dataset.captions)[gid];
  figs = JSON.parse(demo.figures(gid));
  $("#figures").innerHTML = figs.map((f, i) => f.text
    ? `<label for="f${i}">${f.label} <small>(free text; not read by a model here)</small></label>
       <textarea id="f${i}" data-path="${f.path}" maxlength="${window.__maxNotes}" placeholder="none"></textarea>`
    : `<label for="f${i}">${f.label}</label><input id="f${i}" type="number" step="1" inputmode="numeric"
      data-path="${f.path}" value="${f.value ?? ""}" placeholder="blank">`).join("");
  figs.forEach((f, i) => { if (f.text) $(`#f${i}`).value = f.value; });     // as a value: never parsed as HTML
  for (const el of $("#figures").querySelectorAll("input,textarea")) el.addEventListener("input", markChanged);
  check(null);
}

function markChanged() {
  for (const [i, f] of figs.entries()) {
    const el = $(`#f${i}`);
    el.classList.toggle("changed", String(f.value ?? "") !== el.value);
  }
}

function edits() {
  const out = {};
  for (const el of $("#figures").querySelectorAll("input,textarea"))
    out[el.dataset.path] = el.tagName === "TEXTAREA" ? el.value : el.value === "" ? null : Number(el.value);
  return out;
}

function show(res) {
  $("#fig-error").hidden = $("#q-error").hidden = true;
  const ch = res.changed || [];
  $("#changes").hidden = !ch.length;
  $("#changes").textContent = "Changed from the example: " + ch.map((c) => c.path === "notes"
    ? "Officer's notes " + (c.to === null ? "removed" : c.from === null ? "added" : "changed")
    : `${c.label} ${inr(c.from)} → ${inr(c.to)}`).join("; ");
  if (res.questions && res.questions.length) {
    lastQuestions = res.questions;
    $("#questions").hidden = false;
    $("#qform").innerHTML = res.questions.map((q, i) => `<label for="q${i}">${q.label} <small>(${q.rule_id})</small></label>` +
      field(q, i)).join("");
    if (res.error) { $("#q-error").textContent = res.error; $("#q-error").hidden = false; }
    $("#report").hidden = true;
    $("#loading").hidden = true;
    return;
  }
  $("#questions").hidden = true;
  if (res.error) {
    $("#fig-error").textContent = res.error;
    $("#fig-error").hidden = false;
    return;                                                   // keep the last report on screen
  }
  $("#loading").hidden = true;
  const frame = $("#report");
  frame.hidden = false;
  frame.onload = () => { frame.style.height = frame.contentDocument.documentElement.scrollHeight + 20 + "px"; };
  frame.srcdoc = res.html.replace("<head>", '<head><base target="_blank">');
  frame.dataset.status = res.status_label;
}

function field(q, i) {
  if (q.type === "yes/no" || q.type === "choice") {
    const opts = q.type === "yes/no" ? [["true", "Yes"], ["false", "No"]] : q.choices.map((c) => [JSON.stringify(c), c]);
    return `<select id="q${i}"><option value="">Not available yet</option>` +
      opts.map(([v, t]) => `<option value='${v}'>${t}</option>`).join("") + "</select>";
  }
  const num = q.type === "whole number" || q.type === "number";
  return `<input id="q${i}" ${num ? `type="number" step="${q.type === "number" ? "any" : 1}"` : 'type="text"'}
    placeholder="Not available yet">`;
}

function answers() {
  const out = {};
  lastQuestions.forEach((q, i) => {
    const v = $(`#q${i}`).value;
    if (v === "") out[q.id] = null;
    else if (q.type === "yes/no" || q.type === "choice") out[q.id] = JSON.parse(v);
    else if (q.type === "whole number" || q.type === "number") out[q.id] = Number(v);
    else out[q.id] = v;
  });
  return out;
}

function check(ans, tapped = false) {
  show(JSON.parse(demo.run(gid, JSON.stringify(edits()), JSON.stringify(ans))));
  // on a phone the result is below the form: bring it into view after a tap (not on first load)
  if (tapped && matchMedia("(max-width: 860px)").matches) {
    const target = !$("#questions").hidden ? $("#questions") : !$("#fig-error").hidden ? $("#fig-error")
      : !$("#changes").hidden ? $("#changes") : $("#report");
    target.scrollIntoView({ block: "start" });
  }
}

$("#example").addEventListener("change", pick);
$("#recheck").addEventListener("click", (e) => { e.preventDefault(); check(null, true); });
$("#reset").addEventListener("click", (e) => { e.preventDefault(); pick(); });
$("#answer").addEventListener("click", (e) => { e.preventDefault(); check(answers(), true); });
$("#figures").addEventListener("submit", (e) => { e.preventDefault(); check(null); });

boot().catch((err) => {
  $("#loading").textContent = "Could not start Python in this browser: " + err.message;
  console.error(err);
});
