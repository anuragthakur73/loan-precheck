# Held-out salary slips (Week 15 S3, ADR-011): three layouts drawn AFTER the OCR rules (ocr-v1) and the model's prompt (slip-v1)
# were frozen - see the commit order. Neither may be changed to suit these slips; if one is, draw new ones.
#
# run: python -m slips.held_out         writes slips/held_out.json and the images in slips/held_out/
#
# What is harder, each taken from how Indian slips are commonly laid out (Claude's knowledge, not copies of real slips):
#   D  an HR-portal grid: two label/value pairs to a line, and a "fixed" column before the "earned" one
#   E  a public-sector pay bill: "Gross Emoluments", "Net Amount Credited", "Date of Appointment", figures without commas
#   F  a small-company slip: no company suffix, "Salary for", "Amount Payable", net also in words, 2-digit year
# looks: clean; fax (small, speckled, hard black and white); shade (tilted, with a shadow across it)
import hashlib, io, json, pathlib, random
from PIL import Image, ImageChops, ImageDraw, ImageFilter
from slips.build import AS_ON, EMPLOYEE, H, MONTHS, PAN, W, _font, _s, _three, rs

ROOT = pathlib.Path(__file__).resolve().parent
IMG = ROOT / "held_out"

SETS = {
    "H01": dict(layout="D", look="clean", employer="Model Infotech Pvt Ltd", doj="2021-06-14",
                slips=_three(55000, 22000, 18000, 6600, 200, 7200), fixed=1.0,
                facts={"net_monthly_income": 81000, "current_employer_months": 67}),
    "H02": dict(layout="D", look="shade", employer="Model Hospitality Ltd", doj="2024-02-05",       # unpaid leave in Dec
                slips=[_s("2026-10", 30000, 12000, 9000, 3600, 200, 1200), _s("2026-11", 30000, 12000, 9000, 3600, 200, 1200),
                       _s("2026-12", 28000, 11200, 8800, 3360, 200, 1440, fixed=(30000, 12000, 9000))],
                facts={"net_monthly_income": 45000, "current_employer_months": 35}),
    "H03": dict(layout="E", look="clean", employer="Model State Transport Corporation", doj="2009-12-01",
                slips=_three(62000, 14880, 21700, 7440, 200, 6940),
                facts={"net_monthly_income": 84000, "current_employer_months": 205}),
    "H04": dict(layout="E", look="fax", employer="Model District Cooperative Bank", doj="2015-07-27",
                slips=_three(48000, 11520, 16800, 5760, 200, 3360),
                facts={"net_monthly_income": 67000, "current_employer_months": 137}),
    "H05": dict(layout="F", look="clean", employer="Anand Model Stores", doj="2022-10-19",
                slips=_three(21000, 6000, 3000, 2520, 200, 0),
                facts={"net_monthly_income": 27280, "current_employer_months": 50}),
    "H06": dict(layout="F", look="fax", employer="Model Precision Works", doj="2019-03-08",          # bonus in Oct
                slips=[_s("2026-10", 34000, 10200, 5800, 4080, 200, 4720, bonus=30000), _s("2026-11", 34000, 10200, 5800, 4080, 200, 1720),
                       _s("2026-12", 34000, 10200, 5800, 4080, 200, 1720)],
                facts={"net_monthly_income": 44000, "current_employer_months": 94}, notices=["month_left_out"]),
}

def truth(sid: str) -> list[dict]:
    st = SETS[sid]
    return [{"employer": st["employer"], "pay_month": s["month"], "net_pay": sum(s["earn"].values()) - sum(s["ded"].values()),
             "gross_pay": sum(s["earn"].values()), "date_of_joining": st["doj"]} for s in st["slips"]]

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
        "eighteen nineteen").split()
TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()

