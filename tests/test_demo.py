# Week 11 S2: the browser demo runs precheck/flow.py (no LangGraph in the browser). These tests hold it to the graph:
# same questions, same report, same file, for every golden file and for real answers; and they run the demo's own
# Python (web/demo.py, from the bundle the site serves) under CPython. The Pyodide run of the same is S4 (CI, Node).
import io, itertools, json, pathlib, re, subprocess, sys, zipfile
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G, flow as F
from precheck.rules import SnapshotRules
from eval.recorded import RecordedOneA
from scripts import build_demo

ROOT = pathlib.Path(__file__).resolve().parent.parent
GOLDEN = sorted((ROOT / "golden").glob("F*.json"))
RULES, ONEA = SnapshotRules(), RecordedOneA()

def graph_run(app, data, o, first, tid):
    t = G.new_thread(tid)
    st = G.start(app, G.intake(data, o), t)
    qs = None
    if first is not None and (q := G.paused(app, t)):
        qs = q["questions"]
        st = G.resume(app, t, first)
    while (q := G.paused(app, t)):
        qs = qs or q["questions"]
        st = G.resume(app, t, {x["id"]: None for x in q["questions"]})
    return st, qs

def test_flow_has_no_langgraph():
    src = (ROOT / "precheck" / "flow.py").read_text(encoding="utf-8")
    assert "langgraph" not in re.sub(r"#.*", "", src)

@pytest.mark.parametrize("p", GOLDEN, ids=lambda p: p.stem)
def test_flow_matches_graph_not_yet(p):
    """Officer says 'not yet' to every question: the same questions, report and file as the graph."""
    data = json.loads(p.read_text(encoding="utf-8"))["file"]
    o = ONEA if data.get("notes") else None
    st, qs = graph_run(G.build(RULES, InMemorySaver(), ONEA), data, o, None, p.stem)
    r = F.check(data, RULES, o)
    if "questions" in r:
        assert [q["id"] for q in r["questions"]] == [q["id"] for q in qs]
        r = F.check(data, RULES, o, {q["id"]: None for q in r["questions"]})
    else:
        assert qs is None
    assert r["report"] == st["report"] and r["file"] == st["file"]

def _values(q):
    if q["type"] == "yes/no":
        return [True, False, None]
    return [620, 760, -1, None] if "score" in q["id"] else [3000000, 9000000, None]

@pytest.mark.parametrize("gid", ["F07", "F13", "F31", "F47"])
def test_flow_matches_graph_with_answers(gid):
    data = json.loads((ROOT / "golden" / f"{gid}.json").read_text(encoding="utf-8"))["file"]
    o = ONEA if data.get("notes") else None
    app = G.build(RULES, InMemorySaver(), ONEA)
    qs = F.check(data, RULES, o)["questions"]
    statuses = set()
    for k, combo in enumerate(itertools.product(*[_values(q) for q in qs])):
        ans = {q["id"]: v for q, v in zip(qs, combo)}
        st, _ = graph_run(app, data, o, ans, f"{gid}-{k}")
        r = F.check(data, RULES, o, ans)
        assert r["report"] == st["report"] and r["file"] == st["file"], ans
        statuses.add(r["report"]["status"])
    assert len(statuses) > 1                     # the answers change the outcome, so the comparison means something

def test_flow_refuses_an_invalid_answer():
    data = json.loads((ROOT / "golden" / "F07.json").read_text(encoding="utf-8"))["file"]
    r = F.check(data, RULES, None, {"applicants[0].credit_score": 1200})
    assert r["questions"] and "less than or equal to 900" in r["error"] and "report" not in r

# ------------------------------------------------------------------ the demo's own Python, from the served bundle
DEMO_SCRIPT = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import demo
out = {"examples": json.loads(demo.examples()), "figures": json.loads(demo.figures("F36")), "meta": json.loads(demo.meta())}
def run(gid, edits=None, answers=None):
    return json.loads(demo.run(gid, json.dumps(edits or {}), json.dumps(answers)))
