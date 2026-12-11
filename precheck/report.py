# The officer's report (Week 8 S4, ADR-004): Markdown and a static HTML page, both rendered from ONE view so they
# can never say different things. Order is the officers' (branch interviews, 28 Nov): what is pending first, then
# every policy check with its rule, version, effective date and RBI reference, then deviations as "approval
# required" (approver, limit; never a prediction), then the options: changes to the file, each re-checked (Week 9 S1,
# ADR-006), or, when there is none, the change that would fix one failing rule.
# Deterministic: no timestamps, so the example reports in docs/reports/ can be checked in CI against this code.
import html, re
from precheck.engine import GOVERNANCE, NE, OK, DEV, Q
from precheck.options import co_applicant_hint

PRODUCT = {"home_loan": "Home loan", "vehicle_loan": "Car loan", "lap": "Loan against property"}
REPO_1A = "https://github.com/anuragthakur73/bank-policy-qa/blob/main/"
# RBI Master Directions the Demo Bank rules cite (rbi_ref.direction). Titles and pages as in bank-policy-qa
# data/sources.yaml (tests/test_report.py compares them when that checkout is next to this one). Page-level links:
# the clause-level links (text fragments) live in 1A's search index, not in /v1/rules (ADR-004 limits).
RBI = {"CF": ("RBI (Commercial Banks – Credit Facilities) Directions, 2025",
              "https://www.rbi.org.in/ScriptS/BS_ViewMasDirections.aspx?id=13156"),
       "RBC": ("RBI (Commercial Banks – Responsible Business Conduct) Directions, 2025",
               "https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=13140")}

MEANING = {
    Q: "Not ready to submit. Collect the items in section 1, then run the check again.",
    "confirm": "Not ready to submit. Settle the items marked \"officer to confirm\" in section 1 (the officer's notes "
               "could not be decided against the rule), then run the check again.",
    NE: "Do not submit as it is, because:",
    DEV: "Send the file to the {approver} for deviation approval (section 3). The loan is not approved until the "
         "deviation is, and the pre-check does not predict whether it will be approved.",           # Week 10 S3, officer O1
    OK: "Ready to submit: nothing pending and every policy check passes.",
}
OPTIONS_INTRO = ("Each option is this file with the changes shown, run again through the same checks; nothing fails "
                 "on the facts on the file (anything still open in section 1 stays open). Each is subject to the customer "
                 "agreeing, any closure letter being on file, and the check being run again with the change: the pre-check "
                 "does not choose for him and does not predict approval.")       # Week 10 S3, officer O1
RBI_COL = "RBI paragraph this bank rule follows"     # Week 10 S3 (decision 10 Dec): "RBI" read as an outside validation
OFFICER_TO_CONFIRM = "Query – Officer to Confirm"   # Week 10 S3 (decision 10 Dec, officer O3): nothing missing, a fact to settle
RESULT = {"pass": "Pass", "fail": "Fails", "deviation": "Deviation – approval required", "pending": "Pending (data missing)",
          "needs_judgement": "Needs officer / credit judgement"}
# what each check's observed value is, and its unit (rs, pct, yrs, months, n, text)
WHAT = {"DB-HL-001": ("Purpose", "text"), "DB-HL-002": ("Property and use", "text"),
        "DB-HL-003": ("Applicant type", "text"), "DB-HL-004": ("Age at maturity", "yrs"),
        "DB-HL-005": ("Income", "rs"), "DB-HL-007": ("Credit score", "n"), "DB-HL-008": ("Loan amount", "rs"),
        "DB-HL-009": ("LTV", "pct"), "DB-HL-010": ("Property cost counted", "rs"), "DB-HL-011": ("FOIR", "pct"),
        "DB-HL-012": ("Tenure", "yrs"), "DB-HL-021": ("Residual life of the building", "yrs"),
        "DB-HL-032": ("Cost: plot plus construction", "rs"), "DB-HL-033": ("The floor's title and access", "text"),
        "DB-HL-034": ("LTV of both loans", "pct"),
        "DB-HL-030": ("Deviations on the file", "n"), "DB-VL-002": ("Applicant type", "text"),
        "DB-VL-003": ("Age at maturity", "yrs"), "DB-VL-004": ("Annual income", "rs"), "DB-VL-005": ("Credit score", "n"),
        "DB-VL-006": ("Loan amount", "rs"), "DB-VL-007": ("Loan vs finance limit", "rs"), "DB-VL-008": ("FOIR", "pct"),
        "DB-VL-009": ("Tenure", "months"), "DB-VL-020": ("Deviations on the file", "n"),
        "DB-LAP-001": ("End use", "text"), "DB-LAP-002": ("Applicants and owners", "text"),
        "DB-LAP-003": ("Age at maturity", "yrs"), "DB-LAP-004": ("Income", "rs"), "DB-LAP-005": ("Credit score", "n"),
        "DB-LAP-006": ("Loan amount", "rs"), "DB-LAP-007": ("LTV", "pct"), "DB-LAP-008": ("FOIR", "pct"),
        "DB-LAP-009": ("Tenure", "yrs"), "DB-LAP-015": ("Property accepted", "text"),
        "DB-LAP-019": ("Deviations on the file", "n")}
ALLOWED = {"age_years": "up to {v} years beyond the maximum age", "foir_pp": "up to {v} percentage points above the cap",
           "score_floor": "score down to {v}", "income_below_min_pct": "income up to {v}% below the minimum",
           "amount_above_max_pct": "amount up to {v}% above the maximum", "tenure_years": "up to {v} years beyond the maximum tenure",
           "residual_life_years": "up to {v} years short of the residual life needed",
           "income_multiple_pct": "loan up to {v}% above the income multiple",
           "itr_years_short": "ITR for {v} year less than required, if the customer cannot produce it"}

