# Options for the officer (Week 9 S1, ADR-006). Anurag, 3 Dec 2026: "the report should suggest options such as a change
# in tenure or closing an existing EMI"; 4 Dec 2026: close existing loans ONE AT A TIME, up to TWO changes in one option
# (pairs only if no single change works), at most THREE options, a co-applicant only as a mention (no figures).
#
# Each option is a changed copy of the loan file run through the SAME engine (engine.run): nothing here decides a
# check. An option is kept only if, on the facts on the file, NO check fails (the deviation count included) and it
# improves on the file as it is: a Not Eligible file -> no failure; a file with deviations -> fewer deviations. So an
# option can never re-check Not Eligible (eval: "options failing re-check", target 0).
# Checks still waiting for a missing item (pending) or for the officer (needs_judgement) stay open on the option and
# are listed with it: an option is "no failure on the facts on the file", never "eligible once you collect papers".
#
# The changes tried (the levers) are the loan figures the customer can move - amount, tenure - and the existing loans he
# can close. Never the profile (age, income, score), never a deviation the policy does not allow (the engine fails it),
# never a co-applicant's figures (unknown, so any number would be a guess).
# Search (small and explainable, ~0.2 ms per re-check): amount down in Rs 50,000 steps (plus the exact figure a rule's
# own fix names, e.g. the LTV limit); tenure up or down in 12-month steps within the product's tenure limit (plus the
# rule's exact figure, e.g. the age limit); each existing loan closed alone. Per lever (and per pair of levers) the
# SMALLEST change is kept for the first outcome that improves on the file and for the best outcome it reaches
# (Anurag, 4 Dec, F35: show 22 years with an age deviation as well as 20 years with none).
# Order shown (Anurag, 4 Dec, F36 "1-3-2" and "keep"): fewer changes, then the lever that leaves the loan the customer
# asked for most intact (close a loan, then tenure, then amount), then fewer deviations left, then the size of change.
import math
from precheck.schema import LoanFile

STEP_AMOUNT, STEP_TENURE, MAX_OPTIONS = 50_000, 12, 3
LEVER_ORDER = {"close_loan": 0, "tenure": 1, "amount": 2}
TENURE_RULE = {"home_loan": "DB-HL-012", "vehicle_loan": "DB-VL-009", "lap": "DB-LAP-009"}
FOIR_RULE = {"home_loan": "DB-HL-011", "vehicle_loan": "DB-VL-008", "lap": "DB-LAP-008"}
# Rules a lever can move (amount, tenure, existing EMIs): if no failing or deviating rule is one of these, no option can
# exist and the search is skipped (speed only: tests/test_options.py proves the result is the same without it).
LEVER_RULES = {"home_loan": {"DB-HL-004", "DB-HL-008", "DB-HL-009", "DB-HL-011", "DB-HL-012", "DB-HL-021",
                             "DB-HL-034"},                 # Week 9 S4: both loans' LTV moves with the amount
               "vehicle_loan": {"DB-VL-003", "DB-VL-006", "DB-VL-007", "DB-VL-008", "DB-VL-009"},
               "lap": {"DB-LAP-003", "DB-LAP-006", "DB-LAP-007", "DB-LAP-008", "DB-LAP-009"}}
KIND = {"home": "home loan", "car": "car loan", "two_wheeler": "two-wheeler loan", "personal": "personal loan",
        "education": "education loan", "gold": "gold loan", "consumer": "consumer loan", "business": "business loan",
        "lap": "loan against property", "other": "loan"}

def _st(c):
    return c["status"] if isinstance(c, dict) else c.status

def _fix(c):
    return c["fix"] if isinstance(c, dict) else c.fix

def _rupees(x):
    from precheck.engine import _rupees as r
    return r(x)

def months_words(m: int) -> str:
    return f"{m} months" + (f" ({m // 12} years)" if m % 12 == 0 and m >= 24 else "")

def _who(f: LoanFile, i: int) -> str:
    a = f.applicants[i]
    return "applicant" if a.role == "primary" else f"co-applicant ({a.relationship or 'co-applicant'})"

def _tenure_bounds(f: LoanFile, pol) -> tuple[int, int]:
    p = pol.params(TENURE_RULE[f.product])
    hi = p["max_tenure_months"] if "max_tenure_months" in p else int(p["max_tenure_years"] * 12)
    lo = p.get("min_tenure_months") or (int(p["min_tenure_years"] * 12) if "min_tenure_years" in p else STEP_TENURE)
    return int(lo), hi