out["runs"] = {
  "F01": run("F01"),
  "F01_amount": run("F01", {"loan.amount": 9000000}),
  "F01_noscore": run("F01", {"applicants[0].credit_score": None}),
  "F01_noscore_650": run("F01", {"applicants[0].credit_score": None}, {"applicants[0].credit_score": 650}),
  "F01_noscore_bad": run("F01", {"applicants[0].credit_score": None}, {"applicants[0].credit_score": 1200}),
  "F01_bad": run("F01", {"loan.amount": -5}),
  "F01_notallowed": run("F01", {"applicants[0].age": 80, "documents": []}),
  "F17_notes": run("F17", {"notes": "Buyer will live in the flat. <script>alert(1)</script>"}),
  "F17_amount": run("F17", {"loan.amount": 5000000}),
  "F01_add_notes": run("F01", {"notes": "Customer wants a terrace garden."}),
  "F08_add_notes": run("F08", {"notes": "Customer wants a white car."}),
  "F17_same_notes": run("F17", {"notes": "  " + demo.EXAMPLES["F17"]["file"]["notes"] + " "}),
  "F36_emi": run("F36", {"applicants[0].existing_loans[1].emi": 5000}),
  "F13": run("F13"),
  "F17": run("F17"),
}
print(json.dumps(out))
"""

@pytest.fixture(scope="module")
def demo_out(tmp_path_factory):
    d = tmp_path_factory.mktemp("bundle")
    zipfile.ZipFile(io.BytesIO(build_demo.bundle())).extractall(d)
    (d / "t.py").write_text(DEMO_SCRIPT, encoding="utf-8")
    # -I: no repo on the path, so the demo imports only what the bundle holds (as in the browser)
    out = subprocess.run([sys.executable, "-I", str(d / "t.py"), str(d)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)

def test_bundle_examples_are_the_published_ones(demo_out):
    from scripts.build_reports import EXAMPLES
    assert [e["id"] for e in demo_out["examples"]] == list(EXAMPLES)

def test_bundle_reports_match_the_published_examples(demo_out):
    """The unedited example in the demo prints the same report as docs/reports/F01.html."""
    assert demo_out["runs"]["F01"]["html"] == (ROOT / "docs" / "reports" / "F01.html").read_text(encoding="utf-8")
    assert demo_out["runs"]["F17"]["html"] == (ROOT / "docs" / "reports" / "F17.html").read_text(encoding="utf-8")

def test_demo_edits_and_questions(demo_out):
    r = demo_out["runs"]
    assert r["F01"]["status"] == "Eligible" and not r["F01"]["changed"]
    assert r["F01_amount"]["status"] == "Not Eligible"
    assert r["F01_amount"]["changed"] == [{"path": "loan.amount", "from": 6000000, "to": 9000000,
                                           "label": "Loan amount (Rs)"}]
    assert [q["id"] for q in r["F01_noscore"]["questions"]] == ["applicants[0].credit_score"]
    assert r["F01_noscore"]["html"] is None
    assert r["F01_noscore_650"]["status"] == "Not Eligible" and not r["F01_noscore_650"]["questions"]
    assert r["F01_noscore_bad"]["questions"] and r["F01_noscore_bad"]["error"].startswith("Credit score: input")
    assert r["F01_bad"]["error"] == "Loan amount (Rs): input should be greater than 0" and r["F01_bad"]["html"] is None
    assert r["F01_notallowed"]["changed"] == [] and r["F01_notallowed"]["status"] == "Eligible"   # only main figures
    assert r["F36_emi"]["status"] == "Eligible" and not r["F36_emi"]["error"]
    assert {q["id"] for q in r["F13"]["questions"]} == {"property.market_value", "property.valuation_report"}

def test_demo_figures_for_two_existing_loans(demo_out):
    paths = [f["path"] for f in demo_out["figures"]]
    assert paths == ["loan.amount", "loan.tenure_months", "applicants[0].net_monthly_income",
                     "applicants[0].existing_loans[0].emi", "applicants[0].existing_loans[1].emi",
                     "applicants[0].credit_score", "property.cost", "property.market_value", "notes"]
    assert demo_out["figures"][-1] == {"path": "notes", "label": "Officer's notes", "value": "", "text": True}

def test_pinned_wheels_match_requirements():
    """The browser runs the same pydantic as CI: web/pins.json wheels carry the versions in requirements.txt."""
    req = dict(l.strip().lower().replace("_", "-").split("==") for l in (ROOT / "requirements.txt").read_text().splitlines()
               if "==" in l)
    pins = json.loads((ROOT / "web" / "pins.json").read_text(encoding="utf-8"))
    assert len(pins["wheels"]) == 5
    for name in pins["wheels"]:
        dist, ver = name.split("-")[:2]
        assert req[dist.lower().replace("_", "-")] == ver, name

def test_page_loads_nothing_from_other_sites():
    """Pyodide, the wheels and the code come from the demo's own folder: the only outside address is the repo link."""
    for name in ("index.html", "app.js"):
        text = (ROOT / "web" / name).read_text(encoding="utf-8")
        urls = set(re.findall(r"https?://[^\s\"'<>)]+", text))
        assert urls <= {"https://github.com/anuragthakur73/loan-precheck"}, (name, urls)

