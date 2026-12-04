# Week 9 S1 (ADR-006): options in the officer's report. Golden and synthetic files only (banker files are never used
# for tuning). Anurag, 4 Dec 2026: existing loans closed one at a time; up to two changes, pairs only if no single
# change works; at most three options; a co-applicant as a mention only.
import copy, datetime, json, pathlib, re
import pytest
from pydantic import ValidationError
from precheck import options as O
from precheck.engine import run, hl_checks, car_checks, lap_checks, deviations, GOVERNANCE, NE, DEV, OK
from precheck.report import view, to_markdown
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile
from eval import run_eval as E

ROOT = pathlib.Path(__file__).parent.parent
RULES = SnapshotRules()
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
RUNS = [(g, e) for g in GOLD.values() for e in g["expected"]]
IDS = [f'{g["golden_id"]}@{e["as_on"]}' for g, e in RUNS]

def lf(d, as_on=None):
    return LoanFile.model_validate({**d, **({"as_on": as_on} if as_on else {})})

def checked(f):
    pol = RULES.in_force(f.product, f.as_on)
    ch = {"home_loan": hl_checks, "vehicle_loan": car_checks, "lap": lap_checks}[f.product](f, pol)
    devs, gov = deviations(ch, pol, GOVERNANCE[f.product])
    ch[gov.rule_id] = gov
    return pol, ch, devs

# ---------------------------------------------------------------- the invariant, on every golden run
@pytest.mark.parametrize("g,e", RUNS, ids=IDS)
def test_every_option_rechecks_with_no_failure_and_improves_the_file(g, e):
    f = lf(g["file"], e["as_on"])
    r = run(f, RULES)
    assert len(r.options) <= O.MAX_OPTIONS
    base_fail = any(c["status"] == "fail" for c in r.checks.values())
    if r.status == OK:
        assert r.options == []
    for o in r.options:
        after = run(O.apply(f, o["changes"]), RULES, _fixing=False)
        assert after.status != NE and not any(c["status"] == "fail" for c in after.checks.values()), o
        assert base_fail or len(after.deviations) < len(r.deviations), o        # a deviation file: fewer deviations
        assert sorted(after.deviations) == sorted(o["deviations"]) and after.status == o["rechecked"]
        assert 1 <= len(o["changes"]) <= 2

@pytest.mark.parametrize("g,e", RUNS, ids=IDS)
def test_the_speed_shortcut_never_changes_the_options(g, e):
    f = lf(g["file"], e["as_on"])
    pol, ch, devs = checked(f)
    assert O.options(f, RULES, pol, ch, devs, _shortcut=False) == run(f, RULES).options

# ---------------------------------------------------------------- Anurag's four decisions
def test_pairs_only_when_no_single_change_works():
    r = run(lf(GOLD["F35"]["file"]), RULES)                 # LTV and age both fail: pairs
    assert [len(o["changes"]) for o in r.options] == [2, 2]
    # Anurag, 4 Dec: the pair with no deviation, and the smallest tenure change that works (an age deviation)
    assert [({c["change"]: c["to"] for c in o["changes"]}, o["deviations"]) for o in r.options] == [
        ({"loan.tenure_months": 240, "loan.amount": 6400000}, []),
        ({"loan.tenure_months": 264, "loan.amount": 6400000}, ["DB-HL-004"])]
    for gid in ("F36", "F37", "F12", "F28"):                # a single change works: no pair shown
        assert all(len(o["changes"]) == 1 for o in run(lf(GOLD[gid]["file"]), RULES).options), gid

def test_existing_loans_are_closed_one_at_a_time():
    r = run(lf(GOLD["F36"]["file"]), RULES)
    closes = [o for o in r.options if o["changes"][0]["lever"] == "close_loan"]
    assert r.options[:2] == closes                          # Anurag, 4 Dec ("1-3-2"): closures before the amount
    assert [(o["changes"][0]["change"], o["result"]) for o in closes] == [
        ("applicants[0].existing_loans[1]", OK), ("applicants[0].existing_loans[0]", DEV)]
    assert "personal loan (EMI Rs 20,000 a month)" in closes[0]["changes"][0]["text"]
    g = O.apply(lf(GOLD["F36"]["file"]), closes[0]["changes"])
    assert g.applicants[0].existing_emis == 12000 and [x.kind for x in g.applicants[0].existing_loans] == ["car"]

def test_a_total_emi_without_the_loans_listed_is_closed_as_one_and_says_so():
    r = run(lf(GOLD["F37"]["file"]), RULES)
    t = r.options[0]["changes"][0]["text"]
    assert "existing loans (EMIs Rs 22,000 a month in all; the file does not list them one by one)" in t

def test_at_most_three_options():
    d = copy.deepcopy(GOLD["F36"]["file"])                  # four loans: four single closures possible
    d["applicants"][0]["existing_loans"] = [{"kind": "car", "emi": 8000}, {"kind": "personal", "emi": 8000},
                                            {"kind": "gold", "emi": 8000}, {"kind": "consumer", "emi": 8000}]
    assert len(run(lf(d), RULES).options) == 3