# ---------------------------------------------------------------- changes (each a dict the report can word)
def _amount(f, to):
    return {"lever": "amount", "change": "loan.amount", "from": f.loan.amount, "to": to,
            "size": f.loan.amount - to,
            "text": f"Loan amount {_rupees(to)} instead of {_rupees(f.loan.amount)}"}

def _tenure(f, to):
    return {"lever": "tenure", "change": "loan.tenure_months", "from": f.loan.tenure_months, "to": to,
            "size": abs(to - f.loan.tenure_months),
            "text": f"Tenure {months_words(to)} instead of {months_words(f.loan.tenure_months)}"}

def _closures(f: LoanFile) -> list[dict]:
    """Each existing loan closed alone (Anurag, 4 Dec). A file that gives only the total EMI for an applicant has one
    'loan' per applicant: all of that applicant's existing loans, and the wording says so."""
    out = []
    for i, a in enumerate(f.applicants):
        if a.existing_loans:
            for j, l in enumerate(a.existing_loans):
                out.append({"lever": "close_loan", "change": f"applicants[{i}].existing_loans[{j}]", "from": l.emi,
                            "to": 0, "size": l.emi,
                            "text": f"Close the {_who(f, i)}'s {KIND.get(l.kind or 'other', 'loan')} "
                                    f"(EMI {_rupees(l.emi)} a month) before submission, closure letter on file"})
        elif a.existing_emis:
            out.append({"lever": "close_loan", "change": f"applicants[{i}].existing_emis", "from": a.existing_emis,
                        "to": 0, "size": a.existing_emis,
                        "text": f"Close the {_who(f, i)}'s existing loans (EMIs {_rupees(a.existing_emis)} a month in "
                                "all; the file does not list them one by one) before submission, closure letters on file"})
    return out

def apply(f: LoanFile, changes: list[dict]) -> LoanFile:
    d = f.model_dump()
    for c in changes:
        path = c["change"]
        if path.startswith("applicants[") and ".existing_loans[" in path:
            i = int(path.split("[")[1].split("]")[0]); j = int(path.rsplit("[", 1)[1].rstrip("]"))
            a = d["applicants"][i]
            a["existing_emis"] = (a["existing_emis"] or 0) - a["existing_loans"][j]["emi"]
            a["existing_loans"][j] = None
        elif path.startswith("applicants["):
            i = int(path.split("[")[1].split("]")[0])
            d["applicants"][i][path.split(".", 1)[1]] = c["to"]
        else:
            obj = d
            *p, last = path.split(".")
            for k in p:
                obj = obj[k]
            obj[last] = c["to"]
    for a in d["applicants"]:
        if a.get("existing_loans") is not None:
            a["existing_loans"] = [x for x in a["existing_loans"] if x is not None] or None
    return LoanFile.model_validate(d)

# ---------------------------------------------------------------- candidates
def _fix_values(checks, path) -> set:
    return {fx["to"] for c in checks.values() if (fx := _fix(c)) and fx.get("change") == path}

