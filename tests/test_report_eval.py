# Week 8 S4 (ADR-004): the officer report (Markdown + HTML from one view) and the eval script. Offline.
import copy, datetime, html, json, os, pathlib, re
import pytest
from precheck.engine import run, NE, OK, DEV, Q
from precheck.report import view, to_markdown, to_html, person, rupees, RBI
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile
from eval import run_eval as E
from scripts import build_reports as B

ROOT = pathlib.Path(__file__).parent.parent
RULES = SnapshotRules()
D = datetime.date.fromisoformat
GOLD = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "golden").glob("F*.json"))}
RUNS = [(g, e) for g in GOLD.values() for e in g["expected"]]
IDS = [f'{g["golden_id"]}@{e["as_on"]}' for g, e in RUNS]

def report(gid, as_on=None):
    g = GOLD[gid]
    d = D(as_on or g["expected"][0]["as_on"])
    r = run(LoanFile.model_validate(g["file"]), RULES, as_on=d).dict()
    return r, RULES.in_force(r["product"], d)

def text_of(h: str) -> str:
    """What a reader sees: no <style>, no tags."""
    return html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", " ", h, flags=re.S)))

# ---------------------------------------------------------------- the report
@pytest.mark.parametrize("g,e", RUNS, ids=IDS)
def test_markdown_and_html_say_the_same_things(g, e):
    r, pol = report(g["golden_id"], e["as_on"])
    v = view(r, pol)
    md, page = to_markdown(v), text_of(to_html(v))
    assert f"Status: {r['status']}" in md and r["status"] in page
    for c in v["checks"]:                                    # every check, with its result, value, limit, version
        for s in (c["rule_id"], c["result"], c["observed"], c["limit"], f"v{c['version']}", c["effective"], c["rbi"]):
            assert s in md and s in page, (c["rule_id"], s)
    for p in v["pending"]:
        assert p["label"] in md and p["label"] in page
    for d in v["deviations"]:
        assert d["allowed"] in md and d["allowed"] in page and d["approver"] in md and d["approver"] in page
    if v["options"]:                                          # Week 9 S1: options replace the per-rule fixes
        for o in v["options"]:
            assert all(s in md and s in page for s in (o["changes"], o["result"], o["open"]))
    else:
        for x in v["fixes"]:
            assert x["rechecked"] in md and x["rechecked"] in page
    assert v["co_applicant"] in md and v["co_applicant"] in page

@pytest.mark.parametrize("g,e", RUNS, ids=IDS)
def test_officer_text_has_no_codes(g, e):
    """No param keys or snake_case codes in what the officer reads (links and the answers list excepted)."""
    r, pol = report(g["golden_id"], e["as_on"])
    page = text_of(re.sub(r'href="[^"]*"', "", to_html(view(r, pol))))
    assert not re.findall(r"\b[a-z]+_[a-z_]+\b", page), re.findall(r"\b[a-z]+_[a-z_]+\b", page)

def test_order_is_pending_checks_deviations_fix():
    r, pol = report("F12")
    md = to_markdown(view(r, pol))
    i = [md.index(h) for h in ("## 1. Pending", "## 2. Policy checks", "## 3. Deviations", "## 4. Options")]
    assert i == sorted(i)

def test_f28_too_many_deviations():
    r, pol = report("F28")
    md = to_markdown(view(r, pol))
    assert "**3 deviations; DB-HL-030 allows at most 2 on one loan**" in md
    assert "| DB-HL-007 | Credit score | Credit score: 690 | at least 700 | score down to 680 | Regional Credit Head |" in md

def test_f12_tenure_fail_and_the_rechecked_fix():
    r, pol = report("F12")
    md = to_markdown(view(r, pol))
    assert "Maximum tenure (DB-HL-012): 31 years on the file against at most 30 years; no deviation is allowed" in md
    assert "1. Tenure 360 months (30 years) instead of 372 months (31 years) → re-checked: **deviation approval " \
           "needed for credit score and FOIR from the Regional Credit Head**." in md

def test_f04_deviation_names_the_approver_and_never_predicts():
    r, pol = report("F04")
    v = view(r, pol)
    assert r["status"] == DEV and "deviation request to the Regional Credit Head" in v["meaning"]
    md = to_markdown(v)
    assert "does not predict whether it will be approved" in md
    assert not re.search(r"\b(likely|probably|chance|expected to be approved)\b", md, re.I)

def test_f13_pending_first_with_the_rule():
    r, pol = report("F13")
    md = to_markdown(view(r, pol))
    assert "| Market value (valuation) | DB-HL-009 |" in md and "| Valuation report | DB-HL-009 |" in md
    assert "Collect the items in section 1" in md

