# Week 8 S1 (ADR-003): the LangGraph workflow. Offline: rules from rules_snapshot/, 1A replaced by a fake.
# Done-when: F07 pauses with one question; 760 -> Eligible, 690 -> Deviation; the graph's report equals engine.run on
# all 19 golden runs; notes with a name never reach a model, or the checkpoint file, unmasked.
import datetime, io, json, pathlib, re, sqlite3, urllib.error
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from precheck import graph as G
from precheck.engine import run, NE, OK, DEV, Q
from precheck.onea import HttpOneA, MaskUnavailable
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile

ROOT = pathlib.Path(__file__).parent.parent
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
RUNS = [(g, e) for g in GOLD.values() for e in g["expected"]]
IDS = [f'{g["golden_id"]}@{e["as_on"]}' for g, e in RUNS]
RULES = SnapshotRules()
D = datetime.date.fromisoformat
NAME, PAN = "Ramesh Sharma", "ABCDE1234F"

class FakeOneA:
    """Stands in for 1A: masks two known patterns, records every text it is sent, can be made to fail."""
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail
    def mask(self, text):
        self.sent.append(text)
        if self.fail:
            raise MaskUnavailable("1A /v1/mask failed (HTTPError); the notes were not processed")
        out = text.replace(NAME, "<PERSON>")
        out = re.sub(r"[A-Z]{5}\d{4}[A-Z]", "<IN_PAN>", out)
        return out, sorted(({"PERSON"} if NAME in text else set()) | ({"IN_PAN"} if PAN in text else set()))

def app(saver=None):
    return G.build(RULES, saver or InMemorySaver())

def go(a, data, onea=None, as_on=None):
    t = G.new_thread(data["file_id"])
    return t, G.start(a, G.intake(data, onea, as_on), t)

def f07(**change):
    d = json.loads(json.dumps(GOLD["F07"]["file"]))
    d.update(change)
    return d

# ---------------------------------------------------------------- the graph equals the engine (ADR-002 unchanged)
PLAIN = [(g, e) for g, e in RUNS if not g["file"].get("notes")]       # files with notes: judgement step (S3)

@pytest.mark.parametrize("g,e", PLAIN, ids=[f'{g["golden_id"]}@{e["as_on"]}' for g, e in PLAIN])
def test_graph_report_equals_engine(g, e):
    """Officer says 'not yet' to every question, so the file is checked as it is: same report as engine.run."""
    a = app()
    t, out = go(a, g["file"], as_on=D(e["as_on"]))
    while (q := G.paused(a, t)):
        out = G.resume(a, t, {x["id"]: None for x in q["questions"]})
    want = run(LoanFile.model_validate(g["file"]), RULES, as_on=D(e["as_on"])).dict()
    assert out["report"] == want
    assert out["report"]["status"] == e["status"]

def test_only_missing_facts_pause_documents_do_not():
    paused = {}
    for gid, g in GOLD.items():
        a = app()
        t, _ = go(a, g["file"], FakeOneA() if g["file"].get("notes") else None)
        q = G.paused(a, t)
        paused[gid] = [x["id"] for x in q["questions"]] if q else []
    for gid, g in GOLD.items():
        facts = [p for p in g["expected"][0]["pending"] if not p.startswith("doc:")]
        assert paused[gid] == facts, gid               # a file missing only documents runs straight through
    assert paused["F07"] == ["applicants[0].credit_score"]

# ---------------------------------------------------------------- F07: pause, answer, resume
def test_f07_pauses_with_one_question():
    a = app()
    t, out = go(a, f07())
    q = G.paused(a, t)
    assert q["file_id"] == "F07" and len(q["questions"]) == 1
    assert q["questions"][0] == {"id": "applicants[0].credit_score", "label": "Credit score", "rule_id": "DB-HL-007",
                                 "type": "whole number"}
    assert "report" not in out                         # nothing is decided while paused

@pytest.mark.parametrize("score,status,approver", [(760, OK, None),
                                                   (690, DEV, "regional_credit_head"),
                                                   (None, Q, None)])
def test_f07_answer_decides_the_status(score, status, approver):
    a = app()
    t, _ = go(a, f07())
    out = G.resume(a, t, {"applicants[0].credit_score": score})
    r = out["report"]
    assert G.paused(a, t) is None and r["status"] == status
    if score == 690:
        assert r["deviations"] == ["DB-HL-007"] and r["approver"] == approver
        assert r["checks"]["DB-HL-007"]["status"] == "deviation"
    if score is None:
        assert out["deferred"] == ["applicants[0].credit_score"] and out["answers"] == []
    else:
        assert out["answers"] == [{"id": "applicants[0].credit_score", "value": score, "round": 1}]

