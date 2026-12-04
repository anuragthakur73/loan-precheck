# The pre-submission check (Week 7 S5, ADR-002): completeness -> code checks -> deviations -> status -> fixes.
# Every limit comes from the rule's params in the version in force on the file's date (precheck/rules.py); nothing
# here hard-codes a Demo Bank number. What IS fixed here is the check catalogue: which rule each check reads, how the
# file's facts map to it, and which key of the deviation rule's `allowed` covers an excess (DEV_KEY).
# 1B never makes or predicts the credit decision: a deviation is "approval required", by whom, within which limit.
import copy, datetime, math
from dataclasses import dataclass, field, asdict
from precheck.schema import LoanFile
from precheck.completeness import pending
from precheck.rules import SnapshotRules, Policy
from precheck.options import options

NE, OK, DEV, Q = "Not Eligible", "Eligible", "Eligible – Deviation Approval Required", "Query – Pending Documents"
GOVERNANCE = {"home_loan": "DB-HL-030", "vehicle_loan": "DB-VL-020"}
# Judgement rules (Week 8 S3, ADR-005): code decides what the file's fields can; when the officer's notes must be read,
# the check is "needs_judgement" here and the workflow asks 1A /v1/answer (precheck/judge.py). A judgement check that
# stays "needs_judgement" is a question the OFFICER must settle before submission ("officer to confirm"), so the file
# cannot be Eligible: status Query. (Not the same as the NTC score's needs_judgement, which is credit's call.)
JUDGEMENT = {"home_loan": ("DB-HL-001", "DB-HL-002")}

@dataclass
class Check:
    rule_id: str
    status: str                        # pass | fail | deviation | pending | needs_judgement
    observed: object = None
    limit: object = None
    excess: float | None = None        # how far beyond the limit, in the unit of dev_key
    dev_key: str | None = None         # key in the deviation rule's `allowed` that could cover the excess
    note: str = ""
    policy_version: str = ""
    effective_from: str = ""
    rbi_ref: dict | None = None
    link: str = ""
    approver: str | None = None
    fix: dict | None = None            # {"change": path, "to": value, "text": ...}

@dataclass
class Report:
    file_id: str
    product: str
    as_on: str
    policy_version: str | None
    status: str
    pending: list
    checks: dict
    deviations: list
    approver: str | None
    fixes: list = field(default_factory=list)
    notices: list = field(default_factory=list)
    confirm: list = field(default_factory=list)       # judgement checks the officer must settle (ADR-005)
    judgements: list = field(default_factory=list)    # model calls made for judgement checks: verdict, cites, cost
    options: list = field(default_factory=list)       # Week 9 S1 (ADR-006): re-checked changes for the officer

    def dict(self):
        return asdict(self)

def emi(p, rate_pa, months):
    r = rate_pa / 1200
    return p * r * (1 + r) ** months / ((1 + r) ** months - 1)

def _band(bands, x, key_max, key_val):
    return next(b[key_val] for b in bands if b[key_max] is None or x <= b[key_max])

def _rupees(x):
    s = str(int(round(x)))
    if len(s) <= 3:
        return "Rs " + s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:]); head = head[:-2]
    return "Rs " + ",".join(([head] if head else []) + parts + [tail])

# ---------------------------------------------------------------- facts
def _nmi(a):
    if a.net_monthly_income is not None:
        return a.net_monthly_income
    return a.annual_income_itr / 12 if a.annual_income_itr is not None else None

def _earners(f):
    return [a for a in f.applicants if a.role == "primary" or a.income_counted]

def _meets_min_income(x, p_income) -> bool | None:
    """Own income against the minimum for that person's type in the product's income rule. None: not known yet."""
    nmi = _nmi(x)
    if x.type is None or nmi is None:
        return None
    s = p_income["salaried" if x.type == "salaried" else "self_employed"]
    if "min_net_monthly_income" in s:
        return nmi >= s["min_net_monthly_income"]
    return nmi * 12 >= s["min_annual_income" if "min_annual_income" in s else "min_net_annual_income"] - 1e-6

