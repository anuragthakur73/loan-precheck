# Project 2, Week 15 S5 (ADR-013): ITRs for self-employed applicants. Done-when (Week 15 plan): fields measured; the officer
# confirms every field; the confirmed returns fill years of ITR and the latest year's income, sourced to the returns.
import datetime, hashlib, json, pathlib, types
import pytest
from fastapi.testclient import TestClient
from eval import itr as E
from itr import build as B
from precheck import application as A, documents as D, readers as R
from precheck.api import create_app
from precheck.slip_text import assessment_year, itr_form, itr_values
from slips.build import EMPLOYEE, PAN

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXP = E.expected()
T0 = datetime.datetime(2027, 1, 15, 10, 0, tzinfo=datetime.timezone.utc)
AS_ON = datetime.date(2027, 1, 15)

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("KILL_SWITCH", "KILL_SWITCH_MODEL_READER", "KILL_SWITCH_ITR_READER", "LOANPRECHECK_ITR_READER"):
        monkeypatch.delenv(k, raising=False)

def app(t="self_employed_non_professional", product="home_loan", **primary):
    a = A.create(product, AS_ON, at=T0, application_id="A-0000abcd")
    lf = json.loads(json.dumps(a.loan_file))
    lf["applicants"][0] |= {"type": t} | primary
    return A.update_file(a, lf, at=T0)

def add(a, fields, applicant=0, readings=None):
    sha = hashlib.sha256(json.dumps([fields, applicant]).encode()).hexdigest()
    return A.add_document(a, applicant, sha, "image/png", 1000, readings, at=T0, kind="itr")

def confirmed(sid, a=None):
    st = EXP["sets"][sid]
    a = a or app(st["type"])
    for r in st["returns"]:
        a = add(a, r["fields"])
        a = A.confirm_document(a, a.documents[-1].id, r["fields"], at=T0)
    return a

def ret(ay="2026-27", form="ITR-3", gti=1460000, ti=1310000, filed="2026-09-30"):
    return {"assessment_year": ay, "itr_form": form, "gross_total_income": gti, "total_income": ti, "filed_on": filed}

def primary(a):
    return a.loan_file["applicants"][0]

# ------------------------------------------------------------------ the documents
def test_expected_json_matches_the_builder_and_the_images():
    sha = {pathlib.Path(r["image"]).name: r["sha256"] for st in EXP["sets"].values() for r in st["returns"]}
    assert B.manifest(sha) == EXP and len(sha) == 15
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in B.IMG.iterdir()} == sha
    assert {s["layout"] for s in EXP["sets"].values()} == {"A", "B", "C"}

@pytest.mark.parametrize("sid", sorted(EXP["sets"]))
def test_each_set_gives_the_hand_written_result(sid):
    want, got = EXP["sets"][sid], A.income(confirmed(sid), 0)
    assert [p.code for p in got.problems] == want["problems"] and [n.code for n in got.notices] == want["notices"]
    assert got.facts == (want["facts"] or {})

# ------------------------------------------------------------------ print -> value
@pytest.mark.parametrize("s,want", [("2026-27", "2026-27"), ("A.Y. 2026-27", "2026-27"), ("AY 2026-2027", "2026-27"),
                                    ("Assessment Year (A.Y.) 2026-27", "2026-27"), ("2026-28", None), ("F.Y. 2025-26", None),
                                    ("Assessment Year 2026-27, relevant to the financial year ending 31 March", "2026-27"),
                                    ("Previous Year (F.Y.) 2025-26  Assessment Year (A.Y.) 2026-27", None), ("", None), (None, None)])
def test_assessment_year(s, want):
    assert assessment_year(s) == want

@pytest.mark.parametrize("s,want", [("ITR-3", "ITR-3"), ("ITR 4 (SUGAM)", "ITR-4"), ("Form ITR3", "ITR-3"), ("itr-1", "ITR-1"),
                                    ("ITR-5", None), ("ITR-3 / ITR-4", None), ("Form 16", None), (None, None)])