# observed must be AT LEAST the limit for these; for every other check it must be AT MOST the limit
MINIMUM = {"DB-HL-005", "DB-HL-007", "DB-HL-021", "DB-VL-004", "DB-VL-005", "DB-LAP-004", "DB-LAP-005"}

def _note(note: str, gov: str | None, allowed: dict) -> str:
    """Engine notes carry param keys ('deviation allowed by DB-HL-030 (score_floor 680)'); officers get words."""
    if "deviation allowed by" in note:
        return re.sub(r"deviation allowed by (\S+) \((\w+) [^)]*\)", r"within the deviation \1 allows: see section 3", note)
    def words(m):
        k = m.group(1)
        return f"({ALLOWED[k].format(v=allowed.get(k, m.group(2)))})" if k in ALLOWED else m.group(0)
    note = re.sub(r"\((\w+) ([\d.]+)\)", words, note)
    return re.sub(r"\b[a-z]+(?:_[a-z]+)+\b", lambda m: m.group(0).replace("_", " "), note)   # extended_warranty

def _notice(n: str) -> str:
    m = re.fullmatch(r"(\w+) policy v([\d.]+) is a draft", n)
    if m:
        return (f"Policy v{m.group(2)} is a draft: not yet approved by the bank. Results show what it would require; "
                "confirm with credit before relying on them.")
    return n

def person(code: str | None) -> str | None:
    """'regional_credit_head' -> 'Regional Credit Head' (params hold codes; officers read titles)."""
    return None if code is None else " ".join(w.upper() if w in ("rcc", "cro", "ceo") else w.capitalize()
                                              for w in code.split("_"))

def rupees(x) -> str:
    s = str(int(round(x)))
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:]); head = head[:-2]
    return "Rs " + ",".join(([head] if head else []) + parts + [tail]) if len(s) > 3 else "Rs " + s

PART = {"vintage": "{v:g} year{s} in business", "itr": "ITR for {v:g} year{s}"}

def value(x, unit: str) -> str:
    if x is None:
        return "–"
    if isinstance(x, dict):                           # DB-HL-005 self-employed: words, not keys (3 Dec, F30)
        return " and ".join(PART.get(k, "{k} {v}").format(k=k, v=v, s="" if v == 1 else "s") for k, v in x.items())
    if isinstance(x, (list, tuple)):
        return ", ".join(str(v).replace("_", " ") for v in x)
    if isinstance(x, str):
        return x.replace("_", " ")
    if unit == "rs":
        return rupees(x)
    if unit == "pct":
        return f"{x:g}%"
    if unit == "yrs":
        return f"{x:g} years"
    if unit == "months":
        return f"{x:g} months"
    return f"{x:g}"

def date(d: str | None) -> str:
    if not d:
        return "–"
    y, m, dd = d.split("-")
    return f"{int(dd)} {('Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec')[int(m) - 1]} {y}"

def rbi(ref: dict | None) -> tuple[str, str | None]:
    """('RBI CF para 111', page url) or ('Demo Bank rule (no RBI paragraph)', None)."""
    if not ref:
        return "Bank rule only", None
    d = ref.get("direction")
    title, url = RBI.get(d, (d, None))
    para = ref.get("para")
    return f"{title}{', para ' + str(para) if para else ''}", url

# what the officer confirms for an undecided judgement check (1 Dec, Anurag's read of F19)
CONFIRM = {"DB-HL-001": "What the loan will pay for",
           "DB-HL-002": "How the property will be used (any part for business or a shop?) and that it is not in an "
                        "unauthorised colony",
           "DB-LAP-001": "What the money will be used for (not shares, gold, land speculation or lending on)",
           "DB-LAP-015": "That the property is not under litigation, not mortgaged to another lender (unless taken "
                         "over), and not agricultural, industrial or special-use"}

def _deviable(pol, gov, rid, dev_key) -> bool:
    if pol is None or gov not in pol.rules:
        return True
    g = pol.params(gov)
    return dev_key in (g.get("allowed") or {}) and rid not in (g.get("prohibited_rule_ids") or [])

def _judged(r: dict) -> dict:
    return {j["rule_id"]: j for j in r.get("judgements", [])}

