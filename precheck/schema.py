# Loan-file schema for the pre-submission check (Week 7 S4, ADR-001; design v0.3 section 3).
# Two kinds of problem, handled differently:
#   - A file that is malformed or carries a customer identifier is REJECTED (pydantic ValidationError).
#   - A file with a required fact or document missing is ACCEPTED; completeness.pending() lists what is missing,
#     and the file's status becomes "Query - Pending Documents". Officers fill files in stages, so missing is normal.
# No identity fields: no name, PAN, Aadhaar, address, phone, email, date of birth or account number (DPDP Act 2023:
# a policy check needs none of them). Age is used instead of date of birth. Free text (notes) is masked by 1A's
# /v1/mask before any model call.
import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

Product = Literal["home_loan", "vehicle_loan", "lap"]
ApplicantType = Literal["salaried", "self_employed_professional", "self_employed_non_professional"]
Constitution = Literal["individual", "huf", "partnership_firm", "llp", "company", "trust", "society"]
Relationship = Literal["spouse", "parent", "grandparent", "son", "daughter", "grandchild", "sibling", "other"]
HLPurpose = Literal["purchase_new", "purchase_resale", "construction", "plot_plus_construction", "extension",
                    "repair_renovation", "takeover"]
CarPurpose = Literal["new_car"]
# LAP (Anurag, 4 Dec 2026, Week 9 S2): the policy's own list, DB-LAP-001 params.purposes. Education, medical, a wedding
# or debt consolidation are "personal"; prohibited uses (shares, gold, speculation, onward lending) are read from the
# officer's notes (judgement check, as DB-HL-001).
LAPPurpose = Literal["personal", "own_business", "takeover"]
# builder_floor: one floor of a building, own sale deed (home loan DB-HL-033; Anurag, 8 Dec 2026, Week 9 S4)
PropertyType = Literal["residential_flat", "independent_house", "row_house", "builder_floor", "plot", "commercial"]
Fuel = Literal["petrol", "diesel", "cng", "electric", "hybrid"]

# Document codes. Home loan: DB-HL-024. Car: DB-VL-017 (pre-sanction list). LAP: DB-LAP-021 (4 Dec 2026).
Doc = Literal[
    "application_photo", "kyc", "bank_statement_6m", "existing_loan_statements",          # all applicants
    "salary_slips_3m", "form16_or_itr_2y",                                                # salaried
    "itr_2y", "financials_2y_ca", "business_proof", "qualification_certificate",          # self-employed
    "pension_proof",                                                                      # pension-earning (DB-HL-004)
    "sale_agreement", "title_chain", "sanctioned_plan", "occupancy_certificate",          # property
    "encumbrance_certificate", "payment_receipts",
    "proforma_invoice", "income_proof",                                                   # car (DB-VL-017)
    "end_use_undertaking", "takeover_loan_statement", "registered_lease", "rent_credits_6m",  # LAP (DB-LAP-021)
    "takeover_lender_document_list", "property_tax_receipt",                              # LAP, Anurag 4 Dec
]

IDENTITY_KEYS = {
    "name", "first_name", "last_name", "full_name", "applicant_name", "customer_name", "father_name",
    "pan", "pan_no", "pan_number", "aadhaar", "aadhar", "aadhaar_no", "uid", "passport", "passport_no", "voter_id",
    "address", "street", "locality", "pin", "pincode", "pin_code", "mobile", "phone", "email",
    "dob", "date_of_birth", "account_no", "account_number", "ckyc", "ckyc_no", "gstin", "driving_licence"}

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")           # any field not defined here is rejected

def _identity_keys(x, path=""):
    if isinstance(x, dict):
        for k, v in x.items():
            p = f"{path}.{k}" if path else str(k)
            if str(k).lower() in IDENTITY_KEYS:
                yield p
            yield from _identity_keys(v, p)
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from _identity_keys(v, f"{path}[{i}]")

class Loan(_Strict):
    amount: int | None = Field(None, gt=0, description="Rupees")
    tenure_months: int | None = Field(None, gt=0, le=600)
    rate_pa: float | None = Field(None, gt=0, lt=30, description="Interest rate offered, % per year")
    purpose: HLPurpose | CarPurpose | LAPPurpose | None = None