def test_answer_equals_a_complete_file_checked_directly():
    """Resuming with 760 gives the same report as checking F07 with the score already on it."""
    a = app()
    t, _ = go(a, f07())
    out = G.resume(a, t, {"applicants[0].credit_score": 760})
    d = f07()
    d["applicants"][0]["credit_score"] = 760
    assert out["report"] == run(LoanFile.model_validate(d), RULES).dict()

def test_resumed_file_is_rechecked_from_the_start():
    a = app()
    t, _ = go(a, f07())
    out = G.resume(a, t, {"applicants[0].credit_score": 760})
    assert out["trace"] == ["validate", "completeness", "ask_officer", "validate", "completeness", "rules", "checks",
                            "judge", "report"]

def test_invalid_answer_is_asked_again_and_not_stored():
    a = app()
    t, _ = go(a, f07())
    G.resume(a, t, {"applicants[0].credit_score": 950})              # bureau scores stop at 900
    q = G.paused(a, t)
    assert q and "less than or equal to 900" in q["error"]
    assert a.get_state({"configurable": {"thread_id": t}}).values["file"]["applicants"][0]["credit_score"] is None
    out = G.resume(a, t, {"applicants[0].credit_score": "760"})       # typed at a prompt: stored as a number
    assert out["report"]["status"] == OK and out["file"]["applicants"][0]["credit_score"] == 760

def test_answers_to_questions_not_asked_are_ignored():
    a = app()
    t, _ = go(a, f07())
    out = G.resume(a, t, {"applicants[0].credit_score": 760, "loan.amount": 1})
    assert out["file"]["loan"]["amount"] == GOLD["F07"]["file"]["loan"]["amount"]

def test_resume_in_a_later_run_from_sqlite(tmp_path):
    db = tmp_path / "checkpoints.sqlite"
    c1 = sqlite3.connect(db, check_same_thread=False)
    t, _ = go(app(SqliteSaver(c1)), f07())
    c1.close()                                                         # the officer closes the terminal
    c2 = sqlite3.connect(db, check_same_thread=False)
    a2 = app(SqliteSaver(c2))
    assert G.paused(a2, t)["questions"][0]["id"] == "applicants[0].credit_score"
    assert G.resume(a2, t, {"applicants[0].credit_score": 690})["report"]["status"] == DEV
    assert G.paused(a2, t) is None
    c2.close()

# ---------------------------------------------------------------- notes: masked before the graph, fail closed
NOTES = f"Customer {NAME}, PAN {PAN}, wants to close quickly; resale flat, society NOC awaited"

def test_notes_are_masked_before_anything_is_saved(tmp_path):
    db = tmp_path / "checkpoints.sqlite"
    conn = sqlite3.connect(db, check_same_thread=False)
    one = FakeOneA()
    a = app(SqliteSaver(conn))
    t, _ = go(a, f07(notes=NOTES), one)
    out = G.resume(a, t, {"applicants[0].credit_score": 760})
    conn.commit()
    conn.close()
    assert one.sent == [NOTES]                                         # 1A /v1/mask saw it; nothing else did
    assert out["file"]["notes"] == "Customer <PERSON>, PAN <IN_PAN>, wants to close quickly; resale flat, society NOC awaited"
    assert out["mask_entities"] == ["IN_PAN", "PERSON"] and out["notes_masked"] is True
    raw = db.read_bytes()
    assert NAME.encode() not in raw and PAN.encode() not in raw and b"Ramesh" not in raw
    assert b"<PERSON>" in raw                                          # the search is real: masked text is there

def test_mask_unavailable_stops_before_the_graph(tmp_path):
    db = tmp_path / "checkpoints.sqlite"
    conn = sqlite3.connect(db, check_same_thread=False)
    a = app(SqliteSaver(conn))
    with pytest.raises(MaskUnavailable):
        go(a, f07(notes=NOTES), FakeOneA(fail=True))
    with pytest.raises(MaskUnavailable):
        go(a, f07(notes=NOTES), None)                                  # notes but no 1A: refuse, do not skip
    conn.commit()
    assert not conn.execute("select name from sqlite_master where name='checkpoints'").fetchone() or \
        conn.execute("select count(*) from checkpoints").fetchone()[0] == 0
    conn.close()
    assert NAME.encode() not in db.read_bytes()

def test_graph_refuses_a_state_that_skipped_intake():
    a = app()
    with pytest.raises(RuntimeError, match="notes not masked"):
        a.invoke({"file": f07(notes=NOTES)}, {"configurable": {"thread_id": "x"}})

def test_no_notes_needs_no_1a():
    a = app()
    t, _ = go(a, f07(), None)
    assert G.paused(a, t)

