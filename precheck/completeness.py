# Completeness: what is still missing from a loan file (Week 7 S4, ADR-001; design v0.3 section 3).
# All 23 field groups the three branch officers confirmed (16 home loan, 3 car, 4 LAP) are required; conditional
# ones only when they apply. Runs before any policy check; pending items are listed first in the report.
# stage: pre_submission -> the file is "Query - Pending Documents"; before_disbursement -> listed, not a blocker
# (builder's demand letter and construction stage, decision 28 Nov).
from dataclasses import dataclass, asdict
from precheck.schema import LoanFile

@dataclass(frozen=True)
class Pending:
    id: str                      # field path ("applicants[0].itr_years") or "doc:<code>"
    kind: str                    # field | document
    label: str
    rule_id: str | None
    stage: str = "pre_submission"
    def dict(self):
        return asdict(self)

HL, CAR, LAP = "home_loan", "vehicle_loan", "lap"
SAL = "salaried"

# rule behind each field, by product (for the report; HL rule IDs per design section 5)
RULE = {
    HL: {"amount": "DB-HL-008", "tenure_months": "DB-HL-012", "rate_pa": "DB-HL-011", "purpose": "DB-HL-001",
         "type": "DB-HL-003", "constitution": "DB-HL-003", "age": "DB-HL-004", "pension_earning": "DB-HL-004",
         "income": "DB-HL-005", "experience": "DB-HL-005", "credit_score": "DB-HL-007", "obligations": "DB-HL-011",
         "co": "DB-HL-006", "property": "DB-HL-009", "stamp": "DB-HL-010", "building": "DB-HL-021",
         "reports": "DB-HL-020", "construction": "DB-HL-026", "docs": "DB-HL-024", "colony": "DB-HL-002",
         "composite": "DB-HL-032", "floor": "DB-HL-033", "second_house": "DB-HL-034"},
    CAR: {"amount": "DB-VL-006", "tenure_months": "DB-VL-009", "rate_pa": "DB-VL-008", "purpose": "DB-VL-001",
          "type": "DB-VL-002", "constitution": "DB-VL-002", "age": "DB-VL-003", "income": "DB-VL-004",
          "experience": "DB-VL-004", "credit_score": "DB-VL-005", "obligations": "DB-VL-008", "co": "DB-VL-002",
          "price": "DB-VL-007", "fuel": "DB-VL-001", "docs": "DB-VL-017"},
    LAP: {"amount": "DB-LAP-006", "tenure_months": "DB-LAP-009", "rate_pa": "DB-LAP-008", "purpose": "DB-LAP-001",
          "type": "DB-LAP-002", "constitution": "DB-LAP-002", "age": "DB-LAP-003", "income": "DB-LAP-004",
          "experience": "DB-LAP-004", "credit_score": "DB-LAP-005", "obligations": "DB-LAP-008", "co": "DB-LAP-002",
          "property": "DB-LAP-007", "use": "DB-LAP-015", "rent": "DB-LAP-008", "docs": "DB-LAP-021",
          "pension_earning": "DB-LAP-003", "colony": "DB-LAP-015", "owners": "DB-LAP-002", "reports": "DB-LAP-015",
          "construction": "DB-LAP-015"},
}

def _missing(v) -> bool:
    return v is None

