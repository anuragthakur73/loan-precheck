# The demo's blank file (Week 12 S1, for A1): an officer enters a file from memory - choices and figures only, no
# notes, no identity fields (the schema rejects them) - and checks it. Runs in the browser with demo.py.
#   form_json(product, co_applicants) -> sections of fields, each with its type, choices and when it applies
#   required_docs(product, values) -> the documents this file must carry (completeness.required_documents)
#   run(product, values, docs, deferred) -> like demo.run: questions while facts are missing, then the report
# The question rounds mirror the LangGraph workflow: ask what is missing -> validate -> ask what is now missing (a
# fact can make another one needed) -> ... ; "not available yet" is never asked again (the graph's "deferred").
import copy, datetime, html, json
from pydantic import ValidationError
from precheck import flow as F
from precheck.schema import LoanFile, Applicant, Loan, Property, Vehicle, ExistingLoan
from precheck.completeness import required_documents
import demo

AS_ON = "2027-01-15"            # Demo Bank's car and LAP policies take effect 1 Jan 2027; same date as the examples
FILE_ID = "BLANK"
MAX_EXISTING_LOANS = 3
MODELS = {"loan": Loan, "property": Property, "vehicle": Vehicle, "app": Applicant, "el": ExistingLoan}
SE = ["self_employed_professional", "self_employed_non_professional"]

LABEL = {
    "loan.amount": "Loan amount (Rs)", "loan.tenure_months": "Tenure (months)", "loan.rate_pa": "Interest rate offered (% a year)",
    "loan.purpose": "Purpose / end use",
    "type": "Applicant type", "constitution": "Constitution", "age": "Age (completed years)",
    "net_monthly_income": "Net monthly income (Rs)", "total_experience_years": "Total work experience (years)",
    "current_employer_months": "Months with current employer", "pension_earning": "Will draw a pension",
    "annual_income_itr": "Annual income in latest ITR (Rs)", "business_vintage_years": "Business vintage (years)",
    "itr_years": "Years of ITR on file", "second_itr_obtainable": "Can produce the second year's ITR",
    "credit_score": "Credit score (-1 = no credit history)", "existing_emis": "Existing EMIs, total (Rs/month)",
    "card_outstanding": "Credit-card outstanding (Rs)", "relationship": "Relationship to the main applicant",
    "co_owner": "Co-owner of the property", "income_counted": "Income counted for eligibility",
    "property.type": "Property type", "property.cost": "Property cost / agreement value (Rs, without stamp duty)",
    "property.stamp_duty_registration": "Stamp duty and registration (Rs)", "property.market_value": "Market value, bank's valuer (Rs)",
    "property.building_age_years": "Building age (years)", "property.residual_life_years": "Residual life, valuer (years)",
    "property.under_construction": "Under construction", "property.colony_authorised": "Colony authorised or regularised, charges paid",
    "property.valuation_report": "Valuation report on file", "property.legal_report": "Legal / title report on file",
    "property.approved_plan_oc": "Approved plan and occupancy / completion certificate on file",
    "property.construction_stage": "Construction stage (short text, e.g. 'slab 3 of 7')",
    "property.builder_demand_letter": "Builder's demand letter on file",
    "property.plot_price": "Plot price, sale deed (Rs)", "property.construction_estimate": "Construction estimate, bank's valuer (Rs)",
    "property.own_title_with_land_share": "Floor has its own sale deed with a share in the land",
    "property.independent_access": "Floor has independent access", "property.existing_house_on_land": "The land already has a house",
    "property.land_charge": "Mortgage on the land", "property.existing_loan_outstanding": "Existing Demo Bank loan outstanding (Rs)",
    "property.combined_value": "Valuer's value of land and both buildings (Rs)",
    "property.use": "Use of the property", "property.rental_income_counted": "Rental income counted",
    "property.rental_income_monthly": "Rental income (Rs/month)", "property.all_owners_on_loan": "Every owner is an applicant or co-applicant",
    "vehicle.ex_showroom": "Ex-showroom price (Rs)", "vehicle.registration": "Registration charges (Rs)",
    "vehicle.road_tax": "Road tax (Rs)", "vehicle.insurance_first_year": "First-year insurance (Rs)",
    "vehicle.tcs": "TCS on the invoice (Rs, 0 if none)", "vehicle.extended_warranty": "Extended warranty (Rs, 0 if none)",
    "vehicle.accessories": "Accessories (Rs)", "vehicle.maintenance_package": "Maintenance package (Rs)",
    "vehicle.fuel_type": "Fuel type",
}
WORDS = {"huf": "HUF", "llp": "LLP", "lap": "LAP", "cng": "CNG", "demo_bank": "Demo Bank", "new_car": "New car",
         "own_business": "Own business", "purchase_new": "Purchase, new (from builder)", "purchase_resale": "Purchase, resale",
         "plot_plus_construction": "Plot plus construction", "repair_renovation": "Repair / renovation",
         "self_employed_professional": "Self-employed professional",
         "self_employed_non_professional": "Self-employed non-professional", "other_lender": "Another lender",
         "residential_flat": "Residential flat", "independent_house": "Independent house", "row_house": "Row house",
         "builder_floor": "Builder floor"}

