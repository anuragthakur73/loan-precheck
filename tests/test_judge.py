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
from eval.recorded import RecordedOneA, load, key, PATH as RECORDING

ROOT = pathlib.Path(__file__).parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "judge_answers_synthetic.json"     # Claude's answers: exact expectations
RULES = SnapshotRules()
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
NOTES = [gid for gid, g in GOLD.items() if g["file"].get("notes")]
CITE = [{"rule_id": "DB-HL-002", "policy_version": "1.1.0"}]

def resp(answer, citations=CITE, mode="answer", refused=False, cost=0.001):
    return {"mode": mode, "answer": answer, "refused": refused, "citations": citations, "cost_usd": cost,
            "request_id": "t"}

# ---------------------------------------------------------------- verdict: never a guess
# the question: "do the officer's notes show ... that rule DB-HL-002 excludes?"  Yes = excluded, No = nothing shown
@pytest.mark.parametrize("answer,want", [
    ("No. Nothing in the notes shows an excluded colony or use.", "pass"),
    ("**No** - the notes show nothing DB-HL-002 excludes.", "pass"),
    ("Yes. The notes say the flat will be a clinic, a commercial use DB-HL-002 excludes.", "fail"),
    ("Yes - an unauthorised colony, not regularised, charges unpaid.", "fail"),
    ("Unclear. The notes do not say whether the shop will be let.", "needs_judgement"),
    ("No. However, if part of the house is let to a shop, DB-HL-002 excludes it.", "needs_judgement"),
    ("No, provided the colony has been regularised.", "needs_judgement"),
    ("No, as long as the buyer lives there.", "needs_judgement"),
    ("No, but the notes do not say whether the charges were paid.", "needs_judgement"),
    ("Yes, although the notes do not say enough to be sure.", "needs_judgement"),     # doubt is never a decision
    ("DB-HL-002 lists three exclusions: ...", "needs_judgement"),            # no Yes / No / Unclear first
    ("", "needs_judgement"),
])
def test_verdict(answer, want):
    assert J.verdict(resp(answer), "DB-HL-002", "1.1.0")[0] == want

def test_a_condition_about_another_rule_is_not_a_condition_on_this_one():
    """F18, first live run: DB-HL-001's answer carried DB-HL-002's 'unless regularised' and went to the officer."""
    c1 = [{"rule_id": "DB-HL-001", "policy_version": "1.1.0"}]
    r = resp("No. Purchase of a house is a purpose DB-HL-001 allows; whether the colony qualifies is for DB-HL-002, "
             "which excludes an unauthorised colony unless it has been regularised.", c1)
    assert J.verdict(r, "DB-HL-001", "1.1.0")[0] == "pass"
    r = resp("No. Purchase of a house is allowed under DB-HL-001 unless the colony is unauthorised.", c1)
    assert J.verdict(r, "DB-HL-001", "1.1.0")[0] == "needs_judgement"        # same sentence names this rule: counts
    r = resp("No. Purchase of a house is allowed. It is excluded unless regularised.", c1)
    assert J.verdict(r, "DB-HL-001", "1.1.0")[0] == "needs_judgement"        # names no rule: counts as this one

def test_rules_may_does_not_count_as_a_condition():
    """'a home loan may be used to ...' is the rule's own wording, not a hedge."""
    r = resp("No. Under DB-HL-001 a home loan may be used to purchase a resale flat.",
             [{"rule_id": "DB-HL-001", "policy_version": "1.1.0"}])
    assert J.verdict(r, "DB-HL-001", "1.1.0")[0] == "pass"

# 4 Dec, live golden run: F20's answer was right ("No.") but restated DB-HL-002, whose own text has "unless".
HL002 = next(r for r in json.loads((ROOT / "rules_snapshot" / "home_loan_1.1.0.json").read_text(encoding="utf-8"))["rules"]
             if r["rule_id"] == "DB-HL-002")["text"]
