# Project 2, Week 15 S1 (ADR-009): salary slips and the officer-confirm step. Done-when (Week 15 plan): 30 synthetic
# slips with known values; no reader's value reaches the loan file unless the officer confirmed it; a fact leaves the
# file with the document behind it.
import datetime, hashlib, json, pathlib
import pytest
from fastapi.testclient import TestClient
from precheck import application as A, documents as D
from precheck.api import create_app, Images
from precheck.engine import OK
from slips import build as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXP = json.loads((ROOT / "slips" / "expected.json").read_text(encoding="utf-8"))
SETS = EXP["sets"]
T0 = datetime.datetime(2027, 1, 15, 10, 0, tzinfo=datetime.timezone.utc)
AS_ON = datetime.date.fromisoformat(EXP["as_on"])
SRC = "document:D1-D2-D3"

def app(product="home_loan", **primary):
    a = A.create(product, AS_ON, at=T0, application_id="A-0000abcd")
    lf = json.loads(json.dumps(a.loan_file))
    lf["applicants"][0] |= {"type": "salaried"} | primary
    return A.update_file(a, lf, at=T0)

def add(a, fields, applicant=0, readings=None):
    sha = hashlib.sha256(json.dumps([fields, applicant]).encode()).hexdigest()
    return A.add_document(a, applicant, sha, "image/png", 1000, readings, at=T0)

def slip(**kw):
    return {"employer": "Example Textiles Pvt Ltd", "pay_month": "2026-12", "net_pay": 61000, "gross_pay": 68000,
            "date_of_joining": "2022-07-11"} | kw

def confirmed(sid, a=None, applicant=0):
    a = a or app()
    for s in SETS[sid]["slips"]:
        a = add(a, s["fields"], applicant)
        a = A.confirm_document(a, a.documents[-1].id, s["fields"], at=T0)
    return a

def primary(a):
    return a.loan_file["applicants"][0]

# ------------------------------------------------------------------ the slips
def test_expected_json_matches_the_builder_and_the_images_are_the_ones_committed():
    sha = {pathlib.Path(s["image"]).name: s["sha256"] for st in SETS.values() for s in st["slips"]}
    assert S.manifest(sha) == EXP and len(sha) == 30
    on_disk = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT / "slips" / "img").iterdir()}
    assert on_disk == sha

def test_the_sets_cover_three_layouts_and_worn_images():
    assert {s["layout"] for s in SETS.values()} == {"A", "B", "C"}
    assert {s["look"] for s in SETS.values()} == {"clean", "scan", "dim"}
    assert all(s["fields"]["net_pay"] <= s["fields"]["gross_pay"] for st in SETS.values() for s in st["slips"])

@pytest.mark.parametrize("sid", sorted(SETS))
def test_each_set_gives_the_hand_written_result(sid):
    want, got = SETS[sid], A.income(confirmed(sid), 0)
    assert [p.code for p in got.problems] == want["problems"]
    assert [n.code for n in got.notices] == want["notices"]
    assert got.facts == (want["facts"] or {}) and got.ready == (want["facts"] is not None)

# ------------------------------------------------------------------ the rule: nothing unconfirmed
READ = {"model": D.Reading(at=T0, employer="Example Textiles", pay_month="2026-12", net_pay=999_999, gross_pay=68000,
                           date_of_joining="2022-07-11")}

def test_a_readers_value_never_reaches_the_file_unconfirmed():
    a = app()
    before = a.loan_file
    for m in ("2026-10", "2026-11", "2026-12"):
        a = add(a, slip(pay_month=m), readings=READ)
    s = A.income(a, 0)
    assert a.loan_file == before and not s.ready and s.facts == {} and "not_confirmed" in [p.code for p in s.problems]
    with pytest.raises(A.Refused, match="not confirmed"):
        A.fill_income(a, 0, at=T0)
    for d, m in zip(a.documents, ("2026-10", "2026-11", "2026-12")):
        a = A.confirm_document(a, d.id, slip(pay_month=m), at=T0)
        assert a.loan_file == before                   # confirming alone doesn't fill; the officer does
    a = A.fill_income(a, 0, at=T0)
    assert primary(a)["net_monthly_income"] == 61000 and "999999" not in json.dumps(a.loan_file)

