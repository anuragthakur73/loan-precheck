# Synthetic salary slips with known values (Project 2, Week 15 S1; ADR-009).
#
# run: python -m slips.build            writes slips/expected.json and the images in slips/img/
#
# Ten sets of slips in three layouts. The values below are the truth the readers are scored against (S2, S3), so
# accuracy is exact. Every employer, employee and figure is invented. Each slip prints a specimen employee name and a
# specimen PAN, as real slips do, so a test can show that neither reaches the application record.
#
# The images are committed. CI checks them by SHA-256 (slips/expected.json), not by redrawing them: font rendering can
# differ by a pixel between machines. The set-level results (facts, problems) are written by hand, not computed by
# the code they test.
import hashlib, io, json, pathlib, random
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent
IMG = ROOT / "img"
AS_ON = "2027-01-15"
EMPLOYEE, PAN = "SPECIMEN EMPLOYEE", "ABCDE1234F"       # printed on the slip; must never reach the record
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December"]
W, H = 1000, 1180

def _s(month, basic, hra, special, pf, pt, tds, bonus=None, **over):
    return {"month": month, "earn": {"Basic": basic, "HRA": hra, "Special Allowance": special} | ({"Bonus": bonus} if bonus is not None else {}),
            "ded": {"Provident Fund": pf, "Professional Tax": pt, "Income Tax (TDS)": tds}} | over

def _three(*args, months=("2026-10", "2026-11", "2026-12")):
    return [_s(m, *args) for m in months]

# look: clean | scan (tilted, blurred, speckled, JPEG) | dim (low contrast, small JPEG, as a phone photo)
# facts: what the three confirmed slips should put in the file on AS_ON (by hand); problems: codes that stop the fill
SETS = {
    "S01": dict(layout="A", look="clean", employer="Example Textiles Pvt Ltd", doj="2022-07-11",
                slips=_three(40000, 16000, 12000, 4800, 200, 2000),
                facts={"net_monthly_income": 61000, "current_employer_months": 54}),
    "S02": dict(layout="B", look="clean", employer="Sample Software Services Limited", doj="2019-04-01",
                slips=_three(90000, 36000, 38500, 10800, 200, 18500),
                facts={"net_monthly_income": 135000, "current_employer_months": 93}),
    "S03": dict(layout="C", look="clean", employer="Specimen Foods LLP", doj="2025-02-03",
                slips=_three(18000, 7200, 3300, 2160, 200, 0),
                facts={"net_monthly_income": 26140, "current_employer_months": 23}),
    "S04": dict(layout="A", look="scan", employer="Example Auto Components Ltd", doj="2020-11-30",   # unpaid leave in Nov
                slips=[_s("2026-10", 52000, 20800, 9200, 6240, 200, 4560), _s("2026-11", 52000, 20800, 7200, 6240, 200, 4560),
                       _s("2026-12", 52000, 20800, 9200, 6240, 200, 4560)],
                facts={"net_monthly_income": 70333, "current_employer_months": 73}),
    "S05": dict(layout="B", look="scan", employer="Sample Logistics Pvt Ltd", doj="2018-01-15",      # bonus in Nov
                slips=[_s("2026-10", 60000, 24000, 16000, 7200, 200, 9600),
                       _s("2026-11", 60000, 24000, 16000, 7200, 200, 24600, bonus=50000),
                       _s("2026-12", 60000, 24000, 16000, 7200, 200, 9600, bonus=0)],
                facts={"net_monthly_income": 83000, "current_employer_months": 108}, notices=["month_left_out"]),
    "S06": dict(layout="C", look="dim", employer="Specimen Retail India Pvt Ltd", doj="2023-12-16",
                slips=_three(25000, 10000, 6000, 3000, 200, 800),
                facts={"net_monthly_income": 37000, "current_employer_months": 36}),
    "S07": dict(layout="A", look="clean", employer="Example Pharma Ltd", doj="2021-06-01",           # November missing
                slips=_three(47000, 18800, 14200, 5640, 200, 4160, months=("2026-09", "2026-10", "2026-12")),
                facts=None, problems=["months_not_consecutive", "too_old"]),
    "S08": dict(layout="B", look="clean", employer="Sample Finance Services Ltd", doj="2017-03-20",  # changed jobs in Dec
                slips=[_s("2026-10", 70000, 28000, 22000, 8400, 200, 11400), _s("2026-11", 70000, 28000, 22000, 8400, 200, 11400),
                       _s("2026-12", 80000, 32000, 23000, 9600, 200, 15200, employer="Specimen Capital Pvt Ltd", doj="2026-12-01")],
                facts=None, problems=["employer_differs", "joining_differs"]),
    "S09": dict(layout="C", look="clean", employer="Specimen Education Trust", doj=None,             # no joining date printed
                slips=_three(30000, 12000, 8000, 3600, 200, 1200),
                facts={"net_monthly_income": 45000}, notices=["no_joining_date"]),
    "S10": dict(layout="A", look="scan", employer="Example Engineering Consultants Ltd", doj="2016-08-22",
                slips=_three(145000, 58000, 47000, 17400, 200, 42400),
                facts={"net_monthly_income": 190000, "current_employer_months": 124}),
}

