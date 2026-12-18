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
GOVERNANCE = {"home_loan": "DB-HL-030", "vehicle_loan": "DB-VL-020", "lap": "DB-LAP-019"}
# Judgement rules (Week 8 S3, ADR-005): code decides what the file's fields can; when the officer's notes must be read,
# the check is "needs_judgement" here and the workflow asks 1A /v1/answer (precheck/judge.py). A judgement check that
# stays "needs_judgement" is a question the OFFICER must settle before submission ("officer to confirm"), so the file
# cannot be Eligible: status Query. (Not the same as the NTC score's needs_judgement, which is credit's call.)
JUDGEMENT = {"home_loan": ("DB-HL-001", "DB-HL-002"), "lap": ("DB-LAP-001", "DB-LAP-015")}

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
    advice: str | None = None          # Week 9 S4: a next step 1B cannot re-check (e.g. a takeover, DB-HL-034)
    working: str = ""                  # Week 10 S3 (officers' re-test): the arithmetic behind observed / limit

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

def _foir_working(f, e, obl, inc, rent=0.0) -> str:
    """'(EMI Rs 52,069 + other EMIs Rs 15,000) ÷ income Rs 1,20,000 a month' (Week 10 S3: officers recomputed FOIR
    by hand to trust it)."""
    cards = sum(a.card_outstanding or 0 for a in f.applicants)
    emis = sum(a.existing_emis or 0 for a in f.applicants)
    parts = [f"EMI {_rupees(e)}"] + ([f"other EMIs {_rupees(emis)}"] if emis else []) + \
            ([f"card outstanding counted {_rupees(obl - emis)}"] if cards and obl > emis else [])
    earners = len(_earners(f))
    inc_txt = f"income {_rupees(inc)} a month" + (f" ({earners} earners)" if earners > 1 else "")
    if rent:
        inc_txt += f" + 75% of the rent {_rupees(rent)}"
    return f"({' + '.join(parts)}) ÷ {inc_txt}"

_ITEM = {"accessories": "accessories", "extended_warranty": "extended warranty",
         "maintenance_package": "maintenance package", "tcs": "TCS"}     # words for the officer's report

def _on_road(v, includes):
    names = {"first_year_insurance": "insurance_first_year"}
    vals = [getattr(v, names.get(k, k)) for k in includes]
    return None if any(x is None for x in vals) else sum(vals)

# ---------------------------------------------------------------- shared by home loan and LAP (same rule shape)
def _age_check(rid: str, f: LoanFile, P, years, min_tenure_months: int = 1) -> "Check":
    """Maturity age (entry age too): DB-HL-004 / DB-LAP-003. Whose age counts: params.age_basis (_age_tested)."""
    p, a = P(rid), f.primary()
    m = p["max_age_at_maturity"]
    tested, b = _age_tested(f, p, P(p["age_basis_min_income_rule"]) if p.get("age_basis_min_income_rule") else None)
    def hl_limit(x):                                         # a co-applicant's pension not stated: the lower limit
        return (m["salaried_pension"] if x.pension_earning else m["salaried_non_pension"]) if x.type == "salaried" \
            else m["self_employed"]
    if a.age is None or years is None or b is None or any(x.age is None or x.type is None for x in tested) or any(
            x.role == "primary" and x.type == "salaried" and x.pension_earning is None
            and x.age + years > m["salaried_non_pension"] for x in tested):
        return Check(rid, "pending")
    elif a.age < p["min_entry_age"]:
        return Check(rid, "fail", observed=a.age, limit=p["min_entry_age"], note="entry age")
    else:
        w = max(tested, key=lambda x: x.age + years - hl_limit(x))       # the person furthest over (or least under)
        limit, mat = hl_limit(w), w.age + years
        st = "pass" if mat <= limit + 1e-9 else "fail"
        note = (f"age of the youngest earning family co-applicant ({b.relationship}, {b.age}), not the applicant "
                f"({a.age})" if w is b and b is not a else
                f"age of the earning co-applicant ({w.relationship or 'co-applicant'}, {w.age})" if w is not a else "")
        to = int((limit - w.age) * 12)
        return Check(rid, st, observed=round(mat, 2), limit=limit, note=note,
                                 excess=round(mat - limit, 2) if st == "fail" else None, dev_key="age_years",
                                 fix={"change": "loan.tenure_months", "to": to,
                                      "text": f"Tenure of {to} months or less: repaid by age {limit}"}
                                 if st == "fail" and to >= min_tenure_months else None)   # LAP: 36 months


