# 3 Dec 2026, Anurag's decisions on banker file B03 (banker/README.md). These tests use golden files and synthetic
# variants only: banker files are never used for tuning.
# 1. A failure makes the file Not Eligible even with items missing (collecting documents cannot cure it); the missing
#    items stay listed and the next step says to collect them.
# 2. Self-employed maturity age stays 70 (no change, no test here: F-files already cover DB-HL-004).
# 3. ITR for 1 year: the officer first asks for the second year's; only if the customer cannot produce it is it a
#    deviation (DB-HL-030 v1.1; not in v1.0). A shortfall the customer can still cure is pending, never a failure.
import copy, datetime, json, pathlib
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G
from precheck.completeness import pending
from precheck.engine import run, NE, DEV, Q
from precheck.report import view, to_markdown
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile

ROOT = pathlib.Path(__file__).parent.parent
RULES = SnapshotRules()
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}

def f(gid, **applicant):
    d = copy.deepcopy(GOLD[gid]["file"])
    d["applicants"][0].update(applicant)
    return d

def md(d):
    r = run(LoanFile.model_validate(d), RULES)
    return r, to_markdown(view(r.dict(), RULES.in_force(d["product"], datetime.date.fromisoformat(d["as_on"]))))

# ---- decision 1
def test_a_failure_wins_over_missing_items_and_they_stay_listed():
    r, text = md(GOLD["F29"]["file"])
    assert r.status == NE and [p["id"] for p in r.pending] == ["doc:existing_loan_statements"]
    assert "Statements of existing loans" in text.split("## 1.")[1].split("## 2.")[0]
    assert text.split("**Next step:")[1].split("**")[0].rstrip().endswith("Also collect the items in section 1.")

def test_a_fix_that_leaves_another_failure_says_so():
    d = copy.deepcopy(GOLD["F03"]["file"])               # LTV 87.5% fails; FOIR far over as well
    d["applicants"][0]["existing_emis"] = 60000
    r, text = md(d)
    assert r.status == NE and {k for k, c in r.checks.items() if c["status"] == "fail"} == {"DB-HL-009", "DB-HL-011"}
    fix = [x for x in r.fixes if x["rule_id"] == "DB-HL-009"][0]
    assert fix["rechecked"] == NE and fix["still_failing"] == ["DB-HL-011"]
    # Week 9 S1 (ADR-006): the per-rule fix still says FOIR remains, but a smaller loan clears BOTH failures, so the
    # report now leads with the re-checked options and no longer claims "no single change makes this file eligible"
    nxt = text.split("**Next step:")[1].split("**")[0]
    assert "No single change" not in nxt and "options in section 4" in nxt
    assert r.options and all(o["deviations"] == [] or o["result"].startswith("Eligible") for o in r.options)
    assert r.options[0]["changes"][0]["change"] == "loan.amount" and r.options[0]["changes"][0]["to"] < fix["to"]
    # with no option found, the per-rule wording from 3 Dec is still what the officer reads
    v = view({**r.dict(), "options": []}, RULES.in_force("home_loan", datetime.date.fromisoformat(d["as_on"])))
    assert "No single change re-checked here makes this file eligible" in v["next"]
    assert "clears the LTV failure, but FOIR still fails" in v["next"]

def test_a_fix_that_works_is_reported_as_before():
    r, _ = md(GOLD["F03"]["file"])
    assert [(x["rule_id"], x["rechecked"]) for x in r.fixes] == [("DB-HL-009", "Eligible")]
    assert "still_failing" not in r.fixes[0]

# ---- decision 3
def test_one_year_of_itr_unasked_is_a_question_not_a_failure():
    r = run(LoanFile.model_validate(GOLD["F31"]["file"]), RULES)
    assert r.status == Q and r.checks["DB-HL-005"]["status"] == "pending"
    q = [p for p in r.pending if p["id"] == "applicants[0].second_itr_obtainable"]
    assert len(q) == 1 and q[0]["rule_id"] == "DB-HL-005" and q[0]["kind"] == "field"

def test_customer_will_produce_it_keeps_the_itr_pending():
    r = run(LoanFile.model_validate(f("F31", second_itr_obtainable=True)), RULES)
    assert r.status == Q and r.checks["DB-HL-005"]["status"] == "pending"
    assert [p["id"] for p in r.pending] == ["doc:itr_2y"]
    assert r.checks["DB-HL-005"]["note"] == "second year's ITR to be collected"

def test_customer_cannot_produce_it_deviation_in_v11_failure_in_v10():
    d = f("F31", second_itr_obtainable=False)
    jan = run(LoanFile.model_validate(d), RULES, as_on=datetime.date(2027, 1, 15))
    assert (jan.status, jan.checks["DB-HL-005"]["status"], jan.deviations) == (DEV, "deviation", ["DB-HL-005"])
    assert jan.pending == []                              # no 2-year ITR to chase any more
    dec = run(LoanFile.model_validate(d), RULES, as_on=datetime.date(2026, 12, 15))
    assert (dec.status, dec.checks["DB-HL-005"]["status"]) == (NE, "fail")

def test_two_years_short_or_income_short_is_never_a_deviation():
    for over in ({"itr_years": 0, "second_itr_obtainable": False},
                 {"second_itr_obtainable": False, "annual_income_itr": 300000}):
        r = run(LoanFile.model_validate(f("F31", **over)), RULES)
        assert r.status == NE and r.checks["DB-HL-005"]["status"] == "fail", over

def test_the_question_is_only_for_exactly_one_year_of_itr():
    for years in (0, 2):
        ids = [p.id for p in pending(LoanFile.model_validate(f("F31", itr_years=years)))]
        assert "applicants[0].second_itr_obtainable" not in ids, years

def test_the_workflow_asks_the_officer_and_resumes():
    app = G.build(RULES, InMemorySaver())
    t = G.new_thread("F31")
    G.start(app, G.intake(GOLD["F31"]["file"]), t)
    q = G.paused(app, t)
    assert [(x["id"], x["type"], x["rule_id"]) for x in q["questions"]] == [
        ("applicants[0].second_itr_obtainable", "yes/no", "DB-HL-005")]
    out = G.resume(app, t, {"applicants[0].second_itr_obtainable": False})
    assert out["report"]["status"] == DEV and out["report"]["deviations"] == ["DB-HL-005"]

def test_the_officer_reads_words_for_the_itr_deviation():
    _, text = md(f("F31", second_itr_obtainable=False))
    assert "ITR for 1 year less than required, if the customer cannot produce it" in text
    assert "itr_years_short" not in text

def test_itr_and_vintage_are_words_not_keys():          # Claude, 3 Dec, preparing the F30 review
    _, text = md(f("F31", second_itr_obtainable=False))
    assert "5 years in business and ITR for 1 year" in text
    assert "at least 3 years in business and ITR for 2 years" in text
    assert "vintage" not in text and "itr 1" not in text

# ---- 4 Dec 2026, Anurag's decision 3 on banker file B04 (decisions 1 and 2: no change - car score stays 700 with
# deviations for 680-699; items missing -> Query). A Query file says what remains once the items are in.
def test_a_query_file_says_which_deviation_remains():
    r, text = md(GOLD["F32"]["file"])
    assert r.status == Q and r.deviations == ["DB-VL-005"]
    box = text.split("## Status:")[1].split("## 1.")[0]
    assert ("Once they are in, the file still needs a deviation approval for credit score from the Regional Credit "
            "Head (section 3).") in box

def test_a_query_file_without_deviations_says_nothing_more():
    _, text = md(GOLD["F13"]["file"])
    assert "Once they are in" not in text