def test_one_unconfirmed_slip_of_three_stops_the_fill():
    a = app()
    for m in ("2026-10", "2026-11", "2026-12"):
        a = add(a, slip(pay_month=m), readings=READ)
    for d, m in list(zip(a.documents, ("2026-10", "2026-11")))[:2]:
        a = A.confirm_document(a, d.id, slip(pay_month=m), at=T0)
    with pytest.raises(A.Refused, match="D3"):
        A.fill_income(a, 0, at=T0)

def test_corrections_are_counted_per_reader():
    a = add(app(), slip(), readings=READ)
    a = A.confirm_document(a, "D1", slip(), at=T0)
    assert a.documents[0].corrected == {"model": ["employer", "net_pay"]}
    assert a.events[-1].detail == {"document": "D1", "corrected": {"model": ["employer", "net_pay"]}}
    b = add(app(), slip(), readings={"ocr": D.Reading(at=T0, **slip(employer="EXAMPLE TEXTILES PRIVATE LIMITED."))})
    assert A.confirm_document(b, "D1", slip(), at=T0).documents[0].corrected == {"ocr": []}

# ------------------------------------------------------------------ filling
def test_fill_records_the_slips_as_the_source_and_ticks_the_checklist():
    a = A.fill_income(confirmed("S01"), 0, at=T0)
    assert primary(a)["net_monthly_income"] == 61000 and primary(a)["current_employer_months"] == 54
    for k in ("net_monthly_income", "current_employer_months"):
        assert a.facts_source[f"applicants[0].{k}"].source == SRC
    assert a.facts_source["applicants[0].type"].source == "typed"
    assert D.DOC_CODE in a.loan_file["documents"] and a.events[-1].kind == "facts_filled"
    assert a.events[-2].kind == "file_updated" and a.events[-2].detail["source"] == SRC

def test_changing_the_files_date_takes_the_filled_facts_back():
    """54 months on 15 Jan is 55 in February, and October's slip is then too old: filled facts hold for one date."""
    a = A.fill_income(confirmed("S01"), 0, at=T0)
    lf = json.loads(json.dumps(a.loan_file)) | {"as_on": "2027-02-15"}
    b = A.update_file(a, lf, at=T0)
    assert "net_monthly_income" not in primary(b) and "current_employer_months" not in primary(b)
    assert D.DOC_CODE not in b.loan_file["documents"] and not any(d.filled for d in b.documents)
    assert [p.code for p in A.income(b, 0).problems] == ["too_old"]
    lf["applicants"][0]["net_monthly_income"] = 60000          # a figure typed in the same edit is the officer's
    b = A.update_file(a, lf, at=T0)
    assert primary(b)["net_monthly_income"] == 60000
    assert b.facts_source["applicants[0].net_monthly_income"].source == "typed"
    again = A.update_file(a, json.loads(json.dumps(a.loan_file)) | {"loan": {"amount": 4_000_000}}, at=T0)
    assert primary(again)["net_monthly_income"] == 61000 and all(d.filled for d in again.documents)

def test_a_typed_figure_is_replaced_only_by_the_fill_and_the_officer_is_told():
    a = confirmed("S01", app(net_monthly_income=70000, current_employer_months=54))
    assert primary(a)["net_monthly_income"] == 70000
    assert [n.code for n in A.income(a, 0).notices] == ["replaces"]
    a = A.fill_income(a, 0, at=T0)
    assert primary(a)["net_monthly_income"] == 61000
    assert a.facts_source["applicants[0].current_employer_months"].source == SRC    # same value, now backed by slips

def test_no_joining_date_leaves_the_months_to_the_officer():
    a = A.fill_income(confirmed("S09", app(current_employer_months=30)), 0, at=T0)
    assert primary(a)["current_employer_months"] == 30
    assert a.facts_source["applicants[0].current_employer_months"].source == "typed"