def test_co_applicant_is_a_mention_with_no_figures():
    r = run(lf(GOLD["F36"]["file"]), RULES)
    v = view(r.dict(), RULES.in_force("home_loan", datetime.date(2027, 1, 15)))
    assert v["co_applicant"].startswith("Adding an earning co-applicant may also help with FOIR.")
    assert not re.search(r"\d", v["co_applicant"])
    assert not any("co_applicant" in c["change"] for o in r.options for c in o["changes"])

# ---------------------------------------------------------------- what options must never do
def test_no_option_when_the_notes_show_an_exclusion():
    """A judged failure (the model read the notes) cannot be cured by loan figures."""
    f = lf(GOLD["F03"]["file"])
    pol, ch, devs = checked(f)
    assert O.options(f, RULES, pol, ch, devs)                # LTV alone: a smaller loan works
    ch["DB-HL-001"].status = "fail"
    assert O.options(f, RULES, pol, ch, devs) == []

def test_never_beyond_the_tenure_limit_or_a_deviation_the_policy_forbids():
    for g, e in RUNS:
        f = lf(g["file"], e["as_on"])
        lo, hi = O._tenure_bounds(f, RULES.in_force(f.product, f.as_on)) if f.product in O.TENURE_RULE else (0, 0)
        for o in run(f, RULES).options:
            for c in o["changes"]:
                if c["change"] == "loan.tenure_months":
                    assert lo <= c["to"] <= hi
            assert not set(o["deviations"]) & {"DB-HL-009", "DB-HL-012", "DB-VL-007", "DB-VL-009"}

def test_existing_loans_must_add_up():
    d = copy.deepcopy(GOLD["F36"]["file"])
    d["applicants"][0]["existing_emis"] = 30000
    with pytest.raises(ValidationError, match="add up to 32000"):
        lf(d)
    del d["applicants"][0]["existing_emis"]                 # given alone, the list sets the total
    assert lf(d).applicants[0].existing_emis == 32000

def test_the_report_leads_with_the_options():
    r = run(lf(GOLD["F35"]["file"]), RULES)
    md = to_markdown(view(r.dict(), RULES.in_force("home_loan", datetime.date(2027, 1, 15))))
    assert ("Next step: do not submit as it is. Discuss the 2 options in section 4 with the customer; the first: tenure 240 months "
            "(20 years) instead of 300 months (25 years) and loan amount Rs 64,00,000") in md
    assert "## 4. Options to discuss with the customer, each re-checked" in md and "and Loan amount" not in md
    assert "## 4. Changes to the file" not in md            # the per-rule fixes give way to the options

def test_a_deviation_file_points_to_options_that_need_none():
    r = run(lf(GOLD["F37"]["file"]), RULES)
    v = view(r.dict(), RULES.in_force("home_loan", datetime.date(2027, 1, 15)))
    assert r.status == DEV and v["meaning"].endswith("Or, with fewer deviations: see the options in section 4.")
    assert [o["result"] for o in v["options"]] == ["no failure and no deviation"] * 3

# ---------------------------------------------------------------- planted faults: the gate must go red
def test_planted_fault_an_option_that_still_fails_turns_the_eval_red(monkeypatch):
    monkeypatch.setattr(O, "_devs", lambda rep: 0)          # forget to re-check: every change "works"
    results = []
    for gid in ("F03", "F35"):
        g = GOLD[gid]; e = g["expected"][0]
        results.append((g, e, run(lf(g["file"], e["as_on"]), RULES).dict()))
    m = E.score(results, RULES)
    assert m["options_failing"] > 0 and not E.gate(m)

def test_planted_fault_pairs_tried_first_is_caught_by_the_expected_options(monkeypatch):
    real = O._scan
    def pair_first(f, rules, first, cands, base_n):        # pretend a single change never works
        return [] if not first else real(f, rules, first, cands, base_n)
    monkeypatch.setattr(O, "_scan", pair_first)
    g = GOLD["F37"]; e = g["expected"][0]
    m = E.score([(g, e, run(lf(g["file"]), RULES).dict())], RULES)
    assert m["options_right"] == 0 and m["options_expected"] == 1

def test_planted_fault_deviations_before_lever_is_caught_by_f36(monkeypatch):
    """Anurag's 4 Dec order: a closure needing a deviation still comes before a smaller loan needing none."""
    real = O._option
    def devs_first(changes, rep, n):
        o = real(changes, rep, n)
        o["_key"] = (o["_key"][0], n, o["_key"][1], o["_key"][3])
        return o
    monkeypatch.setattr(O, "_option", devs_first)
    g = GOLD["F36"]; e = g["expected"][0]
    m = E.score([(g, e, run(lf(g["file"]), RULES).dict())], RULES)
    assert m["options_right"] == 0
