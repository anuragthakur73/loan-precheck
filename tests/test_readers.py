# Project 2, Week 15 S2 (ADR-010): the model reader, the conversion from print to value, and the accuracy score. No network:
# the model is a stand-in that returns what the test gives it. Live accuracy comes only from eval/slips.py --record.
import base64, json, types
import pytest
from fastapi.testclient import TestClient
from eval import slips as E
from precheck import application as A, documents as D, killswitch, readers as R, slip_text as T
from precheck.api import create_app
from slips import build as S

EXP = E.expected()
PRINTED = {"employer": "Example Textiles Pvt Ltd", "pay_month": "OCTOBER 2026", "net_pay": "Rs. 61,000.00",
           "gross_pay": "68,000.00", "date_of_joining": "11/07/2022"}

class Fake:
    """Stands in for anthropic.Anthropic(); keeps what it was sent."""
    def __init__(self, reply=PRINTED, stop="end_turn", boom=None):
        self.reply, self.stop, self.boom, self.sent = reply, stop, boom, []
        self.messages = self

    def create(self, **kw):
        self.sent.append(kw)
        if self.boom:
            raise self.boom
        text = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return types.SimpleNamespace(stop_reason=self.stop, usage=types.SimpleNamespace(input_tokens=2000, output_tokens=200),
                                     content=[types.SimpleNamespace(type="thinking"), types.SimpleNamespace(type="text", text=text)])

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("KILL_SWITCH", "KILL_SWITCH_MODEL_READER", "LOANPRECHECK_READER", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)

# ------------------------------------------------------------------ print -> value
@pytest.mark.parametrize("s,want", [
    ("Rs. 61,000.00", 61000), ("INR 37,000/-", 37000), ("1,18,000", 118000), ("118,000", 118000), ("₹ 26140", 26140), ("0", 0),
    ("45,000.50", 45000), ("12,34,567.00", 1234567), ("37,000)", 37000), ("Rs 5,000.", 5000),
    ("61,00", None), ("1,1800", None), ("6,1000", None), ("61.000", None), ("1,18,000 9,44,000", None), ("-500", None),
    ("(500)", None), ("Rs. -500", None), ("nil", None), ("", None), (None, None), (61000, None), ("999999999999", None)])
def test_money(s, want):
    assert T.money(s) == want

@pytest.mark.parametrize("s,want", [
    ("11/07/2022", "2022-07-11"), ("01-Apr-2019", "2019-04-01"), ("3 February 2025", "2025-02-03"), ("2022-07-11", "2022-07-11"),
    ("1st Sept 2020", "2020-09-01"), ("30.11.2020", "2020-11-30"),
    ("07/13/2022", None), ("31/02/2022", None), ("11/07/22", None), ("July 2022", None), ("", None), (None, None), ("01/01/1890", None)])
def test_date_is_day_first_and_never_guessed(s, want):
    assert T.date(s) == want

@pytest.mark.parametrize("s,want", [
    ("PAY SLIP FOR THE MONTH OF OCTOBER 2026", "2026-10"), ("Nov-2026", "2026-11"), ("Payslip 10/2026", "2026-10"),
    ("2026-12", "2026-12"), ("Dec '26", "2026-12"), ("01/10/2026 - 31/10/2026", "2026-10"), ("May 2026", "2026-05"),
    ("01/10/2026 - 30/11/2026", None), ("13/2026", None), ("October", None), ("Oct 2026 / Nov 2026", None), (None, None)])
def test_month(s, want):
    assert T.month(s) == want

def test_employer_with_a_pan_is_blank_and_extra_fields_are_dropped():
    v = T.values(PRINTED | {"employer": f"{S.EMPLOYEE} {S.PAN}", "name": S.EMPLOYEE})
    assert v["employer"] is None and set(v) == set(D.FIELDS)

@pytest.mark.parametrize("sid", sorted(S.SETS))
def test_what_the_builder_prints_converts_back_to_the_truth(sid):
    lay, st = S.SETS[sid]["layout"], S.SETS[sid]
    for t in S.truth(sid):
        y, m = t["pay_month"].split("-")
        name = S.MONTHS[int(m) - 1]
        got = T.values({"employer": t["employer"].upper(), "net_pay": f"Rs. {S.rs(t['net_pay'])}.00", "gross_pay": S.rs(t["gross_pay"]),
                        "pay_month": {"A": f"{name} {y}".upper(), "B": f"{name[:3]}-{y}", "C": f"{m}/{y}"}[lay],
                        "date_of_joining": t["date_of_joining"] and S._date(t["date_of_joining"], lay)})
        assert all(E.judge(f, got[f], t[f]) == "right" for f in D.FIELDS), (got, t)