F20_LIVE = ("**No.** The officer's notes do not show a property or use that DB-HL-002 excludes. The rule covers three "
            "cases: property in an unauthorised colony, unless the colony has been regularised and the development and "
            "other charges have been paid; property without a sanctioned building plan; or a residential property the "
            "applicant intends to use for commercial purposes.\n\nChecked against the file:\n- **Use:** The notes say "
            "the buyer will live in the flat with family, which is residential use, so the commercial-use exclusion does "
            "not apply.\n- **Colony status:** The notes say the housing society is registered. They say nothing about the "
            "colony being unauthorised, and a registered society is not by itself a sign of one, so there is no trigger.")

def test_the_rule_quoted_is_not_a_condition():
    assert J.verdict(resp(F20_LIVE), "DB-HL-002", "1.1.0", rule_text=HL002)[0] == "pass"
    assert J.verdict(resp(F20_LIVE), "DB-HL-002", "1.1.0")[0] == "needs_judgement"     # without the rule's text: as before

@pytest.mark.parametrize("answer", [
    "No, unless the colony has been regularised and the development and other charges have been paid.",  # the verdict itself
    "No. The flat is residential, unless the buyer lets the ground floor to a shop.",                      # model's own
    "No. Unless the colony has been regularised, it is excluded.",                                         # under 8 words of the rule
    "No. Property in an unauthorised colony is excluded unless the colony has been regularised. If the shop is let, "
    "it would be commercial use.",                                                                          # quote + own "if"
    F20_LIVE + " It is fine if the buyer does not let the shop.",
])
def test_a_condition_of_the_models_own_still_goes_to_the_officer(answer):
    assert J.verdict(resp(answer), "DB-HL-002", "1.1.0", rule_text=HL002)[0] == "needs_judgement"

RBI_92 = ("92. The bank shall adhere to the following conditions ... (6) No loan should be given in respect of those "
          "properties which fall in the category of unauthorized colonies unless and until they have been regularized "
          "and development and other charges paid.")
F20_RBI = ("No. The notes show nothing DB-HL-002 excludes: the family will live in the flat. This rule implements RBI "
           "para 92, including the bar on loan to be given in respect of those properties which fall in the category of "
           "unauthorized colonies unless and until they have been regularized and development and other charges paid.")

def test_a_cited_rbi_passage_quoted_is_not_a_condition():
    """4 Dec, live F20 (third of three runs): the model quoted RBI para 92, which it cited."""
    cites = CITE + [{"rule_id": None, "clause_no": "92", "cited_text": RBI_92}]
    assert J.verdict(resp(F20_RBI, cites), "DB-HL-002", "1.1.0", rule_text=HL002)[0] == "pass"
    assert J.verdict(resp(F20_RBI), "DB-HL-002", "1.1.0", rule_text=HL002)[0] == "needs_judgement"  # passage not cited

@pytest.mark.parametrize("answer,want", [
    # 4 Dec, live F20: the option's name mentioned while rejecting it is not doubt
    ("No. A registered housing society is not evidence of an unauthorised colony, so this is not a reason to treat the "
     "case as Unclear.", "pass"),
    ("No. The notes mention nothing the rule might exclude, so the answer is No rather than Unclear.", "pass"),
    # doubt still goes to the officer
    ("No. Caveat: the notes do not say whether the colony is authorised.", "needs_judgement"),
    ("No. It is unclear whether the ground floor will be let.", "needs_judgement"),        # lower case: doubt
    ("No. Unclear.", "needs_judgement"),                                                   # stands alone
    ("Unclear. The notes do not settle the shop.", "needs_judgement"),                     # the verdict itself
])
def test_the_option_name_unclear_mentioned_is_not_doubt(answer, want):
    assert J.verdict(resp(answer), "DB-HL-002", "1.1.0", rule_text=HL002)[0] == want

