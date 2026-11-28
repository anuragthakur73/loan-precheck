# Week 8 S3 (ADR-005): judgement checks DB-HL-001 / DB-HL-002 through 1A /v1/answer. Offline: 1A is a fake or the
# recording in eval/recorded_answers.json. "Never a guess": anything but a clean, cited Yes / No is the officer's.
import copy, json, pathlib, re
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G, judge as J
from precheck.engine import run, NE, OK, DEV, Q
from precheck.onea import AnswerUnavailable
from precheck.report import view, to_markdown
from precheck.rules import SnapshotRules, Policy
from precheck.schema import LoanFile
from eval.recorded import RecordedOneA, load

ROOT = pathlib.Path(__file__).parent.parent
RULES = SnapshotRules()
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
NOTES = [gid for gid, g in GOLD.items() if g["file"].get("notes")]
CITE = [{"rule_id": "DB-HL-002", "policy_version": "1.1.0"}]

def resp(answer, citations=CITE, mode="answer", refused=False, cost=0.001):
    return {"mode": mode, "answer": answer, "refused": refused, "citations": citations, "cost_usd": cost,
            "request_id": "t"}

# ---------------------------------------------------------------- verdict: never a guess
@pytest.mark.parametrize("answer,want", [
    ("Yes. Nothing in the notes shows an excluded colony or use.", "pass"),
    ("**Yes** - DB-HL-002 excludes none of this.", "pass"),
    ("No. DB-HL-002 excludes a residential property used for commercial purposes.", "fail"),
    ("No - not in an unauthorised colony unless regularised and charges paid; they are not paid.", "fail"),
    ("Unclear. The notes do not say whether the shop will be let.", "needs_judgement"),
    ("Yes. However, if part of the house is let to a shop, DB-HL-002 excludes it.", "needs_judgement"),
    ("Yes, provided the colony has been regularised.", "needs_judgement"),
    ("Yes, as long as the buyer lives there.", "needs_judgement"),
    ("Yes, but the notes do not say whether the charges were paid.", "needs_judgement"),
    ("DB-HL-002 lists three exclusions: ...", "needs_judgement"),            # no Yes / No / Unclear first
    ("", "needs_judgement"),
])
def test_verdict(answer, want):
    assert J.verdict(resp(answer), "DB-HL-002", "1.1.0")[0] == want

def test_rules_may_does_not_count_as_a_condition():
    """'a home loan may be used to ...' is the rule's own wording, not a hedge."""
    r = resp("Yes. Under DB-HL-001 a home loan may be used to purchase a resale flat.",
             [{"rule_id": "DB-HL-001", "policy_version": "1.1.0"}])
    assert J.verdict(r, "DB-HL-001", "1.1.0")[0] == "pass"

@pytest.mark.parametrize("r,why", [
    (resp("Yes.", citations=[]), "did not cite DB-HL-002"),
    (resp("Yes.", citations=[{"rule_id": "DB-HL-001", "policy_version": "1.1.0"}]), "did not cite DB-HL-002"),
    (resp("Yes.", citations=[{"rule_id": "DB-HL-002", "policy_version": "1.0.0"}]), "not v1.1.0 in force"),
    (resp("No.", citations=[{"rule_id": "DB-HL-002", "policy_version": "1.0.0"}]), "not v1.1.0 in force"),
    (resp("Not covered by the documents.", refused=True), "found nothing"),
    (resp(None, mode="search_only"), "search_only mode"),
    (resp("Which product?", mode="clarify"), "clarify mode"),
])
def test_no_cited_rule_at_the_version_in_force_means_officer_decides(r, why):
    st, reason = J.verdict(r, "DB-HL-002", "1.1.0")
    assert st == "needs_judgement" and why in reason

def test_cut_notes_never_pass_but_a_no_still_fails():
    assert J.verdict(resp("Yes."), "DB-HL-002", "1.1.0", notes_cut=True)[0] == "needs_judgement"
    assert J.verdict(resp("No."), "DB-HL-002", "1.1.0", notes_cut=True)[0] == "fail"