def _income_check(rid: str, a, p) -> "Check":
    """Income, experience / vintage and ITR years: DB-HL-005 / DB-LAP-004 (ITR: Anurag, 3-4 Dec 2026)."""
    if a.type is None:
        return Check(rid, "pending")
    elif a.type == "salaried":
        s = p["salaried"]
        if None in (a.net_monthly_income, a.total_experience_years, a.current_employer_months):
            return Check(rid, "pending")
        elif a.total_experience_years < s["min_total_experience_years"] or \
                a.current_employer_months < s["min_current_employer_months"]:
            return Check(rid, "fail", note="experience below the minimum")
        elif a.net_monthly_income < s["min_net_monthly_income"]:
            short = 100 * (1 - a.net_monthly_income / s["min_net_monthly_income"])
            return Check(rid, "fail", observed=a.net_monthly_income, limit=s["min_net_monthly_income"],
                                     excess=round(short, 2), dev_key="income_below_min_pct")
        else:
            return Check(rid, "pass", observed=a.net_monthly_income, limit=s["min_net_monthly_income"])
    else:
        s = p["self_employed"]
        if None in (a.annual_income_itr, a.business_vintage_years, a.itr_years):
            return Check(rid, "pending")
        elif a.business_vintage_years < s["min_business_vintage_years"]:
            return Check(rid, "fail", observed={"vintage": a.business_vintage_years, "itr": a.itr_years},
                                     limit={"vintage": s["min_business_vintage_years"], "itr": s["itr_years"]})
        elif a.itr_years < s["itr_years"]:
            # Anurag, 3 Dec 2026 (B03): one year short -> ask for the missing year first; a deviation only if the
            # customer cannot produce it. A shortfall the customer can still cure is pending, never a failure.
            short = s["itr_years"] - a.itr_years
            obs, lim = {"vintage": a.business_vintage_years, "itr": a.itr_years}, {"vintage": s["min_business_vintage_years"], "itr": s["itr_years"]}
            if short == 1 and a.second_itr_obtainable is None:
                return Check(rid, "pending", observed=obs, limit=lim,
                                         note="ITR for 1 year: the officer asks whether the customer can produce the second year's")
            elif short == 1 and a.second_itr_obtainable:
                return Check(rid, "pending", observed=obs, limit=lim,
                                         note="second year's ITR to be collected")
            elif a.annual_income_itr < s["min_annual_income"]:
                return Check(rid, "fail", observed=obs, limit=lim,
                                         note="ITR short and income below the minimum")
            else:
                return Check(rid, "fail", observed=obs, limit=lim, excess=short,
                                         dev_key="itr_years_short", note=f"ITR for {a.itr_years} year(s) of {s['itr_years']}"
                                         + ("; the customer cannot produce the second year's" if short == 1 else ""))
        elif a.annual_income_itr < s["min_annual_income"]:
            short = 100 * (1 - a.annual_income_itr / s["min_annual_income"])
            return Check(rid, "fail", observed=a.annual_income_itr, limit=s["min_annual_income"],
                                     excess=round(short, 2), dev_key="income_below_min_pct")
        else:
            return Check(rid, "pass", observed=a.annual_income_itr, limit=s["min_annual_income"])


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

    out["DB-HL-004"] = _age_check("DB-HL-004", f, P, years)
    out["DB-HL-005"] = _income_check("DB-HL-005", a, P("DB-HL-005"))

    out["DB-HL-007"] = _scores("DB-HL-007", f, P("DB-HL-007"))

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
    composite = L.purpose == "plot_plus_construction"         # Week 9 S4 (DB-HL-032; Anurag, 8 Dec 2026)
    c32 = "DB-HL-032" in pol.rules
    if composite:
        if pr is None or pr.plot_price is None or pr.construction_estimate is None:
            out["DB-HL-010"] = Check("DB-HL-010", "pending",
                                     note="needs the plot price and the valuer's construction estimate"); cost = None
        else:
            cost = pr.plot_price + pr.construction_estimate
            out["DB-HL-010"] = Check("DB-HL-010", "pass", observed=cost,
                                     note="plot price plus the valuer's construction estimate; stamp duty and "
                                          "registration on the plot not counted" + (" (DB-HL-032)" if c32 else ""))
    elif pr is None or pr.cost is None or pr.stamp_duty_registration is None:
        out["DB-HL-010"] = Check("DB-HL-010", "pending"); cost = None
    else:
        incl = pr.cost <= p10["stamp_duty_inclusion_max_property_cost"]
        cost = pr.cost + (pr.stamp_duty_registration if incl else 0)
        out["DB-HL-010"] = Check("DB-HL-010", "pass", observed=cost,
                                 note="stamp duty included (cost up to the limit)" if incl else "stamp duty excluded")
    p = P("DB-HL-009")
    lower = p.get("value_basis") == "lower_of_cost_and_valuer_market_value" and not composite
    if cost is None or L.amount is None or (lower and pr.market_value is None):
        out["DB-HL-009"] = Check("DB-HL-009", "pending",
                                 note="needs the valuer's market value (value basis from this version)" if lower else "")
    else:
        base = min(cost, pr.market_value) if lower else cost
        cap = _band(p["ltv_bands"], L.amount, "max_loan", "max_ltv")
        ltv = L.amount / base
        st = "pass" if ltv <= cap + 1e-12 else "fail"
        out["DB-HL-009"] = Check("DB-HL-009", st, observed=round(100 * ltv, 2), limit=round(100 * cap, 2),
                                 note=("on plot price plus the valuer's construction estimate" if composite else
                                       "on the lower of cost and valuer's value" if lower else "on property cost"),
                                 working=f"{_rupees(L.amount)} ÷ {_rupees(base)}"
                                         + (f" (lower of cost {_rupees(cost)} and valuer {_rupees(pr.market_value)})"
                                            if lower else "")
                                         + _ltv_max(p["ltv_bands"], cap, base))
        if st == "fail":
            best = _max_loan_by_band(p["ltv_bands"], base)
            out["DB-HL-009"].fix = {"change": "loan.amount", "to": best,
                                    "text": f"Reduce the loan to {_rupees(best)} (LTV band on {_rupees(base)}; "
                                            f"no deviation on LTV)"}

    if composite and c32:                                     # DB-HL-032: the plot part's cap, shown, not asked
        if cost is None or L.amount is None:
            out["DB-HL-032"] = Check("DB-HL-032", "pending")
        else:                                                 # (Anurag, 8 Dec: 1B works it out; fixed at sanction)
            cap = _band(P("DB-HL-009")["ltv_bands"], L.amount, "max_loan", "max_ltv")
            plot_max = min(L.amount, math.floor(cap * pr.plot_price + 1e-6))
            out["DB-HL-032"] = Check("DB-HL-032", "pass", observed=cost,
                                     note=f"of the loan, at most {_rupees(plot_max)} against the plot ({round(100 * cap):g}% "
                                          f"of the plot price {_rupees(pr.plot_price)}), disbursed first; the rest in "
                                          "stages as construction progresses (DB-HL-026)")

    if "DB-HL-033" in pol.rules and pr is not None and pr.type == "builder_floor":   # Week 9 S4: one floor
        t, acc = pr.own_title_with_land_share, pr.independent_access
        lack = [w for w, v in (("its own sale deed with a share in the land", t), ("independent access", acc))
                if v is False]
        if lack:
            out["DB-HL-033"] = Check("DB-HL-033", "fail", observed="floor without " + " or ".join(lack),
                                     limit="its own sale deed with a share in the land, and independent access",
                                     note="a floor without separate title or access is not financed")
        elif None in (t, acc):
            out["DB-HL-033"] = Check("DB-HL-033", "pending", note="officer to confirm the floor's title and access")
        else:
            out["DB-HL-033"] = Check("DB-HL-033", "pass", observed="own sale deed with land share; independent access",
                                     note="the sanctioned plan must cover the floor (DB-HL-020)")

    if "DB-HL-034" in pol.rules and L.purpose == "construction" and pr is not None \
            and pr.existing_house_on_land is not False:            # Week 9 S4: a second house on the same land
        ch = pr.land_charge
        if pr.existing_house_on_land is None or ch is None:
            out["DB-HL-034"] = Check("DB-HL-034", "pending", note="officer to confirm the land and any mortgage on it")
        elif ch == "none":
            out["DB-HL-034"] = Check("DB-HL-034", "pass", observed="second house; land not mortgaged",
                                     note="the sanctioned plan must cover the second building (DB-HL-020)")
        elif ch == "other_lender":                            # Anurag, 8 Dec: Not Eligible, with the takeover advice
            out["DB-HL-034"] = Check(
                "DB-HL-034", "fail", observed="land mortgaged to another lender",
                limit="that loan taken over by Demo Bank first (no shared or second charge)",
                note="Demo Bank does not share the security through a pari passu or second charge",
                advice="Take over the existing loan from the other lender first (DB-HL-001), so both loans are with "
                       "Demo Bank; then the second house can be financed as additional finance. The pre-check cannot "
                       "re-check a takeover.")
        elif pr.existing_loan_outstanding is None or pr.combined_value is None or L.amount is None:
            out["DB-HL-034"] = Check("DB-HL-034", "pending")
        else:                                                 # Anurag, 8 Dec: outstanding + value of land and both
            bands = P("DB-HL-009")["ltv_bands"]               # buildings; band by the two loans together
            total = pr.existing_loan_outstanding + L.amount
            cap = _band(bands, total, "max_loan", "max_ltv")
            ltv = total / pr.combined_value
            st = "pass" if ltv <= cap + 1e-12 else "fail"
            out["DB-HL-034"] = Check("DB-HL-034", st, observed=round(100 * ltv, 2), limit=round(100 * cap, 2),
                                     note=f"both loans ({_rupees(total)}) on the land and both buildings "
                                          f"({_rupees(pr.combined_value)}); additional finance")
            new = _max_loan_by_band(bands, pr.combined_value) - pr.existing_loan_outstanding
            if st == "fail" and new > 0:
                out["DB-HL-034"].fix = {"change": "loan.amount", "to": new,
                                        "text": f"Reduce the new loan to {_rupees(new)} (both loans within the LTV "
                                                f"band on {_rupees(pr.combined_value)}; no deviation on LTV)"}

    p = P("DB-HL-011")                                       # FOIR
    inc, obl = _income(f), _obligations(f, p["card_outstanding_pct_as_emi"])
    if None in (inc, obl, L.amount, L.rate_pa, L.tenure_months) or not inc:
        out["DB-HL-011"] = Check("DB-HL-011", "pending")
    else:
        foir = 100 * (emi(L.amount, L.rate_pa, L.tenure_months) + obl) / inc
        cap = round(100 * _band(p["foir_bands"], inc, "max_nmi", "max_foir"), 2)
        st = "pass" if foir <= cap + 1e-9 else "fail"
        out["DB-HL-011"] = Check("DB-HL-011", st, observed=round(foir, 1), limit=cap,
                                 excess=round(foir - cap, 2) if st == "fail" else None, dev_key="foir_pp",
                                 working=_foir_working(f, emi(L.amount, L.rate_pa, L.tenure_months), obl, inc))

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

