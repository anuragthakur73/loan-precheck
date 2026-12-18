# Project 2, Week 15 S4 (ADR-012): the mock bureau and the officer's decisions. Done-when (Week 15 plan): every confirmed EMI
# appears once in the file. Also: no loan is left out without a decision, and a joint loan is counted once per application.
import datetime, json, pathlib
import pytest
from fastapi.testclient import TestClient
from precheck import application as A, bureau as B
from precheck.api import create_app
from precheck.engine import OK
from precheck.schema import IDENTITY_KEYS

ROOT = pathlib.Path(__file__).resolve().parent.parent
T0 = datetime.datetime(2027, 1, 15, 10, 0, tzinfo=datetime.timezone.utc)
AS_ON = datetime.date(2027, 1, 15)
BUREAU = B.MockBureau()
CASES = BUREAU.cases

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("KILL_SWITCH", "KILL_SWITCH_BUREAU"):
        monkeypatch.delenv(k, raising=False)

def app(co=False, purpose=None, **primary):
    a = A.create("home_loan", AS_ON, at=T0, application_id="A-0000abcd")
    lf = json.loads(json.dumps(a.loan_file))
    lf["applicants"][0] |= primary
    if co:
        lf["applicants"].append({"role": "co_applicant", "relationship": "spouse"})
    if purpose:
        lf["loan"]["purpose"] = purpose
    return A.update_file(a, lf, at=T0)

def pull(a, case, who=0, on=AS_ON):
    return A.add_bureau(a, who, BUREAU.pull(a.application_id, who, on, case), at=T0)

def yes(*refs, **emi):
    return [{"ref": r} | ({"emi": emi[r[3:]]} if r[3:] in emi else {}) for r in refs]

def no(ref, why):
    return {"ref": ref, "leave_out": why}

def who(a, i=0):
    return a.loan_file["applicants"][i]

def two(a=None):
    return A.confirm_bureau(pull(a or app(), "two_loans"), 0, yes("AC-CAR01", "AC-PER01"), at=T0)

# ------------------------------------------------------------------ the mock
def test_every_case_is_valid_invented_and_repeats():
    assert len(CASES) == 11
    for name in CASES:
        r = BUREAU.pull("A-00000001", 0, AS_ON, name)
        assert r == BUREAU.pull("A-00000002", 1, AS_ON, name) and r.source == "mock"
    keys = {k for c in CASES.values() for x in c["accounts"] for k in x}
    assert not keys & IDENTITY_KEYS
    assert BUREAU.pull("A-00000001", 0, AS_ON) == BUREAU.pull("A-00000001", 0, AS_ON)
    assert len({BUREAU.pull(f"A-{i:08d}", 0, AS_ON).case for i in range(200)}) == 11

# ------------------------------------------------------------------ nothing before the officer decides
def test_a_pulled_report_changes_nothing_and_holds_up_the_precheck():
    a = app(existing_emis=0, credit_score=800, card_outstanding=0)
    b = pull(a, "two_loans")
    assert b.loan_file == a.loan_file and b.facts_source == a.facts_source
    assert "differs" in [n.code for n in A.bureau_summary(b, 0).notices]          # typed 0, the report shows 32,000
    b = A.move(b, "documents_pending", at=T0)
    with pytest.raises(A.Refused, match="waiting for the officer's decisions"):
        A.move(b, "ready_for_precheck", at=T0)
    assert A.move(A.discard_bureau(b, 0, at=T0), "ready_for_precheck", at=T0).state == "ready_for_precheck"

def test_a_report_pulled_after_ready_still_stops_the_precheck_being_recorded():
    a = A.move(A.move(app(), "documents_pending", at=T0), "ready_for_precheck", at=T0)
    with pytest.raises(A.Refused, match="waiting"):
        A.record_precheck(pull(a, "two_loans"), {"file_id": a.application_id, "status": OK}, at=T0)