def rs(n: int) -> str:
    """Indian digit grouping: 190000 -> 1,90,000."""
    s = str(n)
    head, tail = s[:-3], s[-3:]
    parts = []
    while head:
        parts.insert(0, head[-2:]); head = head[:-2]
    return ",".join(parts + [tail])

def truth(sid: str) -> list[dict]:
    """The five fields printed on each slip of a set."""
    st = SETS[sid]
    out = []
    for s in st["slips"]:
        gross = sum(s["earn"].values())
        out.append({"employer": s.get("employer", st["employer"]), "pay_month": s["month"],
                    "net_pay": gross - sum(s["ded"].values()), "gross_pay": gross,
                    "date_of_joining": s.get("doj", st["doj"])})
    return out

def ytd(sid: str, i: int, part: str, key: str) -> int:
    """Year to date (from April, or from joining), month by month: earlier months not in the set are like the first."""
    st, t = SETS[sid], truth(sid)
    y, m = map(int, t[i]["pay_month"].split("-"))
    start = (y if m >= 4 else y - 1, 4)
    if t[i]["date_of_joining"]:
        start = max(start, tuple(map(int, t[i]["date_of_joining"].split("-")[:2])))
    same = {tuple(map(int, t[k]["pay_month"].split("-"))): s for k, s in enumerate(st["slips"])
            if t[k]["employer"] == t[i]["employer"]}
    first, total = same[min(same)], 0
    for n in range(start[0] * 12 + start[1] - 1, y * 12 + m):
        s = same.get((n // 12, n % 12 + 1))
        total += (s or first)[part].get(key, 0) if s or key != "Bonus" else 0
    return total

def _font(size):
    return ImageFont.load_default(size)                 # the font inside Pillow: nothing to install

def _date(iso, style):
    y, m, d = iso.split("-")
    return {"A": f"{d}/{m}/{y}", "B": f"{d}-{MONTHS[int(m) - 1][:3]}-{y}", "C": f"{int(d)} {MONTHS[int(m) - 1]} {y}"}[style]

def draw(sid: str, i: int) -> Image.Image:
    st, s, t = SETS[sid], SETS[sid]["slips"][i], truth(sid)[i]
    y, m = map(int, t["pay_month"].split("-"))
    im = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(im)
    def at(x, yy, text, size=22, right=False):
        d.text((x, yy), text, font=_font(size), fill=20, anchor="ra" if right else "la")
    ded, lay = sum(s["ded"].values()), st["layout"]
    if lay == "A":                                      # two-column table, figures with paise
        at(60, 50, t["employer"], 34); at(60, 100, "PAY SLIP FOR THE MONTH OF " + f"{MONTHS[m - 1]} {y}".upper(), 22)
        info = [("Employee Name", EMPLOYEE), ("PAN", PAN), ("Employee Code", "E-00017")]
        info += [("Date of Joining", _date(t["date_of_joining"], "A"))] if t["date_of_joining"] else []
        for k, (a, b) in enumerate(info):
            at(60, 160 + 36 * k, a); at(300, 160 + 36 * k, ": " + b)
        top = 340
        d.rectangle((60, top, 940, top + 46), outline=20, width=2)
        at(75, top + 10, "Earnings"); at(480, top + 10, "Amount (Rs)", right=True)
        at(515, top + 10, "Deductions"); at(925, top + 10, "Amount (Rs)", right=True)
        rows = max(len(s["earn"]), len(s["ded"]))
        for k, (a, v) in enumerate(s["earn"].items()):
            at(75, top + 64 + 40 * k, a); at(480, top + 64 + 40 * k, rs(v) + ".00", right=True)
        for k, (a, v) in enumerate(s["ded"].items()):
            at(515, top + 64 + 40 * k, a); at(925, top + 64 + 40 * k, rs(v) + ".00" if v else "0.00", right=True)
        b = top + 80 + 40 * rows
        d.line((60, b, 940, b), fill=20, width=2); d.line((497, top, 497, b + 50), fill=20, width=2)
        at(75, b + 12, "Gross Earnings"); at(480, b + 12, rs(t["gross_pay"]) + ".00", right=True)
        at(515, b + 12, "Total Deductions"); at(925, b + 12, rs(ded) + ".00", right=True)
        d.rectangle((60, top, 940, b + 50), outline=20, width=2)
        at(60, b + 90, "Net Pay", 28); at(480, b + 90, "Rs. " + rs(t["net_pay"]) + ".00", 28, right=True)
    elif lay == "B":                                    # one list with a year-to-date column (a figure to get wrong)
        ye = {a: ytd(sid, i, "earn", a) for a in s["earn"]}
        yd = {a: ytd(sid, i, "ded", a) for a in s["ded"]}
        num = lambda v: rs(v) if v else "0"
        at(500 - 8 * len(t["employer"]), 46, t["employer"], 32); at(390, 96, "Salary Statement", 26)
        at(60, 160, f"Pay Period: {MONTHS[m - 1][:3]}-{y}"); at(560, 160, "Emp. Name: " + EMPLOYEE, 20)
        at(60, 196, "PAN: " + PAN); at(560, 196, "DOJ: " + _date(t["date_of_joining"], "B") if t["date_of_joining"] else "")
        at(60, 260, "Description"); at(660, 260, "This month", right=True); at(930, 260, "Year to date", right=True)
        d.line((60, 294, 940, 294), fill=20, width=2)
        yy = 310
        for a, v in s["earn"].items():
            at(60, yy, a); at(660, yy, num(v), right=True); at(930, yy, num(ye[a]), right=True); yy += 40
        at(60, yy, "Total Earnings (A)"); at(660, yy, rs(t["gross_pay"]), right=True); at(930, yy, rs(sum(ye.values())), right=True); yy += 56
        for a, v in s["ded"].items():
            at(60, yy, a); at(660, yy, num(v), right=True); at(930, yy, num(yd[a]), right=True); yy += 40
        at(60, yy, "Total Deductions (B)"); at(660, yy, rs(ded), right=True); at(930, yy, rs(sum(yd.values())), right=True); yy += 50
        d.line((60, yy, 940, yy), fill=20, width=2)
        at(60, yy + 14, "Net Salary Payable (A - B)", 24); at(660, yy + 14, rs(t["net_pay"]), 24, right=True)
        at(930, yy + 14, rs(sum(ye.values()) - sum(yd.values())), 24, right=True)
    else:                                               # plain letter style, short labels, take-home stated first
        at(60, 50, t["employer"].upper(), 28); at(60, 96, f"Payslip {m:02d}/{y}", 24)
        at(60, 150, f"Name {EMPLOYEE}    PAN {PAN}", 20)
        if t["date_of_joining"]:
            at(60, 184, "Joined on " + _date(t["date_of_joining"], "C"), 20)
        d.rectangle((60, 236, 940, 300), outline=20, width=3)
        at(80, 254, "TAKE HOME", 26); at(920, 254, "INR " + rs(t["net_pay"]) + "/-", 26, right=True)
        short = {"Special Allowance": "Spl. Allow.", "Provident Fund": "PF", "Professional Tax": "PT", "Income Tax (TDS)": "TDS"}
        yy = 350
        for a, v in s["earn"].items():
            at(80, yy, short.get(a, a)); at(600, yy, rs(v), right=True); yy += 38
        at(80, yy, "Gross"); at(600, yy, rs(t["gross_pay"]), right=True); yy += 60
        for a, v in s["ded"].items():
            at(80, yy, "Less: " + short.get(a, a)); at(600, yy, rs(v) if v else "0", right=True); yy += 38
    d.line((60, H - 90, 940, H - 90), fill=120)
    at(60, H - 76, "SYNTHETIC SPECIMEN - not a real document. Employer, employee and figures are invented.", 19)
    return im

def worn(im: Image.Image, look: str, seed: str) -> tuple[bytes, str]:
    buf = io.BytesIO()
    if look == "clean":
        im.save(buf, "PNG")
        return buf.getvalue(), "png"
    r = random.Random(seed)                             # same seed, same wear
    if look == "scan":
        im = im.rotate(r.choice([-1, 1]) * r.uniform(0.6, 1.4), resample=Image.Resampling.BICUBIC, fillcolor=255)
        im = im.filter(ImageFilter.GaussianBlur(0.8))
        px = im.load()
        for _ in range(2500):
            px[r.randrange(W), r.randrange(H)] = r.choice([90, 140, 200])
        im.save(buf, "JPEG", quality=55)
    else:
        im = im.resize((700, 826), Image.Resampling.BILINEAR)
        im = ImageEnhance.Brightness(ImageEnhance.Contrast(im).enhance(0.45)).enhance(0.8)
        im.save(buf, "JPEG", quality=45)
    return buf.getvalue(), "jpg"

def manifest(sha: dict[str, str]) -> dict:
    sets = {}
    for sid, st in SETS.items():
        ext = "png" if st["look"] == "clean" else "jpg"
        sets[sid] = {"layout": st["layout"], "look": st["look"], "facts": st["facts"], "problems": st.get("problems", []),
                     "notices": st.get("notices", []),
                     "slips": [{"image": f"img/{sid}-{t['pay_month']}.{ext}",
                                "sha256": sha.get(f"{sid}-{t['pay_month']}.{ext}"), "fields": t} for t in truth(sid)]}
    return {"as_on": AS_ON, "synthetic": True, "sets": sets}

def main():
    IMG.mkdir(exist_ok=True)
    sha = {}
    for sid, st in SETS.items():
        for i, t in enumerate(truth(sid)):
            data, ext = worn(draw(sid, i), st["look"], f"{sid}-{i}")
            name = f"{sid}-{t['pay_month']}.{ext}"
            (IMG / name).write_bytes(data)
            sha[name] = hashlib.sha256(data).hexdigest()
    (ROOT / "expected.json").write_text(json.dumps(manifest(sha), indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(sha)} slips in {len(SETS)} sets")

if __name__ == "__main__":
    main()