def test_units_and_limit_direction():
    r, pol = report("F12")
    c = {x["rule_id"]: x for x in view(r, pol)["checks"]}
    assert (c["DB-HL-005"]["observed"], c["DB-HL-005"]["limit"]) == ("Rs 90,000 a month", "at least Rs 25,000 a month")
    assert (c["DB-HL-011"]["observed"], c["DB-HL-011"]["limit"]) == ("57.1%", "at most 55%")
    assert c["DB-HL-021"]["limit"].startswith("at least") and c["DB-HL-012"]["limit"] == "at most 30 years"
    r, pol = report("F13")
    assert {x["rule_id"]: x for x in view(r, pol)["checks"]}["DB-HL-005"]["limit"] == "at least Rs 3,60,000 a year (ITR)"
    assert rupees(1234567) == "Rs 12,34,567" and rupees(999) == "Rs 999" and person("regional_credit_head") == "Regional Credit Head"

def test_draft_notice_in_plain_words():
    from tests.test_engine import draft_rules
    g, dr = GOLD["F12"], draft_rules()
    r = run(LoanFile.model_validate(g["file"]), dr, as_on=D("2027-01-15")).dict()
    pol = dr.in_force("home_loan", D("2027-01-15"))
    assert view(r, pol)["notices"] == ["Policy v1.1.0 is a draft: not yet approved by the bank. Results show what it "
                                       "would require; confirm with credit before relying on them."]
    r, pol = report("F16", "2026-12-15")                     # v1.0.0 is approved: no notice
    assert view(r, pol)["notices"] == []

def test_html_escapes_and_has_no_scripts():
    r, pol = report("F12")
    v = view(r, pol)
    v["checks"][0]["note"] = "<script>alert(1)</script> & co"
    h = to_html(v)
    assert "<script" not in h and "&lt;script&gt;" in h and "&amp; co" in h

def test_rbi_link_for_cited_paragraphs_only():
    r, pol = report("F12")
    c = {x["rule_id"]: x for x in view(r, pol)["checks"]}
    assert c["DB-HL-009"]["rbi"].endswith("para 111") and c["DB-HL-009"]["rbi_url"] == RBI["CF"][1]
    assert c["DB-HL-011"]["rbi"] == "Bank rule only" and c["DB-HL-011"]["rbi_url"] is None

@pytest.mark.skipif(not (ROOT.parent / "bank-policy-qa" / "data" / "sources.yaml").is_file(),
                    reason="bank-policy-qa checkout not next to this repo")
def test_rbi_pages_match_1a_sources():
    src = (ROOT.parent / "bank-policy-qa" / "data" / "sources.yaml").read_text(encoding="utf-8")
    for _, url in RBI.values():
        assert f'source_url: "{url}"' in src

def test_example_reports_are_what_the_code_prints():
    files = B.build()
    assert sorted(files) == sorted(p.name for p in (ROOT / "docs" / "reports").iterdir())
    for name, text in files.items():
        assert (ROOT / "docs" / "reports" / name).read_text(encoding="utf-8") == text, f"run python -m scripts.build_reports ({name})"

def test_report_is_deterministic():
    assert B.build() == B.build()

def test_cli_writes_the_report(tmp_path, monkeypatch, capsys):
    from precheck import __main__ as cli
    monkeypatch.setattr(cli, "LOGS", tmp_path / "logs")
    assert cli.main([str(ROOT / "golden" / "F13.json"), "--report", str(tmp_path / "out"), "--no-ask"]) == 0
    md = (tmp_path / "out" / "F13.md").read_text(encoding="utf-8")
    assert md == (ROOT / "docs" / "reports" / "F13.md").read_text(encoding="utf-8")
    assert (tmp_path / "out" / "F13.html").is_file()

def test_cli_report_lists_the_officers_answers(tmp_path, monkeypatch):
    from precheck import __main__ as cli
    import io
    monkeypatch.setattr(cli, "LOGS", tmp_path / "logs")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    cli.main([str(ROOT / "golden" / "F07.json")])
    import sqlite3
    t = sqlite3.connect(tmp_path / "logs" / "checkpoints.sqlite").execute(
        "select thread_id from checkpoints limit 1").fetchone()[0]
    assert cli.main(["--resume", t, "--answer", "applicants[0].credit_score=690", "--report", str(tmp_path / "o")]) == 0
    md = (tmp_path / "o" / "F07.md").read_text(encoding="utf-8")
    assert "`applicants[0].credit_score` = 690 (round 1)" in md and "Regional Credit Head" in md

