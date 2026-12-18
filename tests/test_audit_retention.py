# Week 16 S3 (ADR-016): the audit view and the retention of document images. Done-when (Week 16 plan): any figure in a report
# traces to its document or bureau line and the officer who confirmed it. Retention rules: Anurag, 18 Dec 2026 (decision 3).
import datetime, json, pathlib
import pytest
from fastapi.testclient import TestClient
from precheck import application as A, audit, documents as D, retention
from precheck.api import create_app, Images
from precheck.engine import OK, DEV
from slips import build as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXP = json.loads((ROOT / "slips" / "expected.json").read_text(encoding="utf-8"))
SLIPS = EXP["sets"]["S02"]["slips"]
F01 = json.loads((ROOT / "golden" / "F01.json").read_text(encoding="utf-8"))["file"]
T0 = datetime.datetime(2027, 1, 15, 10, 0, tzinfo=datetime.timezone.utc)
DAY = datetime.timedelta(days=1)

class Reader:
    """A stand-in model reader: proposes each slip's true values, except a wrong net pay on the second slip."""
    version, model = "fake-v1", "fake"
    def __init__(self):
        self.n = 0
    def read(self, image, media_type):
        s = SLIPS[self.n]["fields"]
        self.n += 1
        return D.Reading(at=T0, by="fake fake-v1", **(s | ({"net_pay": s["net_pay"] + 1000} if self.n == 2 else {})))

def image(i):
    return (ROOT / "slips" / SLIPS[i]["image"]).read_bytes()

@pytest.fixture
def env(tmp_path):
    store, images = A.Store(), Images(tmp_path / "documents")
    yield TestClient(create_app(store, images=images, readers={"model": Reader()}, itr_readers={})), store, images
    store.close()

def journey(c) -> tuple[str, dict]:
    """F01 with its typed income taken out, filled from the three S02 slips, pre-checked and made ready to submit."""
    a = c.post("/applications", json={"product": "home_loan", "as_on": EXP["as_on"]}).json()
    u = f"/applications/{a['application_id']}"
    lf = json.loads(json.dumps(F01)) | {"file_id": a["application_id"]}
    lf["applicants"][0] |= {"type": "salaried"}
    for k in EXP["sets"]["S02"]["facts"]:
        lf["applicants"][0].pop(k, None)
    lf["documents"] = [x for x in lf["documents"] if x != D.DOC_CODE]
    a = c.put(f"{u}/file", json={"version": 1, "loan_file": lf}).json()
    for i, s in enumerate(SLIPS):
        a = c.post(f"{u}/documents", params={"version": a["version"]}, content=image(i)).json()
        a = c.post(f"{u}/documents/D{i + 1}/confirm", json={"version": a["version"], "fields": s["fields"]}).json()
    a = c.post(f"{u}/income/0/fill", json={"version": a["version"]}).json()
    for to in ("documents_pending", "ready_for_precheck"):
        a = c.post(f"{u}/state", json={"version": a["version"], "to": to}).json()
    a = c.post(f"{u}/precheck", json={"version": a["version"]}).json()["application"]
    assert a["precheck"]["status"] in (OK, DEV), a["precheck"]["status"]
    a = c.post(f"{u}/state", json={"version": a["version"], "to": "ready_to_submit"}).json()
    return u, a