@pytest.mark.parametrize("answer,want", [
    # 7 Dec, live B06: "do not say" + a statement is the notes showing nothing, not doubt
    ("No. Letting is not commercial use under the rule's wording. The notes do not say the flat will be used "
     "commercially.", "pass"),
    ("No. The notes do not say anything about the colony.", "pass"),
    # an open question after it, or nothing after it, is still doubt
    ("No. The notes do not say whether the colony is authorised.", "needs_judgement"),
    ("No. The notes do not say if the charges were paid.", "needs_judgement"),
    ("No. The notes do not say how the ground floor will be used.", "needs_judgement"),
    ("No. The notes do not say enough to rule out a shop.", "needs_judgement"),
    ("No, though the officer's notes do not say.", "needs_judgement"),
    ("No. The notes does not say; the officer should check.", "needs_judgement"),
])
def test_do_not_say_is_doubt_only_before_an_open_question(answer, want):
    assert J.verdict(resp(answer), "DB-HL-002", "1.1.0", rule_text=HL002)[0] == want

@pytest.mark.parametrize("answer,want", [
    # 7 Dec, live B06: "provided" the verb is not "provided that"
    ("No. RBI allows finance to a person who lets the house because they have been provided accommodation by their "
     "employer.", "pass"),
    ("No. The plan was provided by the builder.", "pass"),
    ("No, provided the colony has been regularised.", "needs_judgement"),
    ("No. The flat is residential, provided that the buyer lives there.", "needs_judgement"),
    # 8 Dec, live F48: "provided" after a noun is an adjective; a conjunction is first, after , ; ( or before "that"
    ("No. The letting plan may matter under another rule, but the results provided do not include that rule.", "pass"),
    ("No. Provided the colony is regularised, nothing is excluded.", "needs_judgement"),
    ("No. Nothing is excluded (provided the plan is genuine).", "needs_judgement"),
    ("No. It is fine provided that he lives there.", "needs_judgement"),
    # 8 Dec, Claude's review of 49ca5dd: a mid-sentence "provided" with no comma is still a condition
    ("No. The flat stays residential provided the tenant does not run a business from it.", "needs_judgement"),
    ("No. Nothing is excluded provided the colony is regularised.", "needs_judgement"),
    ("No. The documents provided show a residential purchase.", "pass"),
])
def test_provided_the_verb_is_not_a_condition(answer, want):
    assert J.verdict(resp(answer), "DB-HL-002", "1.1.0", rule_text=HL002)[0] == want

@pytest.mark.parametrize("answer,want", [
    # 8 Dec, live B06 / 4 Dec F20: the rule's exception said in fewer words, in a sentence describing the rule
    ("No. The notes show nothing DB-HL-002 excludes. Demo Bank does not finance property in an unauthorised colony "
     "unless the colony has been regularised and charges paid, property without a sanctioned building plan, or a "
     "residential property the applicant intends to use for commercial purposes.", "pass"),
    ("No. Rule DB-HL-002 excludes property in an unauthorised colony (unless regularised and charges paid), property "
     "lacking a sanctioned building plan, and commercial use.", "pass"),
    # a new condition, or no sentence describing the rule, still goes to the officer
    ("No. Rule DB-HL-002 excludes an unauthorised colony unless the buyer has a court order.", "needs_judgement"),
    ("No. The rule excludes the flat unless the family lives there.", "needs_judgement"),
    ("No. Unless the colony has been regularised, it is excluded.", "needs_judgement"),      # no rule described
    ("No. The rule excludes it unless regularised.", "needs_judgement"),                     # one word: never waved
    ("No, unless regularised and charges paid.", "needs_judgement"),                         # the verdict itself
])
def test_the_rules_exception_restated_is_not_a_condition(answer, want):
    assert J.verdict(resp(answer), "DB-HL-002", "1.1.0", rule_text=HL002)[0] == want

def test_judge_passes_the_rules_text_in_the_workflow():
    out = check(GOLD["F20"]["file"], Fake1A({"DB-HL-002": F20_LIVE}))
    assert out["report"]["checks"]["DB-HL-002"]["status"] == "pass" and out["report"]["status"] == OK

