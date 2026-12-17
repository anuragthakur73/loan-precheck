# The OCR reader for salary slips (Week 15 S3, ADR-011): Tesseract, open source, on this machine. The image goes nowhere.
#
# Tesseract gives words with a confidence, line by line; the rules below find the five fields by the words printed beside them.
# precheck/slip_text.py then makes the values, as for the model reader. Like that reader it never raises for a failed read.
#
# Rules version ocr-v1 was written on the 30 slips in slips/img and then frozen; slips/held_out was drawn afterwards.
# Change a rule = change RULES_VERSION and record again.
import os, pathlib, re, shutil, subprocess, time
from precheck import killswitch
from precheck.documents import Reading
from precheck.slip_text import _NAME, money, month, values

RULES_VERSION = "ocr-v1"
MIN_CONF = 50                                          # a figure or date Tesseract is less sure of than this is left blank
WINDOWS = pathlib.Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")

NET = r"net\s+(?:pay(?:able)?|salary|amount|wages|earnings)|take[\s-]*home|in[\s-]*hand|amount\s+payable"
GROSS = r"gross|total\s+(?:earnings|pay)"
TAKEN = r"total\s+deductions?"
JOINED = r"date\s+of\s+joining|joining\s+date|joined\s+on|\bd\.?o\.?j\b"
TITLE = r"pay\s*slip|salary\s+(?:slip|statement|certificate)|pay\s+(?:period|month)|for\s+the\s+month|month\s*(?:of|:)"
FIRM = r"\b(?:ltd|limited|llp|pvt|private|inc|trust|company|co|corporation|bank|society|foundation)\b\.?"
DATE = rf"\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}(?:st|nd|rd|th)?[\s.-]*{_NAME}[\s.,-]*\d{{4}}"

Line = list[tuple[str, float]]                         # (word, confidence 0-100)

def lines_from_tsv(tsv: str) -> list[Line]:
    out, at = [], None
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) < 12 or c[0] != "5" or not c[11].strip():
            continue
        if c[1:5] != at:
            out.append([]); at = c[1:5]
        out[-1].append((c[11].strip(), float(c[10])))
    return out

def text(line: Line) -> str:
    return " ".join(w for w, _ in line)

def _after(line: Line, label: str) -> Line | None:
    """The words after a label on its line."""
    m = re.search(label, text(line), re.I)
    if not m:
        return None
    at = 0
    for i, (w, _) in enumerate(line):
        if at >= m.end():
            return line[i:]
        at += len(w) + 1
    return []

def _figure(line: Line, label: str) -> str | None:
    """The first figure after the label: this month's, where a year-to-date column follows. None if unsure of it."""
    rest = [(w, c) for w, c in _after(line, label) or [] if re.search(r"\d", w)]
    if len(rest) > 1 and re.fullmatch(r"\d", rest[0][0]):              # a colon is often read as a lone 1 or 2
        rest = rest[1:]
    if not rest or rest[0][1] < MIN_CONF or rest[0][0].endswith(","):  # "1, 18,000": the figure was split
        return None
    return rest[0][0]

def _first(lines: list[Line], label: str) -> str | None:
    for ln in lines:
        if _after(ln, label) is not None and (f := _figure(ln, label)):
            return f
    return None

def find(lines: list[Line]) -> dict:
    """The five fields as printed, by rule; None where a rule finds nothing it trusts."""
    net, gross, taken = (_first(lines, x) for x in (NET, GROSS, TAKEN))
    n, g, t = money(net), money(gross), money(taken)
    if None not in (n, g, t) and g - t != n:           # one of the three was misread and there is no telling which
        net = gross = None
    joined = None
    for ln in lines:
        rest = _after(ln, JOINED)
        if rest and (m := re.search(DATE, text(rest), re.I)):
            if min(c for w, c in rest if w in m[0] or m[0] in w) >= MIN_CONF:
                joined = m[0]
            break
    period = None
    for ln in lines:
        if re.search(TITLE, text(ln), re.I) and not re.search(JOINED, text(ln), re.I) and month(text(ln)):
            period = text(ln)
            break
    top = [text(ln) for ln in lines[:4] if not re.search(TITLE, text(ln), re.I)]
    firm = next((x for x in top if re.search(FIRM, x, re.I)), None)
    return {"employer": firm, "pay_month": period and _month_words(period), "net_pay": net, "gross_pay": gross, "date_of_joining": joined}

def _month_words(s: str) -> str:
    """Only the month out of the line it stands on: the line may also print the employee's name."""
    m = re.search(rf"\b{_NAME}[\s.,'’-]*(?:20\d\d|\d\d)\b|(?<![\d/.-])\d{{1,2}}\s?[/-]\s?20\d\d\b|\b20\d\d-\d\d\b", s, re.I)
    return m[0] if m else s[:20]

def command() -> str | None:
    return os.environ.get("TESSERACT_CMD") or shutil.which("tesseract") or (str(WINDOWS) if WINDOWS.exists() else None)

class OcrReader:
    version = RULES_VERSION

    def __init__(self, run=None):
        self._run = run or self._tesseract             # image bytes -> TSV; tests pass their own
        self._engine = None
        self.last: dict | None = None
        self.last_lines: list[Line] | None = None      # every word read, name and PAN too: for the eval, never the record

    def _tesseract(self, image: bytes) -> str:
        # one page, one block of lines (psm 6); one thread, so times compare
        r = subprocess.run([command(), "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"], input=image, capture_output=True,
                           timeout=60, env=os.environ | {"OMP_THREAD_LIMIT": "1"})
        if r.returncode != 0:
            raise RuntimeError("tesseract failed")
        return r.stdout.decode("utf-8", "replace")

    def engine(self) -> str:
        if self._engine is None:
            out = subprocess.run([command(), "--version"], capture_output=True, timeout=20).stdout.decode("utf-8", "replace")
            self._engine = " ".join(out.split()[:2])
        return self._engine

    def read(self, image: bytes, media_type: str) -> Reading:
        from precheck.readers import _ms, failed, _now
        self.last = self.last_lines = None
        own = self._run == self._tesseract
        if killswitch.off("ocr_reader"):
            return failed("switched off", by=RULES_VERSION)
        if own and not command():
            return failed("Tesseract is not installed", by=RULES_VERSION)
        t = time.perf_counter()
        try:
            by = f"{self.engine()} {RULES_VERSION}" if own else RULES_VERSION
            lines = lines_from_tsv(self._run(image))
        except Exception as e:
            return failed(f"OCR failed ({type(e).__name__})", by=RULES_VERSION, ms=_ms(t))
        if not lines:
            return failed("no text found in the image", by=by, ms=_ms(t))
        self.last_lines, self.last = lines, find(lines)
        return Reading(at=_now(), by=by, ms=_ms(t), cost_usd=0.0, **values(self.last))
