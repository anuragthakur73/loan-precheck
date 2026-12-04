# Week 9 S2: loan against property (LAP v1.0). Anurag's decisions, 4 Dec 2026: documents from the new DB-LAP-021; the
# officer always confirms the colony (DB-LAP-015) and that every owner of the property is on the loan (DB-LAP-002);
# purposes are the policy's three (personal, own business, takeover); 1 year of ITR deviable, as home loan v1.1.
# Golden files F38-F47 cover one rule each; these tests cover the edges they do not.
import copy, json, pathlib
import pytest
from precheck import judge as J
from precheck.completeness import pending
from precheck.engine import run, NE, DEV, OK, Q
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile
from pydantic import ValidationError
from eval import run_eval as E

ROOT = pathlib.Path(__file__).parent.parent
RULES = SnapshotRules()
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
BASE = GOLD["F38"]["file"]

def lap(**change):
    d = copy.deepcopy(BASE)
    for k, v in change.items():
        if k == "applicant":
            d["applicants"][0].update(v)
        elif isinstance(v, dict):
            d[k].update(v)
        else:
            d[k] = v
    return LoanFile.model_validate(d)

def st(f, rid):
    return run(f, RULES).checks[rid]["status"]

def test_base_file_passes_every_check():
    r = run(lap(), RULES)
    assert r.status == OK and r.policy_version == "1.0.0" and r.pending == [] and r.options == []
    assert all(c["status"] == "pass" for c in r.checks.values())

# ---------------------------------------------------------------- DB-LAP-002 owners (Anurag, 4 Dec)
def test_owners_on_the_loan():
    assert st(lap(property={"all_owners_on_loan": False}), "DB-LAP-002") == "fail"
    assert st(lap(property={"all_owners_on_loan": None}), "DB-LAP-002") == "pending"
    co = {"role": "co_applicant", "relationship": "grandparent", "co_owner": True, "income_counted": False,
          "type": "salaried", "constitution": "individual", "age": 70, "credit_score": 760, "existing_emis": 0,
          "card_outstanding": 0}
    f = lap(applicants=[BASE["applicants"][0], co])
    assert st(f, "DB-LAP-002") == "fail"                   # a co-owner outside self/spouse/parent/son/daughter/sibling
    assert st(lap(applicants=[BASE["applicants"][0], {**co, "relationship": "sibling"}]), "DB-LAP-002") == "pass"
    assert st(lap(applicant={"constitution": "huf"}), "DB-LAP-002") == "fail"

# ---------------------------------------------------------------- DB-LAP-015 property (colony: Anurag, 4 Dec)
def test_excluded_properties_by_code():
    assert st(lap(property={"under_construction": True}), "DB-LAP-015") == "fail"
    assert st(lap(property={"colony_authorised": False}), "DB-LAP-015") == "fail"
    r = run(lap(property={"colony_authorised": None}), RULES)
    assert r.status == Q and r.checks["DB-LAP-015"]["status"] == "pending"
    assert [p["id"] for p in r.pending] == ["property.colony_authorised"]

def test_notes_are_read_for_prohibited_use_and_excluded_property():
    r = run(lap(notes="Customer wants the money for his daughter's wedding."), RULES)
    assert {c["rule_id"] for c in r.confirm} == {"DB-LAP-001", "DB-LAP-015"} and r.status == Q
    q, cut = J.question("DB-LAP-001", "Purposes and prohibited uses", lap(notes="Wedding expenses."))
    assert q.startswith("Loan against property pre-submission check against Demo Bank rule DB-LAP-001") and not cut
    assert "DB-HL" not in q

def test_no_option_when_the_property_itself_is_excluded():
    """A plot fails DB-LAP-015 whatever the figures: a smaller loan clears LTV but every option would still fail."""
    r = run(lap(property={"type": "plot", "market_value": 5500000}), RULES)       # plot AND LTV 72.7%
    assert r.status == NE and {k for k, c in r.checks.items() if c["status"] == "fail"} == {"DB-LAP-007", "DB-LAP-015"}
    assert r.options == []

# ---------------------------------------------------------------- DB-LAP-005 score, DB-LAP-008 rent
def test_score_700_and_above_needs_no_deviation_below_700_is_declined():
    """Anurag, 4 Dec 2026 (F42 review): 700 and above acceptable, no deviation; below 700 declined, not deviable."""
    for s, want in ((700, "pass"), (719, "pass"), (699, "fail")):
        r = run(lap(applicant={"credit_score": s}), RULES)
        assert r.checks["DB-LAP-005"]["status"] == want and r.deviations == [], s
    r = run(lap(applicant={"credit_score": 699}), RULES)
    assert r.status == NE and r.options == []                # not a lever, and no deviation to ask for

def test_no_credit_history_fails_for_lap_but_not_for_home_loan():
    assert st(lap(applicant={"credit_score": -1}), "DB-LAP-005") == "fail"
    hl = LoanFile.model_validate({**GOLD["F01"]["file"], "applicants": [{**GOLD["F01"]["file"]["applicants"][0],
                                                                         "credit_score": -1}]})
    assert run(hl, RULES).checks["DB-HL-007"]["status"] == "needs_judgement"

def test_rent_counted_but_not_given_leaves_foir_pending_and_asks_for_it():
    f = lap(property={"rental_income_counted": True}, documents=BASE["documents"] + ["registered_lease", "rent_credits_6m"])
    r = run(f, RULES)
    assert r.checks["DB-LAP-008"]["status"] == "pending" and "property.rental_income_monthly" in [p["id"] for p in r.pending]

