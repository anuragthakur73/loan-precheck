# Salary slips: what a reader says, what the officer confirms, and what that puts in the file (Project 2, Week 15 S1;
# design v0.3 section 6, ADR-009). This module holds the data and the checks; precheck/application.py makes the changes.
#
# Two values are kept for each field and never mixed: a reader's (Document.readings) and the officer's
# (Document.confirmed). summarise() works on the officer's only, so a misread figure can't reach the loan file unless
# the officer confirmed it.
#
# Five fields per slip, nothing else. A slip also prints the employee's name and PAN; a reader that returns them is
# refused (extra="forbid"), and the confirm step has nowhere to put them.
import datetime, re, time
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from precheck.report import rupees as _rs

FIELDS = ("employer", "pay_month", "net_pay", "gross_pay", "date_of_joining")
DOC_CODE = "salary_slips_3m"
MAX_SLIPS = 3
# Home loan and LAP ask for the last 3 months' slips (DB-HL-024, DB-LAP-021), car loan for the latest (DB-VL-017).
NEEDED = {"home_loan": 3, "lap": 3, "vehicle_loan": 1}
# Both limits approved by Anurag, 17 Dec 2026.
OLDEST_MONTHS = 3                                      # a slip's month is at most this many before the file's date
VARIES_PCT = 10                                        # a month this far above the average is left out of it (bonus,
                                                       # arrears) unless the officer gives a reason; below: a notice
_IDENTITY = re.compile(r"[A-Z]{5}\d{4}[A-Z]|\d{4}[ -]?\d{4}[ -]?\d{4}", re.I)      # a PAN or an Aadhaar number

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

class SlipFields(_Strict):
    """The officer's values. date_of_joining may be empty: not every slip prints it."""
    employer: str = Field(min_length=2, max_length=120)
    pay_month: str = Field(pattern=r"^20\d\d-(0[1-9]|1[0-2])$", description="YYYY-MM")
    net_pay: int = Field(ge=0, le=100_000_000, description="Rupees, this month")
    gross_pay: int = Field(gt=0, le=100_000_000, description="Rupees, this month, before deductions")
    date_of_joining: datetime.date | None = None

    @field_validator("employer")
    @classmethod
    def _no_identity(cls, v):
        if _IDENTITY.search(v):
            raise ValueError("employer looks like it holds a PAN or Aadhaar number; enter the employer's name only")
        return v.strip()

class Reading(_Strict):
    """One reader's values, as read: a field it could not read is None. Never used to fill the file."""
    at: datetime.datetime
    employer: str | None = Field(None, max_length=200)
    pay_month: str | None = Field(None, max_length=20)
    net_pay: int | None = None
    gross_pay: int | None = None
    date_of_joining: str | None = Field(None, max_length=20)
    by: str | None = Field(None, max_length=80)        # model or engine, and prompt or rules version (Week 15 S2)
    error: str | None = Field(None, max_length=200)    # why nothing was read; the five fields are then blank
    ms: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None

def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)

def _ms(t: float) -> int:
    return int((time.perf_counter() - t) * 1000)

def failed(why: str, **kw) -> Reading:
    """A read that gave nothing, and why: the slip is kept and the officer types the fields."""
    return Reading(at=_now(), error=why, **kw)

class Document(_Strict):
    id: str = Field(pattern=r"^D\d{1,4}$")
    type: Literal["salary_slip"] = "salary_slip"
    applicant: int = Field(ge=0, le=3)
    added_at: datetime.datetime
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")     # of the image; the image itself is kept outside the record
    media_type: Literal["image/png", "image/jpeg"]
    size: int = Field(gt=0)
    readings: dict[Literal["model", "ocr"], Reading] = {}
    confirmed: SlipFields | None = None
    confirmed_by: str | None = None
    confirmed_at: datetime.datetime | None = None
    corrected: dict[str, list[str]] = {}               # reader -> the fields the officer had to change
    count_reason: str | None = Field(None, min_length=5, max_length=200,
                                     description="Why a month well above the others is regular pay (e.g. increment)")
    filled: list[str] = []                             # facts in the loan file that rest on this slip
    ticked: bool = False                               # and whether it ticked "salary slips, 3 months"

    @field_validator("count_reason")
    @classmethod
    def _reason_no_identity(cls, v):
        if v and _IDENTITY.search(v):
            raise ValueError("the reason looks like it holds a PAN or Aadhaar number")
        return v

class Note(_Strict):
    code: str
    text: str

class Summary(_Strict):
    documents: list[str]
    facts: dict[str, Any]                              # what filling would write; empty while a problem stands
    problems: list[Note]                               # each one stops the fill; the officer can still type the fact
    notices: list[Note]                                # for the officer to look at; they stop nothing
    ready: bool

def source(docs: list[Document]) -> str:
    return "document:" + "-".join(d.id for d in docs)