# ---------------------------------------------------------------- the eval
FIXTURE = ROOT / "tests" / "fixtures" / "judge_answers_synthetic.json"

@pytest.fixture(scope="module")
def results():
    from eval.recorded import RecordedOneA
    return E.run_all(RULES, RecordedOneA(FIXTURE))              # known answers: exact numbers

def test_eval_on_the_golden_set(results):
    m = E.score(results)
    assert (m["runs"], m["missed_pending"], m["wrongly_passed"], m["extra_pending"]) == (59, 0, 0, 0)
    assert m["checks_right"] == m["checks_expected"] and m["status_right"] == 59
    assert m["model_calls"] == 9 and m["pending_expected"] == 10            # 5 notes files x 2 rules, less F18's colony (F48: 7 Dec)
                                                                            # (settled by code, 2 Dec); 3 pending + 1 confirm;
                                                                            # + F47's 2 LAP officer-to-confirm facts (S2)
    assert m["results_cited"] == m["results"] > 0 and E.gate(m)

def _doctor(results, gid, fn):
    out = copy.deepcopy(results)
    for g, e, r in out:
        if g["golden_id"] == gid:
            fn(r)
    return E.score(out)

def test_eval_counts_a_missed_pending_item(results):
    def drop(r):
        r["pending"] = [p for p in r["pending"] if p["id"] != "applicants[0].credit_score"]
    m = _doctor(results, "F07", drop)
    assert m["missed_pending"] == 1 and not E.gate(m)

@pytest.mark.parametrize("gid,new,wrong", [("F07", OK, 1), ("F12", DEV, 1), ("F04", OK, 1), ("F12", Q, 0), ("F01", NE, 0)])
def test_eval_wrongly_passed_is_only_the_favourable_direction(results, gid, new, wrong):
    def setst(r):
        r["status"] = new
    m = _doctor(results, gid, setst)
    assert m["wrongly_passed"] == wrong and m["status_right"] == 58

def test_eval_citation_coverage(results):
    def uncite(r):
        r["checks"]["DB-HL-011"]["link"] = ""
    m = _doctor(results, "F12", uncite)
    assert m["results_cited"] == m["results"] - 1 and not E.gate(m)

def test_eval_cli_and_json_on_the_committed_recording(tmp_path, capsys):
    """Whatever the recording holds (synthetic or live), the CI gate holds: 0 missed, 0 wrongly passed, all cited."""
    assert E.main(["--json", str(tmp_path / "e.json")]) == 0
    out = capsys.readouterr().out
    assert "1. missed pending items   0 of 10" in out and "golden files reviewed by a banker: 54 of 54" in out
    assert "6. options failing re-check 0 of" in out
    assert "answers: recorded (" in out
    j = json.loads((tmp_path / "e.json").read_text(encoding="utf-8"))
    assert j["wrongly_passed"] == 0 and j["missed_pending"] == 0 and j["reviewed"] == [54, 54]
    assert j["options_failing"] == 0 and j["options_right"] == j["options_expected"] == 13

# ---------------------------------------------------------------- 1 Dec: Anurag's 10-minute read ("next step unclear")
def test_f12_box_names_the_reason_and_the_next_step():
    r, pol = report("F12")
    v = view(r, pol)
    assert v["meaning"] == "Do not submit as it is, because:"
    assert v["reasons"] == ["Maximum tenure (DB-HL-012): 31 years on the file against at most 30 years; no deviation "
                            "is allowed on this rule."]
    assert v["next"] == ("Next step: do not submit as it is. Discuss the option in section 4 with the customer: tenure "
                         "360 months (30 years) instead of 372 months (31 years) (re-checked: deviation approval needed "
                         "for credit score and FOIR).")

def test_f28_box_does_not_claim_nothing_can_fix_it():
    """Only the deviation count fails. Week 9 S1: the options find what the 3 Dec ADR-002 note predicted - a 19-year
    tenure leaves two deviations - plus closing the existing loans or a smaller loan."""
    r, pol = report("F28")
    v = view(r, pol)
    assert v["reasons"] == ["3 deviations on the file; DB-HL-030 allows at most 2 on one loan."]
    assert v["next"].startswith("Next step: do not submit as it is. Discuss the 3 options in section 4")
    got = {tuple((c["change"], c["to"]) for c in o["changes"]): sorted(o["deviations"]) for o in r["options"]}
    assert got[(("loan.tenure_months", 228),)] == ["DB-HL-007", "DB-HL-011"]
    assert all(len(d) == 2 for d in got.values())

