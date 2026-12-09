# Week 8 S2: the drift check (scripts/snapshot_rules.py --check), LiveRules, and the live golden comparison.
# Offline: a fake 1A serves the saved snapshots (optionally changed); the real live run is scripts/live_golden.py,
# and test_live_golden_against_running_1a runs it only when PRECHECK_API is set (never in CI).
import copy, datetime, io, json, os, pathlib, shutil, urllib.request
import pytest
from scripts import snapshot_rules as S
from scripts import live_golden as L
from precheck.rules import LiveRules, SnapshotRules
from precheck.engine import run
from precheck.schema import LoanFile

ROOT = pathlib.Path(__file__).parent.parent
SNAPS = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "rules_snapshot").glob("*.json"))}
D = datetime.date.fromisoformat

def fake_1a(snaps: dict):
    """get(path, params) answering /v1/health and /v1/rules from snapshot dicts, as 1A does."""
    snaps = list(snaps.values())
    def get(path, params=None):
        if path == "/v1/health":
            pol = {}
            for s in snaps:
                pol.setdefault(s["product"], []).append({k: s[k] for k in ("version", "status", "effective_from",
                                                                          "effective_to")})
            return {"status": "ok", "api": "v1", "contract": "v0.7", "policies": pol}
        if path == "/v1/rules":
            d = params["as_on"]
            s = next((s for s in snaps if s["product"] == params["product"] and s["effective_from"] <= d
                      and (s["effective_to"] is None or d <= s["effective_to"])), None)
            return {"api": s["api"] if s else "v1", "contract": s["contract"] if s else "v0.7",
                    "in_force": {"in_force": s["version"] if s else None}, "rules": s["rules"] if s else []}
        raise AssertionError(path)
    return get

def live(change=None):
    s = copy.deepcopy(SNAPS)
    if change:
        change(s)
    return fake_1a(s)

def rule(s, key, rid):
    return next(r for r in s[key]["rules"] if r["rule_id"] == rid)

# ---------------------------------------------------------------- --check
def test_no_drift_when_1a_serves_the_snapshots():
    assert S.check(live()) == []

def test_param_change_in_1a_is_drift_with_the_exact_field():
    def c(s):
        rule(s, "home_loan_1.1.0", "DB-HL-011")["params"]["foir_bands"][1]["max_foir"] = 0.58
    assert S.check(live(c)) == ["home_loan v1.1.0 DB-HL-011: params.foir_bands[1].max_foir 0.55 saved, 0.58 live"]

def test_text_change_is_drift_via_content_hash():
    def c(s):
        r = rule(s, "home_loan_1.1.0", "DB-HL-001")
        r["text"] += " (amended)"
        r["content_hash"] = "f" * 64
    got = S.check(live(c))
    assert got[0].startswith("home_loan v1.1.0 DB-HL-001: content_hash ") and any(": text " in x for x in got)

def test_citation_change_is_drift():
    def c(s):
        rule(s, "vehicle_loan_1.0.0", "DB-VL-007")["link"] = "https://example.invalid/other"
    assert [x for x in S.check(live(c)) if "DB-VL-007: link" in x]

def test_status_change_is_drift():
    """A status change in 1A (approved 10 Dec 2026; or set back to draft) means the snapshot, and with it the
    report's draft notice, must be refreshed."""
    def c(s):
        s["home_loan_1.1.0"]["status"] = "draft"
        for r in s["home_loan_1.1.0"]["rules"]:
            r["policy_status"] = "draft"
    got = S.check(live(c))
    assert got[0] == "home_loan v1.1.0: status 'approved' saved, 'draft' live" and len(got) == 1 + len(
        SNAPS["home_loan_1.1.0"]["rules"])

def test_new_version_in_1a_is_drift():
    def c(s):
        v = copy.deepcopy(s["home_loan_1.1.0"])
        s["home_loan_1.1.0"]["effective_to"] = "2027-03-31"
        v.update(version="1.2.0", effective_from="2027-04-01")
        s["home_loan_1.2.0"] = v
    got = S.check(live(c))
    assert "home_loan v1.2.0: served by 1A, no snapshot saved" in got
    assert "home_loan v1.1.0: effective_to None saved, '2027-03-31' live" in got

def test_version_gone_from_1a_is_drift():
    def c(s):
        del s["lap_1.0.0"]
    assert S.check(live(c)) == ["lap v1.0.0: snapshot saved, 1A no longer serves it"]