# ------------------------------------------------------------------ the model reader
def test_reads_five_fields_with_cost_and_version():
    f = Fake()
    r = R.ModelReader(f).read(b"img", "image/png")
    assert (r.employer, r.pay_month, r.net_pay, r.gross_pay, r.date_of_joining) == (
        "Example Textiles Pvt Ltd", "2026-10", 61000, 68000, "2022-07-11")
    assert r.error is None and r.by == f"{R.MODEL} {R.PROMPT_VERSION}" and r.cost_usd == 0.0003 and r.ms >= 0
    kw = f.sent[0]
    assert kw["model"] == R.MODEL and kw["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert set(kw["output_config"]["format"]["schema"]["properties"]) == set(D.FIELDS)
    img, text = kw["messages"][0]["content"]
    assert img["source"] == {"type": "base64", "media_type": "image/png", "data": base64.b64encode(b"img").decode()}

@pytest.mark.parametrize("fake,why", [
    (Fake(boom=TimeoutError("secret-detail")), "TimeoutError"), (Fake(stop="max_tokens"), "max_tokens"), (Fake(stop="refusal"), "refusal"),
    (Fake("not json"), "not the five fields"), (Fake("[]"), "not the five fields"),
    (Fake(PRINTED | {"name": S.EMPLOYEE}), "not the five fields"), (Fake({"net_pay": "1"}), "not the five fields")])
def test_a_failed_read_is_blank_with_a_reason_never_an_exception(fake, why):
    r = R.ModelReader(fake).read(b"img", "image/png")
    assert why in r.error and "secret" not in r.error and all(getattr(r, f) is None for f in D.FIELDS)

def test_no_key_and_no_client_calls_nothing():
    assert R.ModelReader().read(b"img", "image/png").error == "no API key"

@pytest.mark.parametrize("name", ["KILL_SWITCH", "KILL_SWITCH_MODEL_READER"])
def test_kill_switch_by_variable_or_file_without_a_restart(name, monkeypatch, tmp_path):
    f = Fake()
    reader = R.ModelReader(f)
    monkeypatch.setenv(name, "1")
    assert reader.read(b"img", "image/png").error == "switched off" and f.sent == []
    monkeypatch.delenv(name)
    assert reader.read(b"img", "image/png").error is None
    assert not killswitch.off("model_reader", tmp_path)
    (tmp_path / name).touch()
    assert killswitch.off("model_reader", tmp_path)
    assert killswitch.off("other", tmp_path) == (name == "KILL_SWITCH")

def test_readers_are_off_unless_asked_for(monkeypatch):
    assert R.from_env() == {}
    monkeypatch.setenv("LOANPRECHECK_READER", "model")
    assert list(R.from_env()) == ["model"]
    monkeypatch.setenv("LOANPRECHECK_READER", "model, ocr")
    assert list(R.from_env()) == ["model", "ocr"]
    monkeypatch.setenv("LOANPRECHECK_READER", "modle")
    with pytest.raises(SystemExit, match="modle"):
        R.from_env()

# ------------------------------------------------------------------ through the API
def service(fake):
    c = TestClient(create_app(A.Store(), readers={"model": R.ModelReader(fake)}))
    a = c.post("/applications", json={"product": "vehicle_loan", "as_on": "2027-01-15"}).json()
    a["loan_file"]["applicants"][0]["type"] = "salaried"
    u = f"/applications/{a['application_id']}"
    return c, u, c.put(f"{u}/file", json={"version": 1, "loan_file": a["loan_file"]}).json()

def img(i=0):
    return (E.SLIPS / EXP["sets"]["S01"]["slips"][i]["image"]).read_bytes()

def test_upload_reads_but_fills_nothing_until_the_officer_confirms():
    c, u, a = service(Fake(PRINTED | {"net_pay": "67,000.00"}))        # a misread: 61,000 is printed
    before = a["loan_file"]
    a = c.post(f"{u}/documents", params={"version": a["version"]}, content=img()).json()
    d = a["documents"][0]
    assert d["readings"]["model"]["net_pay"] == 67000 and d["confirmed"] is None and a["loan_file"] == before
    assert a["events"][-1]["detail"]["readers"] == {"model": "read"}
    assert c.post(f"{u}/income/0/fill", json={"version": a["version"]}).status_code == 409
    truth = EXP["sets"]["S01"]["slips"][0]["fields"]
    a = c.post(f"{u}/documents/D1/confirm", json={"version": a["version"], "fields": truth}).json()
    assert a["documents"][0]["corrected"] == {"model": ["net_pay"]}
    a = c.post(f"{u}/income/0/fill", json={"version": a["version"]}).json()
    assert a["loan_file"]["applicants"][0]["net_monthly_income"] == 61000

def test_a_failed_reader_still_leaves_a_slip_to_type_from_and_is_not_a_misread():
    c, u, a = service(Fake(boom=TimeoutError()))
    r = c.post(f"{u}/documents", params={"version": a["version"]}, content=img())
    a = r.json()
    assert r.status_code == 201 and a["events"][-1]["detail"]["readers"] == {"model": "model call failed (TimeoutError)"}
    a = c.post(f"{u}/documents/D1/confirm", json={"version": a["version"], "fields": EXP["sets"]["S01"]["slips"][0]["fields"]}).json()
    assert a["documents"][0]["corrected"] == {}

def test_an_upload_that_will_be_refused_is_never_sent_to_the_model():
    f = Fake()
    c, u, a = service(f)
    a = c.post(f"{u}/documents", params={"version": a["version"]}, content=img()).json()
    assert len(f.sent) == 1
    for params, body in (({"version": a["version"]}, img()), ({"version": a["version"] - 1}, img(1)), ({"version": a["version"]}, b"%PDF")):
        assert c.post(f"{u}/documents", params=params, content=body).status_code in (409, 415)
    assert len(f.sent) == 1 and c.get(u).json() == a

# ------------------------------------------------------------------ the score
def recording(change=lambda image, p: p, runs=1):
    """Every slip read perfectly, then changed by the test."""
    reads = {}
    for st in EXP["sets"].values():
        for s in st["slips"]:
            t = s["fields"]
            p = {"employer": t["employer"], "pay_month": t["pay_month"], "net_pay": S.rs(t["net_pay"]), "gross_pay": S.rs(t["gross_pay"]),
                 "date_of_joining": t["date_of_joining"]}
            reads[s["sha256"]] = [{"printed": change(s["image"], dict(p)), "error": None, "tokens_in": 2000, "tokens_out": 200, "ms": 1500}] * runs
    return {"source": "made up for a test", "prompt_version": R.PROMPT_VERSION, "reads": reads}

def test_a_perfect_reader_scores_everything_and_the_problem_sets_still_stop():
    m = E.score(recording(runs=2), EXP)
    assert m["right"] == m["values"] == 300 and m["misses"] == [] and m["steady"] == 30
    assert m["sets"] == {"right": 16, "stopped": 4}                    # S07 and S08 are stopped, in both runs
    assert round(m["cost_per_slip"], 6) == 0.0003 and m["ms_median"] == 1500

def test_wrong_blank_and_made_up_are_told_apart():
    def change(image, p):
        if "S02-2026-10" in image: p["net_pay"] = "9,45,000"           # year-to-date column
        if "S03-2026-10" in image: p["net_pay"] = None
        if "S09-2026-10" in image: p["date_of_joining"] = "01/01/2020"
        return p
    m = E.score(recording(change), EXP)
    assert m["fields"]["net_pay"] == {"right": 28, "wrong": 1, "blank": 1, "made_up": 0}
    assert m["fields"]["date_of_joining"]["made_up"] == 1 and m["right"] == 147
    assert m["sets"] == {"stopped": 3, "typed": 1, "right": 5, "wrong": 1}      # S02 stopped: net over gross; S09 wrong

def test_a_believable_misread_is_the_one_the_officer_must_catch():
    m = E.score(recording(lambda image, p: p | ({"net_pay": "67,000"} if "S01" in image else {})), EXP)
    assert m["sets"]["wrong"] == 1 and "WRONG FIGURE" in E.show(recording(), m)

def test_failed_and_missing_reads_count_against_the_reader():
    rec = recording()
    shas = list(rec["reads"])
    rec["reads"][shas[0]] = [{"printed": None, "error": "model call failed (TimeoutError)", "tokens_in": None, "tokens_out": None, "ms": 9}]
    del rec["reads"][shas[1]]
    m = E.score(rec, EXP)
    assert m["unread"] == 2 and m["right"] == 140 and m["values"] == 150 and m["steady"] == 29

def test_stale_prompt_is_said():
    rec = recording() | {"prompt_version": "slip-v0"}
    assert "STALE" in E.show(rec, E.score(rec, EXP)) and "STALE" not in E.show(recording(), E.score(recording(), EXP))

def test_record_keeps_every_reply_and_nothing_when_it_cannot_run(capsys, monkeypatch, tmp_path):
    rec = E.record("model", R.ModelReader(Fake()), 2, EXP, "2026-12-17")
    assert len(rec["reads"]) == 30 and all(len(v) == 2 and v[0]["printed"] == PRINTED for v in rec["reads"].values())
    assert rec["source"].startswith(f"live: {R.MODEL}, recorded 2026-12-17 on ")
    with pytest.raises(SystemExit, match="no API key"):
        E.record("model", R.ModelReader(), 1, EXP, "2026-12-17")
    with pytest.raises(SystemExit, match="every call failed"):
        E.record("model", R.ModelReader(Fake(boom=TimeoutError())), 1, EXP, "2026-12-17")
    monkeypatch.setattr(E, "load", lambda *a: None)
    E.main([])
    assert capsys.readouterr().out.count("no accuracy figure") == 4

@pytest.mark.parametrize("which", list(E.SETS))
@pytest.mark.parametrize("reader", list(R.READERS))
def test_the_committed_recordings_are_live_complete_and_current(reader, which):
    rec = E.load(reader, which)
    if rec is None:
        pytest.skip("not run yet")
    assert rec["source"].startswith("live:") and rec["prompt_version"] == R.READERS[reader].version
    assert set(rec["reads"]) == {s["sha256"] for st in E.expected(which)["sets"].values() for s in st["slips"]}
    printed = json.dumps([x["printed"] for v in rec["reads"].values() for x in v])
    assert S.PAN not in printed and S.EMPLOYEE not in printed            # what reaches the record; OCR's raw words do hold them