def _age_tested(f, p, p_income=None) -> tuple[list, object | None]:
    """Whose age at maturity is tested (params.age_basis), and the person whose age is used instead of the applicant's.
    - none (home loan v1.0): the applicant.
    - "oldest_earning_co_applicant" (car, Week 8 S5): the oldest earner whose income is used.
    - "youngest_family_earner" (Anurag, 4 Dec 2026, banker file B08): the youngest of the applicant and the earning
      co-applicants who are a listed relative (params.family_relationships: son, daughter, father or mother, spouse) -
      a son can carry a loan past his father's limit; every OTHER earning co-applicant is still tested on his own age.
      With params.age_basis_min_income_rule (Anurag, 4 Dec), a relative's age is used only when his OWN income meets
      that rule's minimum; one below it neither helps nor hurts, and an income not yet known is pending, never a pass.
    Each tested person is held to the limit for his own type."""
    a, basis = f.primary(), p.get("age_basis")
    co = [x for x in f.applicants if x.role != "primary" and x.income_counted]
    if basis == "youngest_family_earner":
        fam = set(p.get("family_relationships") or [])
        group = [a] + [x for x in co if x.relationship in fam]
        if any(x.age is None for x in group):
            return group + [x for x in co if x.relationship not in fam], None
        if p_income is not None:
            younger = [x for x in group[1:] if x.age < a.age]
            if any(_meets_min_income(x, p_income) is None for x in younger):
                return group + [x for x in co if x.relationship not in fam], None
            group = [a] + [x for x in younger if _meets_min_income(x, p_income)]
        b = min(group, key=lambda x: (x.age, x.role != "primary"))      # youngest; the applicant on a tie
        return [b] + [x for x in co if x.relationship not in fam], b
    if basis == "oldest_earning_co_applicant":
        who = [a] + co
        if any(x.age is None for x in who):
            return who, None
        b = max(who, key=lambda x: (x.age, x.role == "primary"))        # oldest; the applicant on a tie
        return [b], b
    return [a], a

def _income(f):
    v = [_nmi(a) for a in _earners(f)]
    return None if any(x is None for x in v) else sum(v)

def _obligations(f, card_pct):
    total = 0.0
    for a in f.applicants:
        if a.existing_emis is None or a.card_outstanding is None:
            return None
        total += a.existing_emis + card_pct * a.card_outstanding
    return total

_ITEM = {"accessories": "accessories", "extended_warranty": "extended warranty",
         "maintenance_package": "maintenance package", "tcs": "TCS"}     # words for the officer's report

def _on_road(v, includes):
    names = {"first_year_insurance": "insurance_first_year"}
    vals = [getattr(v, names.get(k, k)) for k in includes]
    return None if any(x is None for x in vals) else sum(vals)

