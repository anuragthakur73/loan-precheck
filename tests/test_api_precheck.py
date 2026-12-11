# Project 2, Week 14 S4 (ADR-008): POST /applications/{id}/precheck wraps 1B's LangGraph workflow unchanged.
# Done-when (Week 14 plan): on every golden run, the endpoint's report = the workflow's report (what the CLI prints
# with --json --no-ask); golden gate and banker set unchanged (their own tests); a planted fault fails a test.
import datetime, json, pathlib
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from precheck import application as A, graph as G
from precheck.api import create_app
from precheck.engine import OK, DEV, Q
from precheck.rules import SnapshotRules
from eval.recorded import RecordedOneA

ROOT = pathlib.Path(__file__).parent.parent
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
RUNS = [(g, e) for g in GOLD.values() for e in g["expected"]]
IDS = [f'{g["golden_id"]}@{e["as_on"]}' for g, e in RUNS]
RULES, ONEA = SnapshotRules(), RecordedOneA()

@pytest.fixture(scope="module")
def c():
    store = A.Store()
    yield TestClient(create_app(store, RULES, ONEA))
    store.close()

def _ready(c, file: dict, as_on: str) -> dict:
    """A new application carrying this file, at ready_for_precheck."""
    a = c.post("/applications", json={"product": file["product"], "as_on": as_on}).json()
    aid = a["application_id"]
    a = c.post(f"/applications/{aid}/state", json={"version": a["version"], "to": "documents_pending"}).json()
    lf = {**file, "file_id": aid, "as_on": as_on}
    a = c.put(f"/applications/{aid}/file", json={"version": a["version"], "loan_file": lf}).json()
    a = c.post(f"/applications/{aid}/state", json={"version": a["version"], "to": "ready_for_precheck"}).json()
    assert a["state"] == "ready_for_precheck", a
    return a

def _cli(file: dict, as_on: str) -> dict:
    """The workflow as the CLI runs it (--no-ask: "not yet" to every question), with the same 1A stand-in."""
    app = G.build(RULES, InMemorySaver(), ONEA)
    t = G.new_thread(file["file_id"])
    out = G.start(app, G.intake(file, ONEA, datetime.date.fromisoformat(as_on)), t)
    while (q := G.paused(app, t)):
        out = G.resume(app, t, {x["id"]: None for x in q["questions"]})
    return json.loads(json.dumps(out["report"], default=str))

def _run_not_yet(c, a) -> dict:
    aid = a["application_id"]
    r = c.post(f"/applications/{aid}/precheck", json={"version": a["version"]}).json()
    while r.get("questions"):
        r = c.post(f"/applications/{aid}/precheck/answers",
                   json={"version": r["application"]["version"], "run": r["run"],
                         "answers": {x["id"]: None for x in r["questions"]}}).json()
    return r

@pytest.mark.parametrize("g,e", RUNS, ids=IDS)
def test_endpoint_report_equals_the_workflow_on_every_golden_run(c, g, e):
    a = _ready(c, g["file"], e["as_on"])
    r = _run_not_yet(c, a)
    aid = a["application_id"]
    want = _cli({**g["file"], "file_id": aid}, e["as_on"])
    assert r["report"] == want
    assert r["report"]["status"] == e["status"]
    stored = c.get(f"/applications/{aid}").json()
    assert stored["state"] == "checked" and stored["precheck"]["report"] == want and stored["paused_run"] is None
    assert stored["loan_file"] == a["loan_file"]                # "not yet" answers change no fact

def _f07(c):
    f = json.loads(json.dumps(GOLD["F07"]["file"]))
    return _ready(c, f, GOLD["F07"]["expected"][0]["as_on"])

@pytest.mark.parametrize("score,status", [(760, OK), (690, DEV), (None, Q)])
def test_pause_answer_and_the_answer_becomes_a_typed_fact(c, score, status):
    a = _f07(c)
    aid = a["application_id"]
    r = c.post(f"/applications/{aid}/precheck", json={"version": a["version"]}).json()
    assert [x["id"] for x in r["questions"]] == ["applicants[0].credit_score"] and r["report"] is None
    assert r["application"]["state"] == "ready_for_precheck" and r["application"]["paused_run"] == r["run"]
    assert r["application"]["events"][-1]["kind"] == "precheck_paused"
    done = c.post(f"/applications/{aid}/precheck/answers",
                  json={"version": r["application"]["version"], "run": r["run"],
                        "answers": {"applicants[0].credit_score": score}}).json()
    app = done["application"]
    assert done["report"]["status"] == status and app["state"] == "checked"
    if score is None:
        assert app["loan_file"]["applicants"][0].get("credit_score") is None
        assert [e["kind"] for e in app["events"][-2:]] == ["precheck_paused", "precheck_recorded"]
    else:
        assert app["loan_file"]["applicants"][0]["credit_score"] == score
        assert app["facts_source"]["applicants[0].credit_score"]["source"] == "typed"
        assert [e["kind"] for e in app["events"][-2:]] == ["file_updated", "precheck_recorded"]