def _scores(rid, f, p) -> "Check":
    """Every applicant's score against the minimum (Anurag, 18 Dec 2026: a co-applicant meets the same rule as the primary).
    The worst decides: a fail no deviation can cover, then the lowest score, then a missing score, then no credit history.
    When all pass, the primary's score is shown, as before."""
    order = ("fail", "pending", "needs_judgement", "pass")
    worst, who = None, None
    for i, a in enumerate(f.applicants):
        c = _score(rid, a.credit_score, p)
        key = (order.index(c.status) - (c.status == "fail" and c.dev_key is None), -(c.excess or 0), i)
        if worst is None or key < worst[0]:
            worst, who = (key, c), a
    c = worst[1]
    if who.role != "primary" and c.status != "pass":
        c.note = (f"co-applicant ({who.relationship or 'co-applicant'})" + (f": {c.note}" if c.note else ""))
    return c

def _score(rid, score, p):
    if score is None:
        return Check(rid, "pending")
    if score == -1 and p.get("ntc_allowed") is False:  # LAP: no credit history is not eligible (DB-LAP-005)
        return Check(rid, "fail", observed="no credit history (NTC)", limit=p["min_score"],
                     note="applicants with no credit history are not eligible")
    if score == -1:
        return Check(rid, "needs_judgement", observed="no credit history (NTC)", note="NTC rules: officer and credit")
    if score >= p["min_score"]:
        return Check(rid, "pass", observed=score, limit=p["min_score"])
    return Check(rid, "fail", observed=score, limit=p["min_score"], excess=p["min_score"] - score, dev_key="score_floor")

