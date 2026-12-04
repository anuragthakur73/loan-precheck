# Week 8 S5: car golden files to 11, DB-VL-003's age basis ("counting the age of the oldest earning co-applicant whose
# income is used"), the maintenance package on the invoice, and the honest "no fix" next step.
import copy, datetime, json, pathlib
import pytest
from precheck.engine import run, NE, OK, DEV, Q, car_checks
from precheck.report import view, to_markdown
from precheck.rules import SnapshotRules, Policy
from precheck.schema import LoanFile

ROOT = pathlib.Path(__file__).parent.parent
RULES = SnapshotRules()
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
CAR = [gid for gid, g in GOLD.items() if g["file"]["product"] == "vehicle_loan"]

def f27(**spouse):
    d = copy.deepcopy(GOLD["F27"]["file"])
    d["applicants"][1].update(spouse)
    return d

def chk(d, rid="DB-VL-003"):
    return run(LoanFile.model_validate(d), RULES).checks[rid]

def test_ten_or_more_car_files():
    assert len(CAR) == 13 and {"F21", "F22", "F23", "F24", "F25", "F26", "F27"} <= set(CAR)

def test_f27_spouse_is_family_so_the_youngest_counts():          # 4 Dec (B08): was the oldest earner
    r = run(LoanFile.model_validate(GOLD["F27"]["file"]), RULES)
    c = r.checks["DB-VL-003"]
    assert (r.status, c["status"], c["observed"], c["limit"], c["note"]) == (OK, "pass", 50.0, 65, "")

def test_f33_a_brother_is_not_a_listed_relative_so_his_age_counts():
    r = run(LoanFile.model_validate(GOLD["F33"]["file"]), RULES)
    c = r.checks["DB-VL-003"]
    assert (r.status, c["status"], c["observed"], c["limit"]) == (NE, "fail", 66.0, 65)
    assert c["note"] == "age of the earning co-applicant (sibling, 61), not the applicant (45)"
    assert r.fixes == [{"rule_id": "DB-VL-003", "change": "loan.tenure_months", "to": 48,
                        "text": "Tenure of 48 months or less", "rechecked": OK}]

def test_a_co_applicant_whose_income_is_not_used_does_not_count():
    d = f27(income_counted=False)
    c = chk(d)
    assert c["status"] == "pass" and c["observed"] == 50.0 and c["note"] == ""

def test_older_self_employed_co_applicant_gets_the_70_limit():
    d = f27(relationship="sibling", type="self_employed_professional", net_monthly_income=None, annual_income_itr=600000,
            total_experience_years=None, current_employer_months=None, business_vintage_years=10, itr_years=3)
    c = chk(d)
    assert (c["status"], c["limit"], c["observed"]) == ("pass", 70, 66.0)

def test_missing_age_of_an_earning_co_applicant_is_pending_not_passed():
    assert chk(f27(age=None))["status"] == "pending"

def test_no_tenure_fix_below_the_minimum_tenure():
    c = chk(f27(relationship="sibling", age=65))                # 65 + 5 = 70; (65 - 65) x 12 = 0 months: no fix
    assert c["status"] == "fail" and c["fix"] is None
    assert chk(f27(relationship="sibling", age=64))["fix"]["to"] == 12   # one year left: 12 months, the minimum

def test_the_age_basis_comes_from_the_rule_not_the_code():
    """Remove params.age_basis from DB-VL-003 and the check falls back to the applicant alone."""
    f = LoanFile.model_validate(GOLD["F33"]["file"])
    pol = RULES.in_force("vehicle_loan", f.as_on)
    r3 = copy.deepcopy(pol.rules["DB-VL-003"])
    del r3["params"]["age_basis"]
    p2 = Policy(pol.product, pol.version, pol.status, pol.effective_from, pol.effective_to, {**pol.rules, "DB-VL-003": r3})
    c = car_checks(f, p2)["DB-VL-003"]
    assert c.status == "pass" and c.observed == 50.0

