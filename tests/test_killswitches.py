# Week 16 S2 (ADR-015): a kill switch per component, each with a tested fallback. RBI MRM guidance (final, 3 Dec 2026) para 50:
# testing of override and deactivation; para 56: kill switch. RAAI Guidance (10 Dec 2026) paras 162-164: fallback to a manual
# process, tested. For every switch: it stops its own component, leaves the others running, falls back to the officer,
# and the refusal is on record. Offline: fakes and the recorded 1A answers.
import copy, datetime, json, pathlib
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from precheck import application as A, flow as F, governance, graph as G, killswitch, readers as R
from precheck.api import create_app
from precheck.rules import SnapshotRules
from precheck.slip_ocr import OcrReader
from eval.recorded import RecordedOneA

ROOT = pathlib.Path(__file__).resolve().parent.parent
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
NOTES = [gid for gid, g in GOLD.items() if g["file"].get("notes")]
RULES = SnapshotRules()
SWITCHED = [c["switch"] for c in governance.load()["components"] if c["switch"]]
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ["KILL_SWITCH"] + [f"KILL_SWITCH_{s.upper()}" for s in SWITCHED]:
        monkeypatch.delenv(k, raising=False)

class Counting(RecordedOneA):
    """The recorded 1A, counting what is sent to it."""
    def __init__(self):
        super().__init__()
        self.masked, self.answered = [], []
    def mask(self, text):
        self.masked.append(text)
        return super().mask(text)
    def answer(self, query, product, as_on):
        self.answered.append(query)
        return super().answer(query, product, as_on)

def _slip_model():
    from tests.test_readers import Fake
    return R.ModelReader(Fake())

def _itr_model():
    from tests.test_itr import Fake, PRINTED
    return R.ItrModelReader(Fake(PRINTED))

READERS = {"model_reader": _slip_model, "itr_reader": _itr_model, "ocr_reader": lambda: OcrReader(run=lambda img: "")}

def _run(gid: str, onea, as_on=None) -> dict:
    g = GOLD[gid]
    app = G.build(RULES, InMemorySaver(), onea)
    t = G.new_thread(g["file"]["file_id"])
    state = G.intake(g["file"], onea, datetime.date.fromisoformat(as_on or g["expected"][0]["as_on"]))
    out = G.start(app, state, t)
    while (q := G.paused(app, t)):
        out = G.resume(app, t, {x["id"]: None for x in q["questions"]})
    return out

# ---------------------------------------------------------------- the inventory and the switches agree
def test_every_model_in_the_inventory_has_its_own_switch():
    comps = governance.load()["components"]
    assert all(c["switch"] for c in comps if c["is_model"])
    assert len(SWITCHED) == len(set(SWITCHED)) == 6        # no two components share a switch

# ---------------------------------------------------------------- readers: one switch stops one reader
@pytest.mark.parametrize("switch", list(READERS))
def test_a_reader_switch_stops_that_reader_only(monkeypatch, switch):
    monkeypatch.setenv(f"KILL_SWITCH_{switch.upper()}", "1")
    for name, make in READERS.items():
        err = make().read(PNG, "image/png").error
        assert (err == "switched off") == (name == switch), (switch, name, err)

def test_the_global_switch_stops_every_component(monkeypatch):
    monkeypatch.setenv("KILL_SWITCH", "1")
    assert all(make().read(PNG, "image/png").error == "switched off" for make in READERS.values())
    assert all(killswitch.off(s) for s in SWITCHED)

@pytest.mark.parametrize("switch", SWITCHED)
def test_a_switch_file_works_without_a_restart(tmp_path, switch):
    assert not killswitch.off(switch, tmp_path)
    (tmp_path / f"KILL_SWITCH_{switch.upper()}").write_text("", encoding="utf-8")
    assert killswitch.off(switch, tmp_path) and killswitch.own_off(switch, tmp_path)
    assert not any(killswitch.own_off(s, tmp_path) for s in SWITCHED if s != switch)

# ---------------------------------------------------------------- judgement checks: no call to 1A, the officer decides
def _hl002(out):
    return out["report"]["checks"]["DB-HL-002"]

def test_f20_passes_db_hl_002_on_the_notes_when_nothing_is_switched_off():
    out = _run("F20", Counting())                          # the baseline the two switches below must change
    assert _hl002(out)["status"] == "pass"

def test_judgement_switch_no_answer_call_officer_confirms(monkeypatch):
    monkeypatch.setenv("KILL_SWITCH_JUDGEMENT_CHECKS", "1")
    onea = Counting()
    out = _run("F20", onea)
    assert onea.masked and not onea.answered                # masking still runs; nothing asked of the model
    c = _hl002(out)
    assert c["status"] == "needs_judgement" and "judgement checks switched off" in c["note"]
    assert out["report"]["status"] != "Eligible"