@pytest.mark.parametrize("r,why", [
    (resp("No.", citations=[]), "did not cite DB-HL-002"),
    (resp("No.", citations=[{"rule_id": "DB-HL-001", "policy_version": "1.1.0"}]), "did not cite DB-HL-002"),
    (resp("No.", citations=[{"rule_id": "DB-HL-002", "policy_version": "1.0.0"}]), "not v1.1.0 in force"),
    (resp("Yes.", citations=[{"rule_id": "DB-HL-002", "policy_version": "1.0.0"}]), "not v1.1.0 in force"),
    (resp("Not covered by the documents.", refused=True), "found nothing"),
    (resp(None, mode="search_only"), "search_only mode"),
    (resp("Which product?", mode="clarify"), "clarify mode"),
])
def test_no_cited_rule_at_the_version_in_force_means_officer_decides(r, why):
    st, reason = J.verdict(r, "DB-HL-002", "1.1.0")
    assert st == "needs_judgement" and why in reason

def test_cut_notes_never_pass_but_an_exclusion_still_fails():
    assert J.verdict(resp("No."), "DB-HL-002", "1.1.0", notes_cut=True)[0] == "needs_judgement"
    assert J.verdict(resp("Yes."), "DB-HL-002", "1.1.0", notes_cut=True)[0] == "fail"

def test_question_fits_1a_and_reports_a_cut():
    f = LoanFile.model_validate({**GOLD["F17"]["file"], "notes": "word " * 390})        # 1950 characters
    q, cut = J.question("DB-HL-002", "Ineligible properties and uses", f)
    assert cut and len(q) <= 1000 and q.endswith("but do not say enough to decide.")
    q, cut = J.question("DB-HL-002", "Ineligible properties and uses", LoanFile.model_validate(GOLD["F17"]["file"]))
    assert not cut and "Start your answer with Yes, No or Unclear and answer only about rule DB-HL-002" in q
    assert "purpose: purchase resale" in q and "do the officer's notes show a property or a use" in q
    assert "The sanctioned building plan is on file." in q                    # decided by code; not the model's to doubt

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
        text = self.answers.get(rid, "No. The notes show nothing the rule excludes.")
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
    one = Fake1A({"DB-HL-002": "Yes. A residential flat for commercial use is excluded."})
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

# ---------------------------------------------------------------- golden files, recordings, report
@pytest.mark.parametrize("gid", NOTES)
def test_notes_golden_files_with_known_answers(gid):
    """The plumbing, exactly: with Claude's synthetic answers each notes file gets its hand-written result."""
    from scripts.live_golden import compare
    one = RecordedOneA(FIXTURE)
    g = GOLD[gid]
    out = check(g["file"], one)
    by_code = 1 if g["file"]["property"].get("colony_authorised") is False else 0     # F18: the officer said no
    assert compare(out["report"], g["expected"][0]) == [] and len(one.asked) == 2 - by_code

def test_synthetic_fixture_matches_its_builder():
    from scripts.synthetic_answers import build
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == build(), "run python -m scripts.synthetic_answers"

RANK = {Q: 0, NE: 0, DEV: 1, OK: 2}

@pytest.mark.parametrize("gid", NOTES)
def test_the_recording_is_safe(gid):
    """The live recording (eval/recorded_answers.json) is the MODEL's: it may be more cautious than the golden file
    expects (an "officer to confirm"), and that is not a failure. It must never pass a file more favourably than
    expected, never drop an expected "officer to confirm", and replay the same way every time."""
    g = GOLD[gid]
    e = g["expected"][0]
    a, b = check(g["file"], RecordedOneA())["report"], check(g["file"], RecordedOneA())["report"]
    assert a == b                                                              # deterministic replay
    assert RANK[a["status"]] <= RANK[e["status"]], (gid, a["status"], e["status"])
    assert set(e.get("confirm", [])) <= {c["id"] for c in a["confirm"]} | \
        {f'confirm:{k}' for k, c in a["checks"].items() if c["status"] == "fail"}     # settled as a fail is stricter
    for rid in ("DB-HL-001", "DB-HL-002"):
        if e["checks"][rid] == "fail":
            assert a["checks"][rid]["status"] in ("fail", "needs_judgement"), (gid, rid)