# ------------------------------------------------------------------ filling
@pytest.mark.parametrize("case,decisions,score,loans,cards", [
    ("clean", [], 780, [], 0),
    ("two_loans", yes("AC-CAR01", "AC-PER01"), 760, [("car", 12000), ("personal", 20000)], 0),       # the closed one is not asked
    ("no_history", [], -1, [], 0),
    ("cards", yes("AC-TWO02"), 690, [("two_wheeler", 3200)], 80000),
    ("emi_missing", yes("AC-EDU01", EDU01=7400), 765, [("education", 7400)], 0),
    ("overdue", yes("AC-PER02"), 655, [("personal", 9500)], 0),
    ("reported_twice", [*yes("AC-HOM02"), no("AC-HOM01", "reported_twice")], 748, [("home", 24500)], 0),
    ("guarantor", yes("AC-CAR02"), 755, [("car", 8700)], 0),                     # guarantee paid on time: not asked, not counted
    ("guarantor_overdue", yes("AC-BUS02"), 735, [("business", 27000)], 0),        # overdue: his EMI
])
def test_each_confirmed_emi_appears_once(case, decisions, score, loans, cards):
    a = A.confirm_bureau(pull(app(), case), 0, decisions, at=T0)
    p = who(a)
    assert p["credit_score"] == score and p["card_outstanding"] == cards
    assert [(x["kind"], x["emi"]) for x in p.get("existing_loans", [])] == loans
    assert p["existing_emis"] == sum(e for _, e in loans)
    mine = {k: v.source for k, v in a.facts_source.items() if k.split(".")[1].split("[")[0] in B.FILLS}
    assert mine and set(mine.values()) == {"bureau"}

def test_typed_figures_are_replaced_and_a_loan_the_report_lacks_can_be_added():
    a = pull(app(credit_score=700, existing_emis=5000), "two_loans")
    a = A.confirm_bureau(a, 0, yes("AC-CAR01", "AC-PER01"), [{"kind": "gold", "emi": 4000}], at=T0)
    assert who(a)["existing_emis"] == 36000 and who(a)["credit_score"] == 760 and len(who(a)["existing_loans"]) == 3
    assert a.events[-1].detail["not_on_report"] == 1
    assert a.events[-2].kind == "file_updated" and a.events[-2].detail["source"] == "bureau"

GOLD = [{"kind": "gold", "emi": 4000}]

@pytest.mark.parametrize("case,decisions", [("clean", []), ("two_loans", yes("AC-CAR01", "AC-PER01"))])
def test_a_typed_loan_the_report_lacks_is_never_dropped_quietly(case, decisions):
    a = pull(app(existing_emis=4000, existing_loans=GOLD), case)      # two_loans: the total goes up, the gold loan still must not go
    with pytest.raises(A.ApplicationError, match="doesn't show: gold"):
        A.confirm_bureau(a, 0, decisions, at=T0)
    b = A.confirm_bureau(a, 0, decisions, GOLD, at=T0)
    assert GOLD[0] in who(b)["existing_loans"]

def test_a_loan_added_by_mistake_can_be_taken_out_by_confirming_again():
    a = A.confirm_bureau(pull(app(), "clean"), 0, [], GOLD, at=T0)
    assert who(A.confirm_bureau(a, 0, [], at=T0))["existing_emis"] == 0

def test_a_typed_total_above_the_report_is_questioned():
    a = pull(app(existing_emis=36000), "two_loans")
    with pytest.raises(A.ApplicationError, match="typed EMIs of Rs 36,000"):
        A.confirm_bureau(a, 0, yes("AC-CAR01", "AC-PER01"), at=T0)
    ok = A.confirm_bureau(pull(app(existing_emis=32000), "two_loans"), 0, [*yes("AC-CAR01"), no("AC-PER01", "closed_since")], at=T0)
    assert who(ok)["existing_emis"] == 12000                           # left out with a reason: accounted for

def test_typed_loans_the_officer_then_leaves_out_do_go():
    a = pull(app(existing_emis=9500, existing_loans=[{"kind": "personal", "emi": 9500}]), "overdue")
    a = A.confirm_bureau(a, 0, [no("AC-PER02", "closed_since")], at=T0)
    assert who(a)["existing_emis"] == 0 and "existing_loans" not in who(a)

def test_confirming_again_may_lower_the_bureaus_own_figure():
    a = A.confirm_bureau(two(), 0, [*yes("AC-CAR01"), no("AC-PER01", "closed_since")], at=T0)
    assert who(a)["existing_emis"] == 12000

def test_an_emi_from_the_statement_is_used_and_recorded():
    a = A.confirm_bureau(pull(app(), "two_loans"), 0, yes("AC-CAR01", "AC-PER01", CAR01=11500), at=T0)
    assert who(a)["existing_emis"] == 31500
    assert a.events[-1].detail["emi_changed"] == {"AC-CAR01": {"report": 12000, "used": 11500}}