# ------------------------------------------------------------------ S3 guardrails
from precheck.report import view, to_markdown, to_html
from precheck.onea import AnswerUnavailable
import datetime

READ = "Notes read by the model"

def _view(data, onea=ONEA):
    r = F.check(data, RULES, onea if data.get("notes") else None)
    if "questions" in r:
        r = F.check(data, RULES, onea if data.get("notes") else None, {q["id"]: None for q in r["questions"]})
    rep = r["report"]
    return rep, view(rep, RULES.in_force(rep["product"], datetime.date.fromisoformat(rep["as_on"])), r["answers"],
                     r["file"], recorded=onea.label() if hasattr(onea, "label") else None)

NOTES_FILES = sorted(p.stem for p in GOLDEN if json.loads(p.read_text(encoding="utf-8"))["file"].get("notes"))
EDITS = {"as is": lambda f: None,
         "amount": lambda f: f["loan"].__setitem__("amount", f["loan"]["amount"] + 500000),
         "score": lambda f: f["applicants"][0].__setitem__("credit_score", 700),
         "notes edited": lambda f: f.__setitem__("notes", (f.get("notes") or "") + " Customer also mentioned a gym."),
         "notes removed": lambda f: f.__setitem__("notes", None)}

@pytest.mark.parametrize("gid", NOTES_FILES + ["F01", "F08"])
@pytest.mark.parametrize("edit", list(EDITS))
def test_no_model_verdict_the_model_did_not_give(gid, edit):
    """Every verdict the report shows as the model's is a recorded answer to exactly the question this file asks."""
    data = json.loads((ROOT / "golden" / f"{gid}.json").read_text(encoding="utf-8"))["file"]
    EDITS[edit](data)
    rep, v = _view(data)
    asked = {j["rule_id"]: j for j in rep.get("judgements", [])}
    for j in v["judgements"]:
        q = asked[j["rule_id"]]["question"]
        assert q in ONEA.answers, (gid, edit, j["rule_id"])
        assert asked[j["rule_id"]]["request_id"] == ONEA.answers[q]["request_id"]
    md, page = to_markdown(v), to_html(v)
    assert (READ in md) == bool(v["judgements"]) and (READ in page) == bool(v["judgements"])
    if v["judgements"]:
        assert "Recorded answers, replayed" in md and "no model was called for this report" in page
    for x in v["not_read"]:                                       # never passed: back to the officer
        assert rep["checks"][x["rule_id"]]["status"] == "needs_judgement"
        assert x["rule_id"] in {c["rule_id"] for c in v["confirm"]}
    if edit == "notes edited" and rep["product"] != "vehicle_loan":   # car rules do not read notes
        assert not v["judgements"] and v["not_read"]
        assert "Not read by the model" in md and "no recorded model answer for these notes" in md

def test_a_down_1a_is_not_shown_as_read():
    class Down:
        def mask(self, t): return t, []
        def answer(self, *a): raise AnswerUnavailable("503 from 1A")
    data = json.loads((ROOT / "golden" / "F17.json").read_text(encoding="utf-8"))["file"]
    rep, v = _view(data, Down())
    md = to_markdown(v)
    assert READ not in md and "Not read by the model: DB-HL-001, DB-HL-002 (1A unavailable)" in md
    assert "notes not read (1A unavailable): officer to confirm" in md         # the live wording is unchanged
    assert "Recorded answers" not in md and v["status_label"] == "Query – Officer to Confirm"

