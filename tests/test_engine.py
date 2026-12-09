# Week 7 S5 (ADR-002): the engine against the golden files (expected results written by hand in S4, never by the
# engine), plus proof that every limit comes from the rule params in force: change a param, the result changes.
# Offline: rules come from rules_snapshot/ (1A GET /v1/rules responses).
import ast, copy, datetime, json, pathlib
import pytest
from golden.build import HL_BASE, CAR_BASE, merge
from precheck.schema import LoanFile
from precheck.rules import SnapshotRules, Policy
from precheck import engine
from precheck.engine import run, NE, OK, DEV, Q

ROOT = pathlib.Path(__file__).parent.parent
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
RUNS = [(g, e) for g in GOLD.values() for e in g["expected"]]
IDS = [f'{g["golden_id"]}@{e["as_on"]}' for g, e in RUNS]
RULES = SnapshotRules()
D = datetime.date.fromisoformat

def lf(base, **change):
    return LoanFile.model_validate({"file_id": "T1", **merge(base, change)})

def primary(base, **kw):
    return [merge(base["applicants"][0], kw)]

# ---------------------------------------------------------------- the S5 done-when: every golden run, offline
@pytest.mark.parametrize("g,e", RUNS, ids=IDS)
def test_golden(g, e):
    r = run(LoanFile.model_validate(g["file"]), RULES, as_on=D(e["as_on"]))
    if g["file"].get("notes"):                     # the engine cannot read notes: judgement checks wait for 1A (S3)
        judged = ("DB-HL-001", "DB-HL-002")
        for k in judged:                           # read from the notes later, or settled by code (colony: 2 Dec)
            assert r.checks[k]["status"] == "needs_judgement" or r.checks[k]["status"] == e["checks"][k], k
        assert r.status in (Q, NE)
        assert {k: r.checks[k]["status"] for k in e["checks"] if k not in judged} == \
            {k: v for k, v in e["checks"].items() if k not in judged}
        return
    assert (r.status, r.policy_version) == (e["status"], e["policy_version"])
    assert [p["id"] for p in r.pending if p["stage"] == "pre_submission"] == e["pending"]
    assert {k: r.checks[k]["status"] for k in e["checks"]} == e["checks"]
    assert sorted(r.deviations) == sorted(e["deviations"]) and r.approver == e["approver"]
    assert sorted(x["rule_id"] for x in r.fixes) == sorted(x["rule_id"] for x in e["fix"])

# fix values, written by hand from the golden files' fix text
FIX = {("F02b", "2027-01-15"): ("DB-HL-009", 3000000), ("F03", "2027-01-15"): ("DB-HL-009", 6400000),
       ("F06", "2027-01-15"): ("DB-HL-004", 180), ("F08", "2027-01-15"): ("DB-VL-007", 1080000),
       ("F11", "2026-12-15"): ("DB-HL-012", 360), ("F12", "2027-01-15"): ("DB-HL-012", 360),
       ("F11", "2027-01-15"): ("DB-HL-012", 360),
       ("F14", "2027-01-15"): ("DB-VL-007", 1080000), ("F15", "2027-01-15"): ("DB-VL-009", 84),
       ("F16", "2027-01-15"): ("DB-HL-009", 5600000)}

@pytest.mark.parametrize("key", sorted(FIX), ids=lambda k: f"{k[0]}@{k[1]}")
def test_fix_values_and_recheck(key):
    gid, day = key
    r = run(LoanFile.model_validate(GOLD[gid]["file"]), RULES, as_on=D(day))
    fx = {x["rule_id"]: x for x in r.fixes}[FIX[key][0]]
    assert fx["to"] == FIX[key][1]
    assert fx["rechecked"] in (OK, DEV)                  # applying the fix leaves no Not Eligible

def test_f12_tenure_fix_leaves_two_deviations_for_approval():
    """2 Dec: tenure is no longer deviable, so F12's 31 years is a fail; the fix (30 years) leaves score and FOIR."""
    r = run(LoanFile.model_validate(GOLD["F12"]["file"]), RULES)
    assert r.checks["DB-HL-012"]["status"] == "fail" and sorted(r.deviations) == ["DB-HL-007", "DB-HL-011"]
    assert [(x["rule_id"], x["to"], x["rechecked"]) for x in r.fixes] == [("DB-HL-012", 360, DEV)]

def test_f28_three_deviations_no_fix_to_offer():
    r = run(LoanFile.model_validate(GOLD["F28"]["file"]), RULES)
    assert (r.status, r.checks["DB-HL-030"]["status"], r.fixes) == (NE, "fail", [])