def word(v) -> str:
    return WORDS.get(v, str(v).replace("_", " ").capitalize())

def _type(model, name) -> dict:
    k = F._kind_of(model, name)
    if k["type"] == "choice":
        k["choices"] = [[c, word(c)] for c in k["choices"]]
    return k

def _f(path, model, name, label=None, when=None, more=False, choices=None) -> dict:
    d = {"path": path, "label": label or LABEL.get(path) or LABEL[name], **_type(model, name), "more": more}
    if choices is not None:                                  # a product's own subset (purpose)
        d["choices"] = [[c, word(c)] for c in choices]
    if when:
        d["when"] = when
    return d

def _applicant(i: int, product: str) -> list[dict]:
    p, A = f"applicants[{i}]", MODELS["app"]
    w = lambda name, **c: {"path": f"{p}.{name}", **c}
    out = []
    if i:
        out += [_f(f"{p}.relationship", A, "relationship"),
                _f(f"{p}.income_counted", A, "income_counted")]
        if product != "vehicle_loan":
            out.append(_f(f"{p}.co_owner", A, "co_owner"))
    out += [_f(f"{p}.type", A, "type"), _f(f"{p}.constitution", A, "constitution"), _f(f"{p}.age", A, "age")]
    sal, se = w("type", **{"in": ["salaried"]}), w("type", **{"in": SE})
    out += [_f(f"{p}.net_monthly_income", A, "net_monthly_income", when=sal),
            _f(f"{p}.total_experience_years", A, "total_experience_years", when=sal),
            _f(f"{p}.current_employer_months", A, "current_employer_months", when=sal),
            _f(f"{p}.annual_income_itr", A, "annual_income_itr", when=se),
            _f(f"{p}.business_vintage_years", A, "business_vintage_years", when=se),
            _f(f"{p}.itr_years", A, "itr_years", when=se)]
    if product != "vehicle_loan":
        out += [_f(f"{p}.pension_earning", A, "pension_earning", when=sal),
                _f(f"{p}.second_itr_obtainable", A, "second_itr_obtainable", when=w("itr_years", **{"in": [1]}))]
    out += [_f(f"{p}.credit_score", A, "credit_score"), _f(f"{p}.existing_emis", A, "existing_emis"),
            _f(f"{p}.card_outstanding", A, "card_outstanding")]
    E = MODELS["el"]
    for j in range(MAX_EXISTING_LOANS):
        out += [_f(f"{p}.existing_loans[{j}].kind", E, "kind", label=f"Existing loan {j + 1}: kind", more=True),
                _f(f"{p}.existing_loans[{j}].emi", E, "emi", label=f"Existing loan {j + 1}: EMI (Rs/month)", more=True)]
    return out