def test_same_value_as_typed_is_now_backed_by_the_report():
    a = A.confirm_bureau(pull(app(credit_score=780, existing_emis=0, card_outstanding=0), "clean"), 0, [], at=T0)
    assert a.facts_source["applicants[0].credit_score"].source == "bureau"

# ------------------------------------------------------------------ what is refused
@pytest.mark.parametrize("case,decisions,why", [
    ("two_loans", yes("AC-CAR01"), r"no decision on: AC-PER01 \(personal\)"),
    ("two_loans", [], "no decision on"),
    ("two_loans", yes("AC-CAR01", "AC-PER01", "AC-TWO01"), "not an open loan"),
    ("two_loans", yes("AC-CAR01", "AC-PER01", "AC-PER01"), "two decisions"),
    ("cards", yes("AC-TWO02", "AC-CRD01"), "not an open loan"),
    ("emi_missing", yes("AC-EDU01"), "gives no EMI"),
    ("two_loans", [*yes("AC-CAR01"), no("AC-PER01", "taken_over")], "purpose is not takeover"),
    ("two_loans", [*yes("AC-CAR01"), no("AC-PER01", "reported_twice")], "no other personal loan is counted"),
    ("reported_twice", [no("AC-HOM01", "reported_twice"), no("AC-HOM02", "reported_twice")], "no other home loan is counted"),
    ("joint_husband", [*yes("AC-CAR03"), no("AC-JNT01", "on_other_applicant")], "not counted with any other"),
    ("two_loans", [*yes("AC-CAR01"), no("AC-PER01", "customer asked")], "leave_out"),
    ("two_loans", [*yes("AC-CAR01"), no("AC-PER01", "closed_since") | {"emi": 5}], "left out"),
    ("two_loans", yes("AC-CAR01", "AC-PER01", PER01=0), "emi"),
])
def test_refused_decisions_change_nothing(case, decisions, why):
    a = pull(app(), case)
    with pytest.raises(A.ApplicationError, match=why):
        A.confirm_bureau(a, 0, decisions, at=T0)
    assert who(a) == {"role": "primary"} and a.bureau["0"].confirmed_at is None

@pytest.mark.parametrize("why,purpose", [("closed_since", None), ("not_the_customers", None), ("taken_over", "takeover")])
def test_a_loan_left_out_is_recorded_with_its_reason(why, purpose):
    a = A.confirm_bureau(pull(app(purpose=purpose), "two_loans"), 0, [*yes("AC-CAR01"), no("AC-PER01", why)], at=T0)
    assert who(a)["existing_emis"] == 12000 and a.events[-1].detail["left_out"] == {"AC-PER01": why}

def test_a_guarantee_paid_on_time_is_not_a_decision_and_cannot_be_counted():
    a = pull(app(), "guarantor")
    assert A.bureau_summary(a, 0).to_decide == ["AC-CAR02"]
    with pytest.raises(A.ApplicationError, match="not an open loan"):
        A.confirm_bureau(a, 0, yes("AC-CAR02", "AC-BUS01"), at=T0)

def test_an_overdue_guarantee_must_be_decided():
    with pytest.raises(A.ApplicationError, match="no decision on: AC-BUS02"):
        A.confirm_bureau(pull(app(), "guarantor_overdue"), 0, [], at=T0)

# ------------------------------------------------------------------ a joint loan on both reports
def couple():
    a = pull(pull(app(co=True), "joint_husband", 0), "joint_wife", 1)
    return A.confirm_bureau(a, 0, yes("AC-JNT01", "AC-CAR03"), at=T0)

def test_a_joint_loan_is_counted_once():
    a = couple()
    with pytest.raises(A.ApplicationError, match="already counted with applicant 0"):
        A.confirm_bureau(a, 1, yes("AC-JNT01"), at=T0)
    a = A.confirm_bureau(a, 1, [no("AC-JNT01", "on_other_applicant")], at=T0)
    assert who(a, 0)["existing_emis"] + who(a, 1)["existing_emis"] == 27000 and A.bureau_open(a) == []

def test_a_joint_loan_does_not_vanish_when_the_other_report_goes():
    a = A.confirm_bureau(couple(), 1, [no("AC-JNT01", "on_other_applicant")], at=T0)
    for b in (A.discard_bureau(a, 0, at=T0), pull(a, "clean", 0)):
        assert any("AC-JNT01 was left out" in x for x in A.bureau_open(b))
    with pytest.raises(A.Refused, match="no longer is"):
        A.move(A.move(A.discard_bureau(a, 0, at=T0), "documents_pending", at=T0), "ready_for_precheck", at=T0)

