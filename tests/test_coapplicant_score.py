# Anurag, 18 Dec 2026 (Week 15 S4b): a co-applicant's credit score meets the same rule as the primary applicant's, in all
# three products. Before, only the primary's score was tested: a co-applicant at 620 raised no flag.
import pytest
from golden.build import CAR_BASE, HL_BASE, LAP_BASE, merge
from precheck.engine import DEV, NE, OK, Q, run
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile

RULES = SnapshotRules()
RULE = {"home_loan": "DB-HL-007", "vehicle_loan": "DB-VL-005", "lap": "DB-LAP-005"}
BASES = {"home_loan": HL_BASE, "vehicle_loan": CAR_BASE, "lap": LAP_BASE}
CO = {"role": "co_applicant", "relationship": "spouse", "co_owner": True, "income_counted": False, "age": 40,
      "type": "salaried", "constitution": "individual", "existing_emis": 0, "card_outstanding": 0}

def check(product, co_score, primary_score=None, **co):
    base = BASES[product]
    people = [merge(base["applicants"][0], {"credit_score": primary_score}) if primary_score else base["applicants"][0],
              {k: v for k, v in (CO | co).items() if product != "vehicle_loan" or k != "co_owner"}
              | ({"credit_score": co_score} if co_score is not None else {})]
    f = LoanFile.model_validate({"file_id": "T1", **merge(base, {"applicants": people})})
    return run(f, RULES)

@pytest.mark.parametrize("product", list(RULE))
def test_a_co_applicant_good_score_passes_and_shows_the_primarys(product):
    r = check(product, 760)
    c = r.checks[RULE[product]]
    assert c["status"] == "pass" and c["observed"] == BASES[product]["applicants"][0]["credit_score"] and r.status == OK

@pytest.mark.parametrize("product", list(RULE))
def test_a_co_applicant_below_the_floor_fails_the_file(product):
    r = check(product, 620)
    c = r.checks[RULE[product]]
    assert (c["status"], c["observed"], r.status) == ("fail", 620, NE) and c["note"].startswith("co-applicant (spouse)")

@pytest.mark.parametrize("product,status", [("home_loan", DEV), ("vehicle_loan", DEV), ("lap", NE)])   # LAP: no deviation on score
def test_a_co_applicant_in_the_deviation_band(product, status):
    r = check(product, 690)
    assert r.status == status and r.checks[RULE[product]]["observed"] == 690

@pytest.mark.parametrize("product", list(RULE))
def test_a_missing_co_applicant_score_is_pending(product):
    r = check(product, None)
    assert r.status == Q and "applicants[1].credit_score" in [p["id"] for p in r.pending]
    assert r.checks[RULE[product]]["status"] == "pending"

def test_co_applicant_without_credit_history():
    assert check("lap", -1).checks["DB-LAP-005"]["status"] == "fail"                 # LAP: never for any applicant
    assert check("home_loan", -1).checks["DB-HL-007"]["status"] == "needs_judgement"  # as for a primary with no history

def test_the_worse_of_two_decides():
    r = check("home_loan", 690, primary_score=670)
    c = r.checks["DB-HL-007"]
    assert (c["observed"], c["status"], r.status) == (670, "fail", NE) and not c["note"].startswith("co-applicant")
    assert check("home_loan", 670, primary_score=690).checks["DB-HL-007"]["observed"] == 670

def test_a_rule_no_deviation_can_cover_is_shown_first():
    c = check("lap", -1, primary_score=690).checks["DB-LAP-005"]
    assert c["status"] == "fail" and c["observed"] == "no credit history (NTC)" and c["note"].startswith("co-applicant")

def test_a_bad_score_outranks_a_missing_one():
    r = check("home_loan", None, primary_score=650)
    assert r.checks["DB-HL-007"]["status"] == "fail" and r.status == NE