def test_f22_spouse_income_makes_the_minimum():
    r = run(LoanFile.model_validate(GOLD["F22"]["file"]), RULES)
    assert r.status == OK and r.checks["DB-VL-004"]["observed"] == 480000
    d = copy.deepcopy(GOLD["F22"]["file"])
    d["applicants"][1]["income_counted"] = False                # applicant alone: Rs 2.64 lakh, 12% below Rs 3 lakh
    r2 = run(LoanFile.model_validate(d), RULES)
    c = r2.checks["DB-VL-004"]
    assert (c["status"], c["observed"], c["excess"]) == ("fail", 264000, 12.0)    # beyond the 10% deviation
    assert r2.status == NE

def test_f23_score_685_is_a_deviation_for_the_regional_credit_head():
    r = run(LoanFile.model_validate(GOLD["F23"]["file"]), RULES)
    assert (r.status, r.deviations, r.approver) == (DEV, ["DB-VL-005"], "regional_credit_head")

def test_f25_items_not_financed_are_named_and_the_loan_passes_at_exactly_90_percent():
    c = chk(GOLD["F25"]["file"], "DB-VL-007")
    assert (c["status"], c["observed"], c["limit"]) == ("pass", 1080000, 1080000)
    assert "maintenance package" in c["note"] and "accessories" in c["note"] and "TCS" in c["note"]
    v = view(run(LoanFile.model_validate(GOLD["F25"]["file"]), RULES).dict(),
             RULES.in_force("vehicle_loan", datetime.date(2027, 1, 15)))
    note = {x["rule_id"]: x for x in v["checks"]}["DB-VL-007"]["note"]
    assert "maintenance package" in note and "extended warranty" in note          # words, not field names
    assert "{" not in note and "Rs " in note.split("not financed:")[1]            # amounts in rupees, no code dict (B02, 3 Dec)

def test_f26_electric_84_months_is_within_the_maximum():
    r = run(LoanFile.model_validate(GOLD["F26"]["file"]), RULES)
    assert r.status == OK and r.checks["DB-VL-009"]["observed"] == 84

def test_f24_income_multiple_cannot_fail_alone_foir_fails_first():
    """Finding (S5): at 9.5% over 84 months a loan of 48 x NMI has an EMI of ~78% of NMI, above every FOIR cap (50-60%,
    +5 points by deviation); the most anyone can borrow at 60% FOIR is ~36.7 x NMI. The 48x multiple never binds."""
    from precheck.engine import emi
    for rate in (7.0, 9.5, 12.0):
        assert 48 * emi(100000, rate, 84) / 100000 > 0.65                # beyond the highest cap plus its deviation
    r = run(LoanFile.model_validate(GOLD["F24"]["file"]), RULES)
    assert r.status == NE and r.checks["DB-VL-006"]["status"] == "fail" and r.checks["DB-VL-008"]["status"] == "fail"
    assert r.checks["DB-VL-006"]["excess"] == 12.0 and r.fixes == []

def test_no_fix_wording_does_not_overclaim():
    """F21 (experience: time, not figures): the report must not say 'no change makes this file eligible'. F24 (FOIR far
    over): from Week 9 S1 a smaller loan IS found and re-checked, as the S5 note expected."""
    pol = RULES.in_force("vehicle_loan", datetime.date(2027, 1, 15))
    v = view(run(LoanFile.model_validate(GOLD["F21"]["file"]), RULES).dict(), pol)
    assert v["next"] == ("Next step: do not submit as it is. The pre-check has no re-checked change to suggest for "
                         "this file; see the reasons above.")
    r = run(LoanFile.model_validate(GOLD["F24"]["file"]), RULES)
    v = view(r.dict(), pol)
    assert r.options and {c["change"] for o in r.options for c in o["changes"]} == {"loan.amount"}
    assert v["next"].startswith("Next step: do not submit as it is. Discuss the 2 options in section 4")