def _amount_values(f, checks) -> list[int]:
    a = f.loan.amount
    if a is None:
        return []
    vals = set(range((a - 1) // STEP_AMOUNT * STEP_AMOUNT, 0, -STEP_AMOUNT))
    vals |= {v for v in _fix_values(checks, "loan.amount") if 0 < v < a}
    return sorted(vals, reverse=True)                       # smallest reduction first

def _tenure_values(f, checks, pol) -> list[int]:
    t = f.loan.tenure_months
    if t is None:
        return []
    lo, hi = _tenure_bounds(f, pol)
    vals = {t + k * STEP_TENURE for k in range(-t // STEP_TENURE, (hi - t) // STEP_TENURE + 1)}
    vals |= {hi, lo} | _fix_values(checks, "loan.tenure_months")
    vals = {v for v in vals if lo <= v <= hi and v != t}
    return sorted(vals, key=lambda v: (abs(v - t), v < t))  # smallest change first; longer before shorter on a tie

# ---------------------------------------------------------------- re-check
def _recheck(f, changes, rules):
    from precheck.engine import run
    try:
        g = apply(f, changes)
    except ValueError:                                     # a change the file format rejects is no option
        return None
    return run(g, rules, _fixing=False)

def _devs(rep) -> int | None:
    """Deviations left, or None when any check fails (the deviation count included)."""
    return None if any(c["status"] == "fail" for c in rep.checks.values()) else len(rep.deviations)

def _better(n, base_n) -> bool:
    return n is not None and (base_n is None or n < base_n)

def _figures(o: dict, changes, rep, f) -> dict:
    """The option's new EMI and FOIR (Week 10 S3, officers O1 and O3: the customer asks what he will pay; the officer
    asks how close to the cap it is). Separate from _option, so the ranking stays where it was."""
    from precheck.engine import emi
    g = apply(f, changes)
    fc = rep.checks.get(FOIR_RULE.get(f.product)) or {}
    if None not in (g.loan.amount, g.loan.rate_pa, g.loan.tenure_months):
        o["emi"] = round(emi(g.loan.amount, g.loan.rate_pa, g.loan.tenure_months))
    if fc.get("observed") is not None:
        o.update(foir=fc["observed"], foir_cap=fc["limit"])
    return o

def _option(changes, rep, n) -> dict:
    return {"changes": [{k: c[k] for k in ("lever", "change", "from", "to", "text")} for c in changes],
            "rechecked": rep.status, "result": "Eligible" if n == 0 else "Eligible – Deviation Approval Required",
            "deviations": list(rep.deviations),
            "open": [k for k, c in rep.checks.items() if c["status"] in ("pending", "needs_judgement")],
            "_key": (len(changes), tuple(sorted(LEVER_ORDER[c["lever"]] for c in changes)), n,
                     tuple(c["size"] for c in changes))}

def _scan(f, rules, first: list[dict], cands: list[dict], base_n) -> list[dict]:
    """cands in size order. The smallest change for the first outcome better than the file, and for the best."""
    found = {}
    for c in cands:
        rep = _recheck(f, first + [c], rules)
        if rep is None:
            continue
        n = _devs(rep)
        if _better(n, base_n) and n not in found:
            found[n] = _figures(_option(first + [c], rep, n), first + [c], rep, f)
            if n == 0:
                break
    if not found:
        return []
    first_hit = next(iter(found.values()))                 # found in size order: the first is the smallest change
    best = found[min(found)]
    return [first_hit] if first_hit is best else [first_hit, best]

def options(f: LoanFile, rules, pol, checks: dict, devs: list, _shortcut=True) -> list[dict]:
    """Up to MAX_OPTIONS re-checked options for a file with a failure or a deviation. checks: Check objects or dicts,
    after the judgement checks (the graph passes the judged ones)."""
    from precheck.engine import JUDGEMENT, GOVERNANCE
    if f.product not in TENURE_RULE:
        return []
    failing = [k for k, c in checks.items() if _st(c) == "fail"]
    if not failing and not devs:
        return []
    if set(failing) & set(JUDGEMENT.get(f.product, ())):   # the notes show an exclusion: no figure changes that
        return []
    if _shortcut and not (set(failing) | set(devs)) & LEVER_RULES[f.product]:
        return []
    base_n = None if failing else len(devs)
    amounts = [_amount(f, v) for v in _amount_values(f, checks)]
    tenures = [_tenure(f, v) for v in _tenure_values(f, checks, pol)]
    closes = sorted(_closures(f), key=lambda c: c["size"])
    singles = []
    for cands in (closes, tenures, amounts):
        if cands is closes:                                # each loan is its own lever: one option per loan closed
            for c in cands:
                singles += _scan(f, rules, [], [c], base_n)
        else:
            singles += _scan(f, rules, [], cands, base_n)
    found = singles
    if not found:                                          # Anurag, 4 Dec: pairs only if no single change works
        pairs = []
        for c in closes:
            pairs += _scan(f, rules, [c], tenures, base_n) + _scan(f, rules, [c], amounts, base_n)
        # tenure + amount: for each tenure (smallest change first) the smallest cut in the amount that works; keep the
        # first tenure that works at all and the one that leaves fewest deviations (then the smallest cut)
        per_tenure = [o for t in tenures for o in _scan(f, rules, [t], amounts, base_n)[:1]]
        if per_tenure:
            first_hit = per_tenure[0]
            best = min(per_tenure, key=lambda o: (o["_key"][2], o["_key"][3][1], o["_key"][3][0]))
            pairs += [first_hit] if first_hit is best else [first_hit, best]
        found = pairs
    seen, out = set(), []
    for o in sorted(found, key=lambda o: o["_key"]):
        sig = tuple((c["change"], c["to"]) for c in o["changes"])
        if sig not in seen:
            seen.add(sig)
            out.append(o)
    out = out[:MAX_OPTIONS]
    for o in out:
        del o["_key"]
    return out

def co_applicant_hint(checks: dict) -> list[str]:
    """Rules where an earning co-applicant could help (Anurag, 4 Dec: a mention only, no figures)."""
    keys = {"foir_pp", "income_below_min_pct", "income_multiple_pct", "age_years"}   # age: B08, family age basis
    return [k for k, c in checks.items() if _st(c) in ("fail", "deviation")
            and (c["dev_key"] if isinstance(c, dict) else c.dev_key) in keys]