def test_deviation_codes_become_names_in_the_next_step():
    """The deviation-count fix (only if a policy allows a tenure deviation again; none does since 2 Dec) names them."""
    from precheck.report import _not_eligible
    r = {"checks": {"DB-HL-030": {"status": "fail", "limit": 2}}, "deviations": ["a", "b", "c"], "judgements": [],
         "fixes": [{"rule_id": "DB-HL-030", "rechecked": DEV,
                    "text": "3 deviations; at most 2 allowed. A tenure of 30 years leaves 2 (DB-HL-007, DB-HL-011)"}]}
    _, nxt = _not_eligible(r, None, "DB-HL-030", [])
    assert nxt.startswith("Next step: Bring the deviations down to 2: a tenure of 30 years leaves 2 (credit score and "
                          "FOIR)")

@pytest.mark.parametrize("g,e", RUNS, ids=IDS)
def test_every_not_eligible_says_why_and_what_next(g, e):
    r, pol = report(g["golden_id"], e["as_on"])
    v = view(r, pol)
    if r["status"] != NE:
        assert v["reasons"] == [] and v["next"] == ""
        return
    fails = [k for k, c in r["checks"].items() if c["status"] == "fail"]
    assert v["reasons"] and len(v["reasons"]) == len(fails)                   # one reason per failing check
    assert all(k in " ".join(v["reasons"]) for k in fails)
    assert v["next"].startswith("Next step: ") and (("section 4" in v["next"]) == bool(r["fixes"] or r["options"]))


# ---------------------------------------------------------------- Week 10 S1: every figure says what it is
# Before the officer re-test: "55 years" in the age row is the age AT MATURITY, "50 years" in DB-HL-021 is the
# building's RESIDUAL LIFE; unlabelled, both were read as the applicant's and the building's age.
@pytest.mark.parametrize("g,e", RUNS, ids=IDS)
def test_every_figure_on_the_file_is_labelled(g, e):
    r, pol = report(g["golden_id"], e["as_on"])
    v = view(r, pol, file=g["file"])
    md, page = to_markdown(v), text_of(to_html(v))
    for c in v["checks"] + v["deviations"]:
        if c["observed"] != "–":
            assert f"{c['what']}: {c['observed']}" in md, (c["rule_id"], c["observed"])
            assert c["what"] in page, c["rule_id"]

def test_f01_reads_as_the_file_is():
    g = GOLD["F01"]
    r, pol = report("F01")
    md = to_markdown(view(r, pol, file=g["file"]))
    line = next(x for x in md.splitlines() if x.startswith("**The file:**"))
    for s in ("Rs 60,00,000 over 20 years at 8.5%", "salaried, age 35", "Rs 1,20,000 a month", "score 760",
              "cost Rs 80,00,000", "valuer Rs 82,00,000", "building 8 years old"):
        assert s in line, s
    assert "| Age at maturity: 55 years |" in md
    assert "| Residual life of the building: 50 years |" in md

@pytest.mark.parametrize("gid", ["F08", "F13", "F39"])
def test_glance_per_product(gid):
    g = GOLD[gid]
    r, pol = report(gid)
    line = view(r, pol, file=g["file"])["glance"]
    want = {"F08": ["Rs 11,50,000 over 84 months at 9.5%", "car: on-road Rs 12,00,000 (petrol)", "age 35"],
            "F13": ["self-employed, age 40", "Rs 18,00,000 a year (ITR)", "no valuation yet", "score 745"],
            "F39": ["Rs 40,00,000 over 10 years at 9.5%", "property: residential flat, valuer Rs 55,00,000", "valuer Rs 55,00,000"]}[gid]
    for s in want:
        assert s in line, (gid, s)

@pytest.mark.parametrize("gid", [k for k, g in GOLD.items() if g["file"].get("notes")])
def test_glance_never_carries_the_notes(gid):
    g = GOLD[gid]
    r, pol = report(gid, g["expected"][0]["as_on"])
    line = view(r, pol, file=g["file"])["glance"]
    w = g["file"]["notes"].lower().replace(";", " ").replace(",", " ").replace(".", " ").split()
    runs = [" ".join(w[i:i + 3]) for i in range(len(w) - 2)]          # any three words in a row from the notes
    assert not [x for x in runs if x in line.lower()], gid

def test_no_file_no_summary_line():
    r, pol = report("F01")
    v = view(r, pol)
    assert v["glance"] == "" and "**The file:**" not in to_markdown(v) and "The file:" not in text_of(to_html(v))
