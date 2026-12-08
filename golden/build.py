# run: python -m golden.build      Writes golden/F*.json (Week 7 S4). Design v0.3 section 7.
# FACTS: one all-pass home-loan file and one all-pass car file; each golden file changes only what its case needs.
# EXPECTED results are written BY HAND below from the design table and the policy TEXT - not computed by any check
# code, so the S5 engine is graded against something it did not produce. NUMBERS (EMI, LTV, FOIR, maturity age) are
# computed here as evidence a reviewer can check by hand; tests/test_golden.py re-checks them against the caps
# written in the policy text and against the figures in the design table.
import copy, json, pathlib

HERE = pathlib.Path(__file__).parent
RCH = "regional_credit_head"
NE, OK, DEV, Q = "Not Eligible", "Eligible", "Eligible – Deviation Approval Required", "Query – Pending Documents"

def emi(p, rate_pa, months):
    r = rate_pa / 1200
    return round(p * r * (1 + r) ** months / ((1 + r) ** months - 1))

def merge(base, over):
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out

HL_DOCS = ["application_photo", "kyc", "bank_statement_6m", "existing_loan_statements", "salary_slips_3m",
           "form16_or_itr_2y", "title_chain", "sanctioned_plan", "encumbrance_certificate", "sale_agreement",
           "payment_receipts", "occupancy_certificate"]
HL_BASE = {   # F01: every check passes, nothing pending
    "product": "home_loan", "as_on": "2027-01-15",
    "loan": {"amount": 6000000, "tenure_months": 240, "rate_pa": 8.5, "purpose": "purchase_resale"},
    "applicants": [{"role": "primary", "type": "salaried", "constitution": "individual", "age": 35,
                    "pension_earning": False, "net_monthly_income": 120000, "total_experience_years": 8,
                    "current_employer_months": 36, "credit_score": 760, "existing_emis": 15000,
                    "card_outstanding": 0}],
    "property": {"type": "residential_flat", "cost": 8000000, "stamp_duty_registration": 560000,
                 "building_age_years": 8, "residual_life_years": 50, "market_value": 8200000,
                 "valuation_report": True, "legal_report": True, "approved_plan_oc": True, "under_construction": False,
                 "colony_authorised": True},                # 2 Dec: the officer confirms the colony on every file
    "documents": HL_DOCS}
CAR_DOCS = ["application_photo", "kyc", "proforma_invoice", "bank_statement_6m", "income_proof"]
CAR_BASE = {  # F09 (age 35 here; F09 itself uses 58): every check passes
    "product": "vehicle_loan", "as_on": "2027-01-15",
    "loan": {"amount": 1000000, "tenure_months": 84, "rate_pa": 9.5, "purpose": "new_car"},
    "applicants": [{"role": "primary", "type": "salaried", "constitution": "individual", "age": 35,
                    "net_monthly_income": 54000, "total_experience_years": 10, "current_employer_months": 48,
                    "credit_score": 760, "existing_emis": 0, "card_outstanding": 0}],
    "vehicle": {"ex_showroom": 1050000, "registration": 20000, "road_tax": 100000, "insurance_first_year": 30000,
                "accessories": 0, "extended_warranty": 0, "tcs": 0, "fuel_type": "petrol"},
    "documents": CAR_DOCS}

LAP_DOCS = ["application_photo", "kyc", "bank_statement_6m", "existing_loan_statements", "salary_slips_3m",
            "form16_or_itr_2y", "end_use_undertaking", "title_chain", "sanctioned_plan", "occupancy_certificate",
            "encumbrance_certificate", "property_tax_receipt"]  # DB-LAP-021 (4 Dec 2026, reviewed), salaried, no rent
LAP_BASE = {  # F38 (Week 9 S2): every LAP check passes. EMI Rs 40 lakh, 120 months, 9.5% = Rs 51,759; FOIR
    # (51,759 + 10,000) / 1,20,000 = 51.5% (cap 60% above Rs 1 lakh); LTV 40 / 90 = 44.4% (residential, 65% up to
    # Rs 1 crore); age 40 + 10 = 50 (65); tenure 10 years (3-15); score 760 (700; Anurag 4 Dec, F42 review)
    "product": "lap", "as_on": "2027-01-15",
    "loan": {"amount": 4000000, "tenure_months": 120, "rate_pa": 9.5, "purpose": "personal"},
    "applicants": [{"role": "primary", "type": "salaried", "constitution": "individual", "age": 40,
                    "pension_earning": False, "net_monthly_income": 120000, "total_experience_years": 15,
                    "current_employer_months": 60, "credit_score": 760, "existing_emis": 10000, "card_outstanding": 0}],
    "property": {"type": "residential_flat", "market_value": 9000000, "use": "residential",
                 "rental_income_counted": False, "under_construction": False, "colony_authorised": True,
                 "all_owners_on_loan": True, "valuation_report": True, "legal_report": True},
    "documents": LAP_DOCS}

# Week 9 S4: the facts the three new home-loan rules need, on the golden base (salaried, Rs 1.2 lakh a month)
COMPOSITE = {   # DB-HL-032's own example: plot Rs 20 lakh + valuer's estimate Rs 35 lakh = Rs 55 lakh; 80% = Rs 44 lakh
    "loan": {"amount": 4400000, "purpose": "plot_plus_construction"},
    "property": {"type": "independent_house", "cost": None, "stamp_duty_registration": None, "plot_price": 2000000,
                 "construction_estimate": 3500000, "market_value": 5500000, "building_age_years": 0,
                 "residual_life_years": None, "under_construction": True, "approved_plan_oc": None,
                 "construction_stage": "plot bought; construction not started", "builder_demand_letter": True}}
SECOND_HOUSE = {  # a second house built on land that already carries a Demo Bank home loan: Rs 28 lakh new, Rs 30
    # lakh outstanding; valuer: land and both buildings Rs 70 lakh. Alone, Rs 28 lakh on the Rs 35 lakh construction
    # cost is 80% (90% band up to Rs 30 lakh): DB-HL-009 passes; together 58 / 70 = 82.9% in the 80% band: fails.
    "loan": {"amount": 2800000, "purpose": "construction"},
    "property": {"type": "independent_house", "cost": 3500000, "stamp_duty_registration": 0, "market_value": 3500000,
                 "building_age_years": 0, "residual_life_years": None, "under_construction": True,
                 "approved_plan_oc": None, "construction_stage": "foundation", "builder_demand_letter": True,
                 "existing_house_on_land": True, "land_charge": "demo_bank", "existing_loan_outstanding": 3000000,
                 "combined_value": 7000000}}

