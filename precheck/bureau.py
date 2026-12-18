# The credit bureau step (Project 2, Week 15 S4; design v0.3 section 7, ADR-012): a MOCK bureau with invented reports, and what
# the officer decides about them. precheck/application.py makes the changes to the record.
#
# A pulled report changes nothing in the loan file. The officer decides every open loan on it, one by one: counted, or left out
# for one of five reasons. Only then do four facts go in: score, EMIs, the loans one by one, card outstanding. Leaving an EMI out
# makes FOIR look better, so it is never a default and never a free-text excuse.
#
# No identity: a report here has no name, PAN or account number; "ref" is an invented id, the same on two applicants' reports
# when they hold the loan jointly.
import datetime, hashlib, json, pathlib
from collections import Counter
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from precheck import killswitch
from precheck.documents import Note
from precheck.report import rupees as _rs
from precheck.schema import ExistingLoan, LoanKind

CASES = pathlib.Path(__file__).resolve().parent / "mock_bureau.json"
FILLS = ("credit_score", "existing_emis", "existing_loans", "card_outstanding")
MAX_AGE_DAYS = 30                                      # Claude's default, 17 Dec 2026: not a Demo Bank rule, to be approved

Reason = Literal["closed_since", "taken_over", "reported_twice", "on_other_applicant", "not_the_customers"]
REASONS = {"closed_since": "closed since the report; closure letter seen",
           "taken_over": "being taken over by this loan",
           "reported_twice": "the same loan reported twice",
           "on_other_applicant": "joint loan, counted with the other applicant",
           "not_the_customers": "not the customer's loan; dispute raised with the bureau"}

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

class Account(_Strict):
    ref: str = Field(pattern=r"^AC-[A-Z0-9]{4,8}$")
    kind: LoanKind | Literal["credit_card"]
    holder: Literal["single", "joint", "guarantor"]
    status: Literal["open", "closed"]
    emi: int | None = Field(None, gt=0, description="Rupees a month; lenders don't always report it")
    outstanding: int = Field(ge=0)
    days_past_due: int = Field(0, ge=0)

class Report(_Strict):
    source: Literal["mock"] = "mock"
    case: str
    pulled_on: datetime.date
    score: int = Field(ge=-1, le=900, description="-1 = no credit history")
    accounts: list[Account] = []

    @model_validator(mode="after")
    def _refs_differ(self):
        if len({a.ref for a in self.accounts}) != len(self.accounts):
            raise ValueError("two accounts with the same ref")
        return self

    def loans(self) -> list[Account]:
        """The open loans: what the officer decides. Cards are counted by their outstanding instead. A loan the customer only
        guarantees is not his EMI while the borrower pays (Anurag, 18 Dec 2026); once it is overdue it is, like his own."""
        return [a for a in self.accounts if a.status == "open" and a.kind != "credit_card"
                and (a.holder != "guarantor" or a.days_past_due > 0)]

    def guaranteed(self) -> list[Account]:
        """Guarantees running normally: shown, not counted."""
        return [a for a in self.accounts if a.status == "open" and a.holder == "guarantor" and a.days_past_due == 0]

    def cards(self) -> int:
        return sum(a.outstanding for a in self.accounts if a.status == "open" and a.kind == "credit_card")

class Decision(_Strict):
    """What the officer says about one open loan. leave_out empty = counted."""
    ref: str
    leave_out: Reason | None = None
    emi: int | None = Field(None, gt=0, description="From the loan statement, when the report has none or a different one")

class Record(_Strict):
    """One applicant's report and what the officer decided; confirmed_at empty = nothing is in the file yet."""
    report: Report
    pulled_at: datetime.datetime
    decisions: list[Decision] = []
    also: list[ExistingLoan] = []                      # loans the customer has that the report doesn't show
    confirmed_by: str | None = None
    confirmed_at: datetime.datetime | None = None

    def counted(self) -> set[str]:
        return {d.ref for d in self.decisions if d.leave_out is None} if self.confirmed_at else set()

class Summary(_Strict):
    report: Report
    to_decide: list[str]                               # refs of the open loans
    confirmed: bool
    notices: list[Note]

class Unavailable(RuntimeError):
    """The bureau can't be asked; the officer types the score and EMIs."""

class MockBureau:
    """Same report every time for the same case. With no case given, one is picked from the application id and applicant."""
    def __init__(self):
        self.cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]

    def pull(self, application_id: str, applicant: int, on: datetime.date, case: str | None = None) -> Report:
        if killswitch.off("bureau"):
            raise Unavailable("the bureau step is switched off; type the score and EMIs from the bureau report")
        names = sorted(self.cases)
        if case is None:
            case = names[int(hashlib.sha256(f"{application_id}/{applicant}".encode()).hexdigest(), 16) % len(names)]
        if case not in self.cases:
            raise KeyError(case)
        c = self.cases[case]
        return Report(case=case, pulled_on=on, score=c["score"], accounts=c["accounts"])

def stale(report: Report, as_on: datetime.date) -> str | None:
    days = (as_on - report.pulled_on).days
    if days < 0:
        return f"the bureau report ({report.pulled_on}) is dated after the file ({as_on}); pull it again"
    if days > MAX_AGE_DAYS:
        return f"the bureau report is {days} days older than the file's date (limit {MAX_AGE_DAYS}); pull it again"
    return None