# ---------------------------------------------------------------- the audit view: every figure traces to its evidence
def test_net_income_traces_to_three_slips_the_readers_values_and_the_officers(env):
    c, *_ = env
    u, a = journey(c)
    v = c.get(f"{u}/audit").json()
    row = next(f for f in v["facts"] if f["fact"] == "applicants[0].net_monthly_income")
    assert row["value"] == a["loan_file"]["applicants"][0]["net_monthly_income"] == EXP["sets"]["S02"]["facts"]["net_monthly_income"]
    assert row["source"] == "document:D1-D2-D3" and row["by"] == "officer"
    ev = {e["document"]: e for e in row["evidence"]}
    assert list(ev) == ["D1", "D2", "D3"] and all(e["image"] == "kept" and e["confirmed_by"] == "officer" for e in ev.values())
    d2 = ev["D2"]["fields"]["net_pay"]
    assert d2["officer"] == SLIPS[1]["fields"]["net_pay"] and d2["readers"]["model"]["value"] == SLIPS[1]["fields"]["net_pay"] + 1000
    assert d2["officer_changed"] == ["model"] and ev["D1"]["fields"]["net_pay"]["officer_changed"] == []
    assert ev["D1"]["sha256"] == a["documents"][0]["sha256"]
    months = next(f for f in v["facts"] if f["fact"] == "applicants[0].current_employer_months")
    assert set(months["evidence"][0]["fields"]) == {"date_of_joining"}

def test_reader_counts_show_what_the_officer_kept_and_changed(env):
    c, *_ = env
    u, _ = journey(c)
    m = c.get(f"{u}/audit").json()["readers"]["model"]
    assert m["documents"] == 3 and m["proposed"] == 15 and m["kept"] == 14 and m["changed"] == 1
    assert m["changed_fields"] == {"net_pay": 1} and m["changed_rate"] == round(1 / 15, 4)
    g = c.get("/governance/readers").json()
    assert g["readers"]["model"] == m and "para 57" in g["note"]

def test_the_audit_view_shows_the_precheck_and_every_event(env):
    c, *_ = env
    u, a = journey(c)
    v = c.get(f"{u}/audit").json()
    assert v["precheck"]["status"] == a["precheck"]["status"] and v["precheck"]["policy_version"]
    assert [e["kind"] for e in v["events"]] == [e["kind"] for e in a["events"]]
    assert v["retention"] == {"images_kept": 3, "images_deleted": 0, "images_due_for_deletion_on":
                              str(retention.last_activity(A.Application.model_validate(a)) + 120 * DAY),
                              "notes_kept": False, "notes_due_for_clearing_on": None,
                              "rule": v["retention"]["rule"]}
    assert S.PAN not in json.dumps(v) and S.EMPLOYEE not in json.dumps(v)

def test_bureau_facts_trace_to_the_report_and_the_officers_decisions(env):
    c, *_ = env
    a = c.post("/applications", json={"product": "home_loan", "as_on": "2027-01-15"}).json()
    u = f"/applications/{a['application_id']}"
    a = c.post(f"{u}/bureau/0", json={"version": 1, "case": "two_loans"}).json()
    decisions = [{"ref": r, "leave_out": None} for r in c.get(f"{u}/bureau/0").json()["to_decide"]]
    a = c.post(f"{u}/bureau/0/confirm", json={"version": a["version"], "decisions": decisions}).json()
    rows = [f for f in c.get(f"{u}/audit").json()["facts"] if f["source"] == "bureau"]
    assert rows and all(r["evidence"][0]["case"] == "two_loans" and r["evidence"][0]["confirmed_by"] == "officer" for r in rows)

# ---------------------------------------------------------------- closing
def test_close_rules():
    a = A.create("home_loan", datetime.date(2027, 1, 15), at=T0, application_id="A-0000abcd")
    with pytest.raises(A.Refused, match="only a file ready to submit"):
        A.close(a, "submitted", at=T0)
    for bad in (None, "no", "x" * 201):
        with pytest.raises(A.ApplicationError, match="5 to 200"):
            A.close(a, "withdrawn", bad, at=T0)
    with pytest.raises(A.ApplicationError, match="PAN or Aadhaar"):
        A.close(a, "declined", "customer ABCDE1234F not eligible", at=T0)
    with pytest.raises(A.ApplicationError, match="unknown outcome"):
        A.close(a, "sanctioned", "credit approved it", at=T0)
    b = A.close(a, "declined", "FOIR over the cap; customer can't close a loan", at=T0)
    assert (b.state, b.outcome, b.closed_at) == ("closed", "declined", T0) and b.events[-1].kind == "closed"
    with pytest.raises(A.Refused, match="already closed"):
        A.close(b, "withdrawn", "changed mind", at=T0)
    with pytest.raises(A.Refused):                     # nothing changes on a closed file
        A.update_file(b, b.loan_file | {"notes": "x"}, at=T0)