def test_itr_form(s, want):
    assert itr_form(s) == want

def test_values_drop_anything_else():
    v = itr_values(ret(gti="14,60,000", ti="Rs 13,10,000", filed="30-Sep-2026") | {"pan": PAN})
    assert v == {"assessment_year": "2026-27", "itr_form": "ITR-3", "gross_total_income": 1460000, "total_income": 1310000,
                 "filed_on": "2026-09-30"}

# ------------------------------------------------------------------ nothing unconfirmed; the fill
def test_a_readers_value_never_reaches_the_file_unconfirmed():
    bad = {"model": D.ItrReading(at=T0, **itr_values({k: str(v) for k, v in ret(ti=9999999).items()}))}
    a = add(app(), ret(), readings=bad)
    before = a.loan_file
    with pytest.raises(A.Refused, match="not confirmed"):
        A.fill_income(a, 0, at=T0)
    a = A.confirm_document(a, "D1", ret(), at=T0)
    assert a.loan_file == before and a.documents[0].corrected == {"model": ["total_income"]}
    a = A.fill_income(a, 0, at=T0)
    assert primary(a)["annual_income_itr"] == 1310000 and primary(a)["itr_years"] == 1

def test_fill_sources_and_ticks_itr_2y_only_with_two_years():
    a = A.fill_income(confirmed("I01"), 0, at=T0)
    assert (primary(a)["itr_years"], primary(a)["annual_income_itr"]) == (2, 1310000)
    assert a.facts_source["applicants[0].annual_income_itr"].source == "document:D1-D2" and "itr_2y" in a.loan_file["documents"]
    one = A.fill_income(confirmed("I04"), 0, at=T0)
    assert primary(one)["itr_years"] == 1 and "itr_2y" not in one.loan_file.get("documents", [])

def test_discard_takes_the_facts_back_and_unticks():
    a = A.discard_document(A.fill_income(confirmed("I01"), 0, at=T0), "D2", at=T0)
    assert "itr_years" not in primary(a) and "itr_2y" not in a.loan_file["documents"]

def test_redating_takes_the_facts_back():
    a = A.fill_income(confirmed("I01"), 0, at=T0)
    b = A.update_file(a, json.loads(json.dumps(a.loan_file)) | {"as_on": "2027-11-15"}, at=T0)
    assert "annual_income_itr" not in primary(b) and [p.code for p in A.income(b, 0).problems] == ["too_old"]

@pytest.mark.parametrize("rets,code", [
    ([ret(), ret(ti=1)], "same_year_twice"),
    ([ret(ay="2027-28", filed="2027-01-10")], "future_year"),
    ([ret(ti=1500000)], "total_over_gross"),
    ([ret(filed="2026-03-31")], "filed_date"),
    ([ret(filed="2027-01-16")], "filed_date"),
])
def test_problems(rets, code):
    a = app()
    for r in rets:
        a = add(a, r)
        a = A.confirm_document(a, a.documents[-1].id, r, at=T0)
    assert code in [p.code for p in A.income(a, 0).problems]

@pytest.mark.parametrize("ay", ["2026-28", "2026-26"])
def test_an_assessment_year_that_is_not_one_is_refused(ay):
    with pytest.raises(A.ApplicationError, match="not an assessment year"):
        A.confirm_document(add(app(), ret()), "D1", ret(ay=ay), at=T0)

def test_the_expected_year_moves_in_november():
    assert D.latest_expected(datetime.date(2026, 10, 31)) == 2025 and D.latest_expected(datetime.date(2026, 11, 1)) == 2026

def test_salaried_with_an_itr_is_stopped_and_slips_are_still_slips():
    assert "not_self_employed" in [p.code for p in A.income(confirmed("I01", app("salaried")), 0).problems]
    a = A.add_document(app(), 0, "a" * 64, "image/png", 10, at=T0)                 # a slip for a self-employed applicant
    assert A.kind_of(a, 0) == "salary_slip" and "not_salaried" in [p.code for p in A.income(a, 0).problems]