def test_car_loan_needs_one_slip_and_does_not_tick_income_proof():
    a = add(app("vehicle_loan"), slip())
    a = A.fill_income(A.confirm_document(a, "D1", slip(), at=T0), 0, at=T0)
    assert primary(a)["net_monthly_income"] == 61000 and not a.loan_file.get("documents")

def test_the_checklist_waits_for_every_salaried_earner_and_unticks_when_one_goes():
    a = app()
    lf = json.loads(json.dumps(a.loan_file))
    lf["applicants"].append({"role": "co_applicant", "type": "salaried", "relationship": "spouse"})
    lf["documents"] = ["kyc"]
    a = A.fill_income(confirmed("S01", A.update_file(a, lf, at=T0)), 0, at=T0)
    assert a.loan_file["documents"] == ["kyc"]
    a = A.fill_income(confirmed("S03", a, applicant=1), 1, at=T0)
    assert a.loan_file["documents"] == ["kyc", D.DOC_CODE] and a.facts_source["documents"].source == "typed"
    a = A.discard_document(a, "D1", at=T0)             # the first applicant's slip, though the second's fill ticked it
    assert a.loan_file["documents"] == ["kyc"]
    assert a.loan_file["applicants"][1]["net_monthly_income"] == 26140 and "net_monthly_income" not in primary(a)

# ------------------------------------------------------------------ bonus and arrears (Anurag, 17 Dec 2026)
def nets(*pay, product="home_loan"):
    a = app(product)
    for m, p in zip(("2026-10", "2026-11", "2026-12"), pay):
        a = add(a, slip(pay_month=m, net_pay=p, gross_pay=200_000))
        a = A.confirm_document(a, a.documents[-1].id, slip(pay_month=m, net_pay=p, gross_pay=200_000), at=T0)
    return a

@pytest.mark.parametrize("pay,income,codes", [
    ((83000, 118000, 83000), 83000, ["month_left_out"]),
    ((90000, 90000, 120000), 90000, ["month_left_out"]),           # exactly 20% over the average of 1,00,000
    ((95000, 95000, 110000), 100000, []),                         # exactly 10% over: counted
    ((94999, 95000, 110001), 94999, ["month_left_out"]),          # a rupee more: left out
    ((105000, 105000, 90000), 100000, []),                        # exactly 10% under: counted, nothing said
    ((100000, 100000, 80000), 93333, ["net_varies"]),             # a low month is counted, and said
])
def test_a_month_well_above_the_others_is_left_out(pay, income, codes):
    s = A.income(nets(*pay), 0)
    assert s.facts["net_monthly_income"] == income and [n.code for n in s.notices] == codes

def test_the_officer_can_count_a_month_only_with_a_reason_on_record():
    a = nets(60000, 60000, 75000)
    for bad in ("", "        ", "  ok    ", f"see {S.PAN}"):
        with pytest.raises(A.ApplicationError):
            A.count_month(a, "D3", bad, at=T0)
    b = A.count_month(a, "D3", "Increment from December", at=T0)
    s = A.income(b, 0)
    assert s.facts["net_monthly_income"] == 65000 and [n.code for n in s.notices] == ["month_counted"]
    assert "Increment from December" in s.notices[0].text
    assert b.events[-1].kind == "month_counted" and b.events[-1].detail["reason"] == "Increment from December"
    b = A.fill_income(b, 0, at=T0)
    assert primary(b)["net_monthly_income"] == 65000
    b = A.count_month(b, "D3", None, at=T0)                        # taken back: the filled figure goes with it
    assert "net_monthly_income" not in primary(b) and A.income(b, 0).facts["net_monthly_income"] == 60000

def test_a_reason_belongs_to_the_figures_it_was_given_for():
    a = A.count_month(nets(60000, 60000, 75000), "D3", "Increment from December", at=T0)
    same = A.confirm_document(a, "D3", a.documents[2].confirmed.model_dump(mode="json"), at=T0)
    assert same.documents[2].count_reason == "Increment from December"
    a = A.confirm_document(a, "D3", slip(net_pay=150_000, gross_pay=200_000), at=T0)
    assert a.documents[2].count_reason is None and A.income(a, 0).facts["net_monthly_income"] == 60000