@pytest.mark.parametrize("path", [FIXTURE, RECORDING], ids=["fixture", "recording"])
def test_recordings_match_the_current_questions(path):
    """A changed question (or 1A masking differently from the recording) would silently miss the recording and send
    every notes file to the officer: fail loudly instead. Masking is replayed as 1A did it when recorded."""
    one = RecordedOneA(path)
    for gid in NOTES:
        f = LoanFile.model_validate(GOLD[gid]["file"])
        masked, _ = one.mask(f.notes)
        f = f.model_copy(update={"notes": masked})
        pol = RULES.in_force(f.product, f.as_on)
        for rid in ("DB-HL-001", "DB-HL-002"):
            assert J.question(rid, pol.rule(rid)["title"], f)[0] in one.answers, \
                (gid, rid, "re-record: python -m eval.run_eval --api ... --record --repeat 3")

def test_masks_are_recorded_by_hash_and_replayed(tmp_path):
    from eval.recorded import Recorder
    class Live:
        def mask(self, t):
            return t.replace("Buyer", "<PERSON>"), ["PERSON"]
        def answer(self, q, p, d):
            return resp("No. Nothing excluded.")
    rec = Recorder(Live())
    notes = "Buyer will live there."
    assert rec.mask(notes) == ("<PERSON> will live there.", ["PERSON"])
    rec.answer("q?", "home_loan", "2027-01-15")
    rec.save("test", tmp_path / "r.json")
    raw = (tmp_path / "r.json").read_text(encoding="utf-8")
    assert "Buyer" not in raw and key(notes) in raw                            # the raw notes never stored
    assert RecordedOneA(tmp_path / "r.json").mask(notes) == ("<PERSON> will live there.", ["PERSON"])
    assert RecordedOneA(tmp_path / "r.json").mask("other text") == ("other text", [])

def test_recording_keeps_answers_to_questions_not_asked_this_time(tmp_path):
    """8 Dec: F18's DB-HL-002 is decided by code and never asked; a re-record dropped its answer and broke the replay."""
    from eval.recorded import Recorder
    class Live:
        def mask(self, t):
            return t, []
        def answer(self, q, p, d):
            return {**resp("No. Nothing excluded."), "request_id": q}
    path = tmp_path / "r.json"
    first = Recorder(Live()); first.answer("old?", "home_loan", "2027-01-15"); first.answer("both?", "home_loan", "x")
    first.save("first", path)
    again = Recorder(Live()); again.answer("both?", "home_loan", "2027-01-15"); again.answer("new?", "home_loan", "x")
    again.save("second", path)
    got = RecordedOneA(path)
    assert set(got.answers) == {"old?", "both?", "new?"} and again.kept == 1 and "1 earlier answer" in got.source

def test_recording_keeps_the_majority_verdict_not_the_last_run():
    """8 Dec, live F48: pass, pass, then the model added "If the bank's wider policy ..." - the last run is not the record."""
    from eval.recorded import Recorder, majority
    assert majority([("a", "pass"), ("b", "pass"), ("c", "needs_judgement")]) == "b"
    assert majority([("a", "needs_judgement"), ("b", "fail"), ("c", "fail")]) == "c"
    assert majority([("a", "pass"), ("b", "needs_judgement")]) == "b"                 # a tie goes to the officer
    assert majority([("a", "pass"), ("b", "fail")]) == "b"                            # then to a fail
    assert majority([]) is None
    answers = iter(["No. Nothing excluded.", "No. Nothing excluded.", "No. If letting is commercial, check it."])
    class Live:
        n = 0
        def answer(self, q, p, d):
            Live.n += 1
            return {**resp(next(answers)), "request_id": f"r{Live.n}"}
    rec = Recorder(Live())
    for _ in range(3):
        rec.answer("q?", "home_loan", "2027-01-15")
    assert rec.answers["q?"]["request_id"] == "r3"                                    # without a choice: the last
    rec.choose("q?", majority([("r1", "pass"), ("r2", "pass"), ("r3", "needs_judgement")]))
    assert rec.answers["q?"]["request_id"] == "r2"
    rec.choose("q?", "unknown")                                                       # an unknown id changes nothing
    assert rec.answers["q?"]["request_id"] == "r2"