# ---------------------------------------------------------------- home-loan checks (params from the version in force)
def hl_checks(f: LoanFile, pol: Policy) -> dict[str, Check]:
    P, a, L, pr, out = pol.params, f.primary(), f.loan, f.property, {}
    years = L.tenure_months / 12 if L.tenure_months else None
    notes = bool(f.notes and f.notes.strip())

    if "DB-HL-001" in pol.rules:                             # purpose: the field by code; notes need reading
        purposes = P("DB-HL-001").get("purposes") or []
        if L.purpose is None:
            out["DB-HL-001"] = Check("DB-HL-001", "pending")
        elif L.purpose not in purposes:
            out["DB-HL-001"] = Check("DB-HL-001", "fail", observed=L.purpose, limit=purposes,
                                     note="purpose not in this version's list")
        elif notes:
            out["DB-HL-001"] = Check("DB-HL-001", "needs_judgement", observed=L.purpose,
                                     note="purpose on the file is allowed; the officer's notes need reading")
        else:
            out["DB-HL-001"] = Check("DB-HL-001", "pass", observed=L.purpose)

    if "DB-HL-002" in pol.rules:                             # ineligible property / use: text-only rule
        colony = pr.colony_authorised if pr is not None else None
        if colony is False:                                  # the officer's own answer: decided by code, no model
            out["DB-HL-002"] = Check("DB-HL-002", "fail", observed="colony not authorised or not regularised",
                                     note="officer confirms the colony is not authorised, or not regularised with "
                                          "charges paid")
        elif colony is None:
            out["DB-HL-002"] = Check("DB-HL-002", "pending", note="colony not yet confirmed by the officer")
        elif "sanctioned_plan" not in f.documents:
            out["DB-HL-002"] = Check("DB-HL-002", "pending", note="sanctioned building plan not on file")
        elif notes:
            out["DB-HL-002"] = Check("DB-HL-002", "needs_judgement",
                                     note="sanctioned plan on file; the officer's notes need reading")
        else:
            out["DB-HL-002"] = Check("DB-HL-002", "pass",
                                     note="sanctioned plan on file; no notes, so nothing on the file shows an "
                                          "excluded colony or use")

    p = P("DB-HL-003")                                       # applicant type / constitution
    excluded = set(p.get("excluded_applicants") or [])
    bad = [x.constitution for x in f.applicants if x.constitution and x.constitution != "individual"]
    if a.type is None or a.constitution is None:
        out["DB-HL-003"] = Check("DB-HL-003", "pending")
    elif bad or a.type not in p["applicant_types"]:
        note = ("excluded by params" if set(bad) & excluded else
                "params list individual applicant types only; rule text: individuals may apply")
        out["DB-HL-003"] = Check("DB-HL-003", "fail", observed=bad or a.type, limit="individual", note=note,
                                 fix={"change": "applicants[*].constitution", "to": "individual",
                                      "text": "Only individuals may apply; an HUF, firm or company is not eligible. "
                                              "Apply in an individual's name."})
    else:
        out["DB-HL-003"] = Check("DB-HL-003", "pass", observed=a.constitution)

    p = P("DB-HL-004")                                       # maturity age (entry age checked too)
    m = p["max_age_at_maturity"]
    tested, b = _age_tested(f, p, P(p["age_basis_min_income_rule"]) if p.get("age_basis_min_income_rule") else None)
    def hl_limit(x):                                         # a co-applicant's pension not stated: the lower limit
        return (m["salaried_pension"] if x.pension_earning else m["salaried_non_pension"]) if x.type == "salaried" \
            else m["self_employed"]
    if a.age is None or years is None or b is None or any(x.age is None or x.type is None for x in tested) or any(
            x.role == "primary" and x.type == "salaried" and x.pension_earning is None
            and x.age + years > m["salaried_non_pension"] for x in tested):
        out["DB-HL-004"] = Check("DB-HL-004", "pending")
    elif a.age < p["min_entry_age"]:
        out["DB-HL-004"] = Check("DB-HL-004", "fail", observed=a.age, limit=p["min_entry_age"], note="entry age")
    else:
        w = max(tested, key=lambda x: x.age + years - hl_limit(x))       # the person furthest over (or least under)
        limit, mat = hl_limit(w), w.age + years
        st = "pass" if mat <= limit + 1e-9 else "fail"
        note = (f"age of the youngest earning family co-applicant ({b.relationship}, {b.age}), not the applicant "
                f"({a.age})" if w is b and b is not a else
                f"age of the earning co-applicant ({w.relationship or 'co-applicant'}, {w.age})" if w is not a else "")
        to = int((limit - w.age) * 12)
        out["DB-HL-004"] = Check("DB-HL-004", st, observed=round(mat, 2), limit=limit, note=note,
                                 excess=round(mat - limit, 2) if st == "fail" else None, dev_key="age_years",
                                 fix={"change": "loan.tenure_months", "to": to,
                                      "text": f"Tenure of {to} months or less: repaid by age {limit}"}
                                 if st == "fail" and to > 0 else None)

    p = P("DB-HL-005")                                       # income, experience / vintage, ITR years
    if a.type is None:
        out["DB-HL-005"] = Check("DB-HL-005", "pending")
    elif a.type == "salaried":
        s = p["salaried"]
        if None in (a.net_monthly_income, a.total_experience_years, a.current_employer_months):
            out["DB-HL-005"] = Check("DB-HL-005", "pending")
        elif a.total_experience_years < s["min_total_experience_years"] or \
                a.current_employer_months < s["min_current_employer_months"]:
            out["DB-HL-005"] = Check("DB-HL-005", "fail", note="experience below the minimum")
        elif a.net_monthly_income < s["min_net_monthly_income"]:
            short = 100 * (1 - a.net_monthly_income / s["min_net_monthly_income"])
            out["DB-HL-005"] = Check("DB-HL-005", "fail", observed=a.net_monthly_income, limit=s["min_net_monthly_income"],
                                     excess=round(short, 2), dev_key="income_below_min_pct")
        else:
            out["DB-HL-005"] = Check("DB-HL-005", "pass", observed=a.net_monthly_income, limit=s["min_net_monthly_income"])
    else:
        s = p["self_employed"]
        if None in (a.annual_income_itr, a.business_vintage_years, a.itr_years):
            out["DB-HL-005"] = Check("DB-HL-005", "pending")
        elif a.business_vintage_years < s["min_business_vintage_years"]:
            out["DB-HL-005"] = Check("DB-HL-005", "fail", observed={"vintage": a.business_vintage_years, "itr": a.itr_years},
                                     limit={"vintage": s["min_business_vintage_years"], "itr": s["itr_years"]})
        elif a.itr_years < s["itr_years"]:
            # Anurag, 3 Dec 2026 (B03): one year short -> ask for the missing year first; a deviation only if the
            # customer cannot produce it. A shortfall the customer can still cure is pending, never a failure.
            short = s["itr_years"] - a.itr_years
            obs, lim = {"vintage": a.business_vintage_years, "itr": a.itr_years}, {"vintage": s["min_business_vintage_years"], "itr": s["itr_years"]}
            if short == 1 and a.second_itr_obtainable is None:
                out["DB-HL-005"] = Check("DB-HL-005", "pending", observed=obs, limit=lim,
                                         note="ITR for 1 year: the officer asks whether the customer can produce the second year's")
            elif short == 1 and a.second_itr_obtainable:
                out["DB-HL-005"] = Check("DB-HL-005", "pending", observed=obs, limit=lim,
                                         note="second year's ITR to be collected")
            elif a.annual_income_itr < s["min_annual_income"]:
                out["DB-HL-005"] = Check("DB-HL-005", "fail", observed=obs, limit=lim,
                                         note="ITR short and income below the minimum")
            else:
                out["DB-HL-005"] = Check("DB-HL-005", "fail", observed=obs, limit=lim, excess=short,
                                         dev_key="itr_years_short", note=f"ITR for {a.itr_years} year(s) of {s['itr_years']}"
                                         + ("; the customer cannot produce the second year's" if short == 1 else ""))
        elif a.annual_income_itr < s["min_annual_income"]:
            short = 100 * (1 - a.annual_income_itr / s["min_annual_income"])
            out["DB-HL-005"] = Check("DB-HL-005", "fail", observed=a.annual_income_itr, limit=s["min_annual_income"],
                                     excess=round(short, 2), dev_key="income_below_min_pct")
        else:
            out["DB-HL-005"] = Check("DB-HL-005", "pass", observed=a.annual_income_itr, limit=s["min_annual_income"])

    out["DB-HL-007"] = _score("DB-HL-007", a.credit_score, P("DB-HL-007"))

    p = P("DB-HL-008")                                       # amount
    if L.amount is None:
        out["DB-HL-008"] = Check("DB-HL-008", "pending")
    elif L.amount < p["min_amount"]:
        out["DB-HL-008"] = Check("DB-HL-008", "fail", observed=L.amount, limit=p["min_amount"], note="below minimum")
    elif L.amount > p["max_amount"]:
        out["DB-HL-008"] = Check("DB-HL-008", "fail", observed=L.amount, limit=p["max_amount"],
                                 excess=round(100 * (L.amount / p["max_amount"] - 1), 2), dev_key="amount_above_max_pct")
    else:
        out["DB-HL-008"] = Check("DB-HL-008", "pass", observed=L.amount)

    # DB-HL-010 decides what counts as cost; DB-HL-009 applies the LTV band to it
    p10 = P("DB-HL-010")
    if pr is None or pr.cost is None or pr.stamp_duty_registration is None:
        out["DB-HL-010"] = Check("DB-HL-010", "pending"); cost = None
    else:
        incl = pr.cost <= p10["stamp_duty_inclusion_max_property_cost"]
        cost = pr.cost + (pr.stamp_duty_registration if incl else 0)
        out["DB-HL-010"] = Check("DB-HL-010", "pass", observed=cost,
                                 note="stamp duty included (cost up to the limit)" if incl else "stamp duty excluded")
    p = P("DB-HL-009")
    lower = p.get("value_basis") == "lower_of_cost_and_valuer_market_value"
    if cost is None or L.amount is None or (lower and pr.market_value is None):
        out["DB-HL-009"] = Check("DB-HL-009", "pending",
                                 note="needs the valuer's market value (value basis from this version)" if lower else "")
    else:
        base = min(cost, pr.market_value) if lower else cost
        cap = _band(p["ltv_bands"], L.amount, "max_loan", "max_ltv")
        ltv = L.amount / base
        st = "pass" if ltv <= cap + 1e-12 else "fail"
        out["DB-HL-009"] = Check("DB-HL-009", st, observed=round(100 * ltv, 2), limit=round(100 * cap, 2),
                                 note=("on the lower of cost and valuer's value" if lower else "on property cost"))
        if st == "fail":
            best = _max_loan_by_band(p["ltv_bands"], base)
            out["DB-HL-009"].fix = {"change": "loan.amount", "to": best,
                                    "text": f"Reduce the loan to {_rupees(best)} (LTV band on {_rupees(base)}; "
                                            f"no deviation on LTV)"}

    p = P("DB-HL-011")                                       # FOIR
    inc, obl = _income(f), _obligations(f, p["card_outstanding_pct_as_emi"])
    if None in (inc, obl, L.amount, L.rate_pa, L.tenure_months) or not inc:
        out["DB-HL-011"] = Check("DB-HL-011", "pending")
    else:
        foir = 100 * (emi(L.amount, L.rate_pa, L.tenure_months) + obl) / inc
        cap = round(100 * _band(p["foir_bands"], inc, "max_nmi", "max_foir"), 2)
        st = "pass" if foir <= cap + 1e-9 else "fail"
        out["DB-HL-011"] = Check("DB-HL-011", st, observed=round(foir, 1), limit=cap,
                                 excess=round(foir - cap, 2) if st == "fail" else None, dev_key="foir_pp")

    p = P("DB-HL-012")                                       # tenure
    if years is None:
        out["DB-HL-012"] = Check("DB-HL-012", "pending")
    else:
        mx = p["max_tenure_years"]
        st = "pass" if years <= mx + 1e-9 else "fail"
        out["DB-HL-012"] = Check("DB-HL-012", st, observed=round(years, 2), limit=mx,
                                 excess=round(years - mx, 2) if st == "fail" else None, dev_key="tenure_years",
                                 fix={"change": "loan.tenure_months", "to": mx * 12,
                                      "text": f"Tenure of {mx} years or less"} if st == "fail" else None)

    p = P("DB-HL-021")                                       # residual life (resale)
    if f.loan.purpose != "purchase_resale":
        out["DB-HL-021"] = Check("DB-HL-021", "pass", note="not a resale purchase")
    elif pr is None or pr.residual_life_years is None or years is None:
        out["DB-HL-021"] = Check("DB-HL-021", "pending")
    else:
        need = years + p["min_residual_life_over_tenure_years"]
        st = "pass" if pr.residual_life_years >= need - 1e-9 else "fail"
        if pr.building_age_years is not None and pr.building_age_years > p["max_building_age"]:
            st = "fail"
        out["DB-HL-021"] = Check("DB-HL-021", st, observed=pr.residual_life_years, limit=round(need, 2),
                                 excess=round(need - pr.residual_life_years, 2) if st == "fail" else None,
                                 dev_key="residual_life_years")
    return out

