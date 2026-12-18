# Week 7 S4 (ADR-001): the loan-file schema rejects identity fields and malformed files; completeness lists what a
# file is missing (conditional fields only when they apply). Offline.
import copy
import pytest
from pydantic import ValidationError
from golden.build import HL_BASE, CAR_BASE, merge
from precheck.schema import LoanFile
from precheck.completeness import pending

def lf(base, **change):
    return LoanFile.model_validate({"file_id": "T1", **merge(base, change)})

def ids(f, stage="pre_submission"):
    return [p.id for p in pending(f) if p.stage == stage]

def primary(base, **kw):
    return [merge(base["applicants"][0], kw)]

# ---- done-when 1: identity fields are rejected
@pytest.mark.parametrize("where,bad", [
    ("top", {"name": "Ramesh Sharma"}), ("applicant", {"pan": "ABCDE1234F"}), ("applicant", {"Aadhaar": "234567890124"}),
    ("property", {"address": "Flat 302, Baner Road"}), ("applicant", {"date_of_birth": "1990-01-01"}),
    ("top", {"mobile": "9876543210"})])
def test_identity_fields_rejected(where, bad):
    d = {"file_id": "T1", **copy.deepcopy(HL_BASE)}
    target = {"top": d, "applicant": d["applicants"][0], "property": d["property"]}[where]
    target.update(bad)
    with pytest.raises(ValidationError, match="identity fields are not allowed"):
        LoanFile.model_validate(d)

def test_unknown_field_rejected():
    d = {"file_id": "T1", **merge(HL_BASE, {"loan": {"emi_holiday": True}})}
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        LoanFile.model_validate(d)

@pytest.mark.parametrize("change,msg", [
    ({"applicants": [merge(HL_BASE["applicants"][0], {"role": "co_applicant"})]}, "exactly one applicant"),
    ({"loan": {"purpose": "new_car"}}, "not a home_loan purpose"),
    ({"vehicle": CAR_BASE["vehicle"]}, "has 'property', not 'vehicle'"),
    ({"product": "gold_loan"}, "product"), ({"as_on": "15-01-2027"}, "as_on"),
    ({"applicants": [merge(HL_BASE["applicants"][0], {"age": -1})]}, "age")])
def test_malformed_rejected(change, msg):
    with pytest.raises(ValidationError, match=msg):
        lf(HL_BASE, **change)

# ---- done-when 2: a self-employed file without ITR years becomes a pending item (not a rejection)
def test_self_employed_without_itr_years_is_pending():
    f = lf(HL_BASE, applicants=[{"role": "primary", "type": "self_employed_non_professional",
                                 "constitution": "individual", "age": 40, "annual_income_itr": 1800000,
                                 "business_vintage_years": 5, "credit_score": 745, "existing_emis": 0,
                                 "card_outstanding": 0}])
    p = next(x for x in pending(f) if x.id == "applicants[0].itr_years")
    assert (p.kind, p.rule_id, p.stage) == ("field", "DB-HL-005", "pre_submission")
    assert "doc:itr_2y" in ids(f) and "doc:salary_slips_3m" not in ids(f)    # documents follow the applicant type

def test_salaried_is_not_asked_for_itr_years():
    assert not [i for i in ids(lf(HL_BASE, applicants=primary(HL_BASE, itr_years=None))) if "itr" in i]

def test_complete_file_has_nothing_pending():
    assert pending(lf(HL_BASE)) == [] and pending(lf(CAR_BASE)) == []

def test_every_missing_field_is_listed_with_its_rule():
    f = lf(HL_BASE, loan={"amount": None, "rate_pa": None},
           applicants=primary(HL_BASE, credit_score=None, existing_emis=None, net_monthly_income=None))
    got = {p.id: p.rule_id for p in pending(f)}
    assert got == {"loan.amount": "DB-HL-008", "loan.rate_pa": "DB-HL-011", "applicants[0].credit_score": "DB-HL-007",
                   "applicants[0].existing_emis": "DB-HL-011", "applicants[0].net_monthly_income": "DB-HL-005"}