def pending(f: LoanFile) -> list[Pending]:
    r, out = RULE[f.product], []
    def need(path, label, key, stage="pre_submission", kind="field"):
        out.append(Pending(path, kind, label, r.get(key), stage))

    # loan
    for k, label in (("amount", "Loan amount"), ("tenure_months", "Tenure"), ("rate_pa", "Interest rate offered"),
                     ("purpose", "End use of funds" if f.product == LAP else "Purpose")):
        if _missing(getattr(f.loan, k)):
            need(f"loan.{k}", label, k)

    # applicants
    for i, a in enumerate(f.applicants):
        p = f"applicants[{i}]"
        for k, label, key in (("type", "Applicant type", "type"), ("constitution", "Constitution", "constitution"),
                              ("age", "Age", "age")):
            if _missing(getattr(a, k)):
                need(f"{p}.{k}", label, key)
        if a.role == "primary":
            for k, label in (("credit_score", "Credit score"), ("existing_emis", "Existing EMIs"),
                             ("card_outstanding", "Credit-card outstanding")):
                if _missing(getattr(a, k)):
                    need(f"{p}.{k}", label, "credit_score" if k == "credit_score" else "obligations")
        else:
            if _missing(a.credit_score):                 # Anurag, 18 Dec 2026: same score rule for every applicant
                need(f"{p}.credit_score", "Co-applicant credit score", "credit_score")
            if _missing(a.relationship):
                need(f"{p}.relationship", "Co-applicant relationship", "co")
            if f.product in (HL, LAP) and _missing(a.co_owner):
                need(f"{p}.co_owner", "Co-applicant co-owner or not", "co")
        if a.role == "primary" or a.income_counted:
            if a.type == SAL:
                for k, label, key in (("net_monthly_income", "Net monthly income", "income"),
                                      ("total_experience_years", "Total work experience", "experience"),
                                      ("current_employer_months", "Months with current employer", "experience")):
                    if _missing(getattr(a, k)):
                        need(f"{p}.{k}", label, key)
            elif a.type is not None:                                     # self-employed
                for k, label, key in (("annual_income_itr", "Annual income (ITR)", "income"),
                                      ("business_vintage_years", "Business vintage", "experience"),
                                      ("itr_years", "Years of ITR", "experience")):
                    if _missing(getattr(a, k)):
                        need(f"{p}.{k}", label, key)
                # Anurag, 3 Dec 2026 (B03): with 1 year of ITR the officer first asks for the second year's;
                # only if the customer cannot produce it does the file go for a deviation (DB-HL-030)
                if (f.product in (HL, LAP) and a.role == "primary" and a.itr_years == 1
                        and _missing(a.second_itr_obtainable)):
                    need(f"{p}.second_itr_obtainable",
                         "Can the customer produce the second year's ITR? (officer to ask; if not, deviation)",
                         "experience")
        # pension details only when they decide the maturity age (home loan, LAP: 65 without pension, 70 with)
        if (f.product in (HL, LAP) and a.role == "primary" and a.type == SAL and a.pension_earning is None
                and a.age is not None and f.loan.tenure_months and a.age + f.loan.tenure_months / 12 > 65):
            need(f"{p}.pension_earning", "Pension-earning or not (decides maturity age 65 or 70)", "pension_earning")

    # property (home loan, LAP)
    if f.product in (HL, LAP):
        pr = f.property
        if pr is None:
            need("property", "Property details", "property")
        else:
            items = [("type", "Property type", "property")]
            if f.product == HL and f.loan.purpose == "plot_plus_construction":
                # Week 9 S4 (DB-HL-032): the cost is the plot price plus the valuer's construction estimate; stamp duty
                # and registration on the plot are not part of it, so they are not asked
                items += [("plot_price", "Plot price (sale deed)", "composite"),
                          ("construction_estimate", "Construction cost estimated by the bank's valuer", "composite")]
            elif f.product == HL:
                items += [("cost", "Property cost / agreement value", "property"),
                          ("stamp_duty_registration", "Stamp duty and registration amount", "stamp")]
            if f.product == HL:
                items += [
                          ("building_age_years", "Building age", "building"),
                          ("under_construction", "Ready or under construction", "construction"),
                          # Anurag, 2 Dec 2026: the officer always confirms the colony (asked if missing)
                          ("colony_authorised", "Colony authorised or regularised, charges paid (officer to confirm)",
                           "colony")]
            else:                                # LAP: no rule reads the cost (LTV is on the valuer's value)
                items += [("use", "Residential or commercial", "use"),
                          ("rental_income_counted", "Rental income counted or not", "rent"),
                          ("under_construction", "Completed or under construction", "construction"),
                          # Anurag, 4 Dec 2026 (Week 9 S2): the officer always confirms both, as for home loans
                          ("colony_authorised", "Colony authorised or regularised, charges paid (officer to confirm)",
                           "colony"),
                          ("all_owners_on_loan", "Every owner of the property is an applicant or co-applicant "
                           "(officer to confirm)", "owners")]
            items += [("market_value", "Market value (valuation)", "property")]
            for k, label, key in items:
                if _missing(getattr(pr, k)):
                    need(f"property.{k}", label, key)
            if f.product == HL:
                if pr.type == "builder_floor":                 # Week 9 S4 (DB-HL-033; Anurag, 8 Dec: two confirms)
                    for k, label in (("own_title_with_land_share", "The floor has its own registered sale deed with "
                                      "an undivided share in the land (officer to confirm)"),
                                     ("independent_access", "The floor has independent access (officer to confirm)")):
                        if _missing(getattr(pr, k)):
                            need(f"property.{k}", label, "floor")
                if f.loan.purpose == "construction":           # Week 9 S4 (DB-HL-034): a second house on the land?
                    if _missing(pr.existing_house_on_land):
                        need("property.existing_house_on_land", "The land already has a house or not (officer to "
                             "confirm)", "second_house")
                    elif pr.existing_house_on_land:
                        if _missing(pr.land_charge):
                            need("property.land_charge", "Who holds a mortgage on the land: none, Demo Bank or "
                                 "another lender", "second_house")
                        elif pr.land_charge == "demo_bank":
                            for k, label in (("existing_loan_outstanding", "Outstanding of the existing Demo Bank loan"),
                                             ("combined_value", "Valuer's value of the land and both buildings")):
                                if _missing(getattr(pr, k)):
                                    need(f"property.{k}", label, "second_house")
                if f.loan.purpose == "purchase_resale" and _missing(pr.residual_life_years):
                    need("property.residual_life_years", "Residual life of the building (valuer)", "building")
                reports = [("valuation_report", "Valuation report", "property"),
                           ("legal_report", "Legal / title report", "reports")]
                if pr.under_construction is not True:
                    reports.append(("approved_plan_oc", "Approved plan and occupancy / completion certificate",
                                    "reports"))
                for k, label, key in reports:
                    if not getattr(pr, k):                               # None or False: not on file yet
                        need(f"property.{k}", label, key)
                if pr.under_construction:
                    if not pr.construction_stage:
                        need("property.construction_stage", "Construction stage", "construction",
                             "before_disbursement")
                    if not pr.builder_demand_letter:
                        need("property.builder_demand_letter", "Builder's demand letter", "construction",
                             "before_disbursement")
            if f.product == LAP:
                for k, label, key in (("valuation_report", "Valuation report (bank's valuer)", "property"),
                                      ("legal_report", "Legal / title report (bank's advocate)", "reports")):
                    if not getattr(pr, k):
                        need(f"property.{k}", label, key)
            if f.product == LAP and pr.rental_income_counted and _missing(pr.rental_income_monthly):
                need("property.rental_income_monthly", "Rental income", "rent")

    # vehicle (car): the price break-up, with the TCS and extended-warranty lines stated (0 if none)
    if f.product == CAR:
        v = f.vehicle
        if v is None:
            need("vehicle", "On-road price break-up", "price")
        else:
            for k, label, key in (("ex_showroom", "Ex-showroom price", "price"),
                                  ("registration", "Registration charges", "price"),
                                  ("road_tax", "Road tax", "price"),
                                  ("insurance_first_year", "First-year insurance", "price"),
                                  ("tcs", "TCS line on the invoice (0 if none)", "price"),
                                  ("extended_warranty", "Extended warranty line (0 if none)", "price"),
                                  ("fuel_type", "Fuel type", "fuel")):
                if _missing(getattr(v, k)):
                    need(f"vehicle.{k}", label, key)

    # documents
    have = set(f.documents)
    for code, label in required_documents(f):
        if code not in have:
            need(f"doc:{code}", label, "docs", kind="document")
    return out