def _score(rid, score, p):
    if score is None:
        return Check(rid, "pending")
    if score == -1:
        return Check(rid, "needs_judgement", observed="no credit history (NTC)", note="NTC rules: officer and credit")
    if score >= p["min_score"]:
        return Check(rid, "pass", observed=score, limit=p["min_score"])
    return Check(rid, "fail", observed=score, limit=p["min_score"], excess=p["min_score"] - score, dev_key="score_floor")

def _max_loan_by_band(bands, base):
    """Largest loan that passes LTV: within some band, at most that band's share of the base."""
    best, lower = 0, 0
    for b in bands:
        cand = math.floor(b["max_ltv"] * base + 1e-6)
        if b["max_loan"] is not None:
            cand = min(cand, b["max_loan"])
        if cand > lower or (lower == 0 and cand > 0):
            best = max(best, cand)
        lower = b["max_loan"] if b["max_loan"] is not None else lower
    return best

# ---------------------------------------------------------------- car-loan checks
def car_checks(f: LoanFile, pol: Policy) -> dict[str, Check]:
    P, a, L, v, out = pol.params, f.primary(), f.loan, f.vehicle, {}

    p = P("DB-VL-002")
    if a.type is None or a.constitution is None:
        out["DB-VL-002"] = Check("DB-VL-002", "pending")
    elif a.constitution in set(p.get("excluded_applicants") or []) or a.constitution != "individual" \
            or a.type not in p["applicant_types"]:
        out["DB-VL-002"] = Check("DB-VL-002", "fail", observed=a.constitution, limit="individual")
    else:
        out["DB-VL-002"] = Check("DB-VL-002", "pass")

    p = P("DB-VL-003")
    # Week 8 S5: whose age counts comes from params.age_basis (see _age_tested; 4 Dec, B08: youngest earning family
    # member), each person held to the maturity limit for his own type; the entry age is the applicant's.
    tested, b = _age_tested(f, p, P(p["age_basis_min_income_rule"]) if p.get("age_basis_min_income_rule") else None)
    def vl_limit(x):
        return p["max_age_at_maturity"]["salaried" if x.type == "salaried" else "self_employed"]
    if a.age is None or b is None or any(x.age is None or x.type is None for x in tested) or L.tenure_months is None:
        out["DB-VL-003"] = Check("DB-VL-003", "pending")
    else:
        yrs = L.tenure_months / 12
        w = max(tested, key=lambda x: x.age + yrs - vl_limit(x))
        limit, mat = vl_limit(w), w.age + yrs
        st = "pass" if a.age >= p["min_entry_age"] and mat <= limit + 1e-9 else "fail"
        kind = "youngest earning family co-applicant" if p.get("age_basis") == "youngest_family_earner" and w is b \
            else "oldest earning co-applicant" if w is b else "earning co-applicant"
        note = (f"age of the {kind} ({w.relationship or 'co-applicant'}, {w.age}), not the applicant ({a.age})"
                if w is not a else "")
        to = int((limit - w.age) * 12)
        fix = ({"change": "loan.tenure_months", "to": to, "text": f"Tenure of {to} months or less"}
               if st == "fail" and to >= P("DB-VL-009")["min_tenure_months"] else None)   # no tenure below the minimum
        out["DB-VL-003"] = Check("DB-VL-003", st, observed=round(mat, 2), limit=limit, note=note,
                                 excess=round(mat - limit, 2) if st == "fail" else None, dev_key="age_years", fix=fix)

    p = P("DB-VL-004")
    s = p["salaried" if a.type == "salaried" else "self_employed"] if a.type else None
    annual = (_income(f) or 0) * 12 if _income(f) is not None else None
    if s is None or annual is None:
        out["DB-VL-004"] = Check("DB-VL-004", "pending")
    elif a.type == "salaried" and (a.total_experience_years is None or a.current_employer_months is None):
        out["DB-VL-004"] = Check("DB-VL-004", "pending")
    elif a.type == "salaried" and (a.total_experience_years < s["min_total_experience_years"]
                                   or a.current_employer_months < 12 * s["min_current_employer_years"]):
        out["DB-VL-004"] = Check("DB-VL-004", "fail", note="experience below the minimum")
    elif a.type != "salaried" and (a.business_vintage_years is None or a.itr_years is None):
        out["DB-VL-004"] = Check("DB-VL-004", "pending")
    elif a.type != "salaried" and (a.business_vintage_years < s["min_business_vintage_years"] or a.itr_years < s["itr_years"]):
        out["DB-VL-004"] = Check("DB-VL-004", "fail", note="vintage / ITR years below the minimum")
    elif annual < s["min_net_annual_income"]:
        out["DB-VL-004"] = Check("DB-VL-004", "fail", observed=annual, limit=s["min_net_annual_income"],
                                 excess=round(100 * (1 - annual / s["min_net_annual_income"]), 2),
                                 dev_key="income_below_min_pct")
    else:
        out["DB-VL-004"] = Check("DB-VL-004", "pass", observed=annual, limit=s["min_net_annual_income"])

    out["DB-VL-005"] = _score("DB-VL-005", a.credit_score, P("DB-VL-005"))

    p = P("DB-VL-006")
    inc = _income(f)
    if L.amount is None or inc is None or a.type is None:
        out["DB-VL-006"] = Check("DB-VL-006", "pending")
    else:
        mult = p["income_multiple"]
        cap_income = mult["salaried_x_nmi"] * inc if a.type == "salaried" else mult["self_employed_x_annual_income"] * inc * 12
        if L.amount < p["min_amount"]:
            out["DB-VL-006"] = Check("DB-VL-006", "fail", observed=L.amount, limit=p["min_amount"], note="below minimum")
        elif L.amount > p["max_amount"]:
            out["DB-VL-006"] = Check("DB-VL-006", "fail", observed=L.amount, limit=p["max_amount"],
                                     excess=round(100 * (L.amount / p["max_amount"] - 1), 2), dev_key="amount_above_max_pct")
        elif L.amount > cap_income:
            out["DB-VL-006"] = Check("DB-VL-006", "fail", observed=L.amount, limit=round(cap_income),
                                     excess=round(100 * (L.amount / cap_income - 1), 2), dev_key="income_multiple_pct")
        else:
            out["DB-VL-006"] = Check("DB-VL-006", "pass", observed=L.amount, limit=round(cap_income))

    p = P("DB-VL-007")
    on_road = _on_road(v, p["on_road_includes"]) if v else None
    if on_road is None or L.amount is None:
        out["DB-VL-007"] = Check("DB-VL-007", "pending")
    else:
        cap = math.floor(p["max_finance_pct_of_on_road"] * on_road + 1e-6)
        st = "pass" if L.amount <= cap else "fail"
        not_fin = {k: getattr(v, k, None) for k in ("accessories", "extended_warranty", "maintenance_package", "tcs")
                   if getattr(v, k, None)}
        out["DB-VL-007"] = Check("DB-VL-007", st, observed=L.amount, limit=cap,
                                 note=f"on-road {_rupees(on_road)} without {', '.join(_ITEM.get(k, k) for k in p['not_financed'])}"
                                      + ("; on the invoice and not financed: "
                                         + ", ".join(f"{_ITEM.get(k, k)} {_rupees(x)}" for k, x in not_fin.items())
                                         if not_fin else ""),
                                 fix={"change": "loan.amount", "to": cap,
                                      "text": f"Reduce the loan to {_rupees(cap)} "
                                              f"({int(100 * p['max_finance_pct_of_on_road'])}% of the on-road price "
                                              f"{_rupees(on_road)}, without TCS and other items not financed)"}
                                 if st == "fail" else None)

    p = P("DB-VL-008")
    obl = _obligations(f, p["card_outstanding_pct_as_emi"])
    if None in (inc, obl, L.amount, L.rate_pa, L.tenure_months) or not inc:
        out["DB-VL-008"] = Check("DB-VL-008", "pending")
    else:
        foir = 100 * (emi(L.amount, L.rate_pa, L.tenure_months) + obl) / inc
        cap = round(100 * _band(p["foir_bands"], inc, "max_nmi", "max_foir"), 2)
        st = "pass" if foir <= cap + 1e-9 else "fail"
        out["DB-VL-008"] = Check("DB-VL-008", st, observed=round(foir, 1), limit=cap,
                                 excess=round(foir - cap, 2) if st == "fail" else None, dev_key="foir_pp")

    p = P("DB-VL-009")
    if L.tenure_months is None:
        out["DB-VL-009"] = Check("DB-VL-009", "pending")
    else:
        st = "pass" if p["min_tenure_months"] <= L.tenure_months <= p["max_tenure_months"] else "fail"
        out["DB-VL-009"] = Check("DB-VL-009", st, observed=L.tenure_months, limit=p["max_tenure_months"],
                                 fix={"change": "loan.tenure_months", "to": p["max_tenure_months"],
                                      "text": f"Tenure of {p['max_tenure_months']} months or less"}
                                 if st == "fail" and L.tenure_months > p["max_tenure_months"] else None)
    return out