def test_close_by_the_api(env):
    c, *_ = env
    u, a = journey(c)
    r = c.post(f"{u}/close", json={"version": a["version"], "outcome": "submitted"})
    assert r.status_code == 200 and r.json()["outcome"] == "submitted"
    assert c.post(f"{u}/close", json={"version": r.json()["version"], "outcome": "withdrawn", "reason": "again"}).status_code == 409

# ---------------------------------------------------------------- retention
def test_images_go_30_days_after_submission_and_what_stays(env):
    c, store, images = env
    u, a = journey(c)
    a = c.post(f"{u}/close", json={"version": a["version"], "outcome": "submitted"}).json()
    aid, closed = a["application_id"], datetime.datetime.fromisoformat(a["closed_at"]).date()
    shas = [d["sha256"] for d in a["documents"]]
    before = c.get(f"{u}/audit").json()
    assert retention.run(store, images, closed + 29 * DAY) == []
    assert all(images.get(aid, s) for s in shas)
    assert retention.run(store, images, closed + 30 * DAY) == [{"application_id": aid, "steps": ["delete_images"]}]
    assert not any(images.get(aid, s) for s in shas)                                    # the files are gone
    after = c.get(u).json()
    assert [d["sha256"] for d in after["documents"]] == shas                             # hashes stay
    assert after["loan_file"] == a["loan_file"]                                         # every figure on file stays
    for d, s in zip(after["documents"], SLIPS):
        assert d["confirmed"]["employer"] == D.DELETED and d["confirmed"]["date_of_joining"] is None
        assert d["readings"]["model"]["employer"] is None and d["readings"]["model"]["date_of_joining"] is None
        assert d["confirmed"]["net_pay"] == s["fields"]["net_pay"] and d["confirmed_by"] == "officer"
    assert after["events"][-1]["kind"] == "images_deleted" and after["events"][-1]["by"] == "system"
    r = c.get(f"{u}/documents/D1/image")
    assert r.status_code == 410 and "retention" in r.json()["detail"]
    v = c.get(f"{u}/audit").json()
    row = next(f for f in v["facts"] if f["fact"] == "applicants[0].net_monthly_income")
    assert all(e["image"] == f"deleted {closed + 30 * DAY}" for e in row["evidence"])
    assert row["value"] == next(f for f in before["facts"] if f["fact"] == row["fact"])["value"]
    assert v["retention"]["images_kept"] == 0 and v["retention"]["images_due_for_deletion_on"] is None
    m = v["readers"]["model"]                                       # employer and joining date no longer counted
    assert m["proposed"] == 9 and m["changed"] == 1 and m["kept"] == 8 and m["blank"] == 0   # not "blanks" either
    assert retention.run(store, images, closed + 60 * DAY) == []    # once only