def _firm(name: str) -> str:
    """Employer names compare without case, punctuation or the long and short forms of the company type."""
    s = re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " and "))
    return " ".join({"private": "pvt", "limited": "ltd"}.get(w, w) for w in s.split())

def corrections(reading: Reading, values: SlipFields) -> list[str]:
    said, mine = reading.model_dump(mode="json"), values.model_dump(mode="json")
    return [f for f in FIELDS if (_firm(said[f] or "") != _firm(mine[f]) if f == "employer" else said[f] != mine[f])]

def _index(month: str) -> int:
    y, m = month.split("-")
    return int(y) * 12 + int(m) - 1

def _months_between(start: datetime.date, end: datetime.date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day)

def summarise(docs: list[Document], product: str, as_on: datetime.date, applicant: dict) -> Summary:
    problems, notices, facts = [], [], {}
    def stop(code, text): problems.append(Note(code=code, text=text))
    def say(code, text): notices.append(Note(code=code, text=text))
    need = NEEDED[product]
    if applicant.get("type") != "salaried":
        stop("not_salaried", "the applicant is not recorded as salaried")
    if len(docs) < need:
        stop("too_few", f"{len(docs)} of {need} salary slip{'s' if need > 1 else ''} on the application")
    waiting = [d.id for d in docs if d.confirmed is None]
    if waiting:
        stop("not_confirmed", "not confirmed by the officer yet: " + ", ".join(waiting))
    slips = sorted((d for d in docs if d.confirmed), key=lambda d: d.confirmed.pay_month)
    v = [d.confirmed for d in slips]
    if v:
        months = [_index(x.pay_month) for x in v]
        today = as_on.year * 12 + as_on.month - 1
        if len(set(months)) < len(months):
            stop("same_month_twice", "two slips are for the same month")
        elif months[-1] - months[0] != len(months) - 1:
            stop("months_not_consecutive", "the slips are not for consecutive months: " + ", ".join(x.pay_month for x in v))
        if months[-1] > today:
            stop("future_month", f"a slip is for {v[-1].pay_month}, after the file's date")
        old = [x.pay_month for x, m in zip(v, months) if today - m > OLDEST_MONTHS]
        if old:
            stop("too_old", f"more than {OLDEST_MONTHS} months before the file's date: " + ", ".join(old))
        bad = [x.pay_month for x in v if x.net_pay > x.gross_pay]
        if bad:
            stop("net_over_gross", "net pay is more than gross pay: " + ", ".join(bad))
        if len({_firm(x.employer) for x in v}) > 1:
            stop("employer_differs", "the slips name different employers: " + "; ".join(dict.fromkeys(x.employer for x in v)))
        joined = {x.date_of_joining for x in v if x.date_of_joining}
        if len(joined) > 1:
            stop("joining_differs", "the slips give different joining dates: " + ", ".join(str(j) for j in sorted(joined)))
        elif joined and _index(min(joined).isoformat()[:7]) > months[0]:
            stop("joined_after_slip", f"the joining date {min(joined)} is after the first slip's month")
        elif joined and min(joined) > as_on:
            stop("joined_after_slip", f"the joining date {min(joined)} is after the file's date")
        if not problems:
            # Bonus and arrears are not regular income (Anurag, 17 Dec 2026): a month more than VARIES_PCT above the
            # average of all the slips is left out, unless the officer has recorded why it counts.
            total, n = sum(x.net_pay for x in v), len(v)
            high = [d for d in slips if d.confirmed.net_pay * n * 100 > (100 + VARIES_PCT) * total]
            out = [d for d in high if not d.count_reason]
            kept = [d.confirmed.net_pay for d in slips if d not in out]
            avg = sum(kept) // len(kept)               # rounded down to the rupee
            facts["net_monthly_income"] = avg
            show = lambda ds: ", ".join(f"{d.confirmed.pay_month} {_rs(d.confirmed.net_pay)}" for d in ds)
            if out:
                say("month_left_out", f"well above the other months, so left out of the income (bonus or arrears?): "
                    f"{show(out)}; income taken as {_rs(avg)}. To count it, record why it is regular pay")
            for d in high:
                if d.count_reason:
                    say("month_counted", f"well above the other months, counted by the officer: {show([d])} ({d.count_reason})")
            low = [d for d in slips if d.confirmed.net_pay * len(kept) * 100 < (100 - VARIES_PCT) * sum(kept)]
            if low:
                say("net_varies", f"well below the average (unpaid leave?), and counted: {show(low)}")
            if joined:
                facts["current_employer_months"] = _months_between(min(joined), as_on)
            else:
                say("no_joining_date", "no slip prints a joining date; months with the employer must be typed")
            for k, label in (("net_monthly_income", "net monthly income"),
                             ("current_employer_months", "months with current employer")):
                if k in facts and applicant.get(k) not in (None, facts[k]):
                    say("replaces", f"replaces the {label} on file: {applicant[k]} becomes {facts[k]}")
    return Summary(documents=[d.id for d in docs], facts=facts, problems=problems, notices=notices, ready=not problems)
