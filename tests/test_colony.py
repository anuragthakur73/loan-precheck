# 2 Dec 2026 (Anurag, golden-file review of F20): "the officer should always confirm the colony". The colony is a
# required home-loan fact (property.colony_authorised: authorised, or regularised with charges paid), asked if missing;
# "no" fails DB-HL-002 by code with no model call; "yes" lets the check go on (sanctioned plan, then the notes).
import copy, json, pathlib
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G
from precheck.completeness import pending
from precheck.engine import run, NE, OK, Q
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile

ROOT = pathlib.Path(__file__).parent.parent
RULES = SnapshotRules()
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}

def f01(colony):
    d = copy.deepcopy(GOLD["F01"]["file"])
    d["property"]["colony_authorised"] = colony
    return d

def test_every_home_loan_golden_file_states_the_colony():
    for gid, g in GOLD.items():
        if g["file"]["product"] == "home_loan":
            assert g["file"]["property"].get("colony_authorised") in (True, False), gid

def test_missing_colony_is_pending_with_the_rule():
    p = [x for x in pending(LoanFile.model_validate(f01(None))) if x.id == "property.colony_authorised"]
    assert len(p) == 1 and p[0].rule_id == "DB-HL-002" and p[0].stage == "pre_submission"
    assert p[0].label.startswith("Colony authorised or regularised")
    r = run(LoanFile.model_validate(f01(None)), RULES)
    assert r.status == Q and r.checks["DB-HL-002"]["status"] == "pending"

def test_the_workflow_asks_the_officer_and_resumes():
    app = G.build(RULES, InMemorySaver())
    t = G.new_thread("F01")
    G.start(app, G.intake(f01(None)), t)
    q = G.paused(app, t)
    assert [(x["id"], x["type"], x["rule_id"]) for x in q["questions"]] == [("property.colony_authorised", "yes/no",
                                                                            "DB-HL-002")]
    assert G.resume(app, t, {"property.colony_authorised": True})["report"]["status"] == OK
    t2 = G.new_thread("F01")
    G.start(app, G.intake(f01(None)), t2)
    out = G.resume(app, t2, {"property.colony_authorised": False})
    assert out["report"]["status"] == NE and out["report"]["checks"]["DB-HL-002"]["status"] == "fail"

def test_no_is_decided_by_code_without_the_model():
    class Never:
        def mask(self, t):
            return t, []
        def answer(self, *a):
            raise AssertionError("no model call when the officer has said the colony is not authorised")
    class OnlyPurpose(Never):
        asked = []
        def answer(self, q, product, as_on):
            assert "rule DB-HL-002" not in q, "DB-HL-002 sent to the model although the officer said no"
            self.asked.append(q)
            return {"mode": "answer", "answer": "No. Nothing excluded.", "refused": False, "cost_usd": 0.0,
                    "citations": [{"rule_id": "DB-HL-001", "policy_version": "1.1.0"}], "request_id": "t"}
    d = copy.deepcopy(GOLD["F18"]["file"])
    one = OnlyPurpose()
    app = G.build(RULES, InMemorySaver(), one)
    out = app.invoke(G.intake(d, one), {"configurable": {"thread_id": "x"}})
    c = out["report"]["checks"]["DB-HL-002"]
    assert c["status"] == "fail" and "not authorised" in c["note"]
    assert len(one.asked) == 1 and [j["rule_id"] for j in out["judgements"]] == ["DB-HL-001"]

def test_car_files_are_not_asked_about_a_colony():
    assert not [x for x in pending(LoanFile.model_validate(GOLD["F09"]["file"])) if "colony" in x.id]
