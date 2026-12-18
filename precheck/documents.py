# Salary slips and ITRs: what a reader says, what the officer confirms, and what that puts in the file (Project 2, Week 15 S1;
# design v0.3 section 6, ADR-009). This module holds the data and the checks; precheck/application.py makes the changes.
#
# Two values are kept for each field and never mixed: a reader's (Document.readings) and the officer's
# (Document.confirmed). summarise() works on the officer's only, so a misread figure can't reach the loan file unless
# the officer confirmed it.
#
# Five fields per slip, nothing else. A slip also prints the employee's name and PAN; a reader that returns them is
# refused (extra="forbid"), and the confirm step has nowhere to put them.
#
# ITRs (Week 15 S5, ADR-013): the same steps for a self-employed applicant. Five fields per return; the confirmed returns
# fill years of ITR and the latest year's income. Read by the model only (design decision, 10 Dec).
import datetime, re, time
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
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

ITR_FIELDS = ("assessment_year", "itr_form", "gross_total_income", "total_income", "filed_on")
BUSINESS_FORMS = ("ITR-3", "ITR-4")                    # Anurag, 18 Dec 2026: the forms for business or professional income
MAX_ITRS = 3

class ItrFields(_Strict):
    """The officer's values for one return."""
    assessment_year: str = Field(pattern=r"^20\d\d-\d\d$", description="As printed: 2026-27")
    itr_form: Literal["ITR-1", "ITR-2", "ITR-3", "ITR-4"]
    gross_total_income: int = Field(ge=0, le=10_000_000_000, description="Rupees, before Chapter VI-A deductions")
    total_income: int = Field(ge=0, le=10_000_000_000, description="Rupees, the taxable income the return ends with")
    filed_on: datetime.date

    @field_validator("assessment_year")
    @classmethod
    def _two_years(cls, v):
        if (int(v[:4]) + 1) % 100 != int(v[5:]):
            raise ValueError(f"{v} is not an assessment year (the second year follows the first: 2026-27)")
        return v

    def start(self) -> int:
        return int(self.assessment_year[:4])

class _Read(_Strict):
    at: datetime.datetime
    by: str | None = Field(None, max_length=80)        # model or engine, and prompt or rules version (Week 15 S2)
    error: str | None = Field(None, max_length=200)    # why nothing was read; the five fields are then blank
    ms: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None

class Reading(_Read):
    """One reader's values for a salary slip, as read: a field it could not read is None. Never used to fill the file."""
    employer: str | None = Field(None, max_length=200)
    pay_month: str | None = Field(None, max_length=20)
    net_pay: int | None = None
    gross_pay: int | None = None
    date_of_joining: str | None = Field(None, max_length=20)

class ItrReading(_Read):
    """The same for a return."""
    assessment_year: str | None = Field(None, max_length=20)
    itr_form: str | None = Field(None, max_length=20)
    gross_total_income: int | None = None
    total_income: int | None = None
    filed_on: str | None = Field(None, max_length=20)

KINDS = {"salary_slip": (FIELDS, Reading, SlipFields, DOC_CODE, MAX_SLIPS),
         "itr": (ITR_FIELDS, ItrReading, ItrFields, "itr_2y", MAX_ITRS)}

def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)

def _ms(t: float) -> int:
    return int((time.perf_counter() - t) * 1000)

def failed(why: str, kind: str = "salary_slip", **kw):
    """A read that gave nothing, and why: the document is kept and the officer types the fields."""
    return KINDS[kind][1](at=_now(), error=why, **kw)

