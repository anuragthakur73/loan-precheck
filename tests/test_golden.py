# Week 7 S4: the golden files. Checks the DATA, not an engine (the engine is S5):
#   1. every file validates; the committed JSON is exactly what golden/build.py writes (no hand drift);
#   2. each expected pending list equals what completeness finds;
#   3. the numbers match the figures in the design table (28 Nov);
#   4. every expected numeric check status agrees with the caps written in the policy TEXT (hard-coded below from
#      the rule wording, independent of the params S5 will read through /v1/rules) - catches a fact set up wrong;
#   5. the overall status follows the design's order of precedence.
import json, pathlib
import pytest
from golden.build import build, emi
from precheck.schema import LoanFile
from precheck.completeness import pending

GOLD = pathlib.Path(__file__).parent.parent / "golden"
FILES = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(GOLD.glob("F*.json"))}
RUNS = [(g, r) for g in FILES.values() for r in g["expected"]]
RUN_IDS = [f'{g["golden_id"]}@{r["as_on"]}' for g, r in RUNS]
NE, OK, DEV, Q = "Not Eligible", "Eligible", "Eligible – Deviation Approval Required", "Query – Pending Documents"

def test_golden_set_is_complete_and_built_from_source():
    assert len(FILES) == 54 and set(FILES) >= {"F01", "F02", "F02b", "F03", "F04", "F05", "F06", "F07", "F08", "F09",
                                               "F11", "F12", "F13", "F14"}            # the 14 in the Week 7 plan
    assert FILES == build(), "golden/*.json differ from golden/build.py: run python -m golden.build"