# ---------------------------------------------------------------- deviations, status, fixes
def deviations(checks: dict[str, Check], pol: Policy, gov_id: str) -> tuple[list[str], Check]:
    """Turn fails into deviations where the governance rule in force allows it. Returns (deviation ids, gov check)."""
    g = pol.params(gov_id)
    allowed, prohibited = g.get("allowed") or {}, set(g.get("prohibited_rule_ids") or [])
    maxdev = g.get("max_deviations_per_loan", g.get("max_deviations"))
    devs = []
    for rid, c in checks.items():
        if c.status != "fail" or rid in prohibited or c.dev_key not in allowed or c.excess is None:
            continue
        room = allowed[c.dev_key]
        if c.dev_key == "score_floor":                   # floor is a score, not a distance
            ok = c.observed >= room
        else:
            ok = c.excess <= room + 1e-9
        if ok:
            c.status, c.approver, c.fix = "deviation", g["approver"], None
            c.note = (c.note + "; " if c.note else "") + f"deviation allowed by {gov_id} ({c.dev_key} {room})"
            devs.append(rid)
        else:
            c.note = (c.note + "; " if c.note else "") + f"beyond the deviation limit ({c.dev_key} {room})"
    gov = Check(gov_id, "pass" if len(devs) <= maxdev else "fail", observed=len(devs), limit=maxdev)
    return devs, gov