class Document(_Strict):
    id: str = Field(pattern=r"^D\d{1,4}$")
    type: Literal["salary_slip", "itr"] = "salary_slip"
    applicant: int = Field(ge=0, le=3)
    added_at: datetime.datetime
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")     # of the image; the image itself is kept outside the record
    media_type: Literal["image/png", "image/jpeg"]
    size: int = Field(gt=0)
    readings: dict[Literal["model", "ocr"], Reading | ItrReading] = {}
    confirmed: SlipFields | ItrFields | None = None
    confirmed_by: str | None = None
    confirmed_at: datetime.datetime | None = None
    corrected: dict[str, list[str]] = {}               # reader -> the fields the officer had to change
    count_reason: str | None = Field(None, min_length=5, max_length=200,
                                     description="Why a month well above the others is regular pay (e.g. increment)")
    image_deleted_at: datetime.datetime | None = None  # retention (Week 16 S3, ADR-016): the image is gone, sha256 stays
    filled: list[str] = []                             # facts in the loan file that rest on this slip
    ticked: bool = False                               # and whether it ticked "salary slips, 3 months"

    @model_validator(mode="before")
    @classmethod
    def _as_its_kind(cls, data):
        """Readings and confirmed values are read as the document's own kind (a failed reading fits both shapes)."""
        if isinstance(data, dict):
            _, reading, fields, *_ = KINDS.get(data.get("type", "salary_slip"), KINDS["salary_slip"])
            data = dict(data)
            if isinstance(data.get("readings"), dict):
                data["readings"] = {k: reading.model_validate(v) if isinstance(v, dict) else v for k, v in data["readings"].items()}
            if isinstance(data.get("confirmed"), dict):
                data["confirmed"] = fields.model_validate(data["confirmed"])
        return data

    @model_validator(mode="after")
    def _one_kind(self):
        _, reading, fields, *_ = KINDS[self.type]
        if any(not isinstance(r, reading) for r in self.readings.values()) or not isinstance(self.confirmed, (fields, type(None))):
            raise ValueError(f"a {self.type} document holds another kind's values")
        if self.count_reason and self.type != "salary_slip":
            raise ValueError("only a salary slip month can be counted with a reason")
        if isinstance(self.confirmed, SlipFields) and (self.confirmed.employer == DELETED) != (self.image_deleted_at is not None):
            raise ValueError("the deleted-employer marker is written only when the image is deleted")
        return self

    @field_validator("count_reason")
    @classmethod
    def _reason_no_identity(cls, v):
        if v and _IDENTITY.search(v):
            raise ValueError("the reason looks like it holds a PAN or Aadhaar number")
        return v

# Retention (Week 16 S3, ADR-016): what goes with the image. Only slips print these two; an ITR keeps its five figures.
CLEARED_WITH_IMAGE = ("employer", "date_of_joining")
DELETED = "(deleted with the image)"                   # the officer's employer, after deletion; nobody can type it in

def without_image(doc: Document, at: datetime.datetime) -> Document:
    """The document once its image is deleted: employer and joining date cleared, every figure and the hash kept."""
    if doc.type != "salary_slip":
        return doc.model_copy(update={"image_deleted_at": at})
    gone = dict.fromkeys(CLEARED_WITH_IMAGE)
    return Document.model_validate({**doc.model_dump(mode="json"), "image_deleted_at": at.isoformat(),
        "readings": {k: {**r.model_dump(mode="json"), **gone} for k, r in doc.readings.items()},
        "confirmed": None if doc.confirmed is None else {**doc.confirmed.model_dump(mode="json"), **gone, "employer": DELETED}})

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

def corrections(reading, values) -> list[str]:
    said, mine = reading.model_dump(mode="json"), values.model_dump(mode="json")
    return [f for f in type(values).model_fields if (_firm(said[f] or "") != _firm(mine[f]) if f == "employer" else said[f] != mine[f])]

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


# ------------------------------------------------------------------ ITRs (Week 15 S5, ADR-013)
# Defaults proposed by Claude and approved by Anurag, 18 Dec 2026 (checks in code, not rules in the policy text):
FILED_BY_MONTH = 11        # from November, the return for the assessment year that began that April is expected (due dates
                           # 31 July and 31 October; Income-tax Act s.139(1)); before November, the year before will do
JUMP_PCT = 25              # say so when the latest year's income is this much above the year before (one-off income?)