# ---- conditional fields (design section 3)
def test_pension_asked_only_when_it_decides_the_maturity_age():
    over = lf(HL_BASE, applicants=primary(HL_BASE, age=40, pension_earning=None), loan={"tenure_months": 360})
    under = lf(HL_BASE, applicants=primary(HL_BASE, age=30, pension_earning=None), loan={"tenure_months": 360})
    assert "applicants[0].pension_earning" in ids(over) and "applicants[0].pension_earning" not in ids(under)
    assert "doc:pension_proof" in ids(lf(HL_BASE, applicants=primary(HL_BASE, pension_earning=True)))

def test_under_construction_items_are_for_disbursement_not_a_blocker():
    f = lf(HL_BASE, loan={"purpose": "purchase_new"},
           property={"under_construction": True, "approved_plan_oc": None, "builder_demand_letter": None})
    assert {"property.builder_demand_letter", "property.construction_stage"} <= set(ids(f, "before_disbursement"))
    assert ids(f) == []                                 # no OC needed while under construction; nothing blocks

def test_resale_needs_residual_life():
    assert "property.residual_life_years" in ids(lf(HL_BASE, property={"residual_life_years": None}))
    assert "property.residual_life_years" not in ids(lf(HL_BASE, loan={"purpose": "purchase_new"},
                                                        property={"residual_life_years": None}))

def test_co_applicant_details():
    co = {"role": "co_applicant", "type": "salaried", "constitution": "individual", "age": 33,
          "net_monthly_income": 60000, "total_experience_years": 5, "current_employer_months": 24}
    f = lf(HL_BASE, applicants=HL_BASE["applicants"] + [co])
    assert {"applicants[1].relationship", "applicants[1].co_owner"} <= set(ids(f))
    silent = lf(HL_BASE, applicants=HL_BASE["applicants"] + [{**co, "income_counted": False, "net_monthly_income": None,
                                                             "relationship": "spouse", "co_owner": True}])
    assert ids(silent) == ["applicants[1].credit_score"]   # income not used -> income not asked; the score always is
                                                        # (Anurag, 18 Dec 2026: same score rule for every applicant)

def test_car_needs_the_tcs_and_warranty_lines():
    f = lf(CAR_BASE, vehicle={"tcs": None, "extended_warranty": None})
    assert {p.id: p.rule_id for p in pending(f)} == {"vehicle.tcs": "DB-VL-007", "vehicle.extended_warranty": "DB-VL-007"}
    with pytest.raises(ValidationError, match="has 'vehicle', not 'property'"):
        lf(CAR_BASE, property=HL_BASE["property"])

def test_lap_fields():
    base = {"product": "lap", "as_on": "2027-01-15",
            "loan": {"amount": 3000000, "tenure_months": 120, "rate_pa": 10.5, "purpose": "own_business"},
            "applicants": HL_BASE["applicants"],
            "property": {"type": "residential_flat", "market_value": 9000000, "use": "residential",
                         "rental_income_counted": True, "under_construction": False, "colony_authorised": True,
                         "all_owners_on_loan": True, "valuation_report": True, "legal_report": True},
            "documents": ["application_photo", "kyc", "bank_statement_6m", "existing_loan_statements", "salary_slips_3m",
                          "form16_or_itr_2y", "end_use_undertaking", "title_chain", "sanctioned_plan",
                          "occupancy_certificate", "encumbrance_certificate", "property_tax_receipt", "registered_lease",
                          "rent_credits_6m"]}
    assert ids(lf(base)) == ["property.rental_income_monthly"]
    assert ids(lf(base, property={"use": None})) == ["property.use", "property.rental_income_monthly"]
    # Week 9 S2 (Anurag, 4 Dec): the officer always confirms the colony and that every owner is on the loan; LAP
    # documents from DB-LAP-021 (rent documents only when rent is counted)
    p = {x.id: x.rule_id for x in pending(lf(base, property={"colony_authorised": None, "all_owners_on_loan": None,
                                                              "rental_income_counted": False}, documents=[]))}
    assert p["property.colony_authorised"] == "DB-LAP-015" and p["property.all_owners_on_loan"] == "DB-LAP-002"
    assert p["doc:end_use_undertaking"] == "DB-LAP-021" and "doc:registered_lease" not in p