def confirm_of(product: str, checks) -> list[dict]:
    """Judgement checks still undecided: the officer must settle them before submission (ADR-005)."""
    def st(c):
        return c["status"] if isinstance(c, dict) else c.status
    def note(c):
        return c["note"] if isinstance(c, dict) else c.note
    return [{"id": f"confirm:{rid}", "rule_id": rid, "note": note(checks[rid])}
            for rid in JUDGEMENT.get(product, ()) if rid in checks and st(checks[rid]) == "needs_judgement"]

def status_of(pend, checks, confirm=()) -> str:
    """Order: a failure -> Not Eligible, even with items missing (Anurag, 3 Dec 2026, B03: collecting documents
    cannot cure it; the missing items are still listed); something missing -> Query; a judgement the officer must
    settle -> Query; deviations -> approval required; else Eligible. A check fails only on facts on the file: a
    shortfall a missing item could still cure is "pending" (e.g. DB-HL-005 with the second year's ITR to come)."""
    if any((c["status"] if isinstance(c, dict) else c.status) == "fail" for c in checks.values()):
        return NE
    if [p for p in pend if (p["stage"] if isinstance(p, dict) else p.stage) == "pre_submission"]:
        return Q
    if confirm:
        return Q
    if any(c.status == "deviation" for c in checks.values()):
        return DEV
    return OK