def test_every_result_cites_the_version_in_force():
    for g, e in RUNS:
        r = run(LoanFile.model_validate(g["file"]), RULES, as_on=D(e["as_on"]))
        for c in r.checks.values():
            assert c["policy_version"] == e["policy_version"] and c["effective_from"] and c["link"].endswith(c["rule_id"])

# ---------------------------------------------------------------- the engine reads params, not constants
class Mutated:
    """Snapshot rules with one param changed, for one product version."""
    def __init__(self, product, version, rule_id, fn):
        self.base = SnapshotRules()
        for i, p in enumerate(self.base.policies):
            if (p.product, p.version) == (product, version):
                rules = copy.deepcopy(p.rules); fn(rules[rule_id]["params"])
                self.base.policies[i] = Policy(p.product, p.version, p.status, p.effective_from, p.effective_to, rules)
    def in_force(self, product, as_on):
        return self.base.in_force(product, as_on)

@pytest.mark.parametrize("gid,day,mutation,before,after", [
    ("F11", "2027-01-15", ("home_loan", "1.1.0", "DB-HL-030",
                           lambda p: (p["allowed"].update(tenure_years=2), p["prohibited_rule_ids"].remove("DB-HL-012"))),
     NE, DEV),                                           # 2 Dec: the tenure deviation put back -> F11 Deviation again
    ("F04", "2027-01-15", ("home_loan", "1.1.0", "DB-HL-030", lambda p: p["allowed"].update(score_floor=695)), DEV, NE),
    ("F04", "2027-01-15", ("home_loan", "1.1.0", "DB-HL-030", lambda p: p["prohibited_rule_ids"].append("DB-HL-007")), DEV, NE),
    ("F28", "2027-01-15", ("home_loan", "1.1.0", "DB-HL-030", lambda p: p.update(max_deviations_per_loan=3)), NE, DEV),
    ("F03", "2027-01-15", ("home_loan", "1.1.0", "DB-HL-009", lambda p: p["ltv_bands"][1].update(max_ltv=0.9)), NE, OK),
    ("F16", "2027-01-15", ("home_loan", "1.1.0", "DB-HL-009", lambda p: p.pop("value_basis")), NE, OK),
    ("F06", "2027-01-15", ("home_loan", "1.1.0", "DB-HL-004", lambda p: p["max_age_at_maturity"].update(salaried_non_pension=70)), NE, OK),
    ("F15", "2027-01-15", ("vehicle_loan", "1.0.0", "DB-VL-009", lambda p: p.update(max_tenure_months=96)), NE, OK),
    ("F14", "2027-01-15", ("vehicle_loan", "1.0.0", "DB-VL-007", lambda p: p["on_road_includes"].append("tcs")), NE, OK),
])
def test_result_follows_the_params(gid, day, mutation, before, after):
    f = LoanFile.model_validate(GOLD[gid]["file"])
    assert run(f, RULES, as_on=D(day)).status == before
    assert run(f, Mutated(*mutation), as_on=D(day)).status == after

def test_no_demo_bank_numbers_in_the_engine():
    """Limits live in params. Allowed literals: arithmetic and units only (months, percent, rounding, tolerances)."""
    tree = ast.parse((ROOT / "precheck" / "engine.py").read_text(encoding="utf-8"))
    nums = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
            and not isinstance(n.value, bool)}
    assert nums <= {0, 1, 2, 3, 12, 100, 1200, -1, 1e-9, 1e-12, 1e-6}, sorted(nums)

# ---------------------------------------------------------------- cases the golden files do not cover
def test_income_below_minimum_deviable_from_v1_1_only():
    f = lf(HL_BASE, loan={"amount": 1500000}, property={"cost": 3000000, "market_value": 3000000,
                                                        "stamp_duty_registration": 210000},
           applicants=primary(HL_BASE, net_monthly_income=23000, existing_emis=0))      # 8% below Rs 25,000
    assert run(f, RULES, as_on=D("2027-01-15")).checks["DB-HL-005"]["status"] == "deviation"
    assert run(f, RULES, as_on=D("2026-12-15")).checks["DB-HL-005"]["status"] == "fail"
    f2 = lf(HL_BASE, applicants=primary(HL_BASE, net_monthly_income=20000))             # 20% below: beyond the limit
    assert run(f2, RULES).checks["DB-HL-005"]["status"] == "fail"

