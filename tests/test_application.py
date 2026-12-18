# Project 2, Week 14 S2 (ADR-008): the application record. Done-when (Week 14 plan): illegal transitions refused;
# ready_to_submit only after an Eligible / Deviation-Approval status; no identity fields; 1B's LoanFile unchanged.
import datetime, json, pathlib
import pytest
from precheck import application as A
from precheck.engine import run, NE, OK, DEV, Q
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile

ROOT = pathlib.Path(__file__).parent.parent
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
RULES = SnapshotRules()
T0 = datetime.datetime(2026, 12, 14, 10, 0, tzinfo=datetime.timezone.utc)
AS_ON = datetime.date(2027, 1, 15)

def _golden(status):
    """A golden file whose first expected run has this status, with no notes (no 1A needed)."""
    for g in GOLD.values():
        e = g["expected"][0]
        if e["status"] == status and not g["file"].get("notes"):
            return g, e
    raise LookupError(status)

def _filled(status, aid="A-0000abcd"):
    """An application carrying a golden file's facts, moved to ready_for_precheck."""
    g, e = _golden(status)
    a = A.create(g["file"]["product"], datetime.date.fromisoformat(e["as_on"]), at=T0, application_id=aid)
    a = A.move(a, "documents_pending", at=T0)
    a = A.update_file(a, {**g["file"], "file_id": aid}, at=T0)
    return A.move(a, "ready_for_precheck", at=T0)

def _check(a):
    r = run(LoanFile.model_validate(a.loan_file), RULES).dict()
    return A.record_precheck(a, json.loads(json.dumps(r, default=str)), at=T0)

def test_create_is_a_draft_with_an_empty_valid_file_and_one_event():
    a = A.create("home_loan", AS_ON, at=T0, application_id="A-12345678")
    assert a.state == "draft" and a.loan_file["file_id"] == "A-12345678" and a.loan_file["as_on"] == "2027-01-15"
    LoanFile.model_validate(a.loan_file)
    assert [e.kind for e in a.events] == ["created"] and a.facts_source == {} and a.precheck is None

@pytest.mark.parametrize("status", [OK, DEV])
def test_happy_path_to_ready_to_submit(status):
    a = _check(_filled(status))
    assert a.state == "checked" and a.precheck.status == status
    a = A.move(a, "ready_to_submit", at=T0)
    assert a.state == "ready_to_submit"
    assert [e.kind for e in a.events] == ["created", "state_changed", "file_updated", "state_changed",
                                          "precheck_recorded", "state_changed"]

@pytest.mark.parametrize("status", [NE, Q])
def test_not_submittable_after_not_eligible_or_query(status):
    a = _check(_filled(status))
    assert a.precheck.status.startswith(status[:5])
    with pytest.raises(A.ApplicationError, match="can't submit"):
        A.move(a, "ready_to_submit", at=T0)
    back = A.move(a, "documents_pending", at=T0, reason="FOIR over the cap; customer to close a loan")
    assert back.state == "documents_pending" and back.precheck is None     # the old report no longer describes it
    assert back.events[-1].detail["reason"].startswith("FOIR")

ALL_MOVES = [(s, t) for s in A.STATES for t in A.STATES]
# Written out here, not read from A.MOVES, so a change to the code's table fails a test (design v0.3 section 5).
ALLOWED = {("draft", "documents_pending"), ("documents_pending", "ready_for_precheck"),
           ("ready_for_precheck", "documents_pending"), ("checked", "ready_to_submit"), ("checked", "documents_pending")}

@pytest.mark.parametrize("frm,to", ALL_MOVES)
def test_only_listed_moves_are_allowed(frm, to):
    a = _filled(OK)
    path = {"draft": [], "documents_pending": [], "ready_for_precheck": [], "checked": ["check"],
            "ready_to_submit": ["check", "ready_to_submit"], "closed": ["close"]}        # closed: Week 16 S3, only via close()
    if frm in ("draft", "documents_pending"):
        a = A.create("home_loan", AS_ON, at=T0, application_id="A-0000abcd")
        if frm == "documents_pending":
            a = A.move(a, "documents_pending", at=T0)
    for step in path[frm]:
        a = (_check(a) if step == "check" else A.close(a, "withdrawn", "customer withdrew", at=T0) if step == "close"
             else A.move(a, step, at=T0))
    assert a.state == frm
    if (frm, to) in ALLOWED:
        assert A.move(a, to, at=T0).state == to
    else:
        with pytest.raises(A.ApplicationError):
            A.move(a, to, at=T0)

def test_checked_only_through_a_recorded_precheck():
    a = _filled(OK)
    with pytest.raises(A.ApplicationError):
        A.move(a, "checked", at=T0)
    with pytest.raises(A.ApplicationError, match="pre-check runs only"):
        A.record_precheck(A.create("lap", AS_ON, at=T0), {"file_id": "x", "status": OK})

def test_a_report_for_another_file_is_refused():
    a = _filled(OK)
    r = run(LoanFile.model_validate(a.loan_file), RULES).dict()
    with pytest.raises(A.ApplicationError, match="another file"):
        A.record_precheck(a, {**json.loads(json.dumps(r, default=str)), "file_id": "F01"}, at=T0)

