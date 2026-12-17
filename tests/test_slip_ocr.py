# Project 2, Week 15 S3 (ADR-011): the OCR reader's rules, the held-out slips and the comparison. Tesseract itself is not run
# here (CI has none): the rules run on the words it read, kept in the recordings.
import datetime, hashlib, json
import pytest
from eval import slips as E
from precheck import documents as D, readers as R, slip_ocr as O
from precheck.slip_text import values
from slips import build as S, held_out as H

def lines(*rows, conf=95.0):
    return [[(w, conf) for w in r.split()] for r in rows]

def tsv(*rows, conf=95):
    out = ["level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext", "4\t1\t1\t1\t1\t0\t0\t0\t0\t0\t-1\t"]
    for i, r in enumerate(rows, 1):
        out += [f"5\t1\t1\t1\t{i}\t{k}\t0\t0\t0\t0\t{conf}\t{w}" for k, w in enumerate(r.split(), 1)]
    return "\n".join(out)

SLIP = ("Example Textiles Pvt Ltd", "PAY SLIP FOR THE MONTH OF OCTOBER 2026", f"Employee Name : {S.EMPLOYEE}", f"PAN : {S.PAN}",
        "Date of Joining 1 11/07/2022", "Gross Earnings 68,000.00 | Total Deductions 7,000.00", "Net Pay Rs. 61,000.00")
WANT = {"employer": "Example Textiles Pvt Ltd", "pay_month": "2026-10", "net_pay": 61000, "gross_pay": 68000, "date_of_joining": "2022-07-11"}

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("KILL_SWITCH", "KILL_SWITCH_OCR_READER", "TESSERACT_CMD"):
        monkeypatch.delenv(k, raising=False)

def swap(old, new):
    return lines(*(new if r == old else r for r in SLIP))

# ------------------------------------------------------------------ rules
def test_the_five_fields_and_no_identity():
    got = O.find(lines(*SLIP))
    assert values(got) == WANT and S.PAN not in json.dumps(got) and S.EMPLOYEE not in json.dumps(got)

def test_this_month_not_year_to_date():
    got = values(O.find(lines("Total Earnings (A) 1,64,500 13,16,000", "Total Deductions (B) 29,500 2,36,000",
                              "Net Salary Payable (A - B) 1,35,000 10,80,000")))
    assert got["net_pay"] == 135000 and got["gross_pay"] == 164500

@pytest.mark.parametrize("net", ["Net Pay Rs. 67,000.00", "Net Pay Rs. 1,000.00"])
def test_figures_that_do_not_add_up_are_all_blank(net):
    got = O.find(swap(SLIP[-1], net))
    assert got["net_pay"] is None and got["gross_pay"] is None

def test_an_unsure_or_split_figure_is_blank():
    ln = lines(*SLIP)
    ln[-1] = [(w, 49.0 if "6" in w else 95.0) for w, _ in ln[-1]]
    assert O.find(ln)["net_pay"] is None
    assert O.find(lines("Net Pay Rs. 61, 000.00"))["net_pay"] is None        # alone: nothing to add up
    assert values(O.find(swap(SLIP[-1], "Net Pay 1 61,000.00")))["net_pay"] == 61000       # a colon read as 1

def test_an_unsure_date_is_blank():
    ln = lines(*SLIP)
    ln[4] = [(w, 10.0 if "/" in w else 95.0) for w, _ in ln[4]]
    assert O.find(ln)["date_of_joining"] is None

def test_the_month_comes_without_the_rest_of_its_line():
    got = O.find(lines(f"Pay Period: Nov-2026 Emp. Name: {S.EMPLOYEE}"))
    assert got["pay_month"] == "Nov-2026"

def test_nothing_found_is_blank():
    assert set(O.find(lines("hello world")).values()) == {None} and set(O.find([])) == set(D.FIELDS)

# ------------------------------------------------------------------ the reader
def test_reader_reads_tsv():
    r = O.OcrReader(lambda image: tsv(*SLIP)).read(b"img", "image/png")
    assert {f: getattr(r, f) for f in D.FIELDS} == WANT and r.error is None and r.cost_usd == 0 and "ocr-v1" in r.by