def run(f: LoanFile, rules=None, as_on: datetime.date | None = None, _fixing=True) -> Report:
    rules = rules or SnapshotRules()
    if as_on:
        f = f.model_copy(update={"as_on": as_on})
    pol = rules.in_force(f.product, f.as_on)
    pend = pending(f)
    if pol is None:
        return Report(f.file_id, f.product, f.as_on.isoformat(), None, Q if pend else NE, [p.dict() for p in pend], {},
                      [], None, notices=[f"No {f.product} policy in force on {f.as_on}: checks cannot run"])
    if f.product == "home_loan":
        checks = hl_checks(f, pol)
    elif f.product == "vehicle_loan":
        checks = car_checks(f, pol)
    else:
        raise NotImplementedError("LAP checks: Week 9")
    gov_id = GOVERNANCE[f.product]
    devs, gov = deviations(checks, pol, gov_id)
    checks[gov_id] = gov
    for rid, c in checks.items():                        # cite the version in force for every result
        r = pol.rule(rid)
        c.policy_version, c.effective_from, c.rbi_ref, c.link = r["policy_version"], r["effective_from"], r["rbi_ref"], r["link"]
    conf = confirm_of(f.product, checks)
    st = status_of(pend, checks, conf)
    fixes = []
    if st == NE and _fixing:
        fixes = _fixes(f, rules, checks, gov, devs)
    opts = options(f, rules, pol, checks, devs) if _fixing else []
    approver = pol.params(gov_id)["approver"] if st == DEV else None
    return Report(f.file_id, f.product, f.as_on.isoformat(), pol.version, st, [p.dict() for p in pend],
                  {k: asdict(v) for k, v in checks.items()}, devs, approver, fixes,
                  [f"{f.product} policy v{pol.version} is a {pol.status}"] if pol.status != "approved" else [], conf,
                  options=opts)