def test_rule_added_or_removed_is_drift():
    def c(s):
        rs = s["vehicle_loan_1.0.0"]["rules"]
        extra = copy.deepcopy(rs[-1])
        extra["rule_id"] = "DB-VL-099"
        s["vehicle_loan_1.0.0"]["rules"] = [r for r in rs if r["rule_id"] != "DB-VL-020"] + [extra]
    got = S.check(live(c))
    assert "vehicle_loan v1.0.0 DB-VL-099: new rule in 1A" in got and "vehicle_loan v1.0.0 DB-VL-020: rule gone from 1A" in got

def test_check_writes_nothing(tmp_path):
    folder = tmp_path / "snap"
    shutil.copytree(ROOT / "rules_snapshot", folder)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    def c(s):
        rule(s, "home_loan_1.0.0", "DB-HL-007")["params"]["min_score"] = 720
    assert S.check(live(c), folder)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before

def test_cli_exit_codes(capsys):
    assert S.main(["--check"], live()) == 0
    assert capsys.readouterr().out.startswith("no drift: 4 policy versions, 107 rules match")
    def c(s):
        rule(s, "home_loan_1.1.0", "DB-HL-030")["params"]["max_deviations_per_loan"] = 3
    assert S.main(["--check"], live(c)) == 1
    out = capsys.readouterr().out
    assert "DRIFT: 1 difference(s)" in out and "DB-HL-030: params.max_deviations_per_loan 2 saved, 3 live" in out

# ---------------------------------------------------------------- LiveRules
def _serve(monkeypatch, get):
    calls = []
    def urlopen(url, timeout):
        q = dict(x.split("=") for x in url.split("?", 1)[1].split("&"))
        calls.append(q)
        return io.BytesIO(json.dumps(get("/v1/rules", q)).encode())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return calls

def test_live_rules_equal_snapshot_rules(monkeypatch):
    _serve(monkeypatch, live())
    lr, sr = LiveRules(), SnapshotRules()
    for product, d in (("home_loan", "2026-12-15"), ("home_loan", "2027-01-15"), ("vehicle_loan", "2027-01-15"),
                       ("lap", "2027-01-15")):
        assert lr.in_force(product, D(d)) == sr.in_force(product, D(d))
    assert lr.in_force("home_loan", D("2026-11-01")) is None            # before v1.0.0: no policy in force

def test_live_rules_ask_once_per_product_and_date(monkeypatch):
    calls = _serve(monkeypatch, live())
    lr = LiveRules()
    f12 = LoanFile.model_validate(json.loads((ROOT / "golden" / "F12.json").read_text(encoding="utf-8"))["file"])
    r = run(f12, lr)                                                    # Not Eligible: the fix re-check runs again
    assert r.status == "Not Eligible" and r.fixes and lr.calls == 1 and len(calls) == 1

def test_live_rules_refuse_another_api_version(monkeypatch):
    def get(path, q):
        return {**live()(path, q), "api": "v2"}
    _serve(monkeypatch, get)
    with pytest.raises(RuntimeError, match="/v1 only"):
        LiveRules().in_force("home_loan", D("2027-01-15"))

# ---------------------------------------------------------------- the live golden comparison, offline
def test_compare_finds_no_difference_on_the_snapshot_rules():
    from langgraph.checkpoint.memory import InMemorySaver
    from precheck import graph as G
    from eval.recorded import RecordedOneA
    one = RecordedOneA(ROOT / "tests" / "fixtures" / "judge_answers_synthetic.json")
    app = G.build(SnapshotRules(), InMemorySaver(), one)
    n = 0
    for g, e in L.golden_runs():
        assert L.compare(L.run_graph(app, g["file"], D(e["as_on"]), one if g["file"].get("notes") else None)["report"],
                         e) == []
        n += 1
    assert n == 59                                      # Week 9 S1: F35-F37; S2: F38-F47 (LAP); F48 (7 Dec); S4: F49-F54

def test_compare_reports_each_difference():
    g, e = next((g, e) for g, e in L.golden_runs() if g["golden_id"] == "F12")
    r = run(LoanFile.model_validate(g["file"]), SnapshotRules()).dict()
    r["checks"]["DB-HL-011"]["status"] = "pass"
    r["status"] = "Eligible"
    assert L.compare(r, e) == ["status: 'Eligible', expected 'Not Eligible'", "DB-HL-011: pass, expected deviation"]

@pytest.mark.skipif(not os.environ.get("PRECHECK_API"), reason="set PRECHECK_API=http://127.0.0.1:8000 with 1A running")
def test_live_golden_against_running_1a():
    assert L.main(os.environ["PRECHECK_API"]) == 0