def form(product: str, co_applicants: int = 0) -> list[dict]:
    L, P, V = MODELS["loan"], MODELS["property"], MODELS["vehicle"]
    purposes = {"home_loan": "HLPurpose", "vehicle_loan": "CarPurpose", "lap": "LAPPurpose"}[product]
    from precheck import schema
    from typing import get_args
    loan = [_f("loan.amount", L, "amount"), _f("loan.tenure_months", L, "tenure_months"),
            _f("loan.rate_pa", L, "rate_pa"),
            _f("loan.purpose", L, "purpose", choices=list(get_args(getattr(schema, purposes))))]
    secs = [{"title": "Loan", "fields": loan},
            {"title": "Main applicant", "fields": _applicant(0, product)}]
    for i in range(1, co_applicants + 1):
        secs.append({"title": f"Co-applicant {i}", "fields": _applicant(i, product)})
    pp = lambda name, **c: {"path": f"property.{name}", **c}
    if product == "home_loan":
        not_plot = {"path": "loan.purpose", "not_in": ["plot_plus_construction"]}
        plot = {"path": "loan.purpose", "in": ["plot_plus_construction"]}
        fields = [_f("property.type", P, "type"),
                  _f("property.cost", P, "cost", when=not_plot),
                  _f("property.stamp_duty_registration", P, "stamp_duty_registration", when=not_plot),
                  _f("property.plot_price", P, "plot_price", when=plot),
                  _f("property.construction_estimate", P, "construction_estimate", when=plot),
                  _f("property.market_value", P, "market_value"),
                  _f("property.building_age_years", P, "building_age_years"),
                  _f("property.residual_life_years", P, "residual_life_years",
                     when={"path": "loan.purpose", "in": ["purchase_resale"]}),
                  _f("property.under_construction", P, "under_construction"),
                  _f("property.colony_authorised", P, "colony_authorised"),
                  _f("property.valuation_report", P, "valuation_report"),
                  _f("property.legal_report", P, "legal_report"),
                  _f("property.approved_plan_oc", P, "approved_plan_oc", when=pp("under_construction", not_in=[True])),
                  _f("property.construction_stage", P, "construction_stage", when=pp("under_construction", **{"in": [True]})),
                  _f("property.builder_demand_letter", P, "builder_demand_letter", when=pp("under_construction", **{"in": [True]})),
                  _f("property.own_title_with_land_share", P, "own_title_with_land_share", when=pp("type", **{"in": ["builder_floor"]})),
                  _f("property.independent_access", P, "independent_access", when=pp("type", **{"in": ["builder_floor"]})),
                  _f("property.existing_house_on_land", P, "existing_house_on_land",
                     when={"path": "loan.purpose", "in": ["construction"]}),
                  _f("property.land_charge", P, "land_charge", when=pp("existing_house_on_land", **{"in": [True]})),
                  _f("property.existing_loan_outstanding", P, "existing_loan_outstanding", when=pp("land_charge", **{"in": ["demo_bank"]})),
                  _f("property.combined_value", P, "combined_value", when=pp("land_charge", **{"in": ["demo_bank"]}))]
        secs.append({"title": "Property", "fields": fields})
    elif product == "lap":
        fields = [_f("property.type", P, "type"), _f("property.use", P, "use"),
                  _f("property.market_value", P, "market_value"),
                  _f("property.rental_income_counted", P, "rental_income_counted"),
                  _f("property.rental_income_monthly", P, "rental_income_monthly", when=pp("rental_income_counted", **{"in": [True]})),
                  _f("property.under_construction", P, "under_construction"),
                  _f("property.colony_authorised", P, "colony_authorised"),
                  _f("property.all_owners_on_loan", P, "all_owners_on_loan"),
                  _f("property.valuation_report", P, "valuation_report"),
                  _f("property.legal_report", P, "legal_report")]
        secs.append({"title": "Property", "fields": fields})
    else:
        fields = [_f(f"vehicle.{k}", V, k) for k in ("ex_showroom", "registration", "road_tax", "insurance_first_year",
                                                       "tcs", "extended_warranty", "fuel_type")]
        fields += [_f(f"vehicle.{k}", V, k, more=True) for k in ("accessories", "maintenance_package")]
        secs.append({"title": "Car (proforma invoice)", "fields": fields})
    return secs

def label_choices(qs: list[dict]) -> list[dict]:
    """Plain words for a question's choices ('Residential flat', not 'residential_flat'); the values stay codes."""
    for q in qs:
        if q.get("type") == "choice":
            q["choice_labels"] = [word(c) for c in q["choices"]]
    return qs

def form_json(product: str, co_applicants: int = 0) -> str:
    return json.dumps(form(product, co_applicants))

def shows(field: dict, values: dict) -> bool:
    """Same rule as the page (app.js): a field with 'when' shows only if the other field's value matches."""
    w = field.get("when")
    if not w:
        return True
    v = values.get(w["path"])
    return v in w["in"] if "in" in w else v not in w["not_in"]

def visible(product, co_applicants, values) -> dict:
    """Keep only values of fields that show (a hidden field's old value never reaches the file)."""
    keep, known = {}, set()
    for s in form(product, co_applicants):
        for f in s["fields"]:
            known.add(f["path"])
            if f["path"] in values and shows(f, values):
                keep[f["path"]] = values[f["path"]]
    for path, v in values.items():                       # an answer to an engine question with no form field
        if path not in known and F._field(path) is not None:
            keep[path] = v
    return keep