def _apply(f: LoanFile, change: str, to) -> LoanFile:
    d = f.model_dump()
    if change.startswith("applicants[*]."):
        for a in d["applicants"]:
            a[change.split(".", 1)[1]] = to
    else:
        obj = d
        *path, last = change.split(".")
        for k in path:
            obj = obj[k]
        obj[last] = to
    return LoanFile.model_validate(d)

def _fixes(f, rules, checks, gov, devs) -> list[dict]:
    """One fix per failing check; each is RE-CHECKED: applying it must clear that failure. Too many deviations: try
    the tenure fix (the one change that can remove a deviation without touching the customer's profile)."""
    out = []
    for rid, c in checks.items():
        if c.status == "fail" and c.fix:
            after = run(_apply(f, c.fix["change"], c.fix["to"]), rules, _fixing=False)
            if after.checks[rid]["status"] in ("pass", "deviation"):
                sf = [k for k, x in after.checks.items() if x["status"] == "fail"]     # B03: say what still fails
                out.append({"rule_id": rid, **c.fix, "rechecked": after.status, **({"still_failing": sf} if sf else {})})
    if gov.status == "fail":
        tenure_dev = next((r for r in devs if checks[r].dev_key == "tenure_years"), None)
        if tenure_dev:
            mx = int(checks[tenure_dev].limit * 12)
            after = run(_apply(f, "loan.tenure_months", mx), rules, _fixing=False)
            if after.checks[gov.rule_id]["status"] == "pass":
                out.append({"rule_id": gov.rule_id, "change": "loan.tenure_months", "to": mx,
                            "text": f"{len(devs)} deviations; at most {gov.limit} allowed. A tenure of {mx // 12} years "
                                    f"leaves {len(after.deviations)} ({', '.join(after.deviations)})",
                            "rechecked": after.status})
    return out