def test_a_record_cant_be_built_in_ready_to_submit_without_a_passing_check():
    a = _check(_filled(NE))
    data = a.model_dump(mode="json") | {"state": "ready_to_submit"}
    with pytest.raises(ValueError, match="ready_to_submit needs"):
        A.Application.model_validate(data)

def test_file_is_frozen_once_checked():
    a = _check(_filled(OK))
    with pytest.raises(A.ApplicationError, match="can't be changed"):
        A.update_file(a, a.loan_file, at=T0)

def test_facts_source_records_each_changed_leaf_and_drops_removed_ones():
    a = A.create("home_loan", AS_ON, at=T0, application_id="A-0000abcd")
    f = json.loads(json.dumps(a.loan_file))
    f["loan"] = {"amount": 4_000_000, "tenure_months": 240}
    f["applicants"][0]["credit_score"] = 760
    a = A.update_file(a, f, at=T0)
    assert set(a.facts_source) == {"loan.amount", "loan.tenure_months", "applicants[0].credit_score"}
    assert all(s.source == "typed" and s.by == "officer" for s in a.facts_source.values())
    t1 = T0 + datetime.timedelta(hours=1)
    f["loan"] = {"amount": 3_800_000}
    a = A.update_file(a, f, at=t1, source="bureau")
    assert a.facts_source["loan.amount"].at == t1 and a.facts_source["loan.amount"].source == "bureau"
    assert "loan.tenure_months" not in a.facts_source and a.facts_source["applicants[0].credit_score"].at == T0
    assert a.events[-1].detail == {"changed": ["loan.amount"], "removed": ["loan.tenure_months"], "source": "bureau"}

@pytest.mark.parametrize("bad", [{"name": "Ramesh"}, {"pan": "ABCDE1234F"}, {"mobile": "9800000000"}])
def test_identity_fields_are_refused_and_nothing_changes(bad):
    a = A.create("home_loan", AS_ON, at=T0)
    f = json.loads(json.dumps(a.loan_file))
    f["applicants"][0].update(bad)
    with pytest.raises(A.ApplicationError, match="identity fields"):
        A.update_file(a, f, at=T0)
    assert len(a.events) == 1 and "name" not in json.dumps(a.loan_file)

def test_identity_fields_refused_outside_the_loan_file_too():
    a = A.create("home_loan", AS_ON, at=T0)
    with pytest.raises(ValueError, match="identity fields"):
        A.Application.model_validate(a.model_dump(mode="json") | {"bureau": {"pan": "ABCDE1234F"}})

def test_file_id_and_product_are_fixed():
    a = A.create("home_loan", AS_ON, at=T0)
    with pytest.raises(A.ApplicationError, match="fixed"):
        A.update_file(a, {**a.loan_file, "product": "lap"}, at=T0)
    with pytest.raises(A.ApplicationError, match="fixed"):
        A.update_file(a, {**a.loan_file, "file_id": "F01"}, at=T0)

def test_a_malformed_file_is_refused():
    a = A.create("vehicle_loan", AS_ON, at=T0)
    with pytest.raises(A.ApplicationError):
        A.update_file(a, {**a.loan_file, "loan": {"purpose": "construction"}}, at=T0)

@pytest.mark.parametrize("gid", sorted(GOLD))
def test_every_golden_file_fits_an_application_unchanged(gid):
    """1B's LoanFile is unchanged: every golden file goes into an application and comes back the same."""
    g = GOLD[gid]
    a = A.create(g["file"]["product"], at=T0, application_id="A-0000abcd")
    a = A.update_file(a, {**g["file"], "file_id": "A-0000abcd"}, at=T0)
    want = LoanFile.model_validate({**g["file"], "file_id": "A-0000abcd"}).model_dump(mode="json")
    assert LoanFile.model_validate(a.loan_file).model_dump(mode="json") == want

# ------------------------------------------------------------------ store
def test_store_round_trip_list_and_version(tmp_path):
    s = A.Store(str(tmp_path / "apps.sqlite"))
    a = s.save(A.create("home_loan", AS_ON, at=T0, application_id="A-00000001"), 0)
    b = s.save(A.create("lap", AS_ON, at=T0, application_id="A-00000002"), 0)
    assert a.version == 1 and s.get("A-00000001") == a
    b2 = s.save(A.move(b, "documents_pending", at=T0), b.version)
    assert b2.version == 2
    assert [x.application_id for x in s.list()] == ["A-00000001", "A-00000002"]
    assert [x.application_id for x in s.list("documents_pending")] == ["A-00000002"]
    s.close()
    s = A.Store(str(tmp_path / "apps.sqlite"))                 # survives a restart
    assert s.get("A-00000002") == b2 and s.get("A-99999999") is None

def test_store_refuses_a_stale_write_and_a_duplicate():
    s = A.Store()
    a = s.save(A.create("home_loan", AS_ON, at=T0, application_id="A-00000001"), 0)
    s.save(A.move(a, "documents_pending", at=T0), a.version)
    with pytest.raises(A.ApplicationError, match="changed by someone else"):
        s.save(A.move(a, "documents_pending", at=T0), a.version)   # an officer working from the old copy
    with pytest.raises(A.ApplicationError, match="already exists"):
        s.save(A.create("lap", AS_ON, at=T0, application_id="A-00000001"), 0)