LoanKind = Literal["home", "car", "two_wheeler", "personal", "education", "gold", "consumer", "business", "lap", "other"]

class ExistingLoan(_Strict):                            # Week 9 S1 (ADR-006): close existing loans one at a time
    kind: LoanKind | None = None
    emi: int = Field(gt=0, description="Rupees per month")

class Applicant(_Strict):
    role: Literal["primary", "co_applicant"]
    relationship: Relationship | None = Field(None, description="Co-applicants: relationship to the primary")
    co_owner: bool | None = Field(None, description="Co-applicants: co-owner of the property")
    income_counted: bool = Field(True, description="Co-applicants: is this income used for eligibility")
    type: ApplicantType | None = None
    constitution: Constitution | None = None
    age: int | None = Field(None, ge=0, le=100, description="Completed years on the file's as_on date")
    pension_earning: bool | None = Field(None, description="Salaried: will receive a pension (DB-HL-004)")
    net_monthly_income: int | None = Field(None, ge=0, description="Salaried: take-home per month, rupees")
    annual_income_itr: int | None = Field(None, ge=0, description="Self-employed: annual income in the latest ITR")
    total_experience_years: float | None = Field(None, ge=0)
    current_employer_months: int | None = Field(None, ge=0)
    business_vintage_years: float | None = Field(None, ge=0)
    itr_years: int | None = Field(None, ge=0, le=10, description="Self-employed: years of ITR on file")
    second_itr_obtainable: bool | None = Field(
        None, description="Self-employed with 1 year of ITR: can the customer produce the second year's ITR? "
                          "No -> deviation where DB-HL-030 allows it (Anurag, 3 Dec 2026, banker file B03)")
    credit_score: int | None = Field(None, ge=-1, le=900, description="Bureau score; -1 = no credit history (NTC)")
    existing_emis: int | None = Field(None, ge=0, description="Rupees per month, all existing loans")
    existing_loans: list[ExistingLoan] | None = Field(
        None, max_length=10, description="Optional, loan by loan (Week 9 S1): lets the options close one loan at a "
                                         "time. The EMIs must add up to existing_emis; given alone, they set it")
    card_outstanding: int | None = Field(None, ge=0, description="Total credit-card outstanding, rupees")

    @model_validator(mode="after")
    def _loans_add_up(self):
        if self.existing_loans:
            total = sum(x.emi for x in self.existing_loans)
            if self.existing_emis is None:
                self.existing_emis = total
            elif self.existing_emis != total:
                raise ValueError(f"existing_loans EMIs add up to {total}, existing_emis says {self.existing_emis}")
        return self

