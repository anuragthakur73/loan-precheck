# Week 9 S4 (8 Dec 2026, ADR-002 addendum): home loan v1.1 rules DB-HL-032 ... 034, as Anurag decided them.
# The golden files F49-F54 carry the main cases; these cover the branches they do not.
import datetime
from golden.build import HL_BASE, COMPOSITE, SECOND_HOUSE, merge
from precheck.completeness import pending
from precheck.engine import run, NE, OK, Q
from precheck.report import view, to_markdown
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile

RULES = SnapshotRules()

def hl(over, as_on="2027-01-15"):
    return LoanFile.model_validate({"file_id": "T", **merge(merge(HL_BASE, over), {"as_on": as_on})})

def ids(f):
    return [p.id for p in pending(f) if p.stage == "pre_submission"]

# ---- DB-HL-032: plot plus construction
def test_composite_asks_plot_price_and_estimate_not_cost_or_stamp_duty():
    f = hl(merge(COMPOSITE, {"property": {"plot_price": None, "construction_estimate": None}}))
    assert ids(f) == ["property.plot_price", "property.construction_estimate"]
    r = run(f, RULES)
    assert r.status == Q and r.checks["DB-HL-010"]["status"] == "pending" and r.checks["DB-HL-032"]["status"] == "pending"

def test_plot_part_is_the_band_share_of_the_plot_price_but_never_more_than_the_loan():
    r = run(hl(COMPOSITE), RULES)
    assert "at most Rs 16,00,000 against the plot (80%" in r.checks["DB-HL-032"]["note"]
    small = run(hl(merge(COMPOSITE, {"loan": {"amount": 1000000}})), RULES)        # 90% band: Rs 18 lakh > the loan
    assert "at most Rs 10,00,000 against the plot (90%" in small.checks["DB-HL-032"]["note"]

def test_composite_ltv_is_on_the_combined_cost_not_the_lower_of_cost_and_market_value():
    r = run(hl(merge(COMPOSITE, {"property": {"market_value": 4000000}})), RULES)  # a low market value is not used
    assert r.checks["DB-HL-009"]["observed"] == 80.0 and r.status == OK

def test_composite_under_v1_0_has_no_dbhl032_check_and_the_same_cost_basis():
    r = run(hl(COMPOSITE, as_on="2026-12-15"), RULES)
    assert r.policy_version == "1.0.0" and "DB-HL-032" not in r.checks
    assert r.checks["DB-HL-009"]["observed"] == 80.0

# ---- DB-HL-033: one floor
def test_floor_asks_both_confirmations_and_is_pending_until_given():
    f = hl({"property": {"type": "builder_floor"}})
    assert ids(f) == ["property.own_title_with_land_share", "property.independent_access"]
    assert run(f, RULES).checks["DB-HL-033"]["status"] == "pending"

def test_floor_without_independent_access_fails_and_says_which():
    r = run(hl({"property": {"type": "builder_floor", "own_title_with_land_share": True,
                             "independent_access": False}}), RULES)
    assert r.status == NE and r.checks["DB-HL-033"]["observed"] == "floor without independent access"
    assert not r.fixes and not r.options                  # no figure cures a missing title or access

def test_a_text_failure_reads_as_words_in_the_report():
    f = hl({"property": {"type": "builder_floor", "own_title_with_land_share": False, "independent_access": True}})
    v = view(run(f, RULES).dict(), RULES.in_force("home_loan", datetime.date(2027, 1, 15)))
    assert any("floor without its own sale deed with a share in the land; Demo Bank requires its own sale deed" in x
               for x in v["reasons"])

# ---- DB-HL-034: second house on the same land
def test_construction_asks_whether_the_land_has_a_house_then_who_holds_it():
    base = {"loan": SECOND_HOUSE["loan"], "property": merge(SECOND_HOUSE["property"], {
        "existing_house_on_land": None, "land_charge": None, "existing_loan_outstanding": None, "combined_value": None})}
    assert ids(hl(base)) == ["property.existing_house_on_land"]
    assert ids(hl(merge(base, {"property": {"existing_house_on_land": True}}))) == ["property.land_charge"]
    assert ids(hl(merge(base, {"property": {"existing_house_on_land": True, "land_charge": "demo_bank"}}))) == [
        "property.existing_loan_outstanding", "property.combined_value"]
    assert ids(hl(merge(base, {"property": {"existing_house_on_land": False}}))) == []
    r = run(hl(merge(base, {"property": {"existing_house_on_land": False}})), RULES)
    assert "DB-HL-034" not in r.checks and r.status == OK          # a first house: the rule does not apply

def test_unmortgaged_land_passes_and_demo_bank_within_the_band_passes():
    r = run(hl(merge(SECOND_HOUSE, {"property": {"land_charge": "none"}})), RULES)
    assert r.checks["DB-HL-034"]["status"] == "pass" and r.status == OK
    r = run(hl(merge(SECOND_HOUSE, {"loan": {"amount": 2600000}})), RULES)        # 56 / 70 = 80%: the band's edge
    assert r.checks["DB-HL-034"]["observed"] == 80.0 and r.status == OK

def test_both_loans_are_banded_on_their_total_not_the_new_loan_alone():
    # Rs 19.5 lakh new + Rs 20 lakh outstanding = Rs 39.5 lakh on Rs 44 lakh = 89.8%. Banded on the new loan alone
    # (up to Rs 30 lakh: 90%) it would pass; their total is in the 80% band, so it fails.
    r = run(hl(merge(SECOND_HOUSE, {"loan": {"amount": 1950000},
                                    "property": {"existing_loan_outstanding": 2000000, "combined_value": 4400000}})),
            RULES)
    assert r.checks["DB-HL-034"]["limit"] == 80.0 and r.checks["DB-HL-034"]["status"] == "fail"

def test_other_lender_gives_the_takeover_as_the_next_step_not_a_rechecked_option():
    f = hl(merge(SECOND_HOUSE, {"property": {"land_charge": "other_lender"}}))
    r = run(f, RULES)
    assert r.status == NE and not r.fixes and not r.options
    md = to_markdown(view(r.dict(), RULES.in_force("home_loan", datetime.date(2027, 1, 15))))
    assert "Next step: do not submit as it is. Take over the existing loan from the other lender first" in md