DOC_LABELS = {
    "application_photo": "Application form with photograph", "kyc": "KYC", "bank_statement_6m": "Bank statements, 6 months",
    "existing_loan_statements": "Statements of existing loans", "salary_slips_3m": "Salary slips, 3 months",
    "form16_or_itr_2y": "Form 16 or ITR, 2 years", "itr_2y": "ITR, 2 years",
    "financials_2y_ca": "Balance sheet and P&L, 2 years (CA-certified)", "business_proof": "Business-existence proof",
    "qualification_certificate": "Professional qualification certificate", "pension_proof": "Pension proof (PPO / employer certificate)",
    "sale_agreement": "Sale agreement or allotment letter", "title_chain": "Title chain", "sanctioned_plan": "Sanctioned plan",
    "occupancy_certificate": "Occupancy certificate", "encumbrance_certificate": "Encumbrance certificate",
    "payment_receipts": "Payment receipts", "proforma_invoice": "Dealer quotation / proforma invoice", "income_proof": "Income proof",
    "end_use_undertaking": "Signed end-use undertaking", "takeover_loan_statement": "Existing lender's loan statement (takeover)",
    "registered_lease": "Registered lease (rent counted)", "rent_credits_6m": "Bank statements showing 6 months' rent credited",
    "takeover_lender_document_list": "Existing lender's list of property documents held (takeover)",
    "property_tax_receipt": "Latest property tax receipt"}