def _not_eligible(r: dict, pol, gov: str | None, checks: list[dict], notes: str = "") -> tuple[list[str], str]:
    """Each reason the file is Not Eligible, in words, and the next step (1 Dec, Anurag: 'next step unclear').
    notes: the officer's notes AS MASKED by 1A (the graph's file), quoted when the notes fail a rule."""
    js, by = _judged(r), {c["rule_id"]: c for c in checks}
    reasons = []
    for rid, c in r["checks"].items():
        if c["status"] != "fail" or rid == gov:
            continue
        v = by[rid]
        if rid in js:                                   # a judgement check that the notes failed
            reasons.append(f"{v['title']} ({rid}): the officer's notes show something Demo Bank does not finance. "
                           f"{js[rid].get('why') or ''}".strip()
                           + (f' The notes: "{notes}"' if notes else "")     # Week 10 S3 (O2, F17): name the use;
                           + (" (Eligible purposes, DB-HL-001, passes: it is about what the loan pays for; "  # masked
                              "DB-HL-002 is about how the property will be used.)"                          # notes only
                              if rid == "DB-HL-002" and r["checks"].get("DB-HL-001", {}).get("status") == "pass" else ""))
        elif c["dev_key"] and _deviable(pol, gov, rid, c["dev_key"]):     # 2 Dec: ask the rule in force, not the
            reasons.append(f"{v['title']} ({rid}): {v['observed']} on the file against {v['limit']}, beyond the "
                           f"deviation {gov} allows.")                   # check's type (tenure: not deviable now)
        elif isinstance(c["observed"], str) and isinstance(c["limit"], str):
            reasons.append(f"{v['title']} ({rid}): {v['observed']}; Demo Bank requires {v['limit']}. No "  # S4: words
                           "deviation is allowed on this rule.")                                    # not figures
        else:
            reasons.append(f"{v['title']} ({rid}): {v['observed']} on the file against {v['limit']}; no deviation "
                           "is allowed on this rule.")
    g = r["checks"].get(gov)
    if g and g["status"] == "fail":
        reasons.append(f"{len(r['deviations'])} deviations on the file; {gov} allows at most {g['limit']} on one loan.")
    def act(x):                                         # the deviation-count fix opens with its reason, listed above
        t = x["text"]
        if x["rule_id"] == gov and ". " in t:
            t = t.split(". ", 1)[1]
            t = f"bring the deviations down to {r['checks'][gov]['limit']}: {t[0].lower()}{t[1:]}"
            def names(m):                               # 1 Dec, Anurag: "credit score and FOIR", not rule codes
                ns = [WHAT.get(x.strip(), (x.strip(),))[0] for x in m.group(1).split(",")]
                ns = [n if n.isupper() else n.lower() for n in ns]
                return "(" + (", ".join(ns[:-1]) + " and " + ns[-1] if len(ns) > 1 else ns[0]) + ")"
            t = re.sub(r"\(((?:DB-[A-Z]{2}-\d{3}(?:,\s*)?)+)\)", names, t)
        t = t[0].upper() + t[1:]
        if x["rechecked"] == NE and x.get("still_failing"):        # B03: clears one failure, others remain
            return (f"{t.rstrip('.')}; re-checked, this clears the {_names([x['rule_id']])} failure, but "
                    f"{_names(x['still_failing'])} still {'fails' if len(x['still_failing']) == 1 else 'fail'} (section 4).")
        return f"{t.rstrip('.')}; re-checked, this gives {x['rechecked']} (section 4)."
    if r.get("options"):                                # Week 9 S1: whole-file options, each re-checked (ADR-006)
        o, n = r["options"][0], len(r["options"])
        nxt = (f"Next step: do not submit as it is. Discuss the {'option' if n == 1 else f'{n} options'} in section 4 "
               f"with the customer{'' if n == 1 else '; the first'}: {_opt_changes(o)[0].lower()}{_opt_changes(o)[1:]}"
               f" (re-checked: {_opt_result(o, None)}).")
    elif adv := [c["advice"] for c in r["checks"].values() if c["status"] == "fail" and c.get("advice")]:
        nxt = "Next step: do not submit as it is. " + " ".join(adv)       # Week 9 S4: advice 1B cannot re-check
    elif r["fixes"] and all(x["rechecked"] == NE for x in r["fixes"]):
        nxt = ("Next step: do not submit as it is. No single change re-checked here makes this file eligible. "
               + " Or: ".join(act(x) for x in r["fixes"]))
    elif r["fixes"]:
        nxt = "Next step: " + " Or: ".join(act(x) for x in r["fixes"])
    elif (bad := [k for k, c in r["checks"].items() if c["status"] == "fail" and k != gov]) and all(k in js for k in bad):
        nxt = "Next step: do not submit. No change to the loan figures makes this file eligible."
    else:                                               # e.g. FOIR far over: a smaller loan may help, but 1B has no
        nxt = ("Next step: do not submit as it is. The pre-check has no re-checked change to suggest for this file; "
               "see the reasons above.")                # re-checked fix to offer (S5: do not overclaim)
    if [p for p in r.get("pending") or [] if p["stage"] == "pre_submission"]:   # B03: failures first, missing items still due
        nxt += " Also collect the items in section 1."
    return reasons, nxt

def _opt_changes(o) -> str:
    ts = [c["text"] for c in o["changes"]]
    t = " and ".join([ts[0]] + [x[0].lower() + x[1:] for x in ts[1:]])     # "…and loan amount", not "…and Loan"
    return t[0].upper() + t[1:]

def _opt_result(o, approver) -> str:
    """'no failure and no deviation' / 'deviation needed for FOIR (approval: Regional Credit Head)'."""
    if not o["deviations"]:
        return "no failure and no deviation"
    return (f"still needs deviation approval for {_names(o['deviations'])}"   # Week 10 S3 (O3): "re-checked" read as
            + (f" from the {approver}" if approver else ""))                     # cleared

def _opt_figures(o) -> str:
    """'EMI Rs 52,069 a month; FOIR 43.4% (at most 60%)' (Week 10 S3, officers O1 and O3)."""
    out = []
    if o.get("emi") is not None:
        out.append(f"loan EMI {rupees(o['emi'])} a month")
    if o.get("foir") is not None:
        out.append(f"FOIR {o['foir']:g}%" + (f" (at most {o['foir_cap']:g}%)" if o.get("foir_cap") is not None else ""))
    return "; ".join(out)

def _opt_open(o, r) -> str:
    """Checks open on the option but decided on the file as it is (the file's own open checks are in section 1)."""
    base = {k for k, c in r["checks"].items() if c["status"] in ("pending", "needs_judgement")}
    new = [k for k in o["open"] if k not in base]
    return f"Still open on this option: {_names(new)}." if new else ""

def _names(rids) -> str:
    """Rule ids in words for the next step: 'LTV', 'FOIR and credit score'."""
    ns = [WHAT.get(k, (k,))[0] for k in rids]
    ns = [n if n.isupper() else n.lower() for n in ns]
    return ", ".join(ns[:-1]) + " and " + ns[-1] if len(ns) > 1 else ns[0]

AGE_RULES = {"DB-HL-004", "DB-VL-003", "DB-LAP-003"}
WORK_RULES = {"DB-HL-005", "DB-VL-004", "DB-LAP-004"}
AMOUNT_RULES = {"DB-HL-008", "DB-LAP-006"}