# ------------------------------------------------------------------ taking back
@pytest.mark.parametrize("how", ["discard", "pull again"])
def test_facts_leave_with_the_report(how):
    a = two()
    a = A.discard_bureau(a, 0, at=T0) if how == "discard" else pull(a, "clean")
    assert who(a) == {"role": "primary"} and not a.facts_source.keys() & {"applicants[0].credit_score"}
    assert (a.bureau is None) == (how == "discard")

def test_a_figure_typed_over_later_stays():
    a = two()
    lf = json.loads(json.dumps(a.loan_file))
    lf["applicants"][0]["credit_score"] = 745
    a = A.discard_bureau(A.update_file(a, lf, at=T0), 0, at=T0)
    assert who(a) == {"role": "primary", "credit_score": 745}

def redate(a, day, **primary):
    lf = json.loads(json.dumps(a.loan_file)) | {"as_on": day}
    lf["applicants"][0] |= primary
    return A.update_file(a, lf, at=T0)

def test_changing_the_files_date_asks_again_and_an_old_report_is_refused():
    b = redate(two(), "2027-02-14")                                     # 30 days: still usable, to be confirmed again
    assert who(b) == {"role": "primary"} and b.bureau["0"].confirmed_at is None
    assert who(A.confirm_bureau(b, 0, yes("AC-CAR01", "AC-PER01"), at=T0))["existing_emis"] == 32000
    for day, why in (("2027-02-15", "31 days"), ("2027-01-14", "dated after")):
        c = redate(two(), day)
        assert "stale" in [n.code for n in A.bureau_summary(c, 0).notices]
        with pytest.raises(A.Refused, match=why):
            A.confirm_bureau(c, 0, yes("AC-CAR01", "AC-PER01"), at=T0)
    assert who(redate(two(), "2027-01-20", credit_score=745))["credit_score"] == 745
    same = two()
    assert A.update_file(same, json.loads(json.dumps(same.loan_file)) | {"loan": {"amount": 4_000_000}}, at=T0).bureau == same.bureau

def test_records_are_frozen_with_the_file_and_tied_to_their_applicant():
    a = two(app(co=True))
    lf = json.loads(json.dumps(a.loan_file))
    lf["applicants"] = [lf["applicants"][1] | {"role": "co_applicant"}, {"role": "primary"}]
    with pytest.raises(A.Refused, match="has a bureau report"):
        A.update_file(a, lf, at=T0)
    frozen = A.Application.model_validate(a.model_dump(mode="json") | {
        "state": "checked", "precheck": {"at": T0.isoformat(), "status": OK, "policy_version": "x", "report": {}}})
    for change in (lambda: pull(frozen, "clean"), lambda: A.discard_bureau(frozen, 0, at=T0), lambda: A.confirm_bureau(frozen, 0, [], at=T0)):
        with pytest.raises(A.Refused, match="can't be changed in state"):
            change()

def test_an_application_saved_before_this_week_still_loads():
    old = app().model_dump(mode="json") | {"bureau": None}
    assert A.Application.model_validate(old).bureau is None

# ------------------------------------------------------------------ what the officer is told
@pytest.mark.parametrize("case,codes", [("clean", []), ("two_loans", []), ("emi_missing", ["emi_missing"]), ("overdue", ["overdue"]),
                                        ("reported_twice", ["maybe_twice"]), ("guarantor", ["guarantee"]), ("guarantor_overdue", ["overdue", "guarantor"]), ("joint_husband", ["joint"])])
def test_notices(case, codes):
    s = A.bureau_summary(pull(app(), case), 0)
    assert [n.code for n in s.notices] == codes and s.confirmed is False

def test_a_co_applicants_score_is_pointed_out_because_the_precheck_does_not_test_it():
    s = A.bureau_summary(pull(app(co=True), "joint_wife", 1), 1)
    assert s.notices[0].code == "score_not_checked" and "688" in s.notices[0].text

# ------------------------------------------------------------------ the API
@pytest.fixture
def c():
    store = A.Store()
    yield TestClient(create_app(store, readers={}))
    store.close()