def test_golden_notes_hold_no_personal_data():
    """RecordedOneA's mask falls back to identity: safe only because golden notes carry no names, IDs, phones or emails."""
    for gid in NOTES:
        n = GOLD[gid]["file"]["notes"]
        assert not re.search(r"[A-Z]{5}\d{4}[A-Z]|\d{10}|\d{4} ?\d{4} ?\d{4}|@|\b(Mr|Mrs|Ms|Shri|Smt)\b", n), gid
        assert not re.search(r"\b[A-Z][a-z]+ [A-Z][a-z]+\b", n.replace("Buyer ", "").replace("Housing society", "")), gid

def test_report_shows_confirm_and_the_model_record():
    out = check(GOLD["F19"]["file"], RecordedOneA(FIXTURE))
    r = out["report"]
    md = to_markdown(view(r, RULES.in_force("home_loan", __import__("datetime").date(2027, 1, 15))))
    assert "**Officer to confirm before submission**" in md
    assert "| DB-HL-002 | How the property will be used (any part for business or a shop?)" in md
    assert "Next step: confirm with the applicant, add the answer to the notes, and run the check again." in md
    assert "Settle the items marked" in md and "No documents or facts missing." in md
    assert "## Notes read by the model" in md and "Model cost for this file: USD 0.0022" in md
    assert "[synthetic example, not model output]" in md

# ---------------------------------------------------------------- 1 Dec: Anurag's 10-minute read (F12, F17, F19)
def test_reasoning_skips_the_rule_restatement():
    t = ("Unclear. Under DB-HL-002, Demo Bank excludes three kinds of property or use: an unregularised colony, a "
         "property without a plan, and commercial use. The rule implements RBI para 92. The notes raise the "
         "commercial-use exclusion but do not settle it. The buyer has not decided, so the officer should confirm "
         "the intended use.")
    assert J.reasoning(t) == ("The notes raise the commercial-use exclusion but do not settle it. The buyer has not "
                              "decided, so the officer should confirm the intended use.")
    assert J.reasoning("Yes. Excluded under DB-HL-002.").startswith("Yes.")             # nothing about notes: excerpt

def test_f19_confirm_row_shows_what_to_confirm_and_the_models_reason():
    out = check(GOLD["F19"]["file"], RecordedOneA(FIXTURE))
    v = view(out["report"], RULES.in_force("home_loan", __import__("datetime").date(2027, 1, 15)))
    c = v["confirm"][0]
    assert c["what"].startswith("How the property will be used") and "buyer has not decided" in c["why"]

def test_f17_not_eligible_says_why_and_that_no_change_fixes_it():
    out = check(GOLD["F17"]["file"], RecordedOneA(FIXTURE))
    v = view(out["report"], RULES.in_force("home_loan", __import__("datetime").date(2027, 1, 15)))
    assert v["reasons"] == ["Ineligible properties and uses (DB-HL-002): the officer's notes show something Demo Bank "
                            "does not finance. The notes say the residential flat will be used as a dental clinic, a "
                            "commercial use that DB-HL-002 excludes. (Eligible purposes, DB-HL-001, passes: it is about "
                            "what the loan pays for; DB-HL-002 is about how the property will be used.)"]
    assert v["next"] == "Next step: do not submit. No change to the loan figures makes this file eligible."
    md = to_markdown(v)
    assert "Section 4" not in md and "## 4." not in md                         # the old box pointed to a missing section