def _n(x) -> str:
    return f"{x:g}" if isinstance(x, (int, float)) else str(x)

def evidence(rid: str, f: dict | None, pol) -> str:
    """The sub-checks a row passes on, from the file and the rule's own limits (Week 10 S3: officers O1, O2, O3 on 6 of
    9 files: 'it doesn't show the work history or the entry age'). Empty when the file or the limits are missing."""
    if not f or not pol or rid not in pol.rules:
        return ""
    pr, out = pol.params(rid), []
    if rid in AGE_RULES:
        for a in f.get("applicants") or []:
            if a.get("age") is None:
                continue
            co = a.get("role") != "primary"
            lim = pr.get("min_co_applicant_age") if co else pr.get("min_entry_age")
            out.append(f"{'co-applicant' if co else 'entry'} age {a['age']}" + (f" (at least {lim})" if lim else ""))
    elif rid in WORK_RULES:
        a = next((x for x in f.get("applicants") or [] if x.get("role") == "primary"), None) or {}
        if a.get("type") == "salaried":
            sp = pr.get("salaried") or {}
            if a.get("total_experience_years") is not None:
                lim = sp.get("min_total_experience_years")
                out.append(f"{_n(a['total_experience_years'])} years' experience" + (f" (at least {_n(lim)})" if lim is not None else ""))
            if a.get("current_employer_months") is not None:
                if sp.get("min_current_employer_months") is not None:
                    lim = f" (at least {sp['min_current_employer_months']} months)"
                elif sp.get("min_current_employer_years") is not None:
                    y = sp["min_current_employer_years"]
                    lim = f" (at least {_n(y)} year{'' if y == 1 else 's'})"
                else:
                    lim = ""
                out.append(f"{a['current_employer_months']} months in the job{lim}")
        elif a.get("type"):
            sp = pr.get("self_employed") or {}
            if a.get("business_vintage_years") is not None:
                lim = sp.get("min_business_vintage_years")
                out.append(f"{_n(a['business_vintage_years'])} years in business" + (f" (at least {_n(lim)})" if lim is not None else ""))
            if a.get("itr_years") is not None:
                lim = sp.get("itr_years")
                out.append(f"ITR for {a['itr_years']} years" + (f" (at least {lim})" if lim is not None else ""))
    return " · ".join(out)

TYPE = {"salaried": "salaried", "self_employed_professional": "self-employed professional",
        "self_employed_non_professional": "self-employed"}

def glance(f: dict | None) -> str:
    """One line of the file's own facts under the title (Week 10 S1, before the officer re-test): the policy table
    shows each rule's own figure (age AT MATURITY, building's RESIDUAL LIFE), so without the file's facts a reader
    takes 55 for the applicant's age or 50 for the building's. Facts only, never notes; a missing fact is skipped."""
    if not f:
        return ""
    ln, parts = f.get("loan") or {}, []
    if ln.get("amount"):
        t = rupees(ln["amount"])
        if ln.get("tenure_months"):
            m = ln["tenure_months"]
            t += f" over {m // 12} years" if m % 12 == 0 and f.get("product") != "vehicle_loan" else f" over {m} months"
        if ln.get("rate_pa"):
            t += f" at {ln['rate_pa']:g}%"
        parts.append(t)
    if ln.get("purpose"):
        parts.append(str(ln["purpose"]).replace("_", " "))
    for a in f.get("applicants") or []:
        who = "applicant" if a.get("role") == "primary" else "co-applicant"
        bits = [TYPE.get(a.get("type"), str(a.get("type") or "").replace("_", " "))]
        if a.get("age") is not None:
            bits.append(f"age {a['age']}")
        if a.get("net_monthly_income") is not None:
            bits.append(f"{rupees(a['net_monthly_income'])} a month")
        if a.get("annual_income_itr") is not None:
            bits.append(f"{rupees(a['annual_income_itr'])} a year (ITR)")
        if a.get("credit_score") is not None:
            bits.append("no credit history" if a["credit_score"] == -1 else f"score {a['credit_score']}")
        if a.get("existing_emis"):
            bits.append(f"other EMIs {rupees(a['existing_emis'])} a month")
        parts.append(f"{who}: " + ", ".join(b for b in bits if b))
    pr = f.get("property") or {}
    pb = []
    if pr.get("type"):
        t = str(pr["type"]).replace("_", " ")
        pb.append(t + (f" ({pr['use']} use)" if pr.get("use") and pr["use"] not in t else ""))   # not "flat (residential)"
    if pr.get("cost"):
        pb.append(f"cost {rupees(pr['cost'])}")
    if pr.get("market_value"):
        pb.append(f"valuer {rupees(pr['market_value'])}")
    elif pr and pr.get("valuation_report") is False:
        pb.append("no valuation yet")
    if pr.get("building_age_years") is not None:
        pb.append(f"building {pr['building_age_years']} years old")
    if pb:
        parts.append("property: " + ", ".join(pb))
    ve = f.get("vehicle") or {}
    if ve:
        on_road = sum(ve.get(k) or 0 for k in ("ex_showroom", "registration", "road_tax", "insurance_first_year"))
        if on_road:
            parts.append(f"car: on-road {rupees(on_road)}" + (f" ({ve['fuel_type']})" if ve.get("fuel_type") else ""))
    return " · ".join(parts)