def test_question_fits_1a_and_reports_a_cut():
    f = LoanFile.model_validate({**GOLD["F17"]["file"], "notes": "word " * 390})        # 1950 characters
    q, cut = J.question("DB-HL-002", "Ineligible properties and uses", f)
    assert cut and len(q) <= 1000 and q.endswith("Answer Unclear if the notes do not say enough to decide.")
    q, cut = J.question("DB-HL-002", "Ineligible properties and uses", LoanFile.model_validate(GOLD["F17"]["file"]))
    assert not cut and "Start your answer with Yes, No or Unclear" in q and "purpose: purchase resale" in q

# ---------------------------------------------------------------- in the workflow
class Fake1A:
    def __init__(self, answers=None, down=False):
        self.answers, self.down, self.asked, self.masked = answers or {}, down, [], []
    def mask(self, text):
        self.masked.append(text)
        return text.replace("Ramesh Sharma", "<PERSON>"), (["PERSON"] if "Ramesh Sharma" in text else [])
    def answer(self, q, product, as_on):
        self.asked.append(q)
        if self.down:
            raise AnswerUnavailable("1A /v1/answer failed (URLError)")
        rid = re.search(r"rule (DB-HL-\d{3})", q).group(1)
        text = self.answers.get(rid, "Yes. Nothing excluded.")
        return resp(text, [{"rule_id": rid, "policy_version": "1.1.0"}])

def check(data, one):
    app = G.build(RULES, InMemorySaver(), one)
    t = G.new_thread(data["file_id"])
    out = G.start(app, G.intake(data, one), t)
    while (q := G.paused(app, t)):
        out = G.resume(app, t, {x["id"]: None for x in q["questions"]})
    return out

def test_no_notes_no_model_call():
    one = Fake1A()
    out = check(GOLD["F01"]["file"], one)
    assert one.asked == [] and out["judgements"] == [] and out["report"]["status"] == OK
    assert out["report"]["checks"]["DB-HL-002"]["status"] == "pass"

def test_one_call_per_rule_when_notes_need_reading():
    one = Fake1A({"DB-HL-002": "No. A residential flat for commercial use is excluded."})
    out = check(GOLD["F17"]["file"], one)
    assert len(one.asked) == 2 and [j["rule_id"] for j in out["judgements"]] == ["DB-HL-001", "DB-HL-002"]
    r = out["report"]
    assert r["status"] == NE and r["checks"]["DB-HL-002"]["status"] == "fail" and r["fixes"] == []
    assert r["checks"]["DB-HL-002"]["policy_version"] == "1.1.0" and r["checks"]["DB-HL-002"]["link"]

def test_notes_reach_1a_answer_only_masked():
    d = copy.deepcopy(GOLD["F20"]["file"])
    d["notes"] = "Customer Ramesh Sharma will live in the flat with family."
    one = Fake1A()
    check(d, one)
    assert one.masked == [d["notes"]] and len(one.asked) == 2
    assert all("Ramesh" not in q and "<PERSON>" in q for q in one.asked)

@pytest.mark.parametrize("one", [Fake1A(down=True), Fake1A({"DB-HL-001": "Unclear.", "DB-HL-002": "Unclear."}), None])
def test_undecided_goes_back_to_the_officer_never_passes(one):
    if one is None:                                   # notes masked at intake, then no 1A client for the judge step
        st = G.intake(GOLD["F20"]["file"], Fake1A())
        app = G.build(RULES, InMemorySaver(), None)
        out = app.invoke(st, {"configurable": {"thread_id": "x"}})
    else:
        out = check(GOLD["F20"]["file"], one)
    r = out["report"]
    assert r["status"] == Q and [c["id"] for c in r["confirm"]] == ["confirm:DB-HL-001", "confirm:DB-HL-002"]
    assert all(r["checks"][k]["status"] == "needs_judgement" for k in ("DB-HL-001", "DB-HL-002"))
    assert all("officer to confirm" in r["checks"][k]["note"] for k in ("DB-HL-001", "DB-HL-002"))