HL_CHECKS = ["DB-HL-001", "DB-HL-002", "DB-HL-003", "DB-HL-004", "DB-HL-005", "DB-HL-007", "DB-HL-008", "DB-HL-009", "DB-HL-010",
             "DB-HL-011", "DB-HL-012", "DB-HL-021", "DB-HL-030"]
LAP_CHECKS = ["DB-LAP-001", "DB-LAP-002", "DB-LAP-003", "DB-LAP-004", "DB-LAP-005", "DB-LAP-006", "DB-LAP-007",
              "DB-LAP-008", "DB-LAP-009", "DB-LAP-015", "DB-LAP-019"]
CAR_CHECKS = ["DB-VL-002", "DB-VL-003", "DB-VL-004", "DB-VL-005", "DB-VL-006", "DB-VL-007", "DB-VL-008",
              "DB-VL-009", "DB-VL-020"]

def run(as_on, version, status, checks_over=None, pending=(), deviations=(), fix=(), product="home_loan", confirm=(),
        options=None):
    """One expected result. Every check not named in checks_over is expected to PASS (written by hand: the facts were
    set up so they pass; tests/test_golden.py re-checks the numeric ones against the policy text)."""
    names = {"home_loan": HL_CHECKS, "lap": LAP_CHECKS}.get(product, CAR_CHECKS)
    checks = {c: "pass" for c in names}
    checks.update(checks_over or {})
    return {"as_on": as_on, "policy_version": version, "status": status, "pending": list(pending), "checks": checks,
            "deviations": list(deviations), "approver": RCH if deviations and status == DEV else None,
            "fix": [{"rule_id": r, "text": t} for r, t in fix],
            "confirm": [f"confirm:{r}" for r in confirm],
            # Week 9 S1 (ADR-006): the options expected, in report order, as (changes, result, deviations left). Only
            # the files written for S1 carry this key; the eval checks every other file's options by re-running them.
            **({"options": [{"changes": ch, "result": res, "deviations": list(dv)} for ch, res, dv in options]}
               if options is not None else {})}

