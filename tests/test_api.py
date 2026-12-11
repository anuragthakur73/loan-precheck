# Project 2, Week 14 S3 (ADR-008): the /applications API. Done-when (Week 14 plan): a test for each route and for each
# refused change; a refused change changes nothing.
import json, pathlib
import pytest
from fastapi.testclient import TestClient
from precheck import application as A
from precheck.api import create_app

ROOT = pathlib.Path(__file__).parent.parent
F01 = json.loads((ROOT / "golden" / "F01.json").read_text(encoding="utf-8"))["file"]

@pytest.fixture
def c():
    store = A.Store()
    yield TestClient(create_app(store))
    store.close()

def _new(c, product="home_loan", as_on="2027-01-15"):
    r = c.post("/applications", json={"product": product, "as_on": as_on})
    assert r.status_code == 201, r.text
    return r.json()

def _filled(c):
    a = _new(c)
    a = c.post(f"/applications/{a['application_id']}/state", json={"version": 1, "to": "documents_pending"}).json()
    lf = {**F01, "file_id": a["application_id"]}
    return c.put(f"/applications/{a['application_id']}/file", json={"version": a["version"], "loan_file": lf}).json()

def test_create_read_and_list(c):
    a = _new(c)
    assert a["state"] == "draft" and a["version"] == 1 and a["loan_file"]["as_on"] == "2027-01-15"
    assert c.get(f"/applications/{a['application_id']}").json() == a
    b = _new(c, "lap")
    lines = c.get("/applications").json()
    assert {x["application_id"] for x in lines} == {a["application_id"], b["application_id"]}
    assert all(x["state"] == "draft" and x["last_status"] is None for x in lines)
    assert c.get("/applications", params={"state": "checked"}).json() == []

def test_update_file_records_typed_facts_and_bumps_the_version(c):
    a = _filled(c)
    assert a["version"] == 3 and a["loan_file"]["loan"] == F01["loan"]
    assert a["facts_source"]["loan.amount"]["source"] == "typed" and a["facts_source"]["loan.amount"]["by"] == "officer"
    assert [e["kind"] for e in a["events"]] == ["created", "state_changed", "file_updated"]

def test_move_with_a_reason(c):
    a = _filled(c)
    aid = a["application_id"]
    a = c.post(f"/applications/{aid}/state", json={"version": 3, "to": "ready_for_precheck"}).json()
    a = c.post(f"/applications/{aid}/state",
               json={"version": a["version"], "to": "documents_pending", "reason": "valuation report awaited"}).json()
    assert a["state"] == "documents_pending" and a["events"][-1]["detail"]["reason"] == "valuation report awaited"
    assert c.get("/applications", params={"state": "documents_pending"}).json()[0]["application_id"] == aid

def test_unknown_application_is_404(c):
    assert c.get("/applications/A-00000000").status_code == 404
    assert c.put("/applications/A-00000000/file", json={"version": 1, "loan_file": {}}).status_code == 404
    assert c.post("/applications/A-00000000/state", json={"version": 1, "to": "documents_pending"}).status_code == 404

def _unchanged(c, before):
    assert c.get(f"/applications/{before['application_id']}").json() == before

@pytest.mark.parametrize("to", ["checked", "ready_to_submit", "ready_for_precheck"])
def test_refused_moves_are_409_and_change_nothing(c, to):
    a = _new(c)
    r = c.post(f"/applications/{a['application_id']}/state", json={"version": 1, "to": to})
    assert r.status_code == 409, r.text
    _unchanged(c, a)

def test_a_stale_version_is_409_and_changes_nothing(c):
    a = _filled(c)                                           # version 3
    for r in (c.post(f"/applications/{a['application_id']}/state", json={"version": 2, "to": "ready_for_precheck"}),
              c.put(f"/applications/{a['application_id']}/file", json={"version": 2, "loan_file": a["loan_file"]})):
        assert r.status_code == 409 and "version 3" in r.json()["detail"]
    _unchanged(c, a)

@pytest.mark.parametrize("bad", [{"name": "Ramesh"}, {"pan": "ABCDE1234F"}, {"address": "x"}])
def test_identity_fields_are_422_and_change_nothing(c, bad):
    a = _filled(c)
    lf = json.loads(json.dumps(a["loan_file"]))
    lf["applicants"][0].update(bad)
    r = c.put(f"/applications/{a['application_id']}/file", json={"version": a["version"], "loan_file": lf})
    assert r.status_code == 422 and "identity fields" in r.json()["detail"]
    _unchanged(c, a)

def test_malformed_file_and_bad_bodies_are_422(c):
    a = _new(c, "vehicle_loan")
    aid = a["application_id"]
    r = c.put(f"/applications/{aid}/file", json={"version": 1, "loan_file": {**a["loan_file"], "loan": {"purpose": "construction"}}})
    assert r.status_code == 422
    assert c.post("/applications", json={"product": "gold_loan"}).status_code == 422
    assert c.post("/applications", json={"product": "lap", "name": "Ramesh"}).status_code == 422   # extra field
    assert c.post(f"/applications/{aid}/state", json={"version": 1, "to": "approved"}).status_code == 422
    _unchanged(c, a)

def test_product_and_file_id_are_fixed(c):
    a = _new(c)
    r = c.put(f"/applications/{a['application_id']}/file", json={"version": 1, "loan_file": {**a["loan_file"], "product": "lap"}})
    assert r.status_code == 422
    _unchanged(c, a)

def test_a_checked_file_is_frozen_409(c):
    """Recording a pre-check is S4's endpoint; here the record is checked through the module, then edited via the API."""
    a = _filled(c)
    store = c.app.state.store
    cur = store.save(A.move(store.get(a["application_id"]), "ready_for_precheck"), 3)
    from precheck.engine import run
    from precheck.rules import SnapshotRules
    from precheck.schema import LoanFile
    rep = json.loads(json.dumps(run(LoanFile.model_validate(cur.loan_file), SnapshotRules()).dict(), default=str))
    cur = store.save(A.record_precheck(cur, rep), cur.version)
    r = c.put(f"/applications/{cur.application_id}/file", json={"version": cur.version, "loan_file": cur.loan_file})
    assert r.status_code == 409 and "can't be changed" in r.json()["detail"]
    assert c.get("/applications").json()[0]["last_status"] == rep["status"]

def test_default_store_file_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOANPRECHECK_DB", str(tmp_path / "x.sqlite"))
    c1 = TestClient(create_app())
    aid = c1.post("/applications", json={"product": "lap"}).json()["application_id"]
    c1.app.state.store.close()
    c2 = TestClient(create_app())                              # a restart keeps the application
    assert c2.get(f"/applications/{aid}").status_code == 200
    c2.app.state.store.close()