def test_kinds_do_not_mix():
    a = add(app(), ret())
    with pytest.raises(A.ApplicationError):
        A.confirm_document(a, "D1", {"employer": "X Ltd", "pay_month": "2026-12", "net_pay": 1, "gross_pay": 2}, at=T0)
    with pytest.raises(A.Refused, match="not a salary slip"):
        A.count_month(A.confirm_document(a, "D1", ret(), at=T0), "D1", "Increment from December", at=T0)
    with pytest.raises(ValueError, match="another kind"):
        D.Document(id="D1", type="itr", applicant=0, added_at=T0, sha256="a" * 64, media_type="image/png", size=1,
                   readings={"model": D.Reading(at=T0)})
    with pytest.raises(A.ApplicationError, match="unknown document kind"):
        A.add_document(app(), 0, "b" * 64, "image/png", 1, at=T0, kind="form16")
    full = app()
    for y in ("2023-24", "2024-25", "2025-26"):
        full = add(full, ret(ay=y))
    with pytest.raises(A.Refused, match="already has 3"):
        add(full, ret())

@pytest.mark.parametrize("extra", [{"pan": PAN}, {"name": EMPLOYEE}, {"acknowledgement_no": "1"}])
def test_identity_has_nowhere_to_go(extra):
    with pytest.raises(A.ApplicationError):
        A.confirm_document(add(app(), ret()), "D1", ret() | extra, at=T0)

def test_a_record_saved_before_s5_still_loads():
    old = A.add_document(app("salaried"), 0, "c" * 64, "image/png", 1, {"model": D.Reading(at=T0, net_pay=5)}, at=T0)
    data = json.loads(old.model_dump_json())
    for d in data["documents"]:
        d.pop("type")
    assert A.Application.model_validate(data).documents[0].readings["model"].net_pay == 5

# ------------------------------------------------------------------ the reader
class Fake:
    def __init__(self, reply):
        self.reply, self.sent, self.messages = reply, [], self
    def create(self, **kw):
        self.sent.append(kw)
        return types.SimpleNamespace(stop_reason="end_turn", usage=types.SimpleNamespace(input_tokens=1800, output_tokens=100),
                                     content=[types.SimpleNamespace(type="text", text=json.dumps(self.reply))])

PRINTED = {"assessment_year": "A.Y. 2026-27", "itr_form": "ITR-3", "gross_total_income": "14,60,000", "total_income": "13,10,000",
           "filed_on": "30-Sep-2026"}

def test_itr_reader():
    f = Fake(PRINTED)
    r = R.ItrModelReader(f).read(b"img", "image/png")
    assert isinstance(r, D.ItrReading) and r.total_income == 1310000 and r.filed_on == "2026-09-30" and r.by.endswith("itr-v1")
    assert set(f.sent[0]["output_config"]["format"]["schema"]["properties"]) == set(D.ITR_FIELDS)
    assert "income tax return" in f.sent[0]["messages"][0]["content"][1]["text"]
    assert isinstance(R.ItrModelReader(Fake({"x": 1})).read(b"i", "image/png"), D.ItrReading)

def test_itr_reader_off_by_default_and_named(monkeypatch):
    assert R.itr_from_env() == {}
    monkeypatch.setenv("LOANPRECHECK_ITR_READER", "model")
    assert isinstance(R.itr_from_env()["model"], R.ItrModelReader)
    monkeypatch.setenv("LOANPRECHECK_ITR_READER", "ocr")
    with pytest.raises(SystemExit):
        R.itr_from_env()
    monkeypatch.setenv("KILL_SWITCH_MODEL_READER", "1")                 # Week 16 S2 (ADR-015): the slip reader's switch
    assert R.ItrModelReader(Fake(PRINTED)).read(b"i", "image/png").error is None      # no longer stops the ITR reader
    monkeypatch.setenv("KILL_SWITCH_ITR_READER", "1")
    assert R.ItrModelReader(Fake(PRINTED)).read(b"i", "image/png").error == "switched off"