def view(r: dict, pol, answers=(), file: dict | None = None, recorded: str | None = None) -> dict:
    """Everything the officer reads, as plain data. pol = the Policy the report was checked against (titles, params);
    file = the loan file as JSON, for the one-line summary under the title (optional: tests that need only the checks
    leave it out)."""
    gov = GOVERNANCE.get(r["product"])
    allowed = (pol.params(gov).get("allowed") or {}) if pol and gov in pol.rules else {}
    approver = person(r["approver"]) or (person(pol.params(gov).get("approver")) if pol and gov in pol.rules else None)
    checks = []
    for rid, c in r["checks"].items():
        what, unit = WHAT.get(rid, (rid, "n"))
        rb, rb_url = rbi(c["rbi_ref"])
        unit_txt = ""
        if rid in ("DB-HL-005", "DB-LAP-004") and pol and c["limit"] is not None:  # which minimum was applied says the period
            p5 = pol.params(rid)
            if c["limit"] == (p5.get("salaried") or {}).get("min_net_monthly_income"):
                unit_txt = " a month"
            elif c["limit"] == (p5.get("self_employed") or {}).get("min_annual_income"):
                unit_txt = " a year (ITR)"
        lim = value(c["limit"], unit)
        if c["limit"] is None and rid in AMOUNT_RULES and pol and rid in pol.rules:   # Week 10 S3 (O2): show the range
            ap = pol.params(rid)
            if ap.get("min_amount") is not None and ap.get("max_amount") is not None:
                lim = f"{rupees(ap['min_amount'])} to {rupees(ap['max_amount'])}"
        if c["limit"] is not None and (not isinstance(c["limit"], (str, list, dict))
                                       or (isinstance(c["limit"], dict) and rid in MINIMUM)):
            lim = ("at least " if rid in MINIMUM else "at most ") + lim + unit_txt
        checks.append({"rule_id": rid, "title": pol.rule(rid)["title"] if pol else rid, "what": what,  # labels the figure
                       "result": RESULT[c["status"]], "status": c["status"],
                       "observed": value(c["observed"], unit) + (unit_txt if c["observed"] is not None else ""),
                       "limit": lim, "note": _note(c["note"], gov, allowed), "version": c["policy_version"],
                       "working": c.get("working") or "", "evidence": evidence(rid, file, pol),
                       "effective": date(c["effective_from"]), "rbi": rb, "rbi_url": rb_url,
                       "rule_url": REPO_1A + c["link"].split("#")[0] if c["link"] else None})
    devs = []
    for rid in r["deviations"]:
        c = r["checks"][rid]
        what, unit = WHAT.get(rid, (rid, "n"))
        k = c["dev_key"]
        devs.append({"rule_id": rid, "title": pol.rule(rid)["title"] if pol else rid, "what": what,
                     "observed": value(c["observed"], unit),
                     "limit": ("at least " if rid in MINIMUM else "at most ") + value(c["limit"], unit),
                     "allowed": ALLOWED.get(k, k).format(v=allowed.get(k)) if k else "–", "approver": approver})
    gov_c = r["checks"].get(gov)
    hint = co_applicant_hint(r["checks"]) if r["status"] in (NE, DEV) or r.get("deviations") else []
    notes = (file or {}).get("notes") or ""
    reasons, nxt = _not_eligible(r, pol, gov, checks, notes) if r["status"] == NE else ([], "")
    js = _judged(r)
    return {
        "reasons": reasons, "next": nxt,
        "file_id": r["file_id"], "product": PRODUCT[r["product"]], "as_on": date(r["as_on"]), "glance": glance(file),
        "policy": (f"Demo Bank {PRODUCT[r['product']].lower()} policy v{r['policy_version']}"
                   f" ({pol.status}, in force from {date(pol.effective_from)})") if pol and r["policy_version"] else
                  "no Demo Bank policy in force on this date",
        "status": r["status"],
        "status_label": (OFFICER_TO_CONFIRM if r["status"] == Q and r.get("confirm")
                         and not [p for p in r["pending"] if p["stage"] == "pre_submission"] else r["status"]),
        "meaning": (MEANING["confirm"] if r["status"] == Q and r.get("confirm")
                    and not [p for p in r["pending"] if p["stage"] == "pre_submission"]
                    else MEANING[r["status"]]).format(approver=approver or "approver")
                   + (f" Once they are in, the file still needs a deviation approval for {_names(r['deviations'])} "
                      f"from the {approver or 'approver'} (section 3)."      # 4 Dec, Anurag (banker file B04)
                      if r["status"] == Q and r.get("deviations") else "")
                   + (" Or, with fewer deviations: see the options in section 4."
                      if r["status"] != NE and r.get("options") else ""),
        "notices": [_notice(n) for n in r["notices"]],
        "pending": _merge_valuation([p for p in r["pending"] if p["stage"] == "pre_submission"]),
        "later": [p for p in r["pending"] if p["stage"] != "pre_submission"],
        "checks": checks, "deviations": devs,
        "too_many": (gov_c["status"] == "fail") if gov_c else False,
        "max_dev": gov_c["limit"] if gov_c else None, "gov": gov,
        "fixes": [{"rule_id": x["rule_id"], "text": x["text"], "rechecked": x["rechecked"]
                   + (f" ({_names(x['still_failing'])} still failing)" if x.get("still_failing") else "")}
                  for x in r["fixes"]],
        "options": [{"changes": _opt_changes(o), "result": _opt_result(o, approver), "open": _opt_open(o, r),
                     "figures": _opt_figures(o)}
                    for o in r.get("options") or []],
        "co_applicant": (f"Adding an earning co-applicant may also help with {_names(hint)}. The pre-check cannot "
                         "re-check this until the co-applicant's details are on the file." if hint else ""),
        "answers": list(answers),
        "confirm": [{"rule_id": c["rule_id"], "title": pol.rule(c["rule_id"])["title"] if pol else c["rule_id"],
                     "what": CONFIRM.get(c["rule_id"], "the officer's notes against this rule"),
                     "why": (js.get(c["rule_id"]) or {}).get("why") or _confirm_why(c["note"])}
                    for c in r.get("confirm", [])],
        # Week 11 S3: only answers the model gave are shown as the model's; a check it never answered (1A down, no
        # recorded answer) is listed as not read, and its reason, never under "Notes read by the model"
        "judgements": [{"rule_id": j["rule_id"], "verdict": RESULT[j["verdict"]],
                        "answer": ("[synthetic example, not model output] " if str(j.get("request_id") or "")
                                   .startswith("synthetic") else "") + (j.get("why") or j["answer"] or "–"),
                        "cited": ", ".join(j["cited"]) or "–", "cost": j["cost_usd"]} for j in r.get("judgements", [])
                       if _was_read(j)],
        "not_read": [{"rule_id": j["rule_id"], "why": _not_read_why(j)} for j in r.get("judgements", [])
                     if not _was_read(j)],
        "recorded": recorded,
        "model_cost": round(sum(j["cost_usd"] for j in r.get("judgements", [])), 6),
    }