def test_an_invalid_answer_is_asked_again_and_not_stored(c):
    a = _f07(c)
    aid = a["application_id"]
    r = c.post(f"/applications/{aid}/precheck", json={"version": a["version"]}).json()
    r2 = c.post(f"/applications/{aid}/precheck/answers", json={"version": r["application"]["version"], "run": r["run"],
                "answers": {"applicants[0].credit_score": 950}}).json()
    assert r2["questions"] and "less than or equal to 900" in r2["error"] and r2["run"] == r["run"]
    assert r2["application"]["loan_file"]["applicants"][0].get("credit_score") is None

def test_a_change_to_the_file_cancels_the_paused_run(c):
    a = _f07(c)
    aid = a["application_id"]
    r = c.post(f"/applications/{aid}/precheck", json={"version": a["version"]}).json()
    v = r["application"]["version"]
    lf = {**r["application"]["loan_file"], "loan": {**r["application"]["loan_file"]["loan"], "amount": 3_000_000}}
    upd = c.put(f"/applications/{aid}/file", json={"version": v, "loan_file": lf}).json()
    assert upd["paused_run"] is None
    late = c.post(f"/applications/{aid}/precheck/answers", json={"version": upd["version"], "run": r["run"],
                  "answers": {"applicants[0].credit_score": 760}})
    assert late.status_code == 409 and "start one" in late.json()["detail"]

def test_answers_to_an_unknown_run_or_a_stale_version_are_409(c):
    a = _f07(c)
    aid = a["application_id"]
    r = c.post(f"/applications/{aid}/precheck", json={"version": a["version"]}).json()
    v = r["application"]["version"]
    bad_run = c.post(f"/applications/{aid}/precheck/answers", json={"version": v, "run": "F07-deadbeef", "answers": {}})
    stale = c.post(f"/applications/{aid}/precheck/answers", json={"version": v - 1, "run": r["run"], "answers": {}})
    assert bad_run.status_code == 409 and stale.status_code == 409
    assert c.get(f"/applications/{aid}").json()["version"] == v

@pytest.mark.parametrize("state", ["draft", "documents_pending", "checked"])
def test_precheck_only_from_ready_for_precheck(c, state):
    g = GOLD["F01"]
    a = _ready(c, g["file"], g["expected"][0]["as_on"])
    aid = a["application_id"]
    if state == "checked":
        a = _run_not_yet(c, a)["application"]
    else:
        a = c.post(f"/applications/{aid}/state", json={"version": a["version"], "to": "documents_pending"}).json()
        if state == "draft":
            a = c.post("/applications", json={"product": "home_loan"}).json()
            aid = a["application_id"]
    r = c.post(f"/applications/{aid}/precheck", json={"version": a["version"]})
    assert r.status_code == 409 and "runs only" in r.json()["detail"]

def test_notes_without_1a_are_refused_503_and_nothing_changes():
    store = A.Store()
    c = TestClient(create_app(store, RULES, onea=None))
    g = next(g for g in GOLD.values() if g["file"].get("notes"))
    a = _ready(c, g["file"], g["expected"][0]["as_on"])
    r = c.post(f"/applications/{a['application_id']}/precheck", json={"version": a["version"]})
    assert r.status_code == 503 and "nothing was processed" in r.json()["detail"]
    assert c.get(f"/applications/{a['application_id']}").json() == a
    store.close()

def test_ready_to_submit_follows_the_endpoint_status(c):
    g = GOLD["F01"]
    a = _ready(c, g["file"], g["expected"][0]["as_on"])
    r = _run_not_yet(c, a)
    assert r["report"]["status"] in (OK, DEV)
    s = c.post(f"/applications/{a['application_id']}/state",
               json={"version": r["application"]["version"], "to": "ready_to_submit"})
    assert s.status_code == 200 and s.json()["state"] == "ready_to_submit"