def test_recorded_label(tmp_path):
    assert ONEA.label() == ("Recorded answers, replayed: 1A's live model read these notes on 8 Dec 2026; "
                            "no model was called for this report.")
    f = tmp_path / "r.json"
    f.write_text(json.dumps({"source": "synthetic: written by Claude", "answers": {}}), encoding="utf-8")
    assert RecordedOneA(f).label().startswith("Synthetic answers written for testing, not model output")

def test_demo_marks_edited_reports(demo_out):
    r = demo_out["runs"]
    assert "Edited in the demo" not in r["F01"]["html"] and r["F01_bad"]["html"] is None
    n = r["F17_notes"]
    assert "Edited in the demo from example F17" in n["html"] and "not read by a model" in n["html"]
    assert n["status_label"] == "Query – Officer to Confirm" and READ not in n["html"]
    assert "<script>" not in n["html"]                            # notes text is escaped or not shown at all
    a = r["F17_amount"]
    assert "Edited in the demo from example F17" in a["html"] and "6,000,000" not in a["html"]
    assert "Loan amount (Rs): 60,00,000 → 50,00,000" in a["html"]
    assert READ in a["html"] and "Recorded answers, replayed" in a["html"]   # figures edited: same question, replayed
    assert "DB-HL-001, DB-HL-002 go to the officer to confirm" in r["F01_add_notes"]["html"]
    assert "not read by any check for this product" in r["F08_add_notes"]["html"]
    assert r["F17_same_notes"]["changed"] == [] and READ in r["F17_same_notes"]["html"]
    assert demo_out["meta"]["recorded"] == "the examples replay answers 1A's live model gave on 8 Dec 2026."

def test_page_banner_says_the_four_things():
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for s in ("Demo Bank is fictional", "do not enter real customer data", "Not a credit decision",
              "Nothing leaves your browser", "Edited notes are\n    not read by a model here"):
        assert s in page, s

# ------------------------------------------------------------------ S4: build, CI gate, publishing
import yaml
from tests.pyodide import compare as CMP

def test_pins_lock_and_urls_agree():
    pins = json.loads((ROOT / "web" / "pins.json").read_text(encoding="utf-8"))
    assert set(pins["urls"]) == set(pins["wheels"])
    for name, url in pins["urls"].items():
        assert url.startswith("https://files.pythonhosted.org/packages/") and url.endswith("/" + name)
    ver = pins["pyodide"]["npm"].split("@")[1]
    assert json.loads((ROOT / "web" / "package.json").read_text())["dependencies"]["pyodide"] == ver   # exact, no ^
    lock = json.loads((ROOT / "web" / "package-lock.json").read_text())
    assert lock["packages"]["node_modules/pyodide"]["version"] == ver

def test_gate_reports_every_difference():
    run = {"report": {"status": "Eligible", "checks": {}}, "md": "a", "html": "b", "asked": [], "expected_status": "Eligible"}
    same = {"F01@2027-01-15": run, "demo:F01": {"status": "Eligible", "html": "x"}}
    assert CMP.compare(same, json.loads(json.dumps(same))) == []
    other = json.loads(json.dumps(same))
    other["F01@2027-01-15"]["html"] = "c"; other["demo:F01"]["status"] = "Not Eligible"
    assert CMP.compare(other, same) == ["F01@2027-01-15: html differs", "demo:F01: status differs"]
    wrong = json.loads(json.dumps(same)); wrong["F01@2027-01-15"]["expected_status"] = "Not Eligible"
    assert CMP.compare(wrong, wrong) == ["F01@2027-01-15: status Eligible != expected Not Eligible"]
    assert CMP.compare({}, same) == ["different runs: ['F01@2027-01-15', 'demo:F01']"]