def test_count_needs_a_confirmed_slip():
    with pytest.raises(A.Refused, match="not confirmed"):
        A.count_month(add(app(), slip()), "D1", "Increment from December", at=T0)

# ------------------------------------------------------------------ taking back
@pytest.mark.parametrize("how", ["discard", "correct"])
def test_a_fact_leaves_the_file_with_the_document_behind_it(how):
    a = A.fill_income(confirmed("S01"), 0, at=T0)
    if how == "discard":
        a = A.discard_document(a, "D2", at=T0)
    else:
        a = A.confirm_document(a, "D2", slip(pay_month="2026-11", net_pay=60000), at=T0)
    assert "net_monthly_income" not in primary(a) and "current_employer_months" not in primary(a)
    assert not any(s.source.startswith("document") for s in a.facts_source.values())
    assert D.DOC_CODE not in a.loan_file["documents"] and not any(d.filled for d in a.documents)

def test_confirming_the_same_values_again_changes_no_fact():
    a = A.fill_income(confirmed("S01"), 0, at=T0)
    b = A.confirm_document(a, "D1", SETS["S01"]["slips"][0]["fields"], at=T0)
    assert b.loan_file == a.loan_file and b.facts_source == a.facts_source

def test_a_fact_typed_over_later_is_the_officers_and_stays():
    a = A.fill_income(confirmed("S01"), 0, at=T0)
    lf = json.loads(json.dumps(a.loan_file))
    lf["applicants"][0]["net_monthly_income"] = 58000
    a = A.discard_document(A.update_file(a, lf, at=T0), "D1", at=T0)
    assert primary(a)["net_monthly_income"] == 58000 and "current_employer_months" not in primary(a)

def test_a_document_number_is_never_used_twice():
    a = add(app(), slip())
    a = add(A.discard_document(a, "D1", at=T0), slip())
    assert [d.id for d in a.documents] == ["D2"]

# ------------------------------------------------------------------ what stops a fill
@pytest.mark.parametrize("slips,codes", [
    ([slip(pay_month="2026-11"), slip()], ["too_few"]),
    ([slip(pay_month="2026-11"), slip(pay_month="2026-11", net_pay=61001), slip()], ["same_month_twice"]),
    ([slip(pay_month="2026-12"), slip(pay_month="2027-01"), slip(pay_month="2027-02")], ["future_month"]),
    ([slip(pay_month="2026-10"), slip(pay_month="2026-11"), slip(net_pay=68001)], ["net_over_gross"]),
    ([slip(pay_month=m, date_of_joining="2026-11-02") for m in ("2026-10", "2026-11", "2026-12")], ["joined_after_slip"]),
    ([slip(pay_month=m) for m in ("2026-09", "2026-10", "2026-11")], ["too_old"]),
])
def test_problems_stop_the_fill(slips, codes):
    a = app()
    for f in slips:
        a = add(a, f)
        a = A.confirm_document(a, a.documents[-1].id, f, at=T0)
    assert [p.code for p in A.income(a, 0).problems] == codes
    with pytest.raises(A.Refused):
        A.fill_income(a, 0, at=T0)

@pytest.mark.parametrize("t", [None, "self_employed_professional"])
def test_only_a_salaried_applicant(t):
    assert "not_salaried" in [p.code for p in A.income(confirmed("S01", app(type=t)), 0).problems]

def test_documents_are_frozen_with_the_file_and_tied_to_their_applicant():
    a = confirmed("S01")
    lf = json.loads(json.dumps(a.loan_file))
    lf["applicants"] = [{"role": "co_applicant"}, {"role": "primary"}]
    with pytest.raises(A.Refused, match="has salary slips"):
        A.update_file(a, lf, at=T0)
    two = json.loads(json.dumps(app().loan_file))
    two["applicants"].append({"role": "co_applicant", "type": "salaried"})
    b = confirmed("S03", A.update_file(app(), two, at=T0), applicant=1)
    with pytest.raises(A.Refused, match="applicant 1 has salary slips"):
        A.update_file(b, app().loan_file, at=T0)
    data = a.model_dump(mode="json") | {"state": "checked", "precheck": {"at": T0.isoformat(), "status": OK, "policy_version": "x", "report": {}}}
    frozen = A.Application.model_validate(data)
    for change in (lambda: add(frozen, slip(net_pay=1)), lambda: A.confirm_document(frozen, "D1", slip(), at=T0),
                   lambda: A.discard_document(frozen, "D1", at=T0), lambda: A.fill_income(frozen, 0, at=T0),
                   lambda: A.count_month(frozen, "D1", "Increment from December", at=T0)):
        with pytest.raises(A.Refused, match="can't be changed in state"):
            change()