def test_confirm_comes_before_a_deviation():
    d = copy.deepcopy(GOLD["F19"]["file"])
    d["applicants"][0]["credit_score"] = 690                                 # a deviation on its own
    r = check(d, Fake1A({"DB-HL-002": "Unclear. The notes do not say."}))["report"]
    assert r["status"] == Q and r["deviations"] == ["DB-HL-007"] and r["confirm"][0]["rule_id"] == "DB-HL-002"

def test_code_decides_when_it_can_no_model_call():
    one = Fake1A()
    d = copy.deepcopy(GOLD["F17"]["file"])
    d["documents"] = [x for x in d["documents"] if x != "sanctioned_plan"]
    out = check(d, one)
    assert out["report"]["checks"]["DB-HL-002"]["status"] == "pending" and \
        [j["rule_id"] for j in out["judgements"]] == ["DB-HL-001"]          # only the purpose read from the notes
    pol = RULES.in_force("home_loan", LoanFile.model_validate(d).as_on)      # purpose dropped from the version's list
    rules = {**pol.rules, "DB-HL-001": {**pol.rules["DB-HL-001"], "params": {"purposes": ["purchase_new"]}}}
    p2 = Policy(pol.product, pol.version, pol.status, pol.effective_from, pol.effective_to, rules)
    class One(SnapshotRules):
        def in_force(self, product, as_on):
            return p2
    one2 = Fake1A()
    app = G.build(One(), InMemorySaver(), one2)
    out = app.invoke(G.intake(GOLD["F17"]["file"], one2), {"configurable": {"thread_id": "y"}})
    assert out["report"]["checks"]["DB-HL-001"]["status"] == "fail" and \
        not [q for q in one2.asked if "rule DB-HL-001" in q]

# ---------------------------------------------------------------- golden files, recording, report
@pytest.mark.parametrize("gid", NOTES)
def test_notes_golden_files_with_the_recording(gid):
    from scripts.live_golden import compare
    one = RecordedOneA()
    g = GOLD[gid]
    out = check(g["file"], one)
    assert compare(out["report"], g["expected"][0]) == [] and len(one.asked) == 2

def test_recording_matches_the_current_questions():
    """A changed question template would silently miss the recording (-> officer to confirm): fail loudly instead."""
    rec = load()["answers"]
    for gid in NOTES:
        f = LoanFile.model_validate(GOLD[gid]["file"])
        pol = RULES.in_force(f.product, f.as_on)
        for rid in ("DB-HL-001", "DB-HL-002"):
            assert J.question(rid, pol.rule(rid)["title"], f)[0] in rec, (gid, rid)

def test_golden_notes_hold_no_personal_data():
    """RecordedOneA's mask is identity: safe only because golden notes carry no names, IDs, phones or emails."""
    for gid in NOTES:
        n = GOLD[gid]["file"]["notes"]
        assert not re.search(r"[A-Z]{5}\d{4}[A-Z]|\d{10}|\d{4} ?\d{4} ?\d{4}|@|\b(Mr|Mrs|Ms|Shri|Smt)\b", n), gid
        assert not re.search(r"\b[A-Z][a-z]+ [A-Z][a-z]+\b", n.replace("Buyer ", "").replace("Housing society", "")), gid

def test_report_shows_confirm_and_the_model_record():
    out = check(GOLD["F19"]["file"], RecordedOneA())
    r = out["report"]
    md = to_markdown(view(r, RULES.in_force("home_loan", __import__("datetime").date(2027, 1, 15))))
    assert "**Officer to confirm before submission**" in md and "| DB-HL-002 | Ineligible properties and uses |" in md
    assert "Settle the items marked" in md and "No documents or facts missing." in md
    assert "## Notes read by the model" in md and "Model cost for this file: USD 0.0022" in md
    assert "[synthetic example, not model output]" in md                     # until a live recording replaces it