def test_rent_documents_and_takeover_statement_from_db_lap_021():
    ids = lambda f: [p.id for p in pending(f)]
    f = lap(property={"rental_income_counted": True, "rental_income_monthly": 20000})
    assert {"doc:registered_lease", "doc:rent_credits_6m"} <= set(ids(f))
    t = ids(lap(loan={"purpose": "takeover"}))
    assert "doc:takeover_loan_statement" in t and "doc:takeover_lender_document_list" in t   # Anurag, 4 Dec
    assert "doc:takeover_loan_statement" not in ids(lap())
    assert "doc:property_tax_receipt" in ids(lap(documents=[]))                               # Anurag, 4 Dec
    assert "doc:pension_proof" in ids(lap(applicant={"pension_earning": True}))               # Anurag, 4 Dec

# ---------------------------------------------------------------- DB-LAP-004 ITR (Anurag, 4 Dec), DB-LAP-003 age
def test_one_year_of_itr_is_asked_first_then_a_deviation():
    se = dict(GOLD["F45"]["file"]["applicants"][0])
    f = LoanFile.model_validate({**GOLD["F45"]["file"], "applicants": [{**se, "second_itr_obtainable": None}]})
    r = run(f, RULES)
    assert r.status == Q and r.checks["DB-LAP-004"]["status"] == "pending"
    assert "applicants[0].second_itr_obtainable" in [p["id"] for p in r.pending]
    assert run(LoanFile.model_validate(GOLD["F45"]["file"]), RULES).status == DEV

def test_age_fix_never_below_the_three_year_minimum():
    r = run(lap(applicant={"age": 64}, loan={"tenure_months": 60}), RULES)   # 69 at maturity vs 65: over by 4
    c = r.checks["DB-LAP-003"]
    assert c["status"] == "fail" and c["fix"] is None                        # 12 months would be below 36
    # the options still find what the policy allows: 36 months (age 67, within the 2-year deviation) with a smaller
    # loan for FOIR - never a tenure under 3 years
    tenures = [x["to"] for o in r.options for x in o["changes"] if x["change"] == "loan.tenure_months"]
    assert tenures and min(tenures) >= 36
    assert all("DB-LAP-003" in o["deviations"] for o in r.options)

def test_purposes_are_the_policys_three():
    for p in ("personal", "own_business", "takeover"):
        assert st(lap(loan={"purpose": p}), "DB-LAP-001") == "pass"
    with pytest.raises(ValidationError, match="not a lap purpose"):
        lap(loan={"purpose": "purchase_new"})
    with pytest.raises(ValidationError):
        lap(loan={"purpose": "education"})               # 4 Dec: education is "personal"

# ---------------------------------------------------------------- planted faults: the golden set must catch them
def _lap_score(monkeypatch=None):
    results = []
    for gid in [f"F{n}" for n in range(38, 48)]:
        g = GOLD[gid]; e = g["expected"][0]
        results.append((g, e, run(LoanFile.model_validate(g["file"]), RULES).dict()))
    return E.score(results, RULES)

def test_planted_fault_commercial_ltv_read_as_residential(monkeypatch):
    import precheck.engine as EN
    real = EN.lap_checks
    def wrong(f, pol):
        if f.property and f.property.use == "commercial":
            f = f.model_copy(update={"property": f.property.model_copy(update={"use": "residential"})})
        return real(f, pol)
    monkeypatch.setattr(EN, "lap_checks", wrong)
    m = _lap_score()
    assert m["wrongly_passed"] >= 1 and not E.gate(m)      # F40 would pass at 57.1% against 65%

def test_foir_with_rent_matches_the_hand_figure():
    """F41: 75% of the rent (DB-LAP-008). The golden file's FOIR is worked by hand (build.numbers), not by the engine."""
    r = run(LoanFile.model_validate(GOLD["F41"]["file"]), RULES)
    assert r.checks["DB-LAP-008"]["observed"] == GOLD["F41"]["numbers"]["foir_pct"] == 57.4

def test_planted_fault_rent_counted_in_full(monkeypatch):
    import precheck.engine as EN
    real = EN.lap_checks
    class Full:                                            # rent counted at 100%, not 75%
        def __init__(s, pol): s.pol = pol
        def __getattr__(s, k): return getattr(s.pol, k)
        def params(s, rid):
            p = copy.deepcopy(s.pol.params(rid))
            if rid == "DB-LAP-008":
                p["rental_income"]["share_counted"] = 1.0
            return p
    monkeypatch.setattr(EN, "lap_checks", lambda f, pol: real(f, Full(pol)))
    r = run(LoanFile.model_validate(GOLD["F41"]["file"]), RULES)
    assert r.checks["DB-LAP-008"]["observed"] != GOLD["F41"]["numbers"]["foir_pct"]   # the check above goes red

def test_the_workflow_asks_the_officer_both_lap_questions_and_rechecks():
    import datetime
    from langgraph.checkpoint.memory import InMemorySaver
    from precheck import graph as G
    app = G.build(RULES, InMemorySaver(), None)
    d = GOLD["F47"]["file"]
    for answers, want in (({"property.colony_authorised": True, "property.all_owners_on_loan": True}, OK),
                          ({"property.colony_authorised": True, "property.all_owners_on_loan": False}, NE)):
        t = G.new_thread("F47")
        G.start(app, G.intake(d, None, datetime.date(2027, 1, 15)), t)
        assert [q["id"] for q in G.paused(app, t)["questions"]] == list(answers)
        assert G.resume(app, t, answers)["report"]["status"] == want
