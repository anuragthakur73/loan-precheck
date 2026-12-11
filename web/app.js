// The demo page (Week 11 S2). Loads Pyodide and the pinned wheels from this site (no CDN), unpacks bundle.zip (the
// precheck code, rules snapshots, recorded 1A answers, example files) and calls demo.py. Everything runs in the page:
// no server, no model calls, nothing typed here leaves the browser.
import { loadPyodide } from "./pyodide/pyodide.mjs";

const $ = (s) => document.querySelector(s);
const inr = (v) => (v === null || v === undefined ? "blank" : Number(v).toLocaleString("en-IN"));
let demo, blank, gid, figs = [], lastQuestions = [], mode = "example", deferred = new Set(), docsTicked = new Set();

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
  blank = py.pyimport("blank");
  const meta = JSON.parse(demo.meta());
  $("#recorded").textContent = meta.recorded;
  window.__maxNotes = meta.max_notes;
  const ex = JSON.parse(demo.examples());
  $("#example").innerHTML = ex.map((e) => `<option value="${e.id}">${e.id} · ${e.caption}</option>`).join("");
  $("#example").dataset.captions = JSON.stringify(Object.fromEntries(ex.map((e) => [e.id,
    `${e.product.replace("_", " ")} · checked on ${e.as_on}`])));
  for (const id of ["#example", "#recheck", "#reset", "#mode-example", "#mode-blank"]) $(id).disabled = false;
  const q = new URLSearchParams(location.search), want = q.get("file");
  if (want && ex.some((e) => e.id === want)) $("#example").value = want;
  pick();
  if (q.get("mode") === "blank") setMode("blank");
  window.__demoReady = true;                                   // for the browser test
  window.__blank = { values: () => blankValues(), docs: () => blankDocs(), deferred: () => [...deferred] };  // read-only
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
  $("#fig-error").hidden = $("#q-error").hidden = $("#b-error").hidden = true;
  const ch = res.changed || [];
  $("#changes").hidden = !ch.length;
  $("#changes").textContent = "Changed from the example: " + ch.map((c) => c.path === "notes"
    ? "Officer's notes " + (c.to === null ? "removed" : c.from === null ? "added" : "changed")
    : `${c.label} ${inr(c.from)} → ${inr(c.to)}`).join("; ");
  if (res.questions && res.questions.length) {
    lastQuestions = res.questions;
    $("#questions").hidden = false;
    $("#qform").innerHTML = res.questions.map((q, i) => `<label for="q${i}">${q.form_label || q.label} <small>(${q.rule_id})</small></label>` +
      field(q, i)).join("");
    if (res.error) { $("#q-error").textContent = res.error; $("#q-error").hidden = false; }
    $("#report").hidden = true;
    $("#loading").hidden = true;
    return;
  }
  $("#questions").hidden = true;
  if (res.error) {
    const box = mode === "blank" ? $("#b-error") : $("#fig-error");
    box.textContent = res.error;
    box.hidden = false;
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
    const opts = q.type === "yes/no" ? [["true", "Yes"], ["false", "No"]]
      : q.choices.map((c, k) => [JSON.stringify(c), (q.choice_labels || q.choices)[k]]);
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
$("#answer").addEventListener("click", (e) => {
  e.preventDefault();
  if (mode === "blank") blankAnswer(); else check(answers(), true);
});
$("#mode-example").addEventListener("click", (e) => { e.preventDefault(); setMode("example"); });
$("#mode-blank").addEventListener("click", (e) => { e.preventDefault(); setMode("blank"); });
$("#b-product").addEventListener("change", () => renderBlank(true));
$("#b-co").addEventListener("change", () => renderBlank(false));
$("#b-check").addEventListener("click", (e) => { e.preventDefault(); deferred = new Set(); blankCheck(true); });
$("#b-clear").addEventListener("click", (e) => { e.preventDefault(); renderBlank(true); });

// ------------------------------------------------------------------ blank file (Week 12, for A1)
function setMode(m) {
  mode = m;
  $("#mode-example").classList.toggle("on", m === "example");
  $("#mode-blank").classList.toggle("on", m === "blank");
  $("#example-panel").hidden = $("#figures-panel").hidden = m !== "example";
  $("#blank-panel").hidden = m !== "blank";
  $("#questions").hidden = true;
  $("#changes").hidden = true;
  if (m === "blank") {
    if (!$("#b-form").children.length) renderBlank(true);
    $("#report").hidden = true;
    $("#loading").hidden = false;
    $("#loading").textContent = "Enter the file on the left, then Check this file.";
  } else {
    pick();
  }
}

function renderBlank(fresh) {
  const keep = fresh ? {} : blankValues(true);
  if (fresh) {                                                // a new file starts with nothing ticked or carried over
    docsTicked = new Set(); deferred = new Set(); extraValues = {};
    $("#b-docs").innerHTML = "";
  }
  const secs = JSON.parse(blank.form_json($("#b-product").value, Number($("#b-co").value)));
  let html = "";
  for (const s of secs) {
    const main = s.fields.filter((f) => !f.more), more = s.fields.filter((f) => f.more);
    html += `<fieldset><legend>${s.title}</legend>` + main.map(fieldHtml).join("") +
      (more.length ? `<details><summary>More (only if it applies)</summary>${more.map(fieldHtml).join("")}</details>` : "") +
      "</fieldset>";
  }
  $("#b-form").innerHTML = html;
  blankFields = secs.flatMap((s) => s.fields);
  for (const f of blankFields) {
    const el = byPath(f.path);
    if (keep[f.path] !== undefined && keep[f.path] !== null) el.value = f.type === "yes/no" ? String(keep[f.path]) : keep[f.path];
    el.addEventListener("change", blankChanged);
  }
  blankChanged();
}
let blankFields = [], extraValues = {};                     // extra: answers to questions with no form field

function fieldHtml(f) {
  const id = "b_" + f.path.replace(/[^a-z0-9]/gi, "_");
  let input;
  if (f.type === "choice" || f.type === "yes/no") {
    const opts = f.type === "yes/no" ? [["true", "Yes"], ["false", "No"]] : f.choices;
    input = `<select id="${id}" data-path="${f.path}"><option value="">—</option>` +
      opts.map(([v, t]) => `<option value="${v}">${t}</option>`).join("") + "</select>";
  } else if (f.type === "text") {
    input = `<input id="${id}" data-path="${f.path}" type="text" maxlength="100">`;
  } else {
    input = `<input id="${id}" data-path="${f.path}" type="number" step="${f.type === "number" ? "any" : 1}" inputmode="decimal">`;
  }
  return `<div class="bf" data-for="${f.path}"><label for="${id}">${f.label}</label>${input}</div>`;
}

const byPath = (p) => document.querySelector(`#b-form [data-path="${CSS.escape(p)}"]`);

function typed(f, raw) {
  if (raw === "") return null;
  if (f.type === "yes/no") return raw === "true";
  if (f.type === "whole number" || f.type === "number") return Number(raw);
  return raw;
}

function blankValues(all = false) {
  const out = { ...extraValues };
  for (const f of blankFields) {
    const wrap = document.querySelector(`#b-form [data-for="${CSS.escape(f.path)}"]`);
    if (!all && wrap.hidden) continue;
    out[f.path] = typed(f, byPath(f.path).value);
  }
  return out;
}

function shows(f, values) {                                   // same rule as blank.shows() in Python
  if (!f.when) return true;
  const v = values[f.when.path] ?? null;
  return f.when.in ? f.when.in.includes(v) : !f.when.not_in.includes(v);
}

function blankChanged() {
  const all = blankValues(true);
  for (const f of blankFields)
    document.querySelector(`#b-form [data-for="${CSS.escape(f.path)}"]`).hidden = !shows(f, all);
  const docs = JSON.parse(blank.required_docs($("#b-product").value, Number($("#b-co").value), JSON.stringify(blankValues())));
  if (docs === null) return;                                  // not a valid file yet: keep the list
  for (const el of $("#b-docs").querySelectorAll("input")) if (el.checked) docsTicked.add(el.value); else docsTicked.delete(el.value);
  $("#b-docs").innerHTML = docs.map(([c, l]) => `<label class="doc"><input type="checkbox" value="${c}"
    ${docsTicked.has(c) ? "checked" : ""}> ${l}</label>`).join("") || '<p class="caption">None yet.</p>';
}

function blankDocs() {
  return [...$("#b-docs").querySelectorAll("input:checked")].map((el) => el.value);
}

function blankCheck(tapped = false) {
  const res = JSON.parse(blank.run($("#b-product").value, Number($("#b-co").value), JSON.stringify(blankValues()),
    JSON.stringify(blankDocs()), JSON.stringify([...deferred])));
  show(res);
  if (tapped && matchMedia("(max-width: 860px)").matches)
    (!$("#questions").hidden ? $("#questions") : !$("#b-error").hidden ? $("#b-error") : $("#report")).scrollIntoView({ block: "start" });
}

function blankAnswer() {                                     // answers go into the form; "not available yet" is deferred
  const ans = answers();
  for (const [p, v] of Object.entries(ans)) {
    const el = byPath(p);
    if (v === null) { deferred.add(p); continue; }
    if (el) el.value = String(v); else extraValues[p] = v;
  }
  blankChanged();
  blankCheck(true);
}
$("#figures").addEventListener("submit", (e) => { e.preventDefault(); check(null); });

boot().catch((err) => {
  $("#loading").textContent = "Could not start Python in this browser: " + err.message;
  console.error(err);
});
