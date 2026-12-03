# 4 Dec 2026, Anurag's decision on banker file B08 (banker/README.md): the age at maturity is tested on the youngest of
# the applicant and the earning co-applicants who are a son, daughter, father, mother or spouse (params.age_basis
# "youngest_family_earner", params.family_relationships), each against his or her own limit; any other earning
# co-applicant is still tested on his or her own age. Home loan v1.1 and car v1.0; home loan v1.0 (approved) tests the
# applicant only; LAP follows (Anurag, 4 Dec; LAP checks in Week 9); spouse = husband or wife. Golden files F27 (changed), F33, F34; B08 is not used.
import copy, datetime, json, pathlib
from precheck.engine import run, NE, OK
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile

ROOT = pathlib.Path(__file__).parent.parent
RULES = SnapshotRules()
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}

def f34(as_on="2027-01-15", **son):
    d = copy.deepcopy(GOLD["F34"]["file"])
    d["as_on"] = as_on
    d["applicants"][1].update(son)
    return d

def hl(d):
    r = run(LoanFile.model_validate(d), RULES)
    return r, r.checks["DB-HL-004"]

def test_f34_the_son_carries_the_loan_in_v11_not_in_v10():
    r, c = hl(f34())
    assert (r.status, c["status"], c["observed"], c["limit"]) == (OK, "pass", 54.0, 65)
    assert c["note"] == "age of the youngest earning family co-applicant (son, 29), not the applicant (57)"
    r0, c0 = hl(f34("2026-12-15"))
    assert (r0.status, c0["status"], c0["observed"], c0["limit"]) == (NE, "fail", 82.0, 70)

def test_every_listed_relation_counts_and_others_do_not():
    for rel in ("son", "daughter", "parent", "spouse"):
        assert hl(f34(relationship=rel))[1]["status"] == "pass", rel
    for rel in ("sibling", "grandchild", "other"):              # the son's age no longer carries the father's loan
        r, c = hl(f34(relationship=rel))
        assert (c["status"], c["observed"]) == ("fail", 82.0), rel

def test_an_older_non_family_earner_is_still_tested_on_his_own_age():
    d = copy.deepcopy(GOLD["F01"]["file"])                      # applicant 35 + 20 = 55
    d["applicants"].append({"role": "co_applicant", "relationship": "sibling", "co_owner": True, "income_counted": True,
                            "type": "salaried", "constitution": "individual", "age": 50, "pension_earning": False,
                            "net_monthly_income": 40000, "total_experience_years": 25, "current_employer_months": 120,
                            "credit_score": 760, "existing_emis": 0, "card_outstanding": 0})
    r, c = hl(d)                                                # brother 50 + 20 = 70 > 65, beyond the 2-year deviation
    assert (r.status, c["status"], c["observed"], c["limit"]) == (NE, "fail", 70.0, 65)
    assert c["note"].startswith("age of the earning co-applicant (sibling, 50)")
    d["applicants"][1]["income_counted"] = False                # income not used: his age does not count
    assert hl(d)[1]["status"] == "pass"

def test_the_youngest_family_earner_is_held_to_his_own_limit():
    r, c = hl(f34(age=45))                                      # son salaried, no pension: 45 + 25 = 70 > 65
    assert (c["status"], c["observed"], c["limit"]) == ("fail", 70.0, 65)
    assert c["note"].startswith("age of the youngest earning family co-applicant (son, 45)")

def test_a_co_applicants_pension_not_stated_gets_the_lower_limit():
    r, c = hl(f34(age=43, pension_earning=None))                # 43 + 25 = 68: over 65, within 70
    assert c["limit"] == 65 and c["status"] in ("fail", "deviation")   # never the pension limit by default

def test_missing_age_of_a_family_earner_is_pending_not_passed():
    assert hl(f34(age=None))[1]["status"] == "pending"

def test_lap_follows_from_its_rule():                           # Anurag, 4 Dec: LAP follows (checks: Week 9)
    lap = RULES.in_force("lap", datetime.date(2027, 1, 15))
    p = lap.params("DB-LAP-003")
    assert p["age_basis"] == "youngest_family_earner" and p["family_relationships"] == ["son", "daughter", "parent", "spouse"]