def test_untouched_for_90_days_is_withdrawn_then_deleted_30_days_later(env):
    c, store, images = env
    a = c.post("/applications", json={"product": "home_loan", "as_on": EXP["as_on"]}).json()
    a["loan_file"]["applicants"][0]["type"] = "salaried"
    u = f"/applications/{a['application_id']}"
    a = c.put(f"{u}/file", json={"version": 1, "loan_file": a["loan_file"]}).json()
    a = c.post(f"{u}/documents", params={"version": a["version"]}, content=image(0)).json()
    last = retention.last_activity(A.Application.model_validate(a))
    assert retention.run(store, images, last + 89 * DAY) == []
    assert retention.run(store, images, last + 90 * DAY, dry_run=True) == [{"application_id": a["application_id"], "steps": ["withdraw"]}]
    assert c.get(u).json() == a                                                          # dry run: nothing changed
    assert retention.run(store, images, last + 90 * DAY)[0]["steps"] == ["withdraw"]
    b = c.get(u).json()
    assert (b["state"], b["outcome"], b["events"][-1]["by"]) == ("closed", "withdrawn", "system")
    assert retention.REASON in b["events"][-1]["detail"]["reason"]
    assert images.get(b["application_id"], b["documents"][0]["sha256"])                # still there for 30 days
    assert retention.run(store, images, last + 119 * DAY) == []
    assert retention.run(store, images, last + 120 * DAY)[0]["steps"] == ["delete_images"]
    assert images.get(b["application_id"], b["documents"][0]["sha256"]) is None

def test_declined_and_withdrawn_start_the_clock_too(env):
    c, store, images = env
    for outcome in ("declined", "withdrawn"):
        a = c.post("/applications", json={"product": "home_loan", "as_on": EXP["as_on"]}).json()
        a["loan_file"]["applicants"][0]["type"] = "salaried"
        u = f"/applications/{a['application_id']}"
        a = c.put(f"{u}/file", json={"version": 1, "loan_file": a["loan_file"]}).json()
        a = c.post(f"{u}/documents", params={"version": a["version"]}, content=image(0)).json()
        a = c.post(f"{u}/close", json={"version": a["version"], "outcome": outcome, "reason": "customer not proceeding"}).json()
        day = datetime.datetime.fromisoformat(a["closed_at"]).date()
        assert retention.plan(A.Application.model_validate(a), day + 29 * DAY) == []
        assert retention.plan(A.Application.model_validate(a), day + 30 * DAY) == ["delete_images"]

def test_images_are_deleted_only_from_a_closed_file_and_the_marker_cannot_be_typed():
    a = A.create("home_loan", datetime.date(2027, 1, 15), at=T0, application_id="A-0000abcd")
    lf = json.loads(json.dumps(a.loan_file)); lf["applicants"][0]["type"] = "salaried"
    a = A.update_file(a, lf, at=T0)
    a = A.add_document(a, 0, "a" * 64, "image/png", 10, at=T0)
    with pytest.raises(A.Refused, match="closed"):
        A.delete_images(a, at=T0)
    with pytest.raises(A.ApplicationError, match="marker"):
        A.confirm_document(a, "D1", SLIPS[0]["fields"] | {"employer": D.DELETED}, at=T0)
    b = A.delete_images(A.close(a, "withdrawn", "customer went elsewhere", at=T0), at=T0)
    with pytest.raises(A.Refused, match="no images left"):
        A.delete_images(b, at=T0)

def test_an_itr_keeps_all_five_figures_when_its_image_goes():
    a = A.create("home_loan", datetime.date(2027, 1, 15), at=T0, application_id="A-0000abcd")
    lf = json.loads(json.dumps(a.loan_file)); lf["applicants"][0]["type"] = "self_employed_non_professional"
    a = A.update_file(a, lf, at=T0)
    a = A.add_document(a, 0, "b" * 64, "image/png", 10, kind="itr", at=T0)
    f = {"assessment_year": "2026-27", "itr_form": "ITR-3", "gross_total_income": 1460000, "total_income": 1310000,
         "filed_on": "2026-09-30"}
    a = A.confirm_document(a, "D1", f, at=T0)
    b = A.delete_images(A.close(a, "withdrawn", "customer went elsewhere", at=T0), at=T0)
    assert b.documents[0].confirmed.model_dump(mode="json") == f and b.documents[0].image_deleted_at == T0

def test_retention_constants_are_the_approved_ones():
    assert (retention.INACTIVE_DAYS, retention.KEEP_DAYS) == (90, 30)          # Anurag, 18 Dec 2026
    assert D.CLEARED_WITH_IMAGE == ("employer", "date_of_joining")