def test_identity_field_is_rejected_at_intake():
    d = f07()
    d["applicants"][0]["pan"] = PAN
    one = FakeOneA()
    with pytest.raises(G.Rejected, match="identity fields"):
        G.intake(d, one)
    assert one.sent == []

def test_http_client_fails_closed(monkeypatch):
    import urllib.request
    def http_503(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 503, "Masking is unavailable", {}, io.BytesIO(b"{}"))
    monkeypatch.setattr(urllib.request, "urlopen", http_503)
    with pytest.raises(MaskUnavailable, match="not processed"):
        HttpOneA("http://127.0.0.1:8000").mask(NOTES)
    def no_text(req, timeout):
        return io.BytesIO(json.dumps({"masked": None, "entities": []}).encode())
    monkeypatch.setattr(urllib.request, "urlopen", no_text)
    with pytest.raises(MaskUnavailable):
        HttpOneA().mask(NOTES)

# ---------------------------------------------------------------- CLI
def test_cli_pauses_then_resumes_in_another_call(tmp_path, monkeypatch, capsys):
    from precheck import __main__ as cli
    monkeypatch.setattr(cli, "LOGS", tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))                  # not a terminal: print the question, exit 3
    assert cli.main([str(ROOT / "golden" / "F07.json")]) == 3
    out = capsys.readouterr().out
    thread = re.search(r"--resume (F07-[0-9a-f]{8})", out).group(1)
    assert "--answer applicants[0].credit_score=<value>" in out
    assert cli.main(["--resume", thread, "--answer", "applicants[0].credit_score=690"]) == 0
    out = capsys.readouterr().out
    assert f"STATUS: {DEV}" in out and "officer answered applicants[0].credit_score = 690" in out
    assert cli.main(["--resume", thread]) == 2                         # finished: nothing waiting

def test_cli_engine_and_graph_print_the_same_report(tmp_path, monkeypatch, capsys):
    from precheck import __main__ as cli
    monkeypatch.setattr(cli, "LOGS", tmp_path)
    cli.main([str(ROOT / "golden" / "F12.json"), "--engine"])
    e = capsys.readouterr().out
    cli.main([str(ROOT / "golden" / "F12.json")])
    assert capsys.readouterr().out == e

def test_rules_are_read_once_per_run():
    class Counting(SnapshotRules):
        calls = 0
        def in_force(self, product, as_on):
            Counting.calls += 1
            return super().in_force(product, as_on)
    a = G.build(Counting(), InMemorySaver())
    t, _ = go(a, f07())
    G.resume(a, t, {"applicants[0].credit_score": 760})
    assert Counting.calls == 1

def test_an_answer_can_raise_a_new_question():
    """Age unknown; once 50 is given, 50 + 20 years passes 65, so pension status is asked in round 2."""
    d = f07()
    d["applicants"][0]["credit_score"] = 760
    d["applicants"][0]["age"] = None
    d["applicants"][0]["pension_earning"] = None
    a = app()
    t, _ = go(a, d)
    assert [x["id"] for x in G.paused(a, t)["questions"]] == ["applicants[0].age"]
    G.resume(a, t, {"applicants[0].age": 50})
    assert [x["id"] for x in G.paused(a, t)["questions"]] == ["applicants[0].pension_earning"]
    out = G.resume(a, t, {"applicants[0].pension_earning": True})
    assert [x["round"] for x in out["answers"]] == [1, 2] and out["report"]["checks"]["DB-HL-004"]["status"] == "pass"

def test_answer_503_carries_1as_reason_and_still_fails_closed(monkeypatch):
    """Week 9 S4 (8 Dec): 1A now says why /v1/answer cannot run (a key or the index missing); 1B keeps the reason so
    the person running it knows what to fix - and the judgement check still goes to the officer."""
    import urllib.request
    from precheck.onea import AnswerUnavailable
    why = "Answer generation is not set up: missing setting(s) OPENAI_API_KEY (question embeddings (OpenAI))."
    def http_503(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 503, "x", {}, io.BytesIO(json.dumps({"detail": why}).encode()))
    monkeypatch.setattr(urllib.request, "urlopen", http_503)
    with pytest.raises(AnswerUnavailable) as e:
        HttpOneA().answer("q?", "home_loan", "2027-01-15")
    assert str(e.value) == f"1A /v1/answer failed (HTTP 503): {why}"
    def http_500(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 500, "x", {}, io.BytesIO(b"Internal Server Error"))
    monkeypatch.setattr(urllib.request, "urlopen", http_500)
    with pytest.raises(AnswerUnavailable, match=r"^1A /v1/answer failed \(HTTP 500\)$"):   # no JSON: no reason
        HttpOneA().answer("q?", "home_loan", "2027-01-15")