def latest_expected(as_on: datetime.date) -> int:
    """The first year of the latest assessment year a return should be on file for, on this date."""
    return as_on.year if as_on.month >= FILED_BY_MONTH else as_on.year - 1

def summarise_itr(docs: list[Document], product: str, as_on: datetime.date, applicant: dict) -> Summary:
    problems, notices, facts = [], [], {}
    def stop(code, text): problems.append(Note(code=code, text=text))
    def say(code, text): notices.append(Note(code=code, text=text))
    if not str(applicant.get("type") or "").startswith("self_employed"):
        stop("not_self_employed", "the applicant is not recorded as self-employed")
    if not docs:
        stop("too_few", "no return on the application")
    if waiting := [d.id for d in docs if d.confirmed is None]:
        stop("not_confirmed", "not confirmed by the officer yet: " + ", ".join(waiting))
    rets = sorted((d.confirmed for d in docs if d.confirmed), key=lambda x: x.start())
    if rets:
        years = [x.start() for x in rets]
        if len(set(years)) < len(years):
            stop("same_year_twice", "two returns are for the same assessment year")
        elif years[-1] - years[0] != len(years) - 1:
            stop("years_not_consecutive", "the returns are not for consecutive years: " + ", ".join(x.assessment_year for x in rets))
        want = latest_expected(as_on)
        if years[-1] > as_on.year or (years[-1] == as_on.year and as_on.month < 4):
            stop("future_year", f"assessment year {rets[-1].assessment_year} has not begun on the file's date")
        elif years[-1] < want:
            stop("too_old", f"the latest return is for {rets[-1].assessment_year}; on {as_on} the one for "
                 f"{want}-{(want + 1) % 100:02d} is expected")
        if bad := [x.assessment_year for x in rets if x.itr_form not in BUSINESS_FORMS]:
            stop("not_business_form", f"not a business or professional return ({' or '.join(BUSINESS_FORMS)}): " + ", ".join(
                f"{x.assessment_year} {x.itr_form}" for x in rets if x.assessment_year in bad))
        if bad := [x.assessment_year for x in rets if x.total_income > x.gross_total_income]:
            stop("total_over_gross", "total income is more than gross total income: " + ", ".join(bad))
        if bad := [x.assessment_year for x in rets
                   if not datetime.date(x.start(), 4, 1) <= x.filed_on <= as_on]:
            stop("filed_date", "the filing date is outside the assessment year or after the file's date: " + ", ".join(bad))
        if not problems:
            facts = {"itr_years": len(rets), "annual_income_itr": rets[-1].total_income}
            if len(rets) > 1 and rets[-1].total_income * 100 > (100 + JUMP_PCT) * rets[-2].total_income:
                say("income_jump", f"income in {rets[-1].assessment_year} ({_rs(rets[-1].total_income)}) is more than {JUMP_PCT}% "
                    f"above {rets[-2].assessment_year} ({_rs(rets[-2].total_income)}): one-off income?")
            late = [x for x in rets if x.filed_on > datetime.date(x.start(), 12, 31)]
            if late:
                say("late_filing", "filed after 31 December of the assessment year (a revised or updated return?): "
                    + ", ".join(f"{x.assessment_year} on {x.filed_on}" for x in late))
            recent = [x for x in rets if (as_on - x.filed_on).days < 90]
            if recent:
                say("filed_recently", "filed within 90 days of the file's date: " + ", ".join(x.assessment_year for x in recent))
            for k, label in (("itr_years", "years of ITR"), ("annual_income_itr", "annual income (ITR)")):
                if applicant.get(k) not in (None, facts[k]):
                    say("replaces", f"replaces the {label} on file: {applicant[k]} becomes {facts[k]}")
    return Summary(documents=[d.id for d in docs], facts=facts, problems=problems, notices=notices, ready=not problems)

def summarise_any(docs: list[Document], kind: str, product: str, as_on: datetime.date, applicant: dict) -> Summary:
    return (summarise_itr if kind == "itr" else summarise)([d for d in docs if d.type == kind], product, as_on, applicant)