VALUATION = {"property.market_value", "doc:valuation_report", "property.valuation_report"}

def _merge_valuation(items: list) -> list:
    """Market value and valuation report are one action for the officer (Week 10 S3, officer O1 on F13): one row."""
    vs = [p for p in items if p["id"] in VALUATION]
    if len(vs) < 2:
        return items
    merged = {**vs[0], "label": "Valuation report with the valuer's market value",
              "rule_id": ", ".join(dict.fromkeys(p["rule_id"] for p in vs if p["rule_id"])) or None}
    out, done = [], False
    for p in items:
        if p["id"] in VALUATION:
            if not done:
                out.append(merged); done = True
        else:
            out.append(p)
    return out

def _was_read(j: dict) -> bool:
    return bool(j.get("request_id") or j.get("answer"))

def _not_read_why(j: dict) -> str:
    return j.get("not_read") or j.get("reason") or "no answer from the model"

def _not_read_line(v: dict) -> str:
    rules = ", ".join(x["rule_id"] for x in v["not_read"])
    whys = sorted({x["why"] for x in v["not_read"]})
    return (f"Not read by the model: {rules} ({'; '.join(whys)}). No verdict was taken from a model for "
            f"{'this rule' if len(v['not_read']) == 1 else 'these rules'}: the officer confirms "
            f"{'it' if len(v['not_read']) == 1 else 'them'} (section 1).")

def _confirm_why(note: str) -> str:
    """'officer to confirm: the notes do not say enough (model: unclear) ("Unclear - ...")' -> the reason only."""
    note = re.sub(r'\s*\(".*"\)$', "", note or "")
    return note.split("officer to confirm: ", 1)[-1] if "officer to confirm" in note else note

# ------------------------------------------------------------------ Markdown
def _on_file(c) -> str:
    """'Age at maturity: 55 years', not '55 years' (Week 10 S1): every figure says what it is."""
    return c["observed"] if c["observed"] == "–" else f"{c['what']}: {c['observed']}"

def _cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")

def to_markdown(v: dict) -> str:
    L = [f"# Pre-submission check: {v['file_id']} · {v['product']}", "",
         f"Checked as on **{v['as_on']}** against {v['policy']}.", ""]
    if v.get("glance"):
        L += [f"**The file:** {v['glance']}", ""]
    L += [f"## Status: {v['status_label']}", "", v["meaning"], ""]
    if v["reasons"]:
        L += [f"- {x}" for x in v["reasons"]] + ["", f"**{v['next']}**", ""]
    L += [f"> **Note:** {n}" for n in v["notices"]] + ([""] if v["notices"] else [])
    L += ["## 1. Pending before submission", ""]
    if v["pending"]:
        L += ["| Item | Needed by |", "|---|---|"] + [f"| {_cell(p['label'])} | {p['rule_id'] or '–'} |" for p in v["pending"]]
    else:
        L.append("No documents or facts missing." if v["confirm"] else "Nothing pending.")
    if v["confirm"]:
        L += ["", "**Officer to confirm before submission** (read the rule against what you know of the property and its use):",
              "", "| Rule | What to confirm | Why it is open |", "|---|---|---|"]
        L += [f"| {c['rule_id']} | {_cell(c['what'])} | {_cell(c['why'])} |" for c in v["confirm"]]
        L += ["", "Next step: confirm with the applicant, add the answer to the notes, and run the check again."]
    if v["later"]:
        L += ["", "Before disbursement (not a blocker now): " + "; ".join(f"{p['label']} ({p['rule_id']})" for p in v["later"])]
    L += ["", "## 2. Policy checks", "",
          f"| Rule | Check | Result | On the file | Policy limit | Version · in force from | {RBI_COL} |", "|---|---|---|---|---|---|---|"]
    for c in v["checks"]:
        rule = f"[{c['rule_id']}]({c['rule_url']})" if c["rule_url"] else c["rule_id"]
        rb = f"[{_cell(c['rbi'])}]({c['rbi_url']})" if c["rbi_url"] else _cell(c["rbi"])
        res = f"**{c['result']}**" if c["status"] != "pass" else c["result"]
        note = f"<br>{_cell(c['note'])}" if c["note"] else ""
        note += f"<br>Working: {_cell(c['working'])}" if c.get("working") else ""
        note += f"<br>Also checked: {_cell(c['evidence'])}" if c.get("evidence") else ""
        L.append(f"| {rule} | {_cell(c['title'])}{note} | {res} | {_cell(_on_file(c))} | {_cell(c['limit'])} | "
                 f"v{c['version']} · {c['effective']} | {rb} |")
    L += ["", "## 3. Deviations: approval required", ""]
    if v["deviations"]:
        L += ["| Rule | Check | On the file | Policy limit | Deviation allowed | Approver |", "|---|---|---|---|---|---|"]
        L += [f"| {d['rule_id']} | {_cell(d['title'])} | {_cell(_on_file(d))} | {d['limit']} | {d['allowed']} | {d['approver']} |"
              for d in v["deviations"]]
        if v["too_many"]:
            L += ["", f"**{len(v['deviations'])} deviations; {v['gov']} allows at most {v['max_dev']} on one loan**, so the "
                      "file cannot go as a deviation request as it is."]
        L += ["", "The pre-check does not predict whether a deviation will be approved."]
    else:
        L.append("None.")
    if v["options"]:
        L += ["", "## 4. Options to discuss with the customer, each re-checked", "", OPTIONS_INTRO, ""]
        L += [f"{i}. {o['changes']} → re-checked: **{o['result']}**." + (f" {o['figures']}." if o.get("figures") else "")
              + (f" {o['open']}" if o["open"] else "")
              for i, o in enumerate(v["options"], 1)]
    elif v["fixes"]:
        L += ["", "## 4. Changes to the file, each re-checked", ""]
        L += [f"- {x['rule_id']}: {x['text']} → re-checked: **{x['rechecked']}**" for x in v["fixes"]]
    if v["co_applicant"]:
        L += ([] if v["options"] or v["fixes"] else ["", "## 4. Options to discuss with the customer", ""])
        L += ["", v["co_applicant"]]
    if v["judgements"]:
        L += ["", "## Notes read by the model (1A /v1/answer, masked notes)", ""]
        L += [v["recorded"], ""] if v["recorded"] else []
        L += ["| Rule | Result | Model's reasoning about the notes | Cited | Cost (USD) |", "|---|---|---|---|---|"]
        L += [f"| {j['rule_id']} | {j['verdict']} | {_cell(j['answer'])} | {_cell(j['cited'])} | {j['cost']:.4f} |"
              for j in v["judgements"]]
        L += ["", f"Model cost {'when recorded' if v['recorded'] else 'for this file'}: USD {v['model_cost']:.4f}. "
                  "The model is asked whether the notes show "
                  "something the rule excludes; a pass needs the rule cited at the version in force and no condition; "
                  "anything unclear goes back to the officer."]
    if v["not_read"]:
        L += ["", _not_read_line(v)]
    if v["answers"]:
        L += ["", "## Answers given by the officer during this check", ""]
        L += [f"- `{a['id']}` = {a['value']} (round {a['round']})" for a in v["answers"]]
    L += ["", "---", "", "Demo Bank is a fictional bank and this file is synthetic. Limits come from the Demo Bank rule "
                         "version in force on the date above, via bank-policy-qa `/v1/rules`. This is a pre-submission "
                         "check, not a credit decision.", ""]
    return "\n".join(L)

