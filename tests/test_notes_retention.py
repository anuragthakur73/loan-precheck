# Notes cleared with the images (Anurag, 19 Dec 2026; retention rule e, ADR-016 addendum). The officer's notes are free
# text stored as typed (masking applies only to what goes to a model), so they go on the day the images go: 30 days after
# the application is closed, with or without documents.
import datetime, json, pathlib
import pytest
from fastapi.testclient import TestClient
from precheck import application as A, retention
from precheck.api import Images, create_app

ROOT = pathlib.Path(__file__).resolve().parent.parent
F01 = json.loads((ROOT / "golden" / "F01.json").read_text(encoding="utf-8"))["file"]
T0 = datetime.datetime(2027, 1, 15, 10, 0, tzinfo=datetime.timezone.utc)
DAY = datetime.timedelta(days=1)
SECRET = "Rahul Qzxvbn Sharma, 14 Lotus Lane, Pune"          # a made-up name nobody else would write

def closed_with_notes(notes=SECRET, outcome="withdrawn") -> A.Application:
    a = A.create("home_loan", T0.date(), at=T0)
    a = A.move(a, "documents_pending", at=T0)
    a = A.update_file(a, json.loads(json.dumps(F01)) | {"file_id": a.application_id, "notes": notes}, at=T0)
    return A.close(a, outcome, "customer changed plans", at=T0 + DAY)

def store_with(*apps, path=":memory:"):
    s = A.Store(path)
    for a in apps:
        s.save(a, 0)
    return s

def test_cleared_on_day_30_not_day_29_without_any_document():
    a = closed_with_notes()
    assert a.documents == [] and A.has_notes(a)
    closed = a.closed_at.date()
    assert retention.plan(a, closed + 29 * DAY) == []
    assert retention.plan(a, closed + 30 * DAY) == ["clear_notes"]
    assert retention.notes_due_on(a) == closed + 30 * DAY

def test_the_job_clears_them_once_by_system_and_keeps_who_wrote_them():
    s = store_with(closed_with_notes())
    day30 = (T0 + DAY).date() + 30 * DAY
    assert retention.run(s, Images(), day30)[0]["steps"] == ["clear_notes"]
    a = s.list()[0]
    assert a.loan_file["notes"] == A.NOTES_CLEARED and not A.has_notes(a)
    e = a.events[-1]
    assert (e.kind, e.by, e.detail) == ("notes_cleared", "system", {"chars": len(SECRET)})
    assert a.facts_source["notes"].by == "officer"                       # who wrote them and when: kept
    assert retention.run(s, Images(), day30 + DAY) == []                 # nothing left to do: safe to run again
    assert retention.notes_due_on(a) is None
    s.close()

def test_untouched_for_90_days_then_30_more():
    a = A.create("home_loan", T0.date(), at=T0)
    a = A.move(a, "documents_pending", at=T0)
    a = A.update_file(a, json.loads(json.dumps(F01)) | {"file_id": a.application_id, "notes": SECRET}, at=T0)
    s = store_with(a)
    assert retention.run(s, Images(), T0.date() + 90 * DAY)[0]["steps"] == ["withdraw"]
    assert A.has_notes(s.list()[0])                                       # withdrawn today; the 30 days start now
    assert retention.run(s, Images(), T0.date() + 120 * DAY)[0]["steps"] == ["clear_notes"]
    assert not A.has_notes(s.list()[0])
    s.close()

def test_open_applications_and_empty_notes_are_left_alone():
    a = A.create("home_loan", T0.date(), at=T0)
    a = A.move(a, "documents_pending", at=T0)
    a = A.update_file(a, json.loads(json.dumps(F01)) | {"file_id": a.application_id, "notes": SECRET}, at=T0)
    assert retention.plan(a, T0.date() + 89 * DAY) == []
    with pytest.raises(A.Refused, match="closed"):
        A.clear_notes(a)
    for empty in (None, "", "   "):
        b = closed_with_notes(empty)
        assert not A.has_notes(b) and retention.plan(b, T0.date() + 60 * DAY) == []
        with pytest.raises(A.Refused, match="no notes"):
            A.clear_notes(b)

def test_the_text_is_gone_from_the_database_file(tmp_path):
    """Not only replaced in the record: SQLite's secure_delete overwrites the old page, so the bytes are not on disk."""
    db = tmp_path / "applications.sqlite"
    s = store_with(closed_with_notes(), path=str(db))
    assert SECRET.encode() in db.read_bytes()
    retention.run(s, Images(), (T0 + DAY).date() + 30 * DAY)
    s.close()
    assert SECRET.encode() not in db.read_bytes() and b"Qzxvbn" not in db.read_bytes()

def test_secure_delete_is_on():
    s = A.Store()
    assert s._db.execute("PRAGMA secure_delete").fetchone()[0] == 1
    s.close()

def test_audit_view_says_when():
    a = closed_with_notes()
    c = TestClient(create_app(store_with(a), users={}))
    r = c.get(f"/applications/{a.application_id}/audit").json()["retention"]
    assert r["notes_kept"] is True and r["notes_due_for_clearing_on"] == str((T0 + DAY).date() + 30 * DAY)
    assert "notes cleared" in r["rule"]