def test_reviews_sheet_lists_every_golden_file():
    import csv
    with open(GOLD / "reviews.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["golden_id"] for r in rows] == list(build()) and rows[0].keys() >= {"reviewed_by", "reviewed_on", "comment"}

@pytest.mark.parametrize("gid", sorted(FILES))
def test_validates_and_pending_matches(gid):
    g = FILES[gid]
    f = LoanFile.model_validate(g["file"])
    assert g["file"]["as_on"] == g["expected"][0]["as_on"]
    for r in g["expected"]:
        assert [p.id for p in pending(f) if p.stage == "pre_submission"] == r["pending"]

def test_numbers_match_the_design_table():
    n = {k: g["numbers"] for k, g in FILES.items()}
    assert (n["F01"]["emi"], n["F01"]["foir_pct"], n["F01"]["ltv_pct"]) == (52069, 55.9, 75.0)
    assert n["F02"]["ltv_pct"] == 90.0 and FILES["F02"]["file"]["loan"]["amount"] == 3000000
    assert FILES["F02b"]["file"]["loan"]["amount"] == 3000001
    assert n["F03"]["ltv_pct"] == 87.5 and 0.8 * FILES["F03"]["file"]["property"]["cost"] == 6400000
    assert n["F06"]["age_at_maturity"] == 70
    assert round(n["F08"]["ltv_pct"], 1) == 95.8 and 0.9 * n["F08"]["on_road"] == 1080000
    assert (n["F09"]["emi"], n["F09"]["age_at_maturity"]) == (16344, 65)
    assert (n["F11"]["emi"], n["F11"]["age_at_maturity"]) == (30544, 61)
    assert n["F12"]["foir_pct"] == 57.1
    assert (n["F16"]["ltv_pct"], round(n["F16"]["ltv_pct_lower_value"], 1)) == (75.0, 85.7)   # cost vs valuer's value
    # F12's fix (30 years) leaves FOIR as a deviation, within +5 points of the 55% cap: two deviations remain
    f12 = FILES["F12"]["file"]
    foir30 = 100 * (emi(f12["loan"]["amount"], 8.5, 360) + f12["applicants"][0]["existing_emis"]) / 90000
    assert 55 < foir30 <= 60
    v = FILES["F14"]["file"]["vehicle"]
    assert FILES["F14"]["file"]["loan"]["amount"] == round(0.9 * (n["F14"]["on_road"] + v["tcs"]))

# ---- policy caps as written in the rule TEXT (home loan v1.0 / v1.1, car v1.0)
def hl_ltv_cap(amount):                          # DB-HL-009
    return 90 if amount <= 3000000 else 80 if amount <= 7500000 else 75
def foir_cap(nmi, bands):                        # DB-HL-011 / DB-VL-008
    return next(c for limit, c in bands if limit is None or nmi <= limit)
HL_FOIR = [(50000, 50), (100000, 55), (200000, 60), (None, 65)]
CAR_FOIR = [(50000, 50), (100000, 55), (None, 60)]

def numeric_status(value, cap, dev_room, deviable, higher_is_worse=True):
    over = value - cap if higher_is_worse else cap - value
    if over <= 1e-9:
        return "pass"
    return "deviation" if deviable and over <= dev_room + 1e-9 else "fail"

@pytest.mark.parametrize("gid,run", [(g["golden_id"], r) for g, r in RUNS], ids=RUN_IDS)
def test_expected_checks_agree_with_policy_text(gid, run):
    g = FILES[gid]; f = g["file"]; n = g["numbers"]; a = f["applicants"][0]; loan = f["loan"]; c = run["checks"]
    v11 = run["policy_version"] == "1.1.0"
    if f["product"] == "home_loan":
        # DB-HL-009 text: v1.0 "property cost"; v1.1 "the lower of the property cost and the valuer's market value"
        if v11 and n["ltv_pct_lower_value"] is None:
            assert c["DB-HL-009"] == "pending"
        else:
            ltv = n["ltv_pct_lower_value"] if v11 else n["ltv_pct"]
            assert c["DB-HL-009"] == ("pass" if ltv <= hl_ltv_cap(loan["amount"]) + 1e-9 else "fail")
        nmi = a.get("net_monthly_income") or a["annual_income_itr"] / 12
        assert c["DB-HL-011"] == numeric_status(n["foir_pct"], foir_cap(nmi, HL_FOIR), 5, True)
        limit = 65 if a["type"] == "salaried" and not a.get("pension_earning") else 70
        if v11:                                           # v1.1 (4 Dec, B08): the youngest earning family member
            fb = n["family_basis"]
            assert c["DB-HL-004"] == numeric_status(fb["age_at_maturity"], fb["limit"], 2, True)
        else:
            assert c["DB-HL-004"] == numeric_status(n["age_at_maturity"], limit, 2, True)
        assert c["DB-HL-012"] == numeric_status(n["tenure_years"], 30, 2, False)     # never deviable (2 Dec, v1.1 too)
        if a.get("credit_score") is None:
            assert c["DB-HL-007"] == "pending"
        else:
            assert c["DB-HL-007"] == numeric_status(a["credit_score"], 700, 20, True, higher_is_worse=False)
        assert c["DB-HL-008"] == ("pass" if 500000 <= loan["amount"] <= 100000000 else "fail")
        assert c["DB-HL-003"] == ("pass" if a["constitution"] == "individual" else "fail")
        pr = f["property"]                                # Week 9 S4: DB-HL-032 ... 034, from the rule text
        if v11 and loan.get("purpose") == "plot_plus_construction":   # 032: plot part shown, never a failure
            assert n["ltv_pct"] == round(100 * loan["amount"] / (pr["plot_price"] + pr["construction_estimate"]), 2)
            assert c["DB-HL-032"] == "pass"
        if v11 and pr.get("type") == "builder_floor":     # 033: own title with land share AND independent access
            t = (pr.get("own_title_with_land_share"), pr.get("independent_access"))
            assert c["DB-HL-033"] == ("fail" if False in t else "pending" if None in t else "pass")
        if v11 and pr.get("land_charge") == "other_lender":     # 034: takeover first; no shared or second charge
            assert c["DB-HL-034"] == "fail"
        if v11 and pr.get("land_charge") == "demo_bank":  # 034: both loans within the DB-HL-009 band for their total
            both = pr["existing_loan_outstanding"] + loan["amount"]
            assert c["DB-HL-034"] == ("pass" if n["both_loans_ltv_pct"] <= hl_ltv_cap(both) + 1e-9 else "fail")
        if f["property"].get("residual_life_years") is not None:
            assert c["DB-HL-021"] == ("pass" if f["property"]["residual_life_years"] >= n["tenure_years"] + 5 else "fail")
    elif f["product"] == "lap":                             # LAP v1.0 text (Week 9 S2)
        pr = f["property"]
        # DB-LAP-007: residential 65% up to Rs 1 crore, 60% above; commercial 55%; on the valuer's value; not deviable
        cap = 55 if pr["use"] == "commercial" else (65 if loan["amount"] <= 10000000 else 60)
        assert c["DB-LAP-007"] == ("pass" if n["ltv_pct"] <= cap + 1e-9 else "fail")
        # DB-LAP-008: 50% up to Rs 50,000, 55% up to Rs 1 lakh, 60% above (NMI with 75% of a counted rent); +5 deviable
        assert c["DB-LAP-008"] == numeric_status(n["foir_pct"], 50 if n["nmi"] <= 50000 else 55 if n["nmi"] <= 100000
                                                 else 60, 5, True)
        assert c["DB-LAP-009"] == ("pass" if 3 <= n["tenure_years"] <= 15 else "fail")          # not deviable (2 Dec)
        fb = n["family_basis"]
        assert c["DB-LAP-003"] == numeric_status(fb["age_at_maturity"], fb["limit"], 2, True)
        s = a["credit_score"]                               # DB-LAP-005 (4 Dec): 700, no deviation; no history: not eligible
        assert c["DB-LAP-005"] == ("fail" if s == -1 else numeric_status(s, 700, 0, False, higher_is_worse=False))
        assert c["DB-LAP-006"] == ("pass" if 1000000 <= loan["amount"] <= 50000000 else "fail")
        if pr["type"] == "plot" or pr["under_construction"] or pr["colony_authorised"] is False:   # DB-LAP-015
            assert c["DB-LAP-015"] == "fail"
    else:
        assert c["DB-VL-007"] == ("pass" if loan["amount"] <= 0.9 * n["on_road"] else "fail")   # never deviable
        # DB-VL-004/008: income of everyone whose income is used; DB-VL-003: "the oldest earning co-applicant" (S5)
        assert c["DB-VL-008"] == numeric_status(n["foir_pct"], foir_cap(n["nmi"], CAR_FOIR), 5, True)
        fb = n["family_basis"]                              # 4 Dec (B08): youngest earning family member
        assert c["DB-VL-003"] == ("pass" if fb["age_at_maturity"] <= fb["limit"] else "fail")
        assert c["DB-VL-009"] == ("pass" if 12 <= loan["tenure_months"] <= 84 else "fail")
        assert c["DB-VL-006"] == ("pass" if 100000 <= loan["amount"] <= 10000000 and n["income_multiple"] <= 48 else "fail")
        assert c["DB-VL-005"] == numeric_status(a["credit_score"], 700, 20, True, higher_is_worse=False)

@pytest.mark.parametrize("gid,run", [(g["golden_id"], r) for g, r in RUNS], ids=RUN_IDS)
def test_status_follows_the_order_of_precedence(gid, run):
    c = run["checks"]
    devs = [k for k, s in c.items() if s == "deviation"]
    assert sorted(devs) == sorted(run["deviations"])
    gov = "DB-HL-030" if "DB-HL-030" in c else "DB-LAP-019" if "DB-LAP-019" in c else "DB-VL-020"
    assert c[gov] == ("fail" if len(devs) > 2 else "pass")
    if any(s == "fail" for s in c.values()):            # 3 Dec (B03): a failure first, even with items missing
        want = NE
    elif run["pending"]:
        want = Q
    elif run.get("confirm"):                              # a judgement the officer must settle (ADR-005)
        want = Q
    elif devs:
        want = DEV
    else:
        want = OK
    assert run["status"] == want
    assert (run["approver"] == "regional_credit_head") == (want == DEV)
    judged = {"DB-HL-001", "DB-HL-002"}                   # excluded property / use: no change of figures fixes it
    # no re-checked fix offered (yet) for: experience / vintage (time, not figures); FOIR or income multiple far over
    # (a smaller loan may help: loan-reduction fix is a Week 9 candidate). S5: F21, F24.
    # too many deviations: the only re-checked fix trims a TENURE deviation, which no policy version allows any more
    # (home loan, car, LAP: 2 Dec) - F28
    # DB-HL-005 for a self-employed applicant: ITR years, like vintage, are time, not figures (F30 on v1.0, 3 Dec)
    # FOIR far over on a home loan (F36): no per-rule fix either; from Week 9 S1 the whole-file options cover it
    # (tests/test_options.py), as they do the car FOIR / income multiple cases
    # LAP (Week 9 S2): no-credit-history and an excluded property are not cured by figures (F43, F46)
    # Week 9 S4: a floor without its own title, and land mortgaged to another lender (a takeover first), are not cured
    # by figures; land mortgaged to Demo Bank is - a smaller new loan (F53)
    if FILES[gid]["file"].get("property", {}).get("land_charge") == "other_lender":
        judged = judged | {"DB-HL-034"}
    no_fix = judged | {"DB-HL-033", "DB-HL-005", "DB-HL-011", "DB-VL-004", "DB-VL-006", "DB-VL-008", "DB-HL-030", "DB-VL-020",
                       "DB-LAP-001", "DB-LAP-002", "DB-LAP-004", "DB-LAP-005", "DB-LAP-008", "DB-LAP-015", "DB-LAP-019"}
    if want == NE and not any(s == "fail" and k not in no_fix for k, s in c.items()):
        assert not run["fix"]
    else:
        assert bool(run["fix"]) == (want == NE)           # every other Not Eligible says what change would fix it
    assert [x.split(":", 1)[1] for x in run.get("confirm", [])] == [k for k, s in c.items() if s == "needs_judgement"
                                                                   and k in judged]