# ------------------------------------------------------------------ HTML (static, no scripts, prints on A4)
CSS = """
body{font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#1d232b;max-width:1060px;margin:28px auto;padding:0 18px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:26px 0 8px;border-bottom:1px solid #d9dee5;padding-bottom:4px}
.sub{color:#56606c;margin:0 0 16px}.status{border-radius:8px;padding:12px 16px;margin:12px 0;border:1px solid}
.status b{font-size:18px;display:block;margin-bottom:2px}.status ul{margin:6px 0 6px 18px;padding:0}
.status b.next{font-size:15px;margin-top:4px}
.s-ok{background:#eaf6ee;border-color:#9fd0ae}.s-dev{background:#fff6e3;border-color:#ecc77a}
.s-ne{background:#fdecec;border-color:#e6a3a3}.s-q{background:#eaf1fb;border-color:#9dbbe6}
.note{background:#f4f5f7;border-left:4px solid #8a94a1;padding:6px 10px;margin:6px 0}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{border:1px solid #d9dee5;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f4f6f9;font-weight:600}td.r-pass{color:#1e6b36}td.r-fail{color:#a01d1d;font-weight:600}
td.r-deviation{color:#8a5a00;font-weight:600}td.r-pending,td.r-needs_judgement{color:#2a5aa0;font-weight:600}
small{color:#56606c}td.nw,th.nw,span.nw{white-space:nowrap}a{color:#1f5fbf}footer{margin-top:28px;color:#56606c;font-size:13px}
@media print{body{margin:0;max-width:none}a{color:inherit}}
"""
CLS = {OK: "s-ok", DEV: "s-dev", NE: "s-ne", Q: "s-q"}

def _on_file_html(c, e) -> str:
    if c["observed"] == "–":
        return "–"
    return f'<small>{e(c["what"])}</small><br><span class="nw">{e(c["observed"])}</span>'