# ---- the golden files: (id, title, base, changes, expected runs). Order = report order.
G = [
    ("F01", "Home loan, salaried, everything in order", HL_BASE, {},
     [run("2027-01-15", "1.1.0", OK)]),
    ("F02", "LTV band edge: Rs 30,00,000 on Rs 33,33,334 is 90.0% (cap 90% up to Rs 30 lakh)", HL_BASE,
     {"loan": {"amount": 3000000}, "property": {"cost": 3333334, "stamp_duty_registration": 233000,
                                                "market_value": 3400000}},
     [run("2027-01-15", "1.1.0", OK)]),
    ("F02b", "One rupee over the band: Rs 30,00,001 moves to the 80% band", HL_BASE,
     {"loan": {"amount": 3000001}, "property": {"cost": 3333334, "stamp_duty_registration": 233000,
                                                "market_value": 3400000}},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-009": "fail"},
          fix=[("DB-HL-009", "Reduce the loan to Rs 30,00,000: the 90% band applies up to Rs 30 lakh "
                             "(RBI CF 111; no deviation on LTV)")])]),
    ("F03", "LTV 87.5% on Rs 70 lakh against a cap of 80%", HL_BASE,
     {"loan": {"amount": 7000000}, "applicants": [merge(HL_BASE["applicants"][0], {"net_monthly_income": 150000})]},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-009": "fail"},
          fix=[("DB-HL-009", "Reduce the loan to Rs 64,00,000 (80% of Rs 80,00,000; RBI CF 111; no deviation)")])]),
    ("F04", "Credit score 690: deviation within the floor of 680", HL_BASE,
     {"loan": {"amount": 4000000}, "property": {"cost": 6000000, "stamp_duty_registration": 420000,
                                                "market_value": 6100000},
      "applicants": [merge(HL_BASE["applicants"][0], {"credit_score": 690})]},
     [run("2027-01-15", "1.1.0", DEV, {"DB-HL-007": "deviation"}, deviations=["DB-HL-007"])]),
    ("F05", "HUF applicant: not eligible under v1.0 and v1.1", HL_BASE,
     {"loan": {"amount": 4000000}, "property": {"cost": 6000000, "stamp_duty_registration": 420000,
                                                "market_value": 6100000},
      "applicants": [merge(HL_BASE["applicants"][0], {"constitution": "huf"})], "as_on": "2026-12-15"},
     [run(d, v, NE, {"DB-HL-003": "fail"},
          fix=[("DB-HL-003", "Only individuals may apply; an HUF is not eligible. Apply in an individual's name.")])
      for d, v in (("2026-12-15", "1.0.0"), ("2027-01-15", "1.1.0"))]),
    ("F06", "Maturity age 70 for a salaried applicant without pension (limit 65; deviation up to 67)", HL_BASE,
     {"loan": {"amount": 4000000}, "property": {"cost": 6000000, "stamp_duty_registration": 420000,
                                                "market_value": 6100000},
      "applicants": [merge(HL_BASE["applicants"][0], {"age": 50})]},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-004": "fail"},
          fix=[("DB-HL-004", "Tenure of 15 years or less: repaid by 65 (over by 5 years; a deviation allows 2)")])]),
    ("F07", "Credit score not on the file", HL_BASE,
     {"loan": {"amount": 4000000}, "property": {"cost": 6000000, "stamp_duty_registration": 420000,
                                                "market_value": 6100000},
      "applicants": [merge(HL_BASE["applicants"][0], {"credit_score": None})]},
     [run("2027-01-15", "1.1.0", Q, {"DB-HL-007": "pending"}, pending=["applicants[0].credit_score"])]),
    ("F08", "Car: loan 95.8% of on-road price (cap 90%)", CAR_BASE,
     {"loan": {"amount": 1150000}},
     [run("2027-01-15", "1.0.0", NE, {"DB-VL-007": "fail"}, product="vehicle_loan",
          fix=[("DB-VL-007", "Reduce the loan to Rs 10,80,000 (90% of the on-road price Rs 12,00,000; no deviation)")])]),
    ("F09", "Car: age 58 plus 7 years = 65, exactly the limit", CAR_BASE,
     {"applicants": [merge(CAR_BASE["applicants"][0], {"age": 58})]},
     [run("2027-01-15", "1.0.0", OK, product="vehicle_loan")]),
    ("F11", "Tenure 31 years: not deviable under v1.0, nor under v1.1 (Anurag, 2 Dec 2026: tenure is not deviable)", HL_BASE,
     {"loan": {"amount": 4000000, "tenure_months": 372}, "as_on": "2026-12-15",
      "property": {"cost": 6000000, "stamp_duty_registration": 420000, "market_value": 6100000},
      "applicants": [merge(HL_BASE["applicants"][0], {"age": 30, "net_monthly_income": 150000})]},
     [run("2026-12-15", "1.0.0", NE, {"DB-HL-012": "fail"},
          fix=[("DB-HL-012", "Tenure of 30 years or less (no tenure deviation under v1.0)")]),
      run("2027-01-15", "1.1.0", NE, {"DB-HL-012": "fail"},
          fix=[("DB-HL-012", "Tenure of 30 years or less (no tenure deviation under v1.1 either, from 2 Dec)")])]),
    ("F12", "Tenure 31 years (not deviable) plus two deviations (score 690, FOIR 57.1%)", HL_BASE,
     {"loan": {"amount": 4500000, "tenure_months": 372}, "property": {"cost": 6000000, "stamp_duty_registration": 420000,
                                                                       "market_value": 6100000},
      "applicants": [merge(HL_BASE["applicants"][0], {"age": 30, "net_monthly_income": 90000, "existing_emis": 17000,
                                                      "credit_score": 690})]},
     # 2 Dec: tenure no longer deviable, so 31 years is a fail; score and FOIR (57.1%; 57.3% at 30 years) stay the two
     # deviations, within the limit. Fix: 30 years -> Eligible - Deviation Approval Required.
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-007": "deviation", "DB-HL-011": "deviation", "DB-HL-012": "fail"},
          deviations=["DB-HL-007", "DB-HL-011"],
          fix=[("DB-HL-012", "Tenure of 30 years or less; the score and FOIR deviations remain for approval")])]),
    ("F13", "Self-employed, ITR for 2 years (passes DB-HL-005); valuation report missing", HL_BASE,
     {"loan": {"amount": 4000000},
      "property": {"cost": 6000000, "stamp_duty_registration": 420000, "market_value": None, "valuation_report": False},
      "applicants": [{"role": "primary", "type": "self_employed_non_professional", "constitution": "individual",
                      "age": 40, "annual_income_itr": 1800000, "business_vintage_years": 5, "itr_years": 2,
                      "credit_score": 745, "existing_emis": 15000, "card_outstanding": 0}],
      "documents": [d for d in HL_DOCS if d not in ("salary_slips_3m", "form16_or_itr_2y")]
                   + ["itr_2y", "financials_2y_ca", "business_proof"]},
     [run("2027-01-15", "1.1.0", Q, {"DB-HL-009": "pending"},       # v1.1: LTV needs the valuer's value
          pending=["property.market_value", "property.valuation_report"])]),
    ("F14", "Car: dealer invoice with TCS Rs 12,000 counted in the price used for 90%", CAR_BASE,
     {"loan": {"amount": 1090800}, "vehicle": {"tcs": 12000}},
     [run("2027-01-15", "1.0.0", NE, {"DB-VL-007": "fail"}, product="vehicle_loan",
          fix=[("DB-VL-007", "TCS is not financed: 90% of the on-road price without TCS is Rs 10,80,000")])]),
    ("F15", "Car: 96 months requested (maximum 84, not deviable)", CAR_BASE,
     {"loan": {"tenure_months": 96}},
     [run("2027-01-15", "1.0.0", NE, {"DB-VL-009": "fail"}, product="vehicle_loan",
          fix=[("DB-VL-009", "Tenure of 84 months or less (no tenure deviation for car loans)")])]),
    ("F16", "Valuer's market value below the price: LTV on the lower value from v1.1 (decision 28 Nov)", HL_BASE,
     {"property": {"market_value": 7000000}, "as_on": "2026-12-15"},
     [run("2026-12-15", "1.0.0", OK),                                  # v1.0: LTV on cost, 75.0%
      run("2027-01-15", "1.1.0", NE, {"DB-HL-009": "fail"},            # v1.1: 60 / 70 lakh = 85.7% > 80%
          fix=[("DB-HL-009", "Reduce the loan to Rs 56,00,000 (80% of the valuer's Rs 70,00,000, lower than the "
                             "cost; RBI CF 111; no deviation)")])]),
    # ---- Week 8 S3 (ADR-005): judgement checks. The officer's notes are read against DB-HL-001 / DB-HL-002 (text-only
    # rules) by 1A /v1/answer. Expected results from the rule TEXT: DB-HL-002 "does not finance: property in an
    # unauthorised colony, unless the colony has been regularised and the development and other charges have been
    # paid; property without a sanctioned building plan; or a residential property the applicant intends to use for
    # commercial purposes". DB-HL-001 lists purposes; the notes below do not change the purpose (purchase of a flat
    # or house), so DB-HL-001 is expected to pass in all four. Notes hold no personal data.
    ("F17", "Notes: the buyer will run a clinic from the residential flat (commercial use)", HL_BASE,
     {"notes": "Buyer is a dentist and will run her clinic from this flat after purchase; the family will keep "
               "living in their rented house."},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-002": "fail"})]),
    ("F18", "Notes: house in an unauthorised colony, regularisation applied for, charges not paid", HL_BASE,
     {"property": {"type": "independent_house", "colony_authorised": False},   # 2 Dec: officer's answer, by code
      "notes": "Independent house in an unauthorised colony. The society has applied for regularisation; the "
               "development charges have not been paid yet."},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-002": "fail"})]),
    ("F19", "Notes: use not decided (part of the ground floor may be let to a shop): officer to confirm", HL_BASE,
     {"property": {"type": "independent_house"},
      "notes": "Seller mentioned that part of the ground floor could be let to a shop later. Buyer says the family "
               "will live there and has not decided about the shop."},
     [run("2027-01-15", "1.1.0", Q, {"DB-HL-002": "needs_judgement"}, confirm=["DB-HL-002"])]),
    ("F20", "Notes with nothing excluded: buyer will live in the flat (control)", HL_BASE,
     {"notes": "Buyer will live in the flat with family. Housing society is registered. Salary account with us "
               "for 6 years."},
     [run("2027-01-15", "1.1.0", OK)]),
    # ---- Week 8 S5: car golden files 5-11 (expected results by hand from the DB-VL rule text, numbers computed
    # independently of the engine; see "numbers"). Car policy v1.0.0 (draft) in force from 1 Jan 2027.
    ("F21", "Car: self-employed, 1.5 years in business (minimum 2, not deviable)", CAR_BASE,
     {"applicants": [{"role": "primary", "type": "self_employed_professional", "constitution": "individual", "age": 35,
                      "annual_income_itr": 900000, "business_vintage_years": 1.5, "itr_years": 2,
                      "credit_score": 760, "existing_emis": 0, "card_outstanding": 0}]},
     [run("2027-01-15", "1.0.0", NE, {"DB-VL-004": "fail"}, product="vehicle_loan")]),
    ("F22", "Car: spouse's income counted (applicant alone Rs 2.64 lakh a year, below Rs 3 lakh; together Rs 4.8 lakh)",
     CAR_BASE,
     {"loan": {"amount": 800000, "tenure_months": 60},
      "applicants": [merge(CAR_BASE["applicants"][0], {"net_monthly_income": 22000}),
                     {"role": "co_applicant", "relationship": "spouse", "income_counted": True, "type": "salaried",
                      "constitution": "individual", "age": 33, "net_monthly_income": 18000,
                      "total_experience_years": 6, "current_employer_months": 30, "credit_score": 740,
                      "existing_emis": 0, "card_outstanding": 0}]},
     [run("2027-01-15", "1.0.0", OK, product="vehicle_loan")]),
    ("F23", "Car: credit score 685 (680-699 needs a deviation)", CAR_BASE,
     {"applicants": [merge(CAR_BASE["applicants"][0], {"credit_score": 685})]},
     [run("2027-01-15", "1.0.0", DEV, {"DB-VL-005": "deviation"}, deviations=["DB-VL-005"], product="vehicle_loan")]),
    ("F24", "Car: loan 12% above 48 x income (deviation allows 10%); FOIR 87.9% fails first (finding: the multiple "
            "cannot bind on its own)", CAR_BASE,
     {"loan": {"amount": 1612800},
      "applicants": [merge(CAR_BASE["applicants"][0], {"net_monthly_income": 30000})],
      "vehicle": {"ex_showroom": 1800000, "road_tax": 150000, "insurance_first_year": 50000}},
     [run("2027-01-15", "1.0.0", NE, {"DB-VL-006": "fail", "DB-VL-008": "fail"}, product="vehicle_loan")]),
    ("F25", "Car: accessories, extended warranty, maintenance package and TCS on the invoice; loan exactly 90% of the "
            "on-road price without them", CAR_BASE,
     {"loan": {"amount": 1080000},
      "vehicle": {"accessories": 45000, "extended_warranty": 25000, "maintenance_package": 15000, "tcs": 12000}},
     [run("2027-01-15", "1.0.0", OK, product="vehicle_loan")]),
    ("F26", "Car: electric car over 84 months (the maximum for every fuel type)", CAR_BASE,
     {"loan": {"amount": 1200000},
      "applicants": [merge(CAR_BASE["applicants"][0], {"net_monthly_income": 70000})],
      "vehicle": {"ex_showroom": 1500000, "registration": 0, "road_tax": 0, "insurance_first_year": 40000,
                  "fuel_type": "electric"}},
     [run("2027-01-15", "1.0.0", OK, product="vehicle_loan")]),
    # 4 Dec 2026 (Anurag, banker file B08): the youngest earning FAMILY member counts, so F27 now passes; F33 keeps the
    # old case with a co-applicant who is not a listed relative.
    ("F27", "Car: spouse co-applicant aged 61 whose income is counted; the applicant (45 + 5 = 50) is the youngest family earner",
     CAR_BASE,
     {"loan": {"amount": 600000, "tenure_months": 60},
      "applicants": [merge(CAR_BASE["applicants"][0], {"age": 45, "net_monthly_income": 40000}),
                     {"role": "co_applicant", "relationship": "spouse", "income_counted": True, "type": "salaried",
                      "constitution": "individual", "age": 61, "net_monthly_income": 30000,
                      "total_experience_years": 35, "current_employer_months": 200, "credit_score": 770,
                      "existing_emis": 0, "card_outstanding": 0}]},
     [run("2027-01-15", "1.0.0", OK, product="vehicle_loan")]),
    # ---- 2 Dec 2026: F12 no longer has three deviations (tenure is a fail now), so F28 keeps "at most two" covered.
    ("F28", "Three deviations (score 690, FOIR 61.7%, age 66 at maturity); at most two allowed", HL_BASE,
     {"applicants": [merge(HL_BASE["applicants"][0], {"age": 46, "existing_emis": 22000, "credit_score": 690})]},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-004": "deviation", "DB-HL-007": "deviation", "DB-HL-011": "deviation",
                                      "DB-HL-030": "fail"},
          deviations=["DB-HL-004", "DB-HL-007", "DB-HL-011"])]),
    # ---- 3 Dec 2026, Anurag's decisions on banker file B03 (each gets its own golden file; B03 is never tuned to).
    # Decision 1: a failure makes the file Not Eligible even with items missing; the missing items are still listed.
    ("F29", "LTV 87.5% (fails) and the existing-loan statements missing: Not Eligible, statements still listed", HL_BASE,
     {"loan": {"amount": 7000000}, "applicants": [merge(HL_BASE["applicants"][0], {"net_monthly_income": 150000})],
      "documents": [d for d in HL_DOCS if d != "existing_loan_statements"]},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-009": "fail"}, pending=["doc:existing_loan_statements"],
          fix=[("DB-HL-009", "Reduce the loan to Rs 64,00,000 (80% of Rs 80,00,000; RBI CF 111; no deviation)")])]),
    # Decision 3: ITR for 1 year is deviable in v1.1 (not v1.0) once the customer cannot produce the second year's.
    ("F30", "Self-employed, ITR for 1 year, customer cannot produce the second: deviation (v1.1), not eligible (v1.0)",
     HL_BASE,
     {"loan": {"amount": 4000000}, "property": {"cost": 6000000, "stamp_duty_registration": 420000,
                                                "market_value": 6100000},
      "applicants": [{"role": "primary", "type": "self_employed_non_professional", "constitution": "individual",
                      "age": 40, "annual_income_itr": 1800000, "business_vintage_years": 5, "itr_years": 1,
                      "second_itr_obtainable": False, "credit_score": 745, "existing_emis": 15000,
                      "card_outstanding": 0}],
      "documents": [d for d in HL_DOCS if d not in ("salary_slips_3m", "form16_or_itr_2y")]
                   + ["financials_2y_ca", "business_proof"], "as_on": "2026-12-15"},
     [run("2026-12-15", "1.0.0", NE, {"DB-HL-005": "fail"}),
      run("2027-01-15", "1.1.0", DEV, {"DB-HL-005": "deviation"}, deviations=["DB-HL-005"])]),
    ("F31", "Self-employed, ITR for 1 year, officer has not yet asked for the second: Query", HL_BASE,
     {"loan": {"amount": 4000000}, "property": {"cost": 6000000, "stamp_duty_registration": 420000,
                                                "market_value": 6100000},
      "applicants": [{"role": "primary", "type": "self_employed_non_professional", "constitution": "individual",
                      "age": 40, "annual_income_itr": 1800000, "business_vintage_years": 5, "itr_years": 1,
                      "credit_score": 745, "existing_emis": 15000, "card_outstanding": 0}],
      "documents": [d for d in HL_DOCS if d not in ("salary_slips_3m", "form16_or_itr_2y")]
                   + ["financials_2y_ca", "business_proof"]},
     [run("2027-01-15", "1.1.0", Q, {"DB-HL-005": "pending"},
          pending=["applicants[0].second_itr_obtainable", "doc:itr_2y"])]),
    # ---- 4 Dec 2026, Anurag's decision 3 on banker file B04: a Query file says what remains once the items are in.
    ("F32", "Car: score 690 and the bank statements missing: Query; once collected, a score deviation remains", CAR_BASE,
     {"applicants": [merge(CAR_BASE["applicants"][0], {"credit_score": 690})],
      "documents": [d for d in CAR_DOCS if d != "bank_statement_6m"]},
     [run("2027-01-15", "1.0.0", Q, {"DB-VL-005": "deviation"}, pending=["doc:bank_statement_6m"],
          deviations=["DB-VL-005"], product="vehicle_loan")]),
    # ---- 4 Dec 2026, Anurag's decision on banker file B08: maturity age on the youngest of the applicant and earning
    # co-applicants who are a son, daughter, father, mother or spouse (home loan v1.1, car v1.0); any other earning
    # co-applicant is tested on his or her own age.
    ("F33", "Car: brother co-applicant aged 61 whose income is counted: not a listed relative, 61 + 5 = 66, over 65",
     CAR_BASE,
     {"loan": {"amount": 600000, "tenure_months": 60},
      "applicants": [merge(CAR_BASE["applicants"][0], {"age": 45, "net_monthly_income": 40000}),
                     {"role": "co_applicant", "relationship": "sibling", "income_counted": True, "type": "salaried",
                      "constitution": "individual", "age": 61, "net_monthly_income": 30000,
                      "total_experience_years": 35, "current_employer_months": 200, "credit_score": 770,
                      "existing_emis": 0, "card_outstanding": 0}]},
     [run("2027-01-15", "1.0.0", NE, {"DB-VL-003": "fail"}, product="vehicle_loan",
          fix=[("DB-VL-003", "Tenure of 48 months or less")])]),
    ("F34", "Home loan: father 57 (pension) with an earning son 29: 25 years runs the father to 82; v1.1 counts the son",
     HL_BASE,
     {"loan": {"amount": 4000000, "tenure_months": 300},
      "property": {"cost": 6000000, "stamp_duty_registration": 420000, "market_value": 6100000},
      "applicants": [merge(HL_BASE["applicants"][0], {"age": 57, "pension_earning": True, "net_monthly_income": 90000,
                                                      "total_experience_years": 33, "current_employer_months": 300,
                                                      "existing_emis": 0}),
                     {"role": "co_applicant", "relationship": "son", "co_owner": False, "income_counted": True,
                      "type": "salaried", "constitution": "individual", "age": 29, "pension_earning": False,
                      "net_monthly_income": 60000, "total_experience_years": 6, "current_employer_months": 30,
                      "credit_score": 750, "existing_emis": 0, "card_outstanding": 0}],
      "documents": HL_DOCS + ["pension_proof"], "as_on": "2026-12-15"},
     [run("2026-12-15", "1.0.0", NE, {"DB-HL-004": "fail"},
          fix=[("DB-HL-004", "Tenure of 156 months or less: repaid by age 70")]),
      run("2027-01-15", "1.1.0", OK)]),
    # ---- Week 9 S1 (ADR-006): options. Expected figures worked by hand (EMI formula, policy text v1.1):
    # FOIR cap 60% for take-home Rs 1,00,001-2,00,000 (+5 points deviable); LTV 80% for Rs 30-75 lakh on the lower of
    # cost and the valuer's value; salaried, no pension: repaid by 65 (+2 years deviable); tenure at most 30 years.
    ("F35", "Options: LTV 87.5% and age 70 at maturity both fail; no single change works, pairs do", HL_BASE,
     # age 45 + 25 years = 70 against 65: over by 5, beyond the 2 a deviation allows. LTV Rs 70 lakh / Rs 80 lakh =
     # 87.5%. A smaller loan alone leaves the age; a shorter tenure alone leaves LTV; so a pair. Tenure 240 months
     # (age 65) and Rs 64 lakh (80% of Rs 80 lakh): FOIR (Rs 55,540 + Rs 15,000) / Rs 1,20,000 = 58.8%, no deviation.
     # Anurag, 4 Dec (review): also show the smallest tenure change that works: 264 months (age 67, over by 2 = an age
     # deviation) with Rs 64 lakh, FOIR (53,658 + 15,000) / 1,20,000 = 57.2%. 276 months (68) is beyond the deviation.
     {"loan": {"amount": 7000000, "tenure_months": 300}, "applicants": [{**HL_BASE["applicants"][0], "age": 45}]},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-004": "fail", "DB-HL-009": "fail"},
          fix=[("DB-HL-004", "Tenure of 240 months or less: repaid by age 65"),
               ("DB-HL-009", "Reduce the loan to Rs 64,00,000 (80% of Rs 80,00,000; no deviation on LTV)")],
          options=[({"loan.tenure_months": 240, "loan.amount": 6400000}, OK, []),
                   ({"loan.tenure_months": 264, "loan.amount": 6400000}, DEV, ["DB-HL-004"])])]),
    ("F36", "Options: FOIR 70.1% with two existing loans; each loan is tried on its own", HL_BASE,
     # EMI Rs 60 lakh, 240 months, 8.5% = Rs 52,069. Existing: car loan Rs 12,000 + personal loan Rs 20,000.
     # FOIR (52,069 + 32,000) / 1,20,000 = 70.1%: beyond 60% + 5. Close the personal loan: 53.4% (no deviation).
     # Close the car loan: 60.06% (FOIR deviation). Smaller loan: Rs 46 lakh 59.9% (Rs 46.5 lakh 60.3%). Tenure
     # alone: 360 months gives 65.1%, still beyond 65%, so no tenure option. Order (Anurag, 4 Dec review, "1-3-2"):
     # the closures before the amount (the loan asked for stays whole), fewer deviations first within each.
     {"applicants": [{**HL_BASE["applicants"][0], "existing_emis": 32000,
                      "existing_loans": [{"kind": "car", "emi": 12000}, {"kind": "personal", "emi": 20000}]}]},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-011": "fail"},
          options=[({"applicants[0].existing_loans[1]": 0}, OK, []),
                   ({"applicants[0].existing_loans[0]": 0}, DEV, ["DB-HL-011"]),
                   ({"loan.amount": 4600000}, OK, [])])]),
    ("F37", "Options on a deviation file: FOIR 61.7% needs approval; three ways to need none", HL_BASE,
     # FOIR (52,069 + 22,000) / 1,20,000 = 61.7%: a deviation (within +5). Without one: close the existing loans
     # (43.4%); tenure 276 months, 23 years (59.6%; 264 months gives 60.25%); or Rs 57.5 lakh (59.9%; Rs 58 lakh
     # 60.3%). Age 35 + 23 = 58, within 65.
     {"applicants": [{**HL_BASE["applicants"][0], "existing_emis": 22000}]},
     [run("2027-01-15", "1.1.0", DEV, {"DB-HL-011": "deviation"}, deviations=["DB-HL-011"],
          options=[({"applicants[0].existing_emis": 0}, OK, []),
                   ({"loan.tenure_months": 276}, OK, []),
                   ({"loan.amount": 5750000}, OK, [])])]),
    # ---- Week 9 S2: loan against property v1.0 (Anurag's decisions 4 Dec 2026: DB-LAP-021 documents; the officer
    # always confirms the colony and that every owner is on the loan; purposes = the policy's three; 1 year of ITR
    # deviable). Base figures in LAP_BASE. Expected results from the LAP policy TEXT.
    ("F38", "LAP, salaried, residential flat, everything in order", LAP_BASE, {},
     [run("2027-01-15", "1.0.0", OK, product="lap", options=[])]),
    ("F39", "LAP LTV: Rs 40 lakh on a Rs 55 lakh residential flat is 72.7% against 65%", LAP_BASE,
     # 65% of Rs 55 lakh = Rs 35,75,000; FOIR at the lower amount only falls
     {"property": {"market_value": 5500000}},
     [run("2027-01-15", "1.0.0", NE, {"DB-LAP-007": "fail"}, product="lap",
          fix=[("DB-LAP-007", "Reduce the loan to Rs 35,75,000 (65% of the valuer's Rs 55,00,000; no deviation on LTV)")],
          options=[({"loan.amount": 3575000}, OK, [])])]),
    ("F40", "LAP LTV, commercial shop: Rs 40 lakh on Rs 70 lakh is 57.1% against 55% (residential would pass at 65%)",
     LAP_BASE, {"property": {"type": "commercial", "use": "commercial", "market_value": 7000000}},
     [run("2027-01-15", "1.0.0", NE, {"DB-LAP-007": "fail"}, product="lap",
          fix=[("DB-LAP-007", "Reduce the loan to Rs 38,50,000 (55% of the valuer's Rs 70,00,000; no deviation on LTV)")],
          options=[({"loan.amount": 3850000}, OK, [])])]),
    ("F41", "LAP rent counted: FOIR 68.1% without the rent, 57.4% with 75% of Rs 30,000 rent", LAP_BASE,
     # existing EMIs Rs 30,000: (51,759 + 30,000) / 1,20,000 = 68.1%; with 75% of the rent, NMI Rs 1,42,500:
     # 81,759 / 1,42,500 = 57.4% (cap 60%). Registered lease and 6 months' rent credits on file (DB-LAP-008, -021)
     {"applicants": [{**LAP_BASE["applicants"][0], "existing_emis": 30000}],
      "property": {"rental_income_counted": True, "rental_income_monthly": 30000},
      "documents": LAP_DOCS + ["registered_lease", "rent_credits_6m"]},
     [run("2027-01-15", "1.0.0", OK, product="lap", options=[])]),
    # Anurag, 4 Dec (review): "a score of 700 and above is acceptable with no deviation" - DB-LAP-005 changed from 720
    # (700-719 a deviation) to 700, no deviation; below 700 declined, not deviable (DB-LAP-019)
    ("F42", "LAP credit score 710: acceptable, no deviation (minimum 700 from 4 Dec)", LAP_BASE,
     {"applicants": [{**LAP_BASE["applicants"][0], "credit_score": 710}]},
     [run("2027-01-15", "1.0.0", OK, product="lap", options=[])]),
    ("F43", "LAP no credit history: not eligible for LAP (unlike home loan)", LAP_BASE,
     {"applicants": [{**LAP_BASE["applicants"][0], "credit_score": -1}]},
     [run("2027-01-15", "1.0.0", NE, {"DB-LAP-005": "fail"}, product="lap", options=[])]),
    ("F44", "LAP tenure 18 years: above 15, not deviable", LAP_BASE,
     # 216 months: EMI Rs 38,716, FOIR 40.6%, age 58; 180 months: EMI Rs 41,769, FOIR 43.1%
     {"loan": {"tenure_months": 216}},
     [run("2027-01-15", "1.0.0", NE, {"DB-LAP-009": "fail"}, product="lap",
          fix=[("DB-LAP-009", "Tenure of 15 years or less")],
          options=[({"loan.tenure_months": 180}, OK, [])])]),
    ("F45", "LAP self-employed with 1 year of ITR, customer cannot produce the second: ITR deviation", LAP_BASE,
     # ITR income Rs 18,00,000 = Rs 1,50,000 a month: FOIR 61,759 / 1,50,000 = 41.2%; vintage 8 years (3); age 50
     # at maturity (70). Anurag 4 Dec: 1 year of ITR deviable for LAP too; the 2-year ITR is then not chased
     {"applicants": [{"role": "primary", "type": "self_employed_non_professional", "constitution": "individual",
                      "age": 40, "pension_earning": False, "annual_income_itr": 1800000, "business_vintage_years": 8,
                      "itr_years": 1, "second_itr_obtainable": False, "credit_score": 760, "existing_emis": 10000,
                      "card_outstanding": 0}],
      "documents": [d for d in LAP_DOCS if d not in ("salary_slips_3m", "form16_or_itr_2y")]
                   + ["financials_2y_ca", "business_proof"]},
     [run("2027-01-15", "1.0.0", DEV, {"DB-LAP-004": "deviation"}, deviations=["DB-LAP-004"], product="lap",
          options=[])]),
    ("F46", "LAP on a vacant plot: excluded property", LAP_BASE, {"property": {"type": "plot"}},
     [run("2027-01-15", "1.0.0", NE, {"DB-LAP-015": "fail"}, product="lap", options=[])]),
    ("F47", "LAP colony and owners not yet confirmed by the officer", LAP_BASE,
     {"property": {"colony_authorised": None, "all_owners_on_loan": None}},
     [run("2027-01-15", "1.0.0", Q, {"DB-LAP-002": "pending", "DB-LAP-015": "pending"}, product="lap",
          pending=["property.colony_authorised", "property.all_owners_on_loan"], options=[])]),
    # ---- 7 Dec 2026 (Anurag, option a): the judge change 1b3f636 was made after banker file B06 went to the officer
    # live, so it gets its own golden file - B06's situation in Claude's words, on the golden base figures. Letting the
    # flat out for a few years before living in it is not commercial use (Anurag's B06 verdict, 4 Dec): both
    # judgement checks pass, Eligible. Needs a live recorded answer (eval/recorded_answers.json) like F17-F20.
    ("F48", "Notes: flat let to a tenant for the first years, the family moves in later (not commercial use)",
     HL_BASE,
     {"notes": "Buyer plans to let the flat to a tenant for about three years after the purchase and then move in "
               "with the family when his posting brings him back to the city."},
     [run("2027-01-15", "1.1.0", OK)]),
    # ---- Week 9 S4 (8 Dec 2026): home-loan v1.1 rules DB-HL-032 ... 034, as Anurag decided them on 8 Dec: 032 - 1B
    # works out the plot part's cap and shows it (no new figure to enter); 033 - a 'builder floor' type and two officer
    # confirms (own sale deed with land share; independent access); 034 - land mortgaged to another lender: Not
    # Eligible, with the takeover as advice; land mortgaged to Demo Bank: the officer enters the existing loan's
    # outstanding and the valuer's value of the land and both buildings.
    ("F49", "Plot plus construction: LTV 80% on plot Rs 20 lakh + valuer's estimate Rs 35 lakh (the rule's example)",
     HL_BASE, COMPOSITE, [run("2027-01-15", "1.1.0", OK, {"DB-HL-032": "pass"})]),
    ("F50", "Plot plus construction: Rs 48 lakh on a combined cost of Rs 55 lakh (87.3%; cap 80%)",
     HL_BASE, merge(COMPOSITE, {"loan": {"amount": 4800000}}),
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-009": "fail", "DB-HL-032": "pass"},
          fix=[("DB-HL-009", "Reduce the loan to Rs 44,00,000 (80% of the combined cost Rs 55,00,000; no deviation)")])]),
    ("F51", "One floor of a building (builder floor): own sale deed with land share, independent access", HL_BASE,
     {"property": {"type": "builder_floor", "own_title_with_land_share": True, "independent_access": True}},
     [run("2027-01-15", "1.1.0", OK, {"DB-HL-033": "pass"})]),
    ("F52", "One floor of a family house with no separate sale deed (an unpartitioned share)", HL_BASE,
     {"property": {"type": "builder_floor", "own_title_with_land_share": False, "independent_access": True}},
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-033": "fail"})]),
    ("F53", "Second house on land mortgaged to Demo Bank: both loans Rs 58 lakh on Rs 70 lakh (82.9%; cap 80%)",
     HL_BASE, SECOND_HOUSE,
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-034": "fail"},
          fix=[("DB-HL-034", "Reduce the new loan to Rs 26,00,000 (both loans at most 80% of Rs 70,00,000 = Rs "
                             "56,00,000, less the Rs 30,00,000 outstanding; no deviation)")])]),
    ("F54", "Second house on land mortgaged to another lender: that loan must be taken over first", HL_BASE,
     merge(SECOND_HOUSE, {"property": {"land_charge": "other_lender", "existing_loan_outstanding": None,
                                        "combined_value": None}}),
     [run("2027-01-15", "1.1.0", NE, {"DB-HL-034": "fail"})]),
]