# ------------------------------------------------------------------ privacy
@pytest.mark.parametrize("extra", [{"name": S.EMPLOYEE}, {"pan": S.PAN}, {"employee": S.EMPLOYEE}])
def test_a_reader_or_officer_cannot_add_identity(extra):
    with pytest.raises(ValueError):
        D.Reading(at=T0, **slip(), **extra)
    with pytest.raises(A.ApplicationError):
        A.confirm_document(add(app(), slip()), "D1", slip() | extra, at=T0)

@pytest.mark.parametrize("employer", [f"Example Ltd {S.PAN}", "Example 1234 5678 9012"])
def test_an_identity_number_in_the_employer_box_is_refused(employer):
    with pytest.raises(A.ApplicationError, match="PAN or Aadhaar"):
        A.confirm_document(add(app(), slip()), "D1", slip(employer=employer), at=T0)

# ------------------------------------------------------------------ the API, end to end with no reader
@pytest.fixture
def c():
    store = A.Store()
    yield TestClient(create_app(store))
    store.close()

def image(sid, i):
    return (ROOT / "slips" / SETS[sid]["slips"][i]["image"]).read_bytes()

def start(c, product="home_loan"):
    a = c.post("/applications", json={"product": product, "as_on": EXP["as_on"]}).json()
    a["loan_file"]["applicants"][0]["type"] = "salaried"
    return c.put(f"/applications/{a['application_id']}/file", json={"version": 1, "loan_file": a["loan_file"]}).json()

def test_api_upload_confirm_fill_discard(c):
    a = start(c)
    u = f"/applications/{a['application_id']}"
    for i, s in enumerate(SETS["S04"]["slips"]):
        r = c.post(f"{u}/documents", params={"version": a["version"]}, content=image("S04", i))
        assert r.status_code == 201, r.text
        a = r.json()
        d = a["documents"][-1]
        assert d["media_type"] == "image/jpeg" and d["sha256"] == s["sha256"] and d["confirmed"] is None
        got = c.get(f"{u}/documents/{d['id']}/image")
        assert got.content == image("S04", i) and got.headers["content-type"] == "image/jpeg"
        assert c.post(f"{u}/income/0/fill", json={"version": a["version"]}).status_code == 409
        a = c.post(f"{u}/documents/{d['id']}/confirm", json={"version": a["version"], "fields": s["fields"]}).json()
    assert c.get(f"{u}/income/0").json()["facts"] == SETS["S04"]["facts"]
    a = c.post(f"{u}/income/0/fill", json={"version": a["version"]}).json()
    assert a["loan_file"]["applicants"][0]["net_monthly_income"] == 70333
    assert S.PAN not in json.dumps(a) and S.EMPLOYEE not in json.dumps(a)
    sha = a["documents"][0]["sha256"]
    a = c.request("DELETE", f"{u}/documents/D1", params={"version": a["version"]}).json()
    assert "net_monthly_income" not in a["loan_file"]["applicants"][0]
    assert c.get(f"{u}/documents/D1/image").status_code == 404
    assert c.app.state.images.get(a["application_id"], sha) is None