def to_html(v: dict) -> str:
    e = html.escape
    def a(text, url):
        return f'<a href="{e(url)}">{e(text)}</a>' if url else e(text)
    H = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width, initial-scale=1">',
         f"<title>Pre-submission check {e(v['file_id'])}: {e(v['status_label'])}</title><style>{CSS}</style></head><body>",
         f"<h1>Pre-submission check: {e(v['file_id'])} · {e(v['product'])}</h1>",
         f"<p class=\"sub\">Checked as on <b>{e(v['as_on'])}</b> against {e(v['policy'])}.</p>",
         (f"<p class=\"sub\"><b>The file:</b> {e(v['glance'])}</p>" if v.get("glance") else ""),
         f"<div class=\"status {CLS[v['status']]}\"><b>{e(v['status_label'])}</b>{e(v['meaning'])}"
         + ("<ul>" + "".join(f"<li>{e(x)}</li>" for x in v["reasons"]) + f"</ul><b class=\"next\">{e(v['next'])}</b>"
            if v["reasons"] else "") + "</div>"]
    H += [f'<div class="note"><b>Note:</b> {e(n)}</div>' for n in v["notices"]]
    H.append("<h2>1. Pending before submission</h2>")
    if v["pending"]:
        H.append("<table><tr><th>Item</th><th>Needed by</th></tr>" +
                 "".join(f"<tr><td>{e(p['label'])}</td><td>{e(p['rule_id'] or '–')}</td></tr>" for p in v["pending"]) +
                 "</table>")
    else:
        H.append("<p>No documents or facts missing.</p>" if v["confirm"] else "<p>Nothing pending.</p>")
    if v["confirm"]:
        H.append("<p><b>Officer to confirm before submission</b> (read the rule against what you know of the property "
                 "and its use):</p><table><tr><th>Rule</th><th>What to confirm</th><th>Why it is open</th></tr>" +
                 "".join(f"<tr><td class=\"nw\">{e(c['rule_id'])}</td><td>{e(c['what'])}</td><td>{e(c['why'])}</td></tr>"
                         for c in v["confirm"]) + "</table><p><b>Next step:</b> confirm with the applicant, add the "
                 "answer to the notes, and run the check again.</p>")
    if v["later"]:
        H.append("<p><small>Before disbursement (not a blocker now): " +
                 "; ".join(f"{e(p['label'])} ({e(p['rule_id'])})" for p in v["later"]) + "</small></p>")
    H.append("<h2>2. Policy checks</h2><table><tr><th>Rule</th><th>Check</th><th>Result</th><th>On the file</th>"
             f"<th>Policy limit</th><th>Version · in force from</th><th>{RBI_COL}</th></tr>")
    for c in v["checks"]:
        note = f"<br><small>{e(c['note'])}</small>" if c["note"] else ""
        note += f"<br><small>Working: {e(c['working'])}</small>" if c.get("working") else ""
        note += f"<br><small>Also checked: {e(c['evidence'])}</small>" if c.get("evidence") else ""
        H.append(f"<tr><td class=\"nw\">{a(c['rule_id'], c['rule_url'])}</td><td>{e(c['title'])}{note}</td>"
                 f"<td class=\"r-{c['status']}\">{e(c['result'])}</td><td>{_on_file_html(c, e)}</td>"
                 f"<td class=\"nw\">{e(c['limit'])}</td>"
                 f"<td>v{e(c['version'])} · {e(c['effective'])}</td><td>{a(c['rbi'], c['rbi_url'])}</td></tr>")
    H.append("</table><h2>3. Deviations: approval required</h2>")
    if v["deviations"]:
        H.append("<table><tr><th>Rule</th><th>Check</th><th>On the file</th><th>Policy limit</th>"
                 "<th>Deviation allowed</th><th>Approver</th></tr>" +
                 "".join(f"<tr><td class=\"nw\">{e(d['rule_id'])}</td><td>{e(d['title'])}</td><td>{_on_file_html(d, e)}</td>"
                         f"<td class=\"nw\">{e(d['limit'])}</td><td>{e(d['allowed'])}</td><td>{e(d['approver'] or '–')}</td></tr>"
                         for d in v["deviations"]) + "</table>")
        if v["too_many"]:
            H.append(f"<p><b>{len(v['deviations'])} deviations; {e(v['gov'])} allows at most {e(str(v['max_dev']))} on "
                     "one loan</b>, so the file cannot go as a deviation request as it is.</p>")
        H.append("<p><small>The pre-check does not predict whether a deviation will be approved.</small></p>")
    else:
        H.append("<p>None.</p>")
    if v["options"]:
        H.append(f"<h2>4. Options to discuss with the customer, each re-checked</h2><p>{e(OPTIONS_INTRO)}</p><ol>" +
                 "".join(f"<li>{e(o['changes'])} → re-checked: <b>{e(o['result'])}</b>."
                         + (f" {e(o['figures'])}." if o.get("figures") else "")
                         + (f" <small>{e(o['open'])}</small>" if o["open"] else "") + "</li>" for o in v["options"])
                 + "</ol>")
    elif v["fixes"]:
        H.append("<h2>4. Changes to the file, each re-checked</h2><ul>" +
                 "".join(f"<li>{e(x['rule_id'])}: {e(x['text'])} → re-checked: <b>{e(x['rechecked'])}</b></li>"
                         for x in v["fixes"]) + "</ul>")
    if v["co_applicant"]:
        H.append(("" if v["options"] or v["fixes"] else "<h2>4. Options to discuss with the customer</h2>")
                 + f"<p>{e(v['co_applicant'])}</p>")
    if v["judgements"]:
        H.append("<h2>Notes read by the model (1A /v1/answer, masked notes)</h2>"
                 + (f"<p><b>{e(v['recorded'])}</b></p>" if v["recorded"] else "") +
                 "<table><tr><th>Rule</th><th>Result</th>"
                 "<th>Model's reasoning about the notes</th><th>Cited</th><th>Cost (USD)</th></tr>" +
                 "".join(f"<tr><td class=\"nw\">{e(j['rule_id'])}</td><td>{e(j['verdict'])}</td><td>{e(j['answer'])}</td>"
                         f"<td>{e(j['cited'])}</td><td>{j['cost']:.4f}</td></tr>" for j in v["judgements"]) +
                 f"</table><p><small>Model cost {'when recorded' if v['recorded'] else 'for this file'}: USD "
                 f"{v['model_cost']:.4f}. A pass counts only with the rule "
                 "cited at the version in force and no condition; anything unclear goes back to the officer.</small></p>")
    if v["not_read"]:
        H.append(f"<p>{e(_not_read_line(v))}</p>")
    if v["answers"]:
        H.append("<h2>Answers given by the officer during this check</h2><ul>" +
                 "".join(f"<li><code>{e(a_['id'])}</code> = {e(str(a_['value']))} (round {a_['round']})</li>"
                         for a_ in v["answers"]) + "</ul>")
    H.append("<footer>Demo Bank is a fictional bank and this file is synthetic. Limits come from the Demo Bank rule "
             "version in force on the date above, via bank-policy-qa <code>/v1/rules</code>. This is a pre-submission "
             "check, not a credit decision.</footer></body></html>")
    return "\n".join(H) + "\n"