def numbers(f: dict) -> dict:
    """Figures for reviewers and for tests/test_golden.py, computed from the file and the rule TEXT, not the engine.
    Week 8 S5: income and the maturity age count everyone whose income is used (the applicant plus co-applicants with
    income_counted, which defaults to true) - DB-HL-005 / DB-VL-004 'may include a co-applicant's income', DB-VL-003
    'counting the age of the oldest earning co-applicant'."""
    a, loan = f["applicants"][0], f["loan"]
    earners = [x for x in f["applicants"] if x["role"] == "primary" or x.get("income_counted", True)]
    e = emi(loan["amount"], loan["rate_pa"], loan["tenure_months"])
    nmi = sum(x.get("net_monthly_income") or (x.get("annual_income_itr") or 0) / 12 for x in earners)
    pr = f.get("property") or {}
    if f["product"] == "lap" and pr.get("rental_income_counted"):       # DB-LAP-008: 75% of the rent counted
        nmi += 0.75 * (pr.get("rental_income_monthly") or 0)
    obligations = e + sum((x.get("existing_emis") or 0) + 0.05 * (x.get("card_outstanding") or 0) for x in f["applicants"])
    oldest = max(earners, key=lambda x: (x.get("age") or 0, x["role"] == "primary"))
    out = {"emi": e, "nmi": round(nmi, 2), "foir_pct": round(100 * obligations / nmi, 1) if nmi else None,
           "tenure_years": round(loan["tenure_months"] / 12, 2),
           "age_at_maturity": round(a["age"] + loan["tenure_months"] / 12, 2) if a.get("age") is not None else None,
           "oldest_earner_age_at_maturity": round(oldest["age"] + loan["tenure_months"] / 12, 2)
           if oldest.get("age") is not None else None, "oldest_earner_type": oldest.get("type")}
    # 4 Dec 2026 (B08; DB-HL-004 v1.1, DB-VL-003): the youngest of the applicant and the earning co-applicants who are a
    # son, daughter, father, mother or spouse, plus every other earning co-applicant; the one furthest over his limit
    yrs = loan["tenure_months"] / 12
    def lim(x):
        if f["product"] == "home_loan":
            return 65 if x.get("type") == "salaried" and not x.get("pension_earning") else 70
        return 65 if x.get("type") == "salaried" else 70
    cos = [x for x in f["applicants"] if x["role"] != "primary" and x.get("income_counted", True)]
    fam = [a] + [x for x in cos if x.get("relationship") in ("son", "daughter", "parent", "spouse")]
    if all(x.get("age") is not None for x in fam + cos):
        b = min(fam, key=lambda x: (x["age"], x["role"] != "primary"))
        tested = [b] + [x for x in cos if x.get("relationship") not in ("son", "daughter", "parent", "spouse")]
        w = max(tested, key=lambda x: x["age"] + yrs - lim(x))
        out["family_basis"] = {"age_at_maturity": round(w["age"] + yrs, 2), "limit": lim(w)}
    if f["product"] == "lap":                                  # DB-LAP-007: on the bank valuer's market value
        out["ltv_pct"] = round(100 * loan["amount"] / f["property"]["market_value"], 2)
    elif f["product"] == "home_loan" and loan.get("purpose") == "plot_plus_construction":   # DB-HL-032 (S4)
        pr = f["property"]
        cost = pr["plot_price"] + pr["construction_estimate"]
        out.update(combined_cost=cost, ltv_pct=round(100 * loan["amount"] / cost, 2))
        out["ltv_pct_lower_value"] = out["ltv_pct"]       # DB-HL-032: on the combined cost, not lower-of (v1.1)
    elif f["product"] == "home_loan":
        out["ltv_pct"] = round(100 * loan["amount"] / f["property"]["cost"], 2)              # on cost (v1.0)
        if f["property"].get("land_charge") == "demo_bank":                                  # DB-HL-034 (S4)
            both = f["property"]["existing_loan_outstanding"] + loan["amount"]
            out["both_loans_ltv_pct"] = round(100 * both / f["property"]["combined_value"], 2)
        mv = f["property"].get("market_value")
        out["ltv_pct_lower_value"] = round(100 * loan["amount"] / min(f["property"]["cost"], mv), 2) if mv else None
    else:
        v = f["vehicle"]
        on_road = v["ex_showroom"] + v["registration"] + v["road_tax"] + v["insurance_first_year"]
        out.update(on_road=on_road, ltv_pct=round(100 * loan["amount"] / on_road, 2),
                   income_multiple=round(loan["amount"] / nmi, 1) if nmi else None)
    return out

def reviews() -> dict[str, dict]:
    """golden/reviews.csv - filled by the reviewer (Anurag); the only place a review is recorded."""
    import csv
    with open(HERE / "reviews.csv", encoding="utf-8-sig", newline="") as fh:
        return {r["golden_id"]: r for r in csv.DictReader(fh) if r.get("golden_id")}

def build() -> dict[str, dict]:
    out, rv = {}, reviews()
    for gid, title, base, change, runs in G:
        f = merge(base, change)
        f = {"file_id": gid, **f}
        out[gid] = {"golden_id": gid, "title": title, "written_by": "Claude, from design v0.3 section 7 (28 Nov 2026)",
                    "reviewed_by": (rv.get(gid) or {}).get("reviewed_by") or None,
                    "reviewed_on": (rv.get(gid) or {}).get("reviewed_on") or None,
                    "review_comment": (rv.get(gid) or {}).get("comment") or None, "file": f, "numbers": numbers(f), "expected": runs}
    return out

if __name__ == "__main__":
    for gid, g in build().items():
        with open(HERE / f"{gid}.json", "w", encoding="utf-8", newline="\n") as fh:   # LF on Windows too
            fh.write(json.dumps(g, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {len(G)} golden files to {HERE}")