def _steps(wf, job):
    return [s.get("run", "") + " " + s.get("uses", "") for s in
            yaml.safe_load((ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8"))["jobs"][job]["steps"]]

def test_ci_runs_the_browser_gate():
    steps = " ".join(_steps("ci.yml", "browser"))
    for s in ("npm ci --prefix web", "scripts.fetch_demo_deps", "scripts.build_demo", "tests/pyodide/run.mjs",
              "tests.pyodide.compare"):
        assert s in steps, s

def test_pages_gates_before_publishing():
    steps = _steps("pages.yml", "deploy")
    gate = next(i for i, s in enumerate(steps) if "tests.pyodide.compare" in s)
    upload = next(i for i, s in enumerate(steps) if "upload-pages-artifact" in s)
    build = " ".join(steps)
    assert gate < upload and "cp -r docs/reports/. _site/" in build and "--out _site/demo" in build

def test_readme_links_the_demo_and_records_the_rbi_risk():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    first = readme.split("## 1.")[0]
    assert "(https://anuragthakur73.github.io/loan-precheck/demo/)" in first
    limits = readme.split("## 6.")[1].split("## 7.")[0]
    assert "Links to RBI pages" in limits and "prior permission" in limits and "no permission has been sought" in limits
    assert "edited notes are not read" in limits
    idx = (ROOT / "docs" / "reports" / "index.html").read_text(encoding="utf-8")
    assert '<a href="demo/">Try it in your browser</a>' in idx

# ------------------------------------------------------------------ Week 12 S1: the blank file (A1)
from tests.pyodide.golden_check import form_values, blank_rounds

@pytest.fixture(scope="module")
def blankmod(tmp_path_factory):
    d = tmp_path_factory.mktemp("bundle_blank")
    zipfile.ZipFile(io.BytesIO(build_demo.bundle())).extractall(d)
    sys.path.insert(0, str(d))
    import blank
    yield blank
    sys.path.remove(str(d))

def _golden_status(f, as_on=datetime.date(2027, 1, 15)):
    r = F.check(f, RULES, None, None, as_on=as_on)
    if "questions" in r:
        r = F.check(f, RULES, None, {q["id"]: None for q in r["questions"]}, as_on=as_on)
    rep = r["report"]
    return view(rep, RULES.in_force(rep["product"], as_on), r["answers"], r["file"])["status_label"], rep

NO_NOTES = [p for p in GOLDEN if not json.loads(p.read_text(encoding="utf-8"))["file"].get("notes")]

@pytest.mark.parametrize("p", NO_NOTES, ids=lambda p: p.stem)
def test_every_golden_file_can_be_entered_on_the_blank_form(blankmod, p):
    """Entered through the form (only the fields it shows), the file gives the golden file's report on 15 Jan 2027."""
    f = json.loads(p.read_text(encoding="utf-8"))["file"]
    status, rep = _golden_status(f)
    r = blank_rounds(blankmod, f)
    assert r["status_label"] == status and not r["error"]
    d = blankmod.build(f["product"], len(f["applicants"]) - 1, form_values(f), f.get("documents", []))
    got = F.check(d, RULES, None, {q["id"]: None for q in F.check(d, RULES, None).get("questions", [])} or None)["report"]
    assert {**got, "file_id": None} == {**rep, "file_id": None}

def test_blank_form_has_no_free_text_and_no_identity(blankmod):
    for product in ("home_loan", "vehicle_loan", "lap"):
        paths = [f["path"] for s in blankmod.form(product, 3) for f in s["fields"]]
        assert not any(x.endswith("notes") or x.split(".")[-1] in __import__("precheck.schema").schema.IDENTITY_KEYS
                       for x in paths)
        text = [f["path"] for s in blankmod.form(product, 3) for f in s["fields"] if f["type"] == "text"]
        assert text == (["property.construction_stage"] if product == "home_loan" else [])   # 100 characters, a stage
    d = blankmod.build("home_loan", 0, {"notes": "Mr X", "loan.amount": 100}, [])
    assert "notes" not in d                                        # dropped: not a form field
    r = json.loads(blankmod.run("home_loan", 0, json.dumps({"applicants[0].name": "X"})))
    assert "identity fields are not allowed" in r["error"] and r["html"] is None

def test_blank_rounds_follow_the_workflow(blankmod):
    """A fact can make another needed: asked in the next round, as the graph's ask -> validate -> ask loop."""
    v = {"loan.amount": 3000000, "loan.tenure_months": 240, "loan.rate_pa": 8.5, "loan.purpose": "construction"}
    r1 = json.loads(blankmod.run("home_loan", 0, json.dumps(v)))
    ids1 = [q["id"] for q in r1["questions"]]
    assert "property.existing_house_on_land" in ids1 and "property.land_charge" not in ids1
    v2 = {**v, "property.existing_house_on_land": True}
    r2 = json.loads(blankmod.run("home_loan", 0, json.dumps(v2), "[]", json.dumps([i for i in ids1 if i not in v2])))
    assert [q["id"] for q in r2["questions"]] == ["property.land_charge"]          # the next round asks only the new fact
    r3 = json.loads(blankmod.run("home_loan", 0, json.dumps(v2), "[]",
                                 json.dumps([i for i in ids1 if i not in v2] + ["property.land_charge"])))
    assert not r3["questions"] and r3["status_label"] == "Query – Pending Documents"
    assert "Marked not available yet:" in r3["html"] and "A blank file entered in the demo" in r3["html"]
    # the graph, answering the same way, ends with the same report
    app = G.build(RULES, InMemorySaver(), None)
    d = blankmod.build("home_loan", 0, v, [])
    t = G.new_thread("blank-rounds")
    G.start(app, G.intake(d, None), t)
    st = G.resume(app, t, {q: (True if q == "property.existing_house_on_land" else None) for q in ids1})
    while (q := G.paused(app, t)):
        st = G.resume(app, t, {x["id"]: None for x in q["questions"]})
    got = F.check(blankmod.build("home_loan", 0, v2, []), RULES, None,
                  {i: None for i in ids1 if i not in v2} | {"property.land_charge": None})
    assert st["report"]["status"] == got["report"]["status"] == "Query – Pending Documents"
    assert [p["id"] for p in st["report"]["pending"]] == [p["id"] for p in got["report"]["pending"]]

def test_blank_documents_follow_the_file(blankmod):
    sal = json.loads(blankmod.required_docs("home_loan", 0, json.dumps({"applicants[0].type": "salaried",
                                                                       "loan.purpose": "purchase_resale"})))
    se = json.loads(blankmod.required_docs("home_loan", 0, json.dumps({"applicants[0].type": "self_employed_professional"})))
    car = json.loads(blankmod.required_docs("vehicle_loan", 0, "{}"))
    assert "salary_slips_3m" in [c for c, _ in sal] and "sale_agreement" in [c for c, _ in sal]
    assert "itr_2y" in [c for c, _ in se] and "qualification_certificate" in [c for c, _ in se]
    assert [c for c, _ in car] == ["application_photo", "kyc", "proforma_invoice", "bank_statement_6m", "income_proof"]
    assert blankmod.required_docs("home_loan", 0, json.dumps({"loan.amount": -1})) == "null"   # keep the old list

def test_blank_choices_in_plain_words(blankmod):
    r = json.loads(blankmod.run("home_loan", 0, "{}"))
    q = next(q for q in r["questions"] if q["id"] == "property.type")
    assert q["choice_labels"][:2] == ["Residential flat", "Independent house"] and q["choices"][0] == "residential_flat"

def test_blank_purpose_question_offers_only_the_products_purposes(blankmod):
    # Week 12, live check 11 Dec: an empty car file was offered home-loan and LAP purposes ("Construction",
    # "Takeover" twice); the file refused them and the page asked again without saying why.
    want = {"home_loan": ["purchase_new", "purchase_resale", "construction", "plot_plus_construction", "extension",
                          "repair_renovation", "takeover"], "vehicle_loan": ["new_car"],
            "lap": ["personal", "own_business", "takeover"]}
    for product in want:
        r = json.loads(blankmod.run(product, 0, "{}"))
        q = next(q for q in r["questions"] if q["id"] == "loan.purpose")
        assert set(q["choices"]) <= set(want[product]) and len(q["choices"]) == len(set(q["choices"]))
        form_choices = [c for s in json.loads(blankmod.form_json(product, 0)) for f in s["fields"]
                        if f["path"] == "loan.purpose" for c, _ in f["choices"]]
        assert q["choices"] == form_choices                    # the question and the form field offer the same list

def test_blank_lap_in_capitals(blankmod):
    assert blankmod.word("lap") == "LAP"