# ---------------------------------------------------------------- masking: nothing sent, notes withheld not dropped
@pytest.mark.parametrize("gid", NOTES)
def test_masking_switch_sends_nothing_and_never_passes_a_notes_check(monkeypatch, gid):
    monkeypatch.setenv("KILL_SWITCH_MASKING", "1")
    onea = Counting()
    out = _run(gid, onea)
    assert not onea.masked and not onea.answered
    assert out["notes_withheld"] and out["file"]["notes"] == F.WITHHELD
    for j in out.get("judgements", []):
        assert j["verdict"] == "needs_judgement" and j["not_read"] == "masking switched off"
    from precheck.engine import JUDGEMENT
    prod = GOLD[gid]["file"]["product"]
    for rid in JUDGEMENT.get(prod, ()):
        c = out["report"]["checks"].get(rid)
        assert c is None or c["status"] != "pass" or "notes" not in c["note"], (gid, rid, c)

def test_masking_switch_lets_a_file_with_notes_run_without_1a(monkeypatch):
    g = next(GOLD[x] for x in NOTES)
    with pytest.raises(F.MaskUnavailable):                  # switch off: no 1A, notes -> refused (fail closed, unchanged)
        G.intake(g["file"], None)
    monkeypatch.setenv("KILL_SWITCH_MASKING", "1")          # switch on: the officer's fallback, nothing sent anywhere
    assert G.intake(g["file"], None)["notes_withheld"] is True

# ---------------------------------------------------------------- the refusals are on record
@pytest.fixture
def api():
    store = A.Store()
    yield TestClient(create_app(store, RULES, Counting(), readers={"model": _slip_model()}, itr_readers={}))
    store.close()

def _ready(c, gid):
    g = GOLD[gid]
    a = c.post("/applications", json={"product": g["file"]["product"], "as_on": g["expected"][0]["as_on"]}).json()
    aid = a["application_id"]
    a = c.post(f"/applications/{aid}/state", json={"version": a["version"], "to": "documents_pending"}).json()
    a = c.put(f"/applications/{aid}/file", json={"version": a["version"],
                                                 "loan_file": {**g["file"], "file_id": aid, "as_on": g["expected"][0]["as_on"]}}).json()
    return c.post(f"/applications/{aid}/state", json={"version": a["version"], "to": "ready_for_precheck"}).json()

def _precheck(c, a):
    aid = a["application_id"]
    r = c.post(f"/applications/{aid}/precheck", json={"version": a["version"]}).json()
    while r.get("questions"):
        r = c.post(f"/applications/{aid}/precheck/answers", json={"version": r["application"]["version"], "run": r["run"],
                                                                   "answers": {x["id"]: None for x in r["questions"]}}).json()
    return r["application"]["events"][-1]

@pytest.mark.parametrize("switch,want", [(None, []), ("JUDGEMENT_CHECKS", ["judgement_checks"]), ("MASKING", ["masking"])])
def test_the_precheck_event_names_the_switches_that_were_on(api, monkeypatch, switch, want):
    if switch:
        monkeypatch.setenv(f"KILL_SWITCH_{switch}", "1")
    ev = _precheck(api, _ready(api, "F20"))
    assert ev["kind"] == "precheck_recorded" and ev["detail"]["switched_off"] == want

def test_a_switched_off_reader_is_named_on_the_upload_event(api, monkeypatch):
    monkeypatch.setenv("KILL_SWITCH_MODEL_READER", "1")
    a = api.post("/applications", json={"product": "home_loan", "as_on": "2027-01-15"}).json()
    r = api.post(f"/applications/{a['application_id']}/documents?version=1", content=PNG)
    assert r.status_code == 201
    ev = r.json()["events"][-1]
    assert ev["kind"] == "document_added" and ev["detail"]["switched_off"] == ["model"]
    assert r.json()["documents"][0]["readings"]["model"]["error"] == "switched off"      # kept; the officer types

# ---------------------------------------------------------------- what an operator sees
def test_switches_endpoint_shows_each_switch_and_the_global_one(api, monkeypatch):
    s = api.get("/governance/switches").json()
    assert {c["id"] for c in s["components"]} == set(SWITCHED) and not s["all_off"]
    assert not any(c["off"] for c in s["components"])
    monkeypatch.setenv("KILL_SWITCH_ITR_READER", "1")
    s = {c["id"]: c for c in api.get("/governance/switches").json()["components"]}
    assert s["itr_reader"]["off"] and s["itr_reader"]["own_switch_on"] and not s["model_reader"]["off"]
    assert s["itr_reader"]["switch"] == "KILL_SWITCH_ITR_READER" and s["itr_reader"]["fallback"]
    monkeypatch.setenv("KILL_SWITCH", "1")
    s = api.get("/governance/switches").json()
    assert s["all_off"] and all(c["off"] for c in s["components"])