class Property(_Strict):                                # home loan and LAP
    type: PropertyType | None = None
    cost: int | None = Field(None, gt=0, description="Agreement value / cost, without stamp duty and registration")
    stamp_duty_registration: int | None = Field(None, ge=0, description="Stamp duty + registration, rupees")
    building_age_years: int | None = Field(None, ge=0, le=200)
    residual_life_years: int | None = Field(None, ge=0, description="Valuer's estimate (resale, DB-HL-021)")
    market_value: int | None = Field(None, gt=0, description="From the valuation report")
    valuation_report: bool | None = None
    legal_report: bool | None = None
    approved_plan_oc: bool | None = Field(None, description="Approved plan and occupancy / completion certificate")
    under_construction: bool | None = None
    colony_authorised: bool | None = Field(None, description="Officer confirms the colony is authorised, or regularised "
                                           "with charges paid (home loan DB-HL-002, Anurag 2 Dec 2026; LAP DB-LAP-015, "
                                           "4 Dec 2026)")
    all_owners_on_loan: bool | None = Field(None, description="LAP: officer confirms every owner of the property is an "
                                            "applicant or co-applicant (DB-LAP-002; Anurag, 4 Dec 2026)")
    construction_stage: str | None = Field(None, max_length=100)
    builder_demand_letter: bool | None = None
    use: Literal["residential", "commercial"] | None = Field(None, description="LAP")
    rental_income_counted: bool | None = Field(None, description="LAP")
    rental_income_monthly: int | None = Field(None, ge=0, description="LAP, when counted")
    # Week 9 S4 (Anurag, 8 Dec 2026), home loan v1.1 rules DB-HL-032 ... 034
    plot_price: int | None = Field(None, gt=0, description="Plot plus construction: plot price on the sale deed, "
                                   "without stamp duty and registration (DB-HL-032)")
    construction_estimate: int | None = Field(None, gt=0, description="Plot plus construction: construction cost "
                                              "estimated by the bank's valuer (DB-HL-032)")
    own_title_with_land_share: bool | None = Field(None, description="Builder floor: officer confirms the floor has "
                                                   "its own registered sale deed with an undivided share in the land "
                                                   "(DB-HL-033)")
    independent_access: bool | None = Field(None, description="Builder floor: officer confirms independent access "
                                            "(DB-HL-033)")
    existing_house_on_land: bool | None = Field(None, description="Construction: officer confirms whether the land "
                                                "already has a house (second house, DB-HL-034)")
    land_charge: Literal["none", "demo_bank", "other_lender"] | None = Field(
        None, description="Second house on the same land: who holds a mortgage on the land (DB-HL-034)")
    existing_loan_outstanding: int | None = Field(None, ge=0, description="Second house, land mortgaged to Demo "
                                                  "Bank: outstanding of the existing loan (DB-HL-034)")
    combined_value: int | None = Field(None, gt=0, description="Second house, land mortgaged to Demo Bank: valuer's "
                                       "value of the land and both buildings (DB-HL-034)")

class Vehicle(_Strict):                                 # car loan; on-road price break-up from the proforma invoice
    ex_showroom: int | None = Field(None, gt=0)
    registration: int | None = Field(None, ge=0)
    road_tax: int | None = Field(None, ge=0)
    insurance_first_year: int | None = Field(None, ge=0)
    accessories: int | None = Field(None, ge=0, description="Not financed (DB-VL-007)")
    extended_warranty: int | None = Field(None, ge=0, description="Not financed (DB-VL-007)")
    maintenance_package: int | None = Field(None, ge=0, description="Not financed (DB-VL-007); Week 8 S5")
    tcs: int | None = Field(None, ge=0, description="Tax collected at source on the invoice; not financed. 0 if none")
    fuel_type: Fuel | None = None

class LoanFile(_Strict):
    file_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,20}$")
    product: Product
    as_on: datetime.date = Field(description="Date the file is checked on: picks the policy version in force")
    loan: Loan
    applicants: list[Applicant] = Field(min_length=1, max_length=4)
    property: Property | None = None
    vehicle: Vehicle | None = None
    documents: list[Doc] = []
    notes: str | None = Field(None, max_length=2000, description="Officer's free text; masked by 1A before a model")

    @model_validator(mode="before")
    @classmethod
    def _no_identity(cls, data):
        found = list(_identity_keys(data))
        if found:
            raise ValueError(f"identity fields are not allowed in a loan file: {', '.join(found)}. "
                             "The pre-check needs no customer identifiers (DPDP Act 2023).")
        return data

    @model_validator(mode="after")
    def _shape(self):
        if sum(a.role == "primary" for a in self.applicants) != 1:
            raise ValueError("exactly one applicant must have role 'primary'")
        if self.product == "vehicle_loan" and self.property is not None:
            raise ValueError("a car-loan file has 'vehicle', not 'property'")
        if self.product in ("home_loan", "lap") and self.vehicle is not None:
            raise ValueError(f"a {self.product} file has 'property', not 'vehicle'")
        allowed = {"home_loan": HLPurpose, "vehicle_loan": CarPurpose, "lap": LAPPurpose}[self.product]
        if self.loan.purpose is not None and self.loan.purpose not in allowed.__args__:
            raise ValueError(f"purpose {self.loan.purpose!r} is not a {self.product} purpose")
        return self

    def primary(self) -> Applicant:                     # a method: the field named 'property' hides the builtin
        return next(a for a in self.applicants if a.role == "primary")