def test_experience_shortfall_is_not_deviable():
    f = lf(HL_BASE, applicants=primary(HL_BASE, total_experience_years=1))
    assert run(f, RULES).checks["DB-HL-005"]["status"] == "fail"

def test_residual_life_short_deviation():
    f = lf(HL_BASE, property={"residual_life_years": 24})       # needs 20 + 5 = 25: one year short, allowed 2
    r = run(f, RULES)
    assert r.checks["DB-HL-021"]["status"] == "deviation" and r.status == DEV
    assert run(f, RULES, as_on=D("2026-12-15")).checks["DB-HL-021"]["status"] == "fail"      # not deviable in v1.0

def test_small_house_stamp_duty_counts_in_cost():
    f = lf(HL_BASE, loan={"amount": 850000}, property={"cost": 900000, "stamp_duty_registration": 60000,
                                                       "market_value": 1000000})
    c = run(f, RULES).checks
    assert c["DB-HL-010"]["observed"] == 960000 and c["DB-HL-009"]["status"] == "pass"      # 88.5% of 9.6 lakh
    f2 = lf(HL_BASE, loan={"amount": 850000}, property={"cost": 1100000, "stamp_duty_registration": 70000,
                                                        "market_value": 1100000})
    assert run(f2, RULES).checks["DB-HL-010"]["observed"] == 1100000

def test_co_applicant_income_counts_for_foir():
    co = {"role": "co_applicant", "relationship": "spouse", "co_owner": True, "type": "salaried",
          "constitution": "individual", "age": 33, "net_monthly_income": 60000, "total_experience_years": 5,
          "current_employer_months": 24, "existing_emis": 0, "card_outstanding": 0}
    alone = lf(HL_BASE, applicants=primary(HL_BASE, net_monthly_income=80000))
    joint = lf(HL_BASE, applicants=primary(HL_BASE, net_monthly_income=80000) + [co])
    assert run(alone, RULES).checks["DB-HL-011"]["status"] == "fail"
    assert run(joint, RULES).checks["DB-HL-011"]["status"] == "pass"

def test_ntc_needs_judgement():
    r = run(lf(HL_BASE, applicants=primary(HL_BASE, credit_score=-1)), RULES)
    assert r.checks["DB-HL-007"]["status"] == "needs_judgement" and r.status == OK     # flagged, not decided

def test_car_age_and_income_multiple():
    old = lf(CAR_BASE, applicants=primary(CAR_BASE, age=59))                   # 59 + 7 = 66 > 65; not deviable
    r = run(old, RULES)
    assert r.checks["DB-VL-003"]["status"] == "fail" and r.status == NE
    assert {x["rule_id"]: x["to"] for x in r.fixes}["DB-VL-003"] == 72
    big = lf(CAR_BASE, loan={"amount": 1080000}, vehicle={"ex_showroom": 1250000},
             applicants=primary(CAR_BASE, net_monthly_income=21500))           # 48 x 21,500 = 10.32 lakh; 4.7% over
    c = run(big, RULES).checks
    assert c["DB-VL-006"]["status"] == "deviation" and c["DB-VL-006"]["dev_key"] == "income_multiple_pct"

def test_no_policy_in_force():
    r = run(lf(HL_BASE), RULES, as_on=D("2026-11-15"))
    assert r.status == NE and r.policy_version is None and "No home_loan policy in force" in r.notices[0]

def draft_rules(product="home_loan", version="1.1.0"):
    """The snapshots with one version marked draft. Every Demo Bank version is approved since 10 Dec 2026 (Anurag,
    after the officers' re-test); the draft path stays tested on a copy."""
    import dataclasses
    r = SnapshotRules()
    r.policies = [dataclasses.replace(p, status="draft") if (p.product, p.version) == (product, version) else p
                  for p in r.policies]
    return r

def test_draft_policy_is_flagged():
    assert run(lf(HL_BASE), draft_rules()).notices == ["home_loan policy v1.1.0 is a draft"]
    assert run(lf(HL_BASE), draft_rules(), as_on=D("2026-12-15")).notices == []

def test_approved_policies_carry_no_notice():
    assert {p.status for p in RULES.policies} == {"approved"}
    assert run(lf(HL_BASE), RULES).notices == []

def test_snapshots_cover_every_version():
    got = {(p.product, p.version) for p in RULES.policies}
    assert got == {("home_loan", "1.0.0"), ("home_loan", "1.1.0"), ("vehicle_loan", "1.0.0"), ("lap", "1.0.0")}
    for p in RULES.policies:
        assert all(r["policy_version"] == p.version for r in p.rules.values())