@pytest.mark.parametrize("run,why", [(lambda i: tsv(), "no text found"), (lambda i: 1 / 0, "ZeroDivisionError")])
def test_a_failed_read_is_blank_with_a_reason(run, why):
    r = O.OcrReader(run).read(b"img", "image/png")
    assert why in r.error and all(getattr(r, f) is None for f in D.FIELDS)

def test_not_installed_and_switched_off(monkeypatch):
    monkeypatch.setattr(O, "command", lambda: None)
    assert O.OcrReader().read(b"img", "image/png").error == "Tesseract is not installed"
    monkeypatch.setenv("KILL_SWITCH_OCR_READER", "1")
    assert O.OcrReader(lambda i: tsv(*SLIP)).read(b"img", "image/png").error == "switched off"
    monkeypatch.delenv("KILL_SWITCH_OCR_READER")
    monkeypatch.setenv("KILL_SWITCH_MODEL_READER", "1")                # the other reader's switch
    assert O.OcrReader(lambda i: tsv(*SLIP)).read(b"img", "image/png").error is None

# ------------------------------------------------------------------ held-out slips
EXP = E.expected("held_out")

def test_held_out_manifest_matches_its_builder_and_images():
    sha = {s["image"].split("/")[1]: s["sha256"] for st in EXP["sets"].values() for s in st["slips"]}
    assert H.manifest(sha) == EXP and len(sha) == 18
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in H.IMG.iterdir()} == sha

@pytest.mark.parametrize("sid", sorted(EXP["sets"]))
def test_held_out_sets_give_the_hand_written_result(sid):
    st = EXP["sets"][sid]
    assert E.accepted(st, [s["fields"] for s in st["slips"]], datetime.date.fromisoformat(EXP["as_on"])) == "right"

def test_held_out_stays_held_out():
    """If this fails, a rule or the prompt changed after these slips were seen: they no longer test it. Draw new ones."""
    assert EXP["held_out_from"] == {"ocr_rules": O.RULES_VERSION, "model_prompt": R.PROMPT_VERSION}

@pytest.mark.parametrize("which", list(E.SETS))
def test_recorded_ocr_values_are_what_the_rules_give_now(which):
    """Rules changed without a new version and a new recording would show here."""
    for reads in E.load("ocr", which)["reads"].values():
        for r in reads:
            assert O.find([[tuple(w) for w in ln] for ln in r["lines"]]) == r["printed"]

# ------------------------------------------------------------------ the comparison
def test_results_file_is_current():
    assert E.RESULTS.read_text(encoding="utf-8") == E.compare()

def test_together_counts_agreement_and_shared_mistakes():
    exp = E.expected()
    s = [s for st in exp["sets"].values() for s in st["slips"]]
    def rec(**first):
        out = {}
        for i, x in enumerate(s):
            p = {k: str(v) if isinstance(v, int) else v for k, v in x["fields"].items()}
            out[x["sha256"]] = [{"printed": p | (first if i == 0 else {})}]
        return {"reads": out}
    assert E.together(rec(), rec(), exp) == {"agree_right": 150, "agree_wrong": 0, "differ": 0}
    assert E.together(rec(net_pay="5"), rec(), exp) == {"agree_right": 149, "agree_wrong": 0, "differ": 1}
    assert E.together(rec(net_pay="5"), rec(net_pay="5"), exp) == {"agree_right": 149, "agree_wrong": 1, "differ": 0}
    assert E.together(rec(net_pay=None), rec(net_pay=None), exp) == {"agree_right": 149, "agree_wrong": 0, "differ": 1}

def test_a_blank_joining_date_is_to_type_not_a_wrong_figure():
    st = E.expected()["sets"]["S01"]
    reads = [s["fields"] | {"date_of_joining": None} for s in st["slips"]]
    assert E.accepted(st, reads, datetime.date(2027, 1, 15)) == "typed"
