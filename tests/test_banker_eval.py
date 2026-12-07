# Week 9 S3: the banker set's own score (eval/banker.py). These tests check the SCORER - that it scores against the
# banker's written result as written, never fails a build, names the costly direction, and keeps RESULTS.md current.
# They never pin the engine's result on a banker file (banker files are never used for tuning).
import copy, json, pathlib, re
from eval import banker as B
from precheck.engine import OK, DEV, NE, Q

ROOT = pathlib.Path(__file__).parent.parent

def test_every_banker_file_has_a_written_expectation_and_back():
    exp = B.expected()
    on_disk = {p.stem for p in (ROOT / "banker").glob("B*.json")}
    assert set(exp) == on_disk
    for bid, e in exp.items():
        assert e["status"] in (OK, DEV, NE, Q) and e["written"] and e["source"], bid
        assert all(m["words"] and m["ids"] for m in e["missing"]), bid
        assert all(re.fullmatch(r"DB-(HL|VL|LAP)-\d{3}", x["rule_id"]) and x["kind"] in ("fail", "deviation")
                   for x in e["rules"]), bid

def test_expected_results_are_the_ones_written_before_any_run():
    """Spot-check against Anurag's forms: B03 and B04 stay as written even though later decisions changed the policy."""
    e = B.expected()
    assert e["B03"]["status"] == NE and {x["rule_id"] for x in e["B03"]["rules"]} == {"DB-HL-004", "DB-HL-005", "DB-HL-009"}
    form = (ROOT / "banker/forms/B04.md").read_text(encoding="utf-8")
    assert "Status: Eligible" in form and e["B04"]["status"] == OK              # not Query, though decision 2 kept it
    assert e["B08"]["status"] == DEV                                            # not Eligible, though option b passes it

def test_the_script_never_fails_a_build_and_results_md_is_current(capsys):
    assert B.main([]) == 0
    rows = B.run_all(B.SnapshotRules(), B.recorded.RecordedOneA(B.RECORDING))
    text = B.results_md(rows, B.score(rows), "rules_snapshot/ (offline)",
                        f"recorded ({B.recorded.RecordedOneA(B.RECORDING).source.split(':')[0]})"
                        if B.RECORDING.is_file() else "none recorded")
    assert B.RESULTS.read_text(encoding="utf-8") == text, "run: python -m eval.banker --write"

def test_write_is_offline_only():
    assert B.main(["--api", "http://127.0.0.1:1", "--write"]) == 2

def _row(status, exp_status, flagged=None, confirm=(), pending=(), missing=(), rules=()):
    e = {"status": exp_status, "missing": list(missing), "rules": list(rules), "independence": "banker", "reasons": {}}
    r = {"status": status, "pending": [{"id": p} for p in pending], "confirm": [{"rule_id": c} for c in confirm],
         "checks": {k: {"status": v} for k, v in (flagged or {}).items()}, "options": []}
    return B.score_one("BX", e, r)

def test_planted_fault_a_pass_where_the_banker_said_no_is_named_first():
    x = _row(OK, NE, rules=[{"words": "LTV", "rule_id": "DB-HL-009", "kind": "fail"}])
    m = B.score([x])
    assert m["passed_where_banker_did_not"] == ["BX"] and x["rules_missed"] == ["DB-HL-009"]
    assert "passed where the banker did not   1  (BX)" in B.render([x], m, "s", "a")

def test_missing_items_any_mapped_id_counts_and_extras_are_listed():
    miss = [{"words": "2 year ITR", "ids": ["doc:itr_2y", "applicants[0].second_itr_obtainable"]},
            {"words": "photograph", "ids": ["doc:application_photo"]}]
    x = _row(Q, Q, pending=["applicants[0].second_itr_obtainable", "doc:kyc"], missing=miss)
    assert x["missing_found"] == ["2 year ITR"] and x["missing_missed"] == ["photograph"] and x["extra_pending"] == ["doc:kyc"]
    assert "missing item not found: photograph - for Anurag" in B._why(x)

def test_notes_not_read_are_not_scored_as_a_rule_disagreement():
    x = _row(Q, NE, flagged={"DB-HL-002": "needs_judgement"}, confirm=["DB-HL-002"],
             rules=[{"words": "commercial use", "rule_id": "DB-HL-002", "kind": "fail"}])
    assert x["kind_differs"] == {} and x["rules_found"] == ["DB-HL-002"]
    assert B._why(x).startswith("status depends on the officer's notes")
    assert B.score([x])["decided"] == 0

def test_why_the_notes_were_left_gives_the_judges_reason():
    """7 Dec: B03 said "run live (--api)" after a live run; its notes had been cut to fit 1A's question."""
    cut = ('officer to confirm: notes were cut to fit the question; nothing shown in part of the notes is not enough '
           '("The notes cover the income documents.")')
    assert "longer than 1A's question allows and were cut" in B._left("DB-HL-001", cut)
    assert "run live (--api)" not in B._left("DB-HL-001", cut) and "income documents" not in B._left("DB-HL-001", cut)
    assert "run live (--api)" in B._left("DB-HL-002", "notes not read (no 1A connection): officer to confirm")
    assert "run live (--api)" in B._left("DB-HL-002", "")
    other = 'officer to confirm: the notes do not say enough (model: unclear) ("The shop is undecided.")'
    assert B._left("DB-HL-002", other) == "notes left to the officer (DB-HL-002): the notes do not say enough (model: unclear)"