def build(product: str, co_applicants: int, values: dict, docs: list) -> dict:
    """The loan file from the form's values ({path: value}; None or missing = not entered)."""
    d = {"file_id": FILE_ID, "product": product, "as_on": AS_ON, "loan": {},
         "applicants": [{"role": "primary"}] + [{"role": "co_applicant"} for _ in range(co_applicants)],
         "documents": list(docs)}
    d["vehicle" if product == "vehicle_loan" else "property"] = {}
    for path, v in visible(product, co_applicants, values).items():
        if v is None or v == "":
            continue
        steps = [int(x) if x.isdigit() else x for x in path.replace("[", ".").replace("]", "").split(".")]
        cur = d
        for s, nxt in zip(steps, steps[1:]):
            if isinstance(s, int):
                cur = cur[s]
            else:
                cur = cur.setdefault(s, [] if isinstance(nxt, int) else {})
                if isinstance(nxt, int):
                    while len(cur) <= nxt:
                        cur.append({})
        cur[steps[-1]] = v
    for a in d["applicants"]:                                    # loan rows the officer left half-filled
        if "existing_loans" in a:
            a["existing_loans"] = [x for x in a["existing_loans"] if x]
            if a["existing_loans"]:
                a.pop("existing_emis", None) if a.get("existing_emis") is None else None
            else:
                a.pop("existing_loans")
    return d

def required_docs(product: str, co_applicants: int, values_json: str) -> str:
    """Documents for the file as entered so far; null if the values don't make a valid file yet (keep the old list)."""
    try:
        f = LoanFile.model_validate(build(product, co_applicants, json.loads(values_json), []))
    except ValidationError:
        return "null"
    return json.dumps([[c, l] for c, l in required_documents(f)])

def _labels(product, co_applicants) -> dict:
    return {f["path"]: f["label"] for s in form(product, co_applicants) for f in s["fields"]}

def _readable(e: ValidationError, labels: dict) -> str:
    out = []
    for x in e.errors():
        path = demo._path(x["loc"])
        out.append(f'{labels.get(path, path) if path else "File"}: {x["msg"][0].lower() + x["msg"][1:]}')
    return "; ".join(out)

def run(product: str, co_applicants: int, values_json: str, docs_json: str = "[]", deferred_json: str = "[]") -> str:
    """Questions while facts are missing (minus those 'not available yet'), then the report - the workflow's rounds."""
    values, docs, deferred = json.loads(values_json), json.loads(docs_json), set(json.loads(deferred_json))
    labels = _labels(product, co_applicants)
    out = {"status": None, "status_label": None, "html": None, "questions": [], "error": None, "deferred": sorted(deferred)}
    d = build(product, co_applicants, values, docs)
    try:
        LoanFile.model_validate(d)
        state = F.intake(d, None, None)
    except ValidationError as e:
        out["error"] = _readable(e, labels)
        return json.dumps(out)
    state.update(F.completeness_step(state))
    qs = [q for q in F.questions(state) if q["id"] not in deferred]
    if qs:
        for q in qs:
            q["form_label"] = labels.get(q["id"])
        label_choices(qs)
        out["questions"] = qs
        return json.dumps(out)
    asked = [q["id"] for q in F.questions(state)]                   # only "not available yet" ones remain
    r = F.check(d, demo.RULES, None, {q: None for q in asked} if asked else None)
    rep = r["report"]
    pol = demo.RULES.in_force(rep["product"], datetime.date.fromisoformat(rep["as_on"]))
    v = demo.view(rep, pol, r["answers"], r["file"])
    page = demo.to_html(v).replace("<body>", "<body>" + _box(product, asked, labels), 1)
    out.update(status=v["status"], status_label=v["status_label"], html=page)
    return json.dumps(out)

def _box(product, not_yet, labels) -> str:
    e = html.escape
    lines = [f"<b>A blank file entered in the demo</b> ({e(word(product).lower())}), checked as on 15 Jan 2027 against "
             "the Demo Bank policy in force then.",
             "Same checks and rules as the examples, but this file is not a golden file and no banker has reviewed the "
             "result."]
    if not_yet:
        lines.append("Marked not available yet: " + e("; ".join(labels.get(i, i) for i in not_yet)) + ".")
    return demo.BOX.format("<br>".join(lines))