def required_documents(f: LoanFile) -> list[tuple[str, str]]:
    """Documents the file must carry: home loan DB-HL-024, car DB-VL-017, LAP DB-LAP-021 (4 Dec 2026)."""
    codes: list[str] = []
    earners = [a for a in f.applicants if a.role == "primary" or a.income_counted]
    if f.product in (HL, LAP):                          # the applicant documents are the same in both rules
        codes += ["application_photo", "kyc", "bank_statement_6m"]
        if any((a.existing_emis or 0) > 0 for a in f.applicants):
            codes.append("existing_loan_statements")
        if any(a.type == SAL for a in earners):
            codes += ["salary_slips_3m", "form16_or_itr_2y"]
        if any(a.type and a.type != SAL for a in earners):
            # no 2-year ITR to chase once the officer records that the customer cannot produce it (deviation)
            if not any(a.type != SAL and a.itr_years == 1 and a.second_itr_obtainable is False for a in earners):
                codes.append("itr_2y")
            codes += ["financials_2y_ca", "business_proof"]
        if any(a.type == "self_employed_professional" for a in earners):
            codes.append("qualification_certificate")
        if any(a.pension_earning for a in f.applicants):
            codes.append("pension_proof")
    if f.product == LAP:
        codes.append("end_use_undertaking")
        if f.loan.purpose == "takeover":                 # Anurag 4 Dec (DB-LAP-021 review): and the lender's list
            codes += ["takeover_loan_statement", "takeover_lender_document_list"]
        codes += ["title_chain", "sanctioned_plan", "occupancy_certificate", "encumbrance_certificate",
                  "property_tax_receipt"]
        if f.property and f.property.rental_income_counted:
            codes += ["registered_lease", "rent_credits_6m"]
    if f.product == HL:
        uc = bool(f.property and f.property.under_construction)
        codes += ["title_chain", "sanctioned_plan", "encumbrance_certificate"]
        if f.loan.purpose in ("purchase_new", "purchase_resale", "plot_plus_construction", "takeover"):
            codes += ["sale_agreement", "payment_receipts"]
        if f.loan.purpose in ("purchase_new", "purchase_resale") and not uc:
            codes.append("occupancy_certificate")
    elif f.product == CAR:
        codes += ["application_photo", "kyc", "proforma_invoice", "bank_statement_6m", "income_proof"]
    return [(c, DOC_LABELS[c]) for c in dict.fromkeys(codes)]