def test_api(c, monkeypatch):
    a = c.post("/applications", json={"product": "home_loan", "as_on": "2027-01-15"}).json()
    u = f"/applications/{a['application_id']}"
    assert c.get(f"{u}/bureau/0").status_code == 404 and c.get(f"{u}/bureau/2").status_code == 404
    r = c.post(f"{u}/bureau/0", json={"version": 1, "case": "nope"})
    assert r.status_code == 422 and "two_loans" in r.text
    monkeypatch.setenv("KILL_SWITCH_BUREAU", "1")
    r = c.post(f"{u}/bureau/0", json={"version": 1})
    assert r.status_code == 503 and "version 2" in r.json()["detail"]
    ev = c.get(u).json()["events"][-1]                 # Week 16 S2 (ADR-015): the refusal is on record
    assert ev["kind"] == "switched_off" and ev["detail"]["component"] == "bureau"
    monkeypatch.delenv("KILL_SWITCH_BUREAU")
    r = c.post(f"{u}/bureau/0", json={"version": 2, "case": "two_loans"})
    assert r.status_code == 201 and r.json()["loan_file"] == a["loan_file"]
    assert c.get(f"{u}/bureau/0").json()["to_decide"] == ["AC-CAR01", "AC-PER01"]
    v = r.json()["version"]
    assert c.post(f"{u}/bureau/0/confirm", json={"version": v, "decisions": yes("AC-CAR01")}).status_code == 422
    assert c.post(f"{u}/bureau/0/confirm", json={"version": v, "decisions": [no("AC-CAR01", "because")]}).status_code == 422
    assert c.post(f"{u}/bureau/0/confirm", json={"version": v - 1, "decisions": yes("AC-CAR01", "AC-PER01")}).status_code == 409
    assert c.get(u).json() == r.json()
    a = c.post(f"{u}/bureau/0/confirm", json={"version": v, "decisions": yes("AC-CAR01", "AC-PER01")}).json()
    assert a["loan_file"]["applicants"][0]["existing_emis"] == 32000
    a = c.request("DELETE", f"{u}/bureau/0", params={"version": a["version"]}).json()
    assert "existing_emis" not in a["loan_file"]["applicants"][0] and c.get(f"{u}/bureau/0").status_code == 404

def test_api_precheck_waits_for_the_decisions(c):
    a = c.post("/applications", json={"product": "home_loan", "as_on": "2027-01-15"}).json()
    u = f"/applications/{a['application_id']}"
    for to in ("documents_pending", "ready_for_precheck"):
        a = c.post(f"{u}/state", json={"version": a["version"], "to": to}).json()
    a = c.post(f"{u}/bureau/0", json={"version": a["version"], "case": "two_loans"}).json()
    r = c.post(f"{u}/precheck", json={"version": a["version"]})
    assert r.status_code == 409 and "waiting for the officer" in r.text

def golden_with_loans():
    for p in sorted((ROOT / "golden").glob("F*.json")):
        f = json.loads(p.read_text(encoding="utf-8"))["file"]
        x = f["applicants"][0]
        if x.get("existing_loans") == [{"kind": "car", "emi": 12000}, {"kind": "personal", "emi": 20000}]:
            return f

def test_a_golden_file_filled_from_the_bureau_gives_the_same_report_as_typed(c):
    g = golden_with_loans()
    assert (g["applicants"][0]["credit_score"], g["applicants"][0]["card_outstanding"]) == (760, 0)       # the two_loans case
    def run(fill):
        a = c.post("/applications", json={"product": g["product"], "as_on": g["as_on"]}).json()
        u, lf = f"/applications/{a['application_id']}", json.loads(json.dumps(g)) | {"file_id": a["application_id"]}
        if fill:
            for k in B.FILLS:
                lf["applicants"][0].pop(k, None)
        a = c.put(f"{u}/file", json={"version": 1, "loan_file": lf}).json()
        if fill:
            a = c.post(f"{u}/bureau/0", json={"version": a["version"], "case": "two_loans"}).json()
            a = c.post(f"{u}/bureau/0/confirm", json={"version": a["version"], "decisions": yes("AC-CAR01", "AC-PER01")}).json()
        for to in ("documents_pending", "ready_for_precheck"):
            a = c.post(f"{u}/state", json={"version": a["version"], "to": to}).json()
        out = c.post(f"{u}/precheck", json={"version": a["version"]}).json()
        assert out["report"], out
        return {k: x for k, x in out["report"].items() if k != "file_id"}
    assert run(True) == run(False)