def problems(rec: Record, decisions: list[Decision], applicant: int, others: dict[int, Record], purpose: str | None) -> list[str]:
    """What is wrong with the officer's decisions. others: the other applicants' records."""
    out, loans = [], {a.ref: a for a in rec.report.loans()}
    given = [d.ref for d in decisions]
    if missing := [r for r in loans if r not in given]:
        out.append("no decision on: " + ", ".join(f"{r} ({loans[r].kind.replace('_', ' ')})" for r in missing))
    if unknown := sorted({r for r in given if r not in loans}):
        out.append("not an open loan on this report: " + ", ".join(unknown))
    if len(set(given)) < len(given):
        out.append("two decisions on the same loan")
    counted = {d.ref for d in decisions if d.leave_out is None}
    elsewhere = {r: i for i, o in others.items() for r in o.counted()}
    for d in decisions:
        a = loans.get(d.ref)
        if a is None:
            continue
        if d.leave_out is None:
            if a.emi is None and d.emi is None:
                out.append(f"{d.ref}: the report gives no EMI; enter it from the loan statement")
            if d.ref in elsewhere:
                out.append(f"{d.ref}: already counted with applicant {elsewhere[d.ref]}; a joint loan is counted once")
        elif d.emi is not None:
            out.append(f"{d.ref}: an EMI is given for a loan that is left out")
        if d.leave_out == "taken_over" and purpose != "takeover":
            out.append(f"{d.ref}: this loan's purpose is not takeover")
        if d.leave_out == "on_other_applicant" and d.ref not in elsewhere:
            out.append(f"{d.ref}: not counted with any other applicant")
        if d.leave_out == "reported_twice" and not any(loans[r].kind == a.kind for r in counted if r in loans and r != d.ref):
            out.append(f"{d.ref}: no other {a.kind.replace('_', ' ')} loan is counted, so it is not a second report of one")
    return out

def facts(rec: Record, decisions: list[Decision], also: list[ExistingLoan]) -> dict:
    """The four facts for the loan file, from the decisions."""
    by = {a.ref: a for a in rec.report.loans()}
    loans = [{"kind": by[d.ref].kind, "emi": d.emi or by[d.ref].emi} for d in decisions if d.leave_out is None]
    loans += [x.model_dump(mode="json") for x in also]
    out = {"credit_score": rec.report.score, "existing_emis": sum(x["emi"] for x in loans), "card_outstanding": rec.report.cards()}
    return out | ({"existing_loans": loans} if loans else {})

def unaccounted(rec: Record, decisions: list[Decision], also: list[ExistingLoan], applicant: dict) -> str | None:
    """A loan the officer had typed that neither the report nor `also` covers: it must not drop out of FOIR quietly. A loan he
    left out with a reason is covered."""
    covered = Counter(a.kind for a in rec.report.loans()) + Counter(x.kind for x in also)
    typed = Counter(x["kind"] for x in applicant.get("existing_loans") or [] if x.get("kind"))
    if gone := typed - covered:
        return "the file has a typed loan the report doesn't show: " + ", ".join(k.replace("_", " ") for k in sorted(gone.elements()))
    by = {a.ref: a for a in rec.report.loans()}
    total = facts(rec, decisions, also)["existing_emis"] + sum(by[d.ref].emi or 0 for d in decisions if d.leave_out)
    if (applicant.get("existing_emis") or 0) > total:
        return f"the file has typed EMIs of {_rs(applicant['existing_emis'])} a month; the report and the loans added come to {_rs(total)}"
    return None

def summarise(rec: Record, applicant: dict, as_on: datetime.date, co_applicants: int) -> Summary:
    notes = []
    def say(code, text): notes.append(Note(code=code, text=text))
    r = rec.report
    if s := stale(r, as_on):
        say("stale", s)
    if applicant["role"] != "primary":
        say("score_not_checked", f"score {'none (no credit history)' if r.score == -1 else r.score}: the pre-check tests the primary "
            "applicant's score only, so look at this one yourself")
    loans = r.loans()
    for a in loans:
        what = f"{a.ref} {a.kind.replace('_', ' ')} loan"
        if a.emi is None:
            say("emi_missing", f"{what}: no EMI on the report; take it from the loan statement")
        if a.days_past_due:
            say("overdue", f"{what}: payment {a.days_past_due} days late. No pre-check rule covers this; credit will see it")
        if a.holder == "guarantor":
            say("guarantor", f"{what}: the customer is guarantor and the borrower is {a.days_past_due} days late, so it counts "
                "as his EMI unless a reason applies")
        if a.holder == "joint":
            say("joint", f"{what}: held jointly. Count it once on this application" + ("" if co_applicants else
                "; no co-applicant is on the file"))
    for a in r.guaranteed():
        say("guarantee", f"{a.ref} {a.kind.replace('_', ' ')} loan: the customer is guarantor; paid on time, so not counted "
            f"(EMI {_rs(a.emi) if a.emi else 'not reported'})")
    pairs = [(a, b) for i, a in enumerate(loans) for b in loans[i + 1:] if a.kind == b.kind and a.emi and a.emi == b.emi]
    for a, b in pairs:
        say("maybe_twice", f"{a.ref} and {b.ref}: same kind, same EMI ({_rs(a.emi)}). One loan reported by two lenders?")
    typed = applicant.get("existing_emis")
    if rec.confirmed_at is None and typed is not None:
        shown = sum(a.emi or 0 for a in loans)
        if typed != shown:
            say("differs", f"the file says existing EMIs {_rs(typed)}; the open loans on the report add up to {_rs(shown)}")
    return Summary(report=r, to_decide=[a.ref for a in loans], confirmed=rec.confirmed_at is not None, notices=notes)