def words(n: int) -> str:
    def two(k): return ONES[k] if k < 20 else (TENS[k // 10] + ("" if k % 10 == 0 else " " + ONES[k % 10]))
    out = []
    for size, name in ((100000, "lakh"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            out.append(two(n // size) + " " + name); n %= size
    return " ".join(out + ([two(n)] if n else []))

def draw(sid: str, i: int) -> Image.Image:
    st, s, t = SETS[sid], SETS[sid]["slips"][i], truth(sid)[i]
    y, m = map(int, t["pay_month"].split("-"))
    jy, jm, jd = t["date_of_joining"].split("-")
    ded = sum(s["ded"].values())
    im = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(im)
    def at(x, yy, txt, size=20, right=False):
        d.text((x, yy), txt, font=_font(size), fill=20, anchor="ra" if right else "la")
    if st["layout"] == "D":
        at(60, 44, t["employer"], 30); at(940, 52, f"Payslip - {MONTHS[m - 1][:3]} {y}", 22, right=True)
        for k, (a, b, c, e) in enumerate((("Name", EMPLOYEE, "Emp ID", "10442"), ("DOJ", f"{jd}-{MONTHS[int(jm) - 1][:3]}-{jy}", "PAN", PAN),
                                          ("Paid days", "31" if i != 2 or "fixed" not in s else "28", "UAN", "not printed"))):
            at(60, 120 + 34 * k, a); at(200, 120 + 34 * k, b); at(560, 120 + 34 * k, c); at(690, 120 + 34 * k, e)
        d.rectangle((60, 250, 940, 290), fill=225, outline=20)
        at(75, 258, "Earnings"); at(420, 258, "Fixed", right=True); at(560, 258, "Earned", right=True)
        at(590, 258, "Deductions"); at(925, 258, "Amount", right=True)
        fixed = s.get("fixed") or tuple(s["earn"].values())[:3]
        for k, (a, v) in enumerate(s["earn"].items()):
            at(75, 306 + 38 * k, a); at(420, 306 + 38 * k, rs(fixed[k]), right=True); at(560, 306 + 38 * k, rs(v), right=True)
        for k, (a, v) in enumerate(s["ded"].items()):
            at(590, 306 + 38 * k, a); at(925, 306 + 38 * k, rs(v), right=True)
        d.line((60, 430, 940, 430), fill=20)
        at(75, 440, "Gross"); at(420, 440, rs(sum(fixed)), right=True); at(560, 440, rs(t["gross_pay"]), right=True)
        at(590, 440, "Total"); at(925, 440, rs(ded), right=True)
        at(60, 510, f"Net Pay for the month: Rs {rs(t['net_pay'])}", 26)
    elif st["layout"] == "E":
        at(60, 44, t["employer"].upper(), 28); at(60, 88, f"PAY BILL {MONTHS[m - 1].upper()} {y}", 22)
        at(60, 140, f"Name of employee   {EMPLOYEE}"); at(60, 172, f"PAN No.   {PAN}")
        at(60, 204, "Designation   Clerk"); at(520, 204, f"Date of Appointment   {jd}.{jm}.{jy}")
        names = {"Basic": "Basic Pay", "HRA": "House Rent Allowance", "Special Allowance": "Dearness Allowance",
                 "Provident Fund": "P.F. Contribution", "Professional Tax": "Prof. Tax", "Income Tax (TDS)": "Income Tax"}
        yy = 270
        for a, v in s["earn"].items():
            at(60, yy, names.get(a, a)); at(620, yy, str(v), right=True); yy += 36
        at(60, yy + 6, "Gross Emoluments", 22); at(620, yy + 6, str(t["gross_pay"]), 22, right=True); yy += 62
        for a, v in s["ded"].items():
            at(60, yy, names.get(a, a)); at(620, yy, str(v), right=True); yy += 36
        at(60, yy + 6, "Total Recoveries", 22); at(620, yy + 6, str(ded), 22, right=True); yy += 62
        at(60, yy, "Net Amount Credited to Bank", 22); at(620, yy, str(t["net_pay"]), 22, right=True)
    else:
        at(60, 50, t["employer"], 30); at(60, 96, "Wholesale and Retail, Main Road", 18)
        at(60, 150, f"Salary for: {MONTHS[m - 1][:3]} '{y % 100}"); at(60, 184, f"Employee: {EMPLOYEE} ({PAN})")
        at(60, 218, f"Joining Dt. {jd}-{jm}-{jy}")
        yy = 280
        for a, v in s["earn"].items():
            at(80, yy, a); at(560, yy, rs(v) + "/-", right=True); yy += 36
        at(80, yy + 4, "Total Salary"); at(560, yy + 4, rs(t["gross_pay"]) + "/-", right=True); yy += 50
        for a, v in s["ded"].items():
            at(80, yy, a + " (less)"); at(560, yy, (rs(v) if v else "Nil") + ("/-" if v else ""), right=True); yy += 36
        at(80, yy + 10, "Amount Payable", 24); at(560, yy + 10, rs(t["net_pay"]) + "/-", 24, right=True)
        at(80, yy + 60, f"(Rupees {words(t['net_pay'])} only)", 18)
    d.line((60, H - 90, 940, H - 90), fill=120)
    at(60, H - 76, "SYNTHETIC SPECIMEN - not a real document. Employer, employee and figures are invented.", 19)
    return im

def worn(im: Image.Image, look: str, seed: str) -> tuple[bytes, str]:
    buf = io.BytesIO()
    if look == "clean":
        im.save(buf, "PNG")
        return buf.getvalue(), "png"
    r = random.Random(seed)
    if look == "fax":
        im = im.resize((720, 850), Image.Resampling.BILINEAR)
        px = im.load()
        for _ in range(3500):
            px[r.randrange(720), r.randrange(850)] = r.choice([0, 255])
        im = im.point(lambda v: 255 if v > 150 else 0)
        im.save(buf, "PNG")
        return buf.getvalue(), "png"
    im = im.rotate(r.choice([-1, 1]) * r.uniform(1.5, 2.5), resample=Image.Resampling.BICUBIC, fillcolor=255)
    shadow = Image.new("L", (W, H), 255)
    ImageDraw.Draw(shadow).polygon([(0, 0), (int(W * r.uniform(.5, .8)), 0), (int(W * r.uniform(.2, .5)), H), (0, H)], fill=135)
    im = ImageChops.multiply(im.filter(ImageFilter.GaussianBlur(1.1)), shadow.filter(ImageFilter.GaussianBlur(40)))
    im.save(buf, "JPEG", quality=45)
    return buf.getvalue(), "jpg"

def ext(st: dict) -> str:
    return "jpg" if st["look"] == "shade" else "png"

def manifest(sha: dict[str, str]) -> dict:
    return {"as_on": AS_ON, "synthetic": True, "held_out_from": {"ocr_rules": "ocr-v1", "model_prompt": "slip-v1"}, "sets": {
        sid: {"layout": st["layout"], "look": st["look"], "facts": st["facts"], "problems": [], "notices": st.get("notices", []),
              "slips": [{"image": f"held_out/{sid}-{t['pay_month']}.{ext(st)}", "sha256": sha.get(f"{sid}-{t['pay_month']}.{ext(st)}"),
                         "fields": t} for t in truth(sid)]} for sid, st in SETS.items()}}

def main():
    IMG.mkdir(exist_ok=True)
    sha = {}
    for sid, st in SETS.items():
        for i, t in enumerate(truth(sid)):
            data, e = worn(draw(sid, i), st["look"], f"{sid}-{i}")
            name = f"{sid}-{t['pay_month']}.{e}"
            (IMG / name).write_bytes(data)
            sha[name] = hashlib.sha256(data).hexdigest()
    (ROOT / "held_out.json").write_text(json.dumps(manifest(sha), indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(sha)} held-out slips in {len(SETS)} sets")

if __name__ == "__main__":
    main()