def test_api_refusals_change_nothing_and_keep_no_image(c):
    a = start(c)
    u, v = f"/applications/{a['application_id']}", a["version"]
    ok = image("S01", 0)
    for r, code in ((c.post(f"{u}/documents", params={"version": v}, content=b"%PDF-1.7"), 415),
                    (c.post(f"{u}/documents", params={"version": v}, content=ok[:8] + b"0" * 5 * 1024 * 1024), 413),
                    (c.post(f"{u}/documents", params={"version": v - 1}, content=ok), 409),
                    (c.post(f"{u}/documents", params={"version": v, "applicant": 1}, content=ok), 404),
                    (c.post("/applications/A-00000000/documents", params={"version": 1}, content=ok), 404),
                    (c.post(f"{u}/documents/D9/confirm", json={"version": v, "fields": slip()}), 404),
                    (c.get(f"{u}/income/3"), 404)):
        assert r.status_code == code, r.text
    assert c.get(u).json() == a and c.app.state.images._mem == {}
    a = c.post(f"{u}/documents", params={"version": v}, content=ok).json()
    assert c.post(f"{u}/documents", params={"version": a["version"]}, content=ok).status_code == 409      # same image twice
    for bad in (slip(net_pay=-1), slip(pay_month="Dec 2026"), slip() | {"pan": S.PAN}, {"employer": "x y"}):
        assert c.post(f"{u}/documents/D1/confirm", json={"version": a["version"], "fields": bad}).status_code == 422
    assert c.get(u).json() == a

def test_api_count_a_month(c):
    a = start(c)
    u = f"/applications/{a['application_id']}"
    for i, s in enumerate(SETS["S05"]["slips"]):
        a = c.post(f"{u}/documents", params={"version": a["version"]}, content=image("S05", i)).json()
        a = c.post(f"{u}/documents/D{i + 1}/confirm", json={"version": a["version"], "fields": s["fields"]}).json()
    assert c.get(f"{u}/income/0").json()["facts"]["net_monthly_income"] == 83000
    v = a["version"]
    assert c.post(f"{u}/documents/D2/count", json={"version": v}).status_code == 422
    assert c.post(f"{u}/documents/D2/count", json={"version": v, "reason": ""}).status_code == 422
    assert c.post(f"{u}/documents/D2/count", json={"version": v - 1, "reason": "Paid every quarter"}).status_code == 409
    assert c.get(u).json() == a
    assert c.post(f"{u}/documents/D2/count", json={"version": v, "reason": "Paid every quarter"}).status_code == 200
    assert c.get(f"{u}/income/0").json()["facts"]["net_monthly_income"] == 94666

def test_images_on_disk(tmp_path):
    im = Images(tmp_path / "docs")
    im.put("A-00000001", "ab", b"x")
    assert im.get("A-00000001", "ab") == b"x"
    im.drop("A-00000001", "ab"); im.drop("A-00000001", "ab")
    assert im.get("A-00000001", "ab") is None

def test_slips_to_report():
    """The point of it: a golden file with its typed income removed, filled from slips, gives the report of the slips' figures."""
    g = json.loads((ROOT / "golden" / "F01.json").read_text(encoding="utf-8"))["file"]
    client = TestClient(create_app(A.Store()))
    def run(fill):
        a = client.post("/applications", json={"product": "home_loan", "as_on": EXP["as_on"]}).json()
        u, lf = f"/applications/{a['application_id']}", json.loads(json.dumps(g)) | {"file_id": a["application_id"]}
        lf["applicants"][0] |= {"type": "salaried"} | SETS["S02"]["facts"]
        if fill:
            for k in SETS["S02"]["facts"]:
                del lf["applicants"][0][k]
            lf["documents"] = [x for x in lf["documents"] if x != D.DOC_CODE]
        a = client.put(f"{u}/file", json={"version": 1, "loan_file": lf}).json()
        if fill:
            for i, s in enumerate(SETS["S02"]["slips"]):
                a = client.post(f"{u}/documents", params={"version": a["version"]}, content=image("S02", i)).json()
                a = client.post(f"{u}/documents/D{i + 1}/confirm", json={"version": a["version"], "fields": s["fields"]}).json()
            a = client.post(f"{u}/income/0/fill", json={"version": a["version"]}).json()
        for to in ("documents_pending", "ready_for_precheck"):
            a = client.post(f"{u}/state", json={"version": a["version"], "to": to}).json()
        out = client.post(f"{u}/precheck", json={"version": a["version"]}).json()
        assert out["report"], out
        return {k: x for k, x in out["report"].items() if k != "file_id"}
    assert run(True) == run(False)