def test_api_end_to_end_with_the_itr_reader():
    f = Fake(PRINTED)
    c = TestClient(create_app(A.Store(), readers={}, itr_readers={"model": R.ItrModelReader(f)}))
    a = c.post("/applications", json={"product": "home_loan", "as_on": "2027-01-15"}).json()
    u = f"/applications/{a['application_id']}"
    a["loan_file"]["applicants"][0]["type"] = "self_employed_non_professional"
    a = c.put(f"{u}/file", json={"version": 1, "loan_file": a["loan_file"]}).json()
    for r in EXP["sets"]["I01"]["returns"]:
        a = c.post(f"{u}/documents", params={"version": a["version"], "kind": "itr"}, content=(E.DIR / r["image"]).read_bytes()).json()
        d = a["documents"][-1]
        assert d["type"] == "itr" and d["readings"]["model"]["total_income"] == 1310000
        a = c.post(f"{u}/documents/{d['id']}/confirm", json={"version": a["version"], "fields": r["fields"]}).json()
    assert a["documents"][0]["corrected"] == {"model": ["assessment_year", "gross_total_income", "total_income", "filed_on"]}
    assert c.post(f"{u}/documents/D1/confirm", json={"version": a["version"], "fields": ret() | {"pan": PAN}}).status_code == 422
    a = c.post(f"{u}/income/0/fill", json={"version": a["version"]}).json()
    assert a["loan_file"]["applicants"][0]["itr_years"] == 2 and PAN not in json.dumps(a) and len(f.sent) == 2
    assert c.post(f"{u}/documents", params={"version": a["version"], "kind": "form16"}, content=b"\x89PNG\r\n\x1a\n").status_code == 422

# ------------------------------------------------------------------ the eval
def perfect(change=lambda img, p: p):
    reads = {}
    for st in EXP["sets"].values():
        for r in st["returns"]:
            p = {k: str(v) for k, v in r["fields"].items()}
            reads[r["sha256"]] = [{"printed": change(r["image"], p), "error": None, "tokens_in": 1800, "tokens_out": 100, "ms": 900}]
    return {"source": "made up for a test", "prompt_version": R.ITR_VERSION, "reads": reads}

def test_eval_perfect_reader_and_a_misread():
    m = E.score(perfect(), EXP)
    assert m["right"] == m["values"] == 75 and m["sets"] == {"right": 8}
    bad = E.score(perfect(lambda img, p: p | ({"total_income": "1460000"} if "I01-2026-27" in img else {})), EXP)
    assert bad["sets"]["wrong"] == 1 and bad["fields"]["total_income"]["wrong"] == 1
    fy = E.score(perfect(lambda img, p: p | ({"assessment_year": "2025-26"} if "I02-2026-27" in img else {})), EXP)
    assert fy["sets"]["stopped"] == 1                                 # the financial year for the assessment year: two the same

def test_eval_says_when_nothing_is_recorded(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(E, "RECORDING", tmp_path / "none.json")
    E.main([])
    assert "no accuracy figure" in capsys.readouterr().out

def test_committed_recording_is_live_and_current():
    if not E.RECORDING.is_file():
        pytest.skip("no live run recorded yet")
    rec = json.loads(E.RECORDING.read_text(encoding="utf-8"))
    assert rec["source"].startswith("live:") and rec["prompt_version"] == R.ITR_VERSION
    assert set(rec["reads"]) == {r["sha256"] for st in EXP["sets"].values() for r in st["returns"]}
    assert PAN not in json.dumps([x["printed"] for v in rec["reads"].values() for x in v])