def _ltv_max(bands, cap, base) -> str:
    """'; 80% of Rs 80,00,000 = Rs 64,00,000', or, when the largest loan sits in another band (near a band edge,
    F02b), '; largest loan within the LTV bands on Rs 33,33,334: Rs 30,00,000'."""
    best = _max_loan_by_band(bands, base)
    if not best:
        return ""
    if best == math.floor(cap * base + 1e-6):
        return f"; {100 * cap:g}% of {_rupees(base)} = {_rupees(best)}"
    return f"; largest loan within the LTV bands on {_rupees(base)}: {_rupees(best)}"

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

# ---------------------------------------------------------------- LAP checks (Week 9 S2; Anurag's decisions 4 Dec 2026)
def lap_checks(f: LoanFile, pol: Policy) -> dict[str, Check]:
    """Loan against property v1.0. Same shape as the home loan where the rules are the same (age, income / ITR,
    amount, FOIR); LAP's own: LTV on the bank valuer's market value by residential / commercial use, rent at 75% in
    FOIR income, tenure 3-15 years (not deviable), no-credit-history not eligible, owners on the loan, and excluded
    properties. Judgement checks (the officer's notes): DB-LAP-001 prohibited use, DB-LAP-015 excluded property."""
    P, a, L, pr, out = pol.params, f.primary(), f.loan, f.property, {}
    years = L.tenure_months / 12 if L.tenure_months else None
    notes = bool(f.notes and f.notes.strip())

    purposes = P("DB-LAP-001").get("purposes") or []    # personal, own_business, takeover (schema = this list)
    if L.purpose is None:
        out["DB-LAP-001"] = Check("DB-LAP-001", "pending")
    elif L.purpose not in purposes:
        out["DB-LAP-001"] = Check("DB-LAP-001", "fail", observed=L.purpose, limit=purposes)
    elif notes:
        out["DB-LAP-001"] = Check("DB-LAP-001", "needs_judgement", observed=L.purpose,
                                  note="purpose on the file is allowed; the officer's notes need reading")
    else:
        out["DB-LAP-001"] = Check("DB-LAP-001", "pass", observed=L.purpose)

    p = P("DB-LAP-002")                                   # applicants, and every owner on the loan
    excluded = set(p.get("excluded_applicants") or [])
    bad = [x.constitution for x in f.applicants if x.constitution and x.constitution != "individual"]
    rel = set(p.get("owner_relationships") or [])
    odd = [x.relationship for x in f.applicants if x.role != "primary" and x.co_owner and x.relationship not in rel]
    owners = pr.all_owners_on_loan if pr is not None else None
    if a.type is None or a.constitution is None:
        out["DB-LAP-002"] = Check("DB-LAP-002", "pending")
    elif bad or a.type not in p["applicant_types"]:
        out["DB-LAP-002"] = Check("DB-LAP-002", "fail", observed=bad or a.type, limit="individual",
                                  note="excluded by params" if set(bad) & excluded else "individuals only")
    elif odd:
        out["DB-LAP-002"] = Check("DB-LAP-002", "fail", observed=odd, limit=sorted(rel - {"self"}),
                                  note="a co-owner who is not the applicant's spouse, parent, son, daughter or sibling")
    elif owners is False:
        out["DB-LAP-002"] = Check("DB-LAP-002", "fail", observed="an owner of the property is not on the loan",
                                  note="officer confirms not every owner of the property is an applicant or co-applicant")
    elif owners is None:
        out["DB-LAP-002"] = Check("DB-LAP-002", "pending", note="owners on the loan not yet confirmed by the officer")
    else:
        out["DB-LAP-002"] = Check("DB-LAP-002", "pass", observed=a.constitution)

    lo_t, hi_t = int(P("DB-LAP-009")["min_tenure_years"] * 12), int(P("DB-LAP-009")["max_tenure_years"] * 12)
    out["DB-LAP-003"] = _age_check("DB-LAP-003", f, P, years, min_tenure_months=lo_t)
    out["DB-LAP-004"] = _income_check("DB-LAP-004", a, P("DB-LAP-004"))
    out["DB-LAP-005"] = _scores("DB-LAP-005", f, P("DB-LAP-005"))

    p = P("DB-LAP-006")                                   # amount
    if L.amount is None:
        out["DB-LAP-006"] = Check("DB-LAP-006", "pending")
    elif L.amount < p["min_amount"]:
        out["DB-LAP-006"] = Check("DB-LAP-006", "fail", observed=L.amount, limit=p["min_amount"], note="below minimum")
    elif L.amount > p["max_amount"]:
        out["DB-LAP-006"] = Check("DB-LAP-006", "fail", observed=L.amount, limit=p["max_amount"],
                                  excess=round(100 * (L.amount / p["max_amount"] - 1), 2), dev_key="amount_above_max_pct")
    else:
        out["DB-LAP-006"] = Check("DB-LAP-006", "pass", observed=L.amount)

    p = P("DB-LAP-007")                                   # LTV on the bank valuer's market value, by use
    if pr is None or pr.market_value is None or pr.use is None or L.amount is None:
        out["DB-LAP-007"] = Check("DB-LAP-007", "pending", note="needs the valuer's market value and the property's use")
    else:
        bands = p[pr.use]
        cap = _band(bands, L.amount, "max_loan", "max_ltv")
        ltv = L.amount / pr.market_value
        st = "pass" if ltv <= cap + 1e-12 else "fail"
        out["DB-LAP-007"] = Check("DB-LAP-007", st, observed=round(100 * ltv, 2), limit=round(100 * cap, 2),
                                  note=f"{pr.use} property, on the valuer's market value",
                                  working=f"{_rupees(L.amount)} ÷ valuer {_rupees(pr.market_value)}"
                                          + _ltv_max(bands, cap, pr.market_value))
        if st == "fail":
            best = _max_loan_by_band(bands, pr.market_value)
            out["DB-LAP-007"].fix = {"change": "loan.amount", "to": best,
                                     "text": f"Reduce the loan to {_rupees(best)} ({pr.use} LTV on the valuer's "
                                             f"{_rupees(pr.market_value)}; no deviation on LTV)"}

    p = P("DB-LAP-008")                                   # FOIR; rent at 75% when counted (lease + 6 months' credits)
    inc, obl = _income(f), _obligations(f, p["card_outstanding_pct_as_emi"])
    rent = None
    if pr is not None and pr.rental_income_counted:
        rent = None if pr.rental_income_monthly is None else p["rental_income"]["share_counted"] * pr.rental_income_monthly
    elif pr is not None and pr.rental_income_counted is False:
        rent = 0.0
    if None in (inc, obl, rent, L.amount, L.rate_pa, L.tenure_months) or not (inc + rent):
        out["DB-LAP-008"] = Check("DB-LAP-008", "pending")
    else:
        nmi = inc + rent
        foir = 100 * (emi(L.amount, L.rate_pa, L.tenure_months) + obl) / nmi
        cap = round(100 * _band(p["foir_bands"], nmi, "max_nmi", "max_foir"), 2)
        st = "pass" if foir <= cap + 1e-9 else "fail"
        out["DB-LAP-008"] = Check("DB-LAP-008", st, observed=round(foir, 1), limit=cap,
                                  excess=round(foir - cap, 2) if st == "fail" else None, dev_key="foir_pp",
                                  note=f"income includes 75% of the rent, {_rupees(rent)} a month" if rent else "",
                                  working=_foir_working(f, emi(L.amount, L.rate_pa, L.tenure_months), obl, inc, rent))

    if L.tenure_months is None:                           # tenure 3-15 years, not deviable (2 Dec)
        out["DB-LAP-009"] = Check("DB-LAP-009", "pending")
    else:
        st = "pass" if lo_t <= L.tenure_months <= hi_t else "fail"
        out["DB-LAP-009"] = Check("DB-LAP-009", st, observed=round(L.tenure_months / 12, 2), limit=hi_t // 12,
                                  note="" if st == "pass" else f"tenure must be {lo_t // 12} to {hi_t // 12} years",
                                  fix={"change": "loan.tenure_months", "to": hi_t,
                                       "text": f"Tenure of {hi_t // 12} years or less"}
                                  if L.tenure_months > hi_t else None)

    # DB-LAP-015: excluded properties. By code: the type (plot), under construction, the officer's colony answer;
    # the rest (litigation, another lender's charge, special-use) only the notes can show -> judgement
    if pr is None or pr.type is None or pr.under_construction is None:
        out["DB-LAP-015"] = Check("DB-LAP-015", "pending")
    elif pr.type == "plot":
        out["DB-LAP-015"] = Check("DB-LAP-015", "fail", observed="vacant plot", note="vacant plots are not accepted")
    elif pr.under_construction:
        out["DB-LAP-015"] = Check("DB-LAP-015", "fail", observed="under construction",
                                  note="only completed property is accepted")
    elif pr.colony_authorised is False:
        out["DB-LAP-015"] = Check("DB-LAP-015", "fail", observed="colony not authorised or not regularised",
                                  note="officer confirms the colony is not authorised, or not regularised with charges paid")
    elif pr.colony_authorised is None:
        out["DB-LAP-015"] = Check("DB-LAP-015", "pending", note="colony not yet confirmed by the officer")
    elif notes:
        out["DB-LAP-015"] = Check("DB-LAP-015", "needs_judgement",
                                  note="completed property; the officer's notes need reading")
    else:
        out["DB-LAP-015"] = Check("DB-LAP-015", "pass",
                                  note="completed; no notes, so nothing on the file shows an excluded property")
    return out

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

    out["DB-VL-005"] = _scores("DB-VL-005", f, P("DB-VL-005"))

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
        if out["DB-VL-006"].limit == round(cap_income):        # Week 10 S3 (O3): where Rs 25.92 lakh comes from
            out["DB-VL-006"].working = (f"{mult['salaried_x_nmi']} × net monthly income {_rupees(inc)}"
                                        if a.type == "salaried" else
                                        f"{mult['self_employed_x_annual_income']} × annual income {_rupees(inc * 12)}") \
                                       + f" = {_rupees(cap_income)}; Demo Bank range {_rupees(p['min_amount'])} to {_rupees(p['max_amount'])}"

    p = P("DB-VL-007")
    on_road = _on_road(v, p["on_road_includes"]) if v else None
    if on_road is None or L.amount is None:
        out["DB-VL-007"] = Check("DB-VL-007", "pending")
    else:
        cap = math.floor(p["max_finance_pct_of_on_road"] * on_road + 1e-6)
        st = "pass" if L.amount <= cap else "fail"
        not_fin = {k: getattr(v, k, None) for k in ("accessories", "extended_warranty", "maintenance_package", "tcs")
                   if getattr(v, k, None)}
        parts = [(n, getattr(v, {"first_year_insurance": "insurance_first_year"}.get(k, k)))
                 for k, n in (("ex_showroom", "ex-showroom"), ("registration", "registration"), ("road_tax", "road tax"),
                              ("first_year_insurance", "first-year insurance")) if k in p["on_road_includes"]]
        working = (f"{int(100 * p['max_finance_pct_of_on_road'])}% of on-road {_rupees(on_road)} ("
                   + " + ".join(f"{n} {_rupees(x)}" for n, x in parts) + f") = {_rupees(cap)}")
        out["DB-VL-007"] = Check("DB-VL-007", st, observed=L.amount, limit=cap, working=working,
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
                                 excess=round(foir - cap, 2) if st == "fail" else None, dev_key="foir_pp",
                                 working=_foir_working(f, emi(L.amount, L.rate_pa, L.tenure_months), obl, inc))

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
        checks = lap_checks(f, pol)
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