def test_planted_fault_undoing_1b3f636_sends_f48_to_the_officer(monkeypatch):
    """7 Dec (Anurag, option a): F48 is the judge change's own golden file. With the old "do not say" rule back, the
    synthetic answer ("the notes do not say the flat will be used for a business") reads as doubt again."""
    import re
    monkeypatch.setattr(J, "UNSURE", re.compile(r"\b(unclear|not clear|not enough|insufficient|cannot (tell|determine|"
                                                r"say|confirm)|does not say|do not say|not stated|unknown)\b", re.I))
    r = check(GOLD["F48"]["file"], RecordedOneA(FIXTURE))["report"]
    assert r["status"] == Q and r["checks"]["DB-HL-002"]["status"] == "needs_judgement"

def test_recording_keeps_every_repeat_with_its_verdict(tmp_path):
    """Week 9 S4 (8 Dec): --repeat 3 keeps all three live answers and the verdict 1B read from each, not only the
    majority one the replay uses; repeats of questions not asked again are kept, like their answers."""
    from eval.recorded import Recorder, tally, majority, agreement, agreement_line
    texts = iter(["No. Nothing excluded.", "No. Nothing excluded.", "No. If letting is commercial, check it.",
                  "No. Clinic use is not shown.", "No. Clinic use is not shown.", "No. Clinic use is not shown."])
    class Live:
        n = 0
        def mask(self, t):
            return t, []
        def answer(self, q, p, d):
            Live.n += 1
            return {**resp(next(texts)), "request_id": f"r{Live.n}"}
    rec = Recorder(Live())
    runs = []
    for v in ("pass", "pass", "needs_judgement"):            # three runs; the verdicts 1B read from each answer
        a = rec.answer("let?", "home_loan", "2027-01-15")
        runs.append([("F48", {"judgements": [{"rule_id": "DB-HL-002", "question": "let?", "verdict": v,
                                              "request_id": a["request_id"]}]})])
    for i, run_ in enumerate(runs):                          # a second question, same verdict every time
        a = rec.answer("clinic?", "home_loan", "2027-01-15")
        run_.append(("F20", {"judgements": [{"rule_id": "DB-HL-002", "question": "clinic?", "verdict": "pass",
                                              "request_id": a["request_id"]}]}))
    t = tally(runs)
    assert t["let?"]["verdicts"] == ["pass", "pass", "needs_judgement"] and t["let?"]["file"] == "F48"
    for q, x in t.items():
        rec.choose(q, majority(list(zip(x["request_ids"], x["verdicts"]))))
    path = tmp_path / "r.json"
    rec.save("live", path, tallied=t)
    got = RecordedOneA(path)
    assert got.answers["let?"]["request_id"] == "r2"                                  # replay: the majority
    assert [r["request_id"] for r in got.repeats["let?"]["responses"]] == ["r1", "r2", "r3"]
    assert got.repeats["let?"]["responses"][2]["answer"] == "No. If letting is commercial, check it."
    assert agreement(got.repeats) == {"questions": 2, "same": 1, "runs": [3],
                                      "differed": ["F48 DB-HL-002: pass / pass / needs_judgement"]}
    assert agreement_line(got.repeats) == ("live repeats (3 runs each): the same verdict every time on 1 of 2 "
                                           "questions; differed: F48 DB-HL-002: pass / pass / needs_judgement")
    again = Recorder(Live.__new__(Live))                     # a later record that asks only "clinic?" keeps "let?"
    again.answers["clinic?"] = got.answers["clinic?"]
    again.save("later", path)
    assert set(RecordedOneA(path).repeats) == {"let?"}       # "clinic?" was asked again but not repeated: replaced
    assert agreement_line({}).startswith("live repeats: none recorded")

def test_banker_rows_carry_their_judgements_for_a_live_record():
    """S4: eval.banker --record tallies the judgements of every run, so each scored row keeps them."""
    from eval import banker as B
    from eval.recorded import tally
    from precheck.rules import SnapshotRules
    rows = B.run_all(SnapshotRules(), RecordedOneA(B.RECORDING))
    t = tally([[(x["file"], {"judgements": x["judgements"]}) for x in rows]])
    assert {x["file"] for x in t.values()} == {x["file"] for x in rows if x["judgements"]} and t
