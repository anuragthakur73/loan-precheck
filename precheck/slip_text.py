# From what is printed on a salary slip to a value (Week 15 S2, ADR-010). Both readers (model, and OCR in S3) give the
# text as printed and this code turns it into a value, so comparing them compares reading, not arithmetic.
# Anything not clearly one value is None: a blank makes the officer look, a wrong figure may not.
import datetime, re
from precheck.documents import FIELDS, _IDENTITY

_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_NAME = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_GROUPED = re.compile(r"\d+|\d{1,2}(,\d{2})*,\d{3}|\d{1,3}(,\d{3})+")      # plain, Indian (1,18,000) or western (118,000)

def money(s) -> int | None:
    """'Rs. 1,18,000.00' -> 118000 (paise dropped). None for two figures, a negative, or commas in the wrong place."""
    if not isinstance(s, str):
        return None
    found = re.findall(r"\d[\d,.]*", s)
    if len(found) != 1 or re.match(r"\s*(?:rs\.?|inr|₹)?\s*[-(]", s, re.I):
        return None
    whole, dot, paise = found[0].rstrip(".,").partition(".")
    if (dot and not re.fullmatch(r"\d{1,2}", paise)) or not _GROUPED.fullmatch(whole):
        return None
    n = int(whole.replace(",", ""))
    return n if n <= 100_000_000 else None

def date(s) -> str | None:
    """Day first, as Indian slips print it: '11/07/2022', '01-Apr-2019', '3 February 2025', '2022-07-11' -> ISO."""
    if not isinstance(s, str):
        return None
    s = s.strip()
    if m := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", s):
        d, mo, y = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s):
        y, mo, d = map(int, m.groups())
    elif m := re.fullmatch(rf"(\d{{1,2}})(?:st|nd|rd|th)?[\s.-]*{_NAME}[\s.,-]*(\d{{4}})", s, re.I):
        d, mo, y = int(m[1]), _MONTHS[m[2][:3].lower()], int(m[3])
    else:
        return None
    try:
        v = datetime.date(y, mo, d)
    except ValueError:
        return None
    return v.isoformat() if 1950 <= y <= 2099 else None

def month(s) -> str | None:
    """'OCTOBER 2026', 'Nov-2026', "Dec '26", '10/2026', '2026-10', '01/10/2026 - 31/10/2026' -> 'YYYY-MM'."""
    if not isinstance(s, str):
        return None
    seen = {(int(y), int(m)) for m, y in re.findall(r"\b\d{1,2}[/.-](\d{1,2})[/.-](20\d\d)\b", s)}
    if not seen:
        seen |= {(int(y) if len(y) == 4 else 2000 + int(y), _MONTHS[m[:3].lower()])
                 for m, y in re.findall(rf"\b{_NAME}[\s.,'’-]*(20\d\d|\d\d)\b", s, re.I)}
        seen |= {(int(y), int(m)) for m, y in re.findall(r"(?<![\d/.-])(\d{1,2})\s?[/-]\s?(20\d\d)\b", s)}
        seen |= {(int(y), int(m)) for y, m in re.findall(r"\b(20\d\d)-(\d\d)\b", s)}
    if len(seen) != 1:
        return None
    y, m = seen.pop()
    return f"{y}-{m:02d}" if 1 <= m <= 12 else None

def employer(s) -> str | None:
    """As printed; None when it holds a PAN or Aadhaar number (the reader took the wrong line)."""
    if not isinstance(s, str) or not 2 <= len(s.strip()) <= 120 or _IDENTITY.search(s):
        return None
    return " ".join(s.split())

READ = {"employer": employer, "pay_month": month, "net_pay": money, "gross_pay": money, "date_of_joining": date}

def values(printed: dict) -> dict:
    """The five fields as values; anything else in `printed` is dropped."""
    return {f: READ[f](printed.get(f)) for f in FIELDS}

# ------------------------------------------------------------------ ITRs (Week 15 S5, ADR-013)
def assessment_year(s) -> str | None:
    """'A.Y. 2026-27', 'AY 2026-2027', 'Assessment Year: 2026-27' -> '2026-27'. Not a financial year: 'F.Y.' alone is None."""
    if not isinstance(s, str) or re.search(r"\bf\.?\s?y\b|financial", s, re.I) and not re.search(r"\ba\.?\s?y\b|assessment", s, re.I):
        return None
    found = {(int(a), b) for a, b in re.findall(r"\b(20\d\d)\s*[-–/]\s*(\d{2}|20\d\d)\b", s)}
    if len(found) != 1:
        return None
    a, b = found.pop()
    b2 = int(b) % 100
    return f"{a}-{b2:02d}" if (a + 1) % 100 == b2 else None

def itr_form(s) -> str | None:
    """'ITR-3', 'ITR 4 (SUGAM)', 'Form ITR3' -> 'ITR-3'. Two forms, or none of 1 to 4, is None."""
    if not isinstance(s, str):
        return None
    found = set(re.findall(r"\bITR\s*[-–]?\s*([1-7])\b", s, re.I))
    return f"ITR-{found.pop()}" if len(found) == 1 and found <= {"1", "2", "3", "4"} else None

ITR_READ = {"assessment_year": assessment_year, "itr_form": itr_form, "gross_total_income": money, "total_income": money,
            "filed_on": date}

def itr_values(printed: dict) -> dict:
    return {f: ITR_READ[f](printed.get(f)) for f in ITR_READ}
