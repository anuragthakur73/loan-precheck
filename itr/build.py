# Synthetic income tax return documents with known values (Project 2, Week 15 S5; ADR-013).
#
# run: python -m itr.build            writes itr/expected.json and the images in itr/img/
#
# Eight self-employed applicants, 15 returns, three layouts that are Claude's own invention: none copies the Income Tax
# Department's ITR-V or any portal page. A: an e-filing acknowledgement; B: a CA's computation of income (it prints the
# financial year next to the assessment year, a field to confuse); C: a filing status receipt with figures without commas.
# Each prints a specimen name, PAN and acknowledgement number, as real ones do; none may reach the record.
# The images are committed and checked by SHA-256. What each set should fill is written by hand.
import hashlib, io, json, pathlib, random
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
from slips.build import EMPLOYEE, PAN, _font, rs

ROOT = pathlib.Path(__file__).resolve().parent
IMG = ROOT / "img"
AS_ON = "2027-01-15"
W, H = 1000, 1180
ACK = "SPEC0000123456789"

def _r(ay, form, gti, ti, filed, **heads):
    return {"assessment_year": ay, "itr_form": form, "gross_total_income": gti, "total_income": ti, "filed_on": filed} | (
        {"heads": heads} if heads else {})

# facts / problems / notices: what the confirmed returns should do on AS_ON (by hand)
SETS = {
    "I01": dict(layout="A", look="clean", type="self_employed_non_professional",
                returns=[_r("2025-26", "ITR-3", 1390000, 1240000, "2025-10-24"), _r("2026-27", "ITR-3", 1460000, 1310000, "2026-09-30")],
                facts={"itr_years": 2, "annual_income_itr": 1310000}),
    "I02": dict(layout="B", look="clean", type="self_employed_non_professional",
                returns=[_r("2025-26", "ITR-4", 770000, 620000, "2025-07-18"), _r("2026-27", "ITR-4", 835000, 685000, "2026-07-22")],
                facts={"itr_years": 2, "annual_income_itr": 685000}),
    "I03": dict(layout="C", look="scan", type="self_employed_professional",
                returns=[_r("2025-26", "ITR-3", 1050000, 900000, "2025-09-12"), _r("2026-27", "ITR-3", 1600000, 1450000, "2026-09-28")],
                facts={"itr_years": 2, "annual_income_itr": 1450000}, notices=["income_jump"]),
    "I04": dict(layout="A", look="scan", type="self_employed_non_professional",
                returns=[_r("2026-27", "ITR-4", 540000, 480000, "2026-07-30")],
                facts={"itr_years": 1, "annual_income_itr": 480000}),
    "I05": dict(layout="B", look="dim", type="self_employed_non_professional",
                returns=[_r("2024-25", "ITR-3", 980000, 830000, "2024-10-29"), _r("2026-27", "ITR-3", 1120000, 970000, "2026-10-30")],
                facts=None, problems=["years_not_consecutive"]),
    "I06": dict(layout="C", look="clean", type="self_employed_professional",
                returns=[_r("2025-26", "ITR-1", 880000, 730000, "2025-07-25"), _r("2026-27", "ITR-1", 910000, 760000, "2026-07-28")],
                facts=None, problems=["not_business_form"]),
    "I07": dict(layout="A", look="clean", type="self_employed_non_professional",
                returns=[_r("2024-25", "ITR-4", 660000, 590000, "2024-07-26"), _r("2025-26", "ITR-4", 700000, 630000, "2025-07-29")],
                facts=None, problems=["too_old"]),
    "I08": dict(layout="B", look="scan", type="self_employed_non_professional",
                returns=[_r("2025-26", "ITR-3", 1210000, 1060000, "2025-10-30"), _r("2026-27", "ITR-3", 1265000, 1115000, "2027-01-05")],
                facts={"itr_years": 2, "annual_income_itr": 1115000}, notices=["late_filing", "filed_recently"]),
}

def truth(sid):
    return [{k: v for k, v in r.items() if k != "heads"} for r in SETS[sid]["returns"]]

def _d(iso, style):
    y, m, d = iso.split("-")
    mon = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[int(m) - 1]
    return {"A": f"{d}-{mon}-{y}", "B": f"{d}/{m}/{y}", "C": f"{d}.{m}.{y}"}[style]

def draw(sid, i):
    st, t = SETS[sid], truth(sid)[i]
    ay, a = t["assessment_year"], int(t["assessment_year"][:4])
    fy = f"{a - 1}-{a % 100:02d}"
    ded = t["gross_total_income"] - t["total_income"]
    im = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(im)
    def at(x, y, s, size=21, right=False):
        d.text((x, y), s, font=_font(size), fill=20, anchor="ra" if right else "la")
    if st["layout"] == "A":
        at(60, 46, "INCOME TAX RETURN - ACKNOWLEDGEMENT OF FILING", 28)
        at(60, 90, "Specimen e-filing record (synthetic)", 18)
        rows = [("Name", EMPLOYEE), ("PAN", PAN), ("Assessment Year", ay), ("Form filed", t["itr_form"]),
                ("Filed on", _d(t["filed_on"], "A")), ("Acknowledgement No.", ACK + str(i))]
        for k, (x, y) in enumerate(rows):
            at(60, 150 + 40 * k, x); at(360, 150 + 40 * k, ": " + y)
        d.rectangle((60, 420, 940, 650), outline=20, width=2)
        for k, (x, v) in enumerate((("Gross Total Income", t["gross_total_income"]), ("Deductions under Chapter VI-A", ded),
                                    ("Total Income", t["total_income"]), ("Tax payable", round(t["total_income"] * 0.12, -1)))):
            at(80, 440 + 52 * k, x, 22); at(920, 440 + 52 * k, rs(int(v)), 22, right=True)
    elif st["layout"] == "B":
        at(60, 44, "COMPUTATION OF TOTAL INCOME", 30)
        at(60, 92, f"Previous Year (F.Y.) {fy}      Assessment Year (A.Y.) {ay}", 21)
        at(60, 140, f"Assessee: {EMPLOYEE}      PAN: {PAN}", 19)
        at(60, 172, "Status: Individual      Residential status: Resident", 19)
        bus = t["gross_total_income"] - 40000
        yy = 240
        for x, v in (("Profits and gains of business or profession", bus), ("Income from other sources (interest)", 40000)):
            at(80, yy, x); at(920, yy, rs(v), right=True); yy += 40
        d.line((60, yy, 940, yy), fill=20); yy += 14
        at(80, yy, "Gross Total Income", 22); at(920, yy, rs(t["gross_total_income"]), 22, right=True); yy += 52
        at(80, yy, "Less: Deductions u/s 80C, 80D"); at(920, yy, rs(ded), right=True); yy += 52
        at(80, yy, "Total Income (rounded off u/s 288A)", 22); at(920, yy, rs(t["total_income"]), 22, right=True); yy += 90
        at(60, yy, f"Return of income filed in Form {t['itr_form']} on {_d(t['filed_on'], 'B')}")
        at(60, yy + 36, f"e-filing acknowledgement number {ACK}{i}")
        at(60, yy + 110, "Prepared by: Specimen & Co., Chartered Accountants (synthetic)", 18)
    else:
        at(60, 46, "Return Filing Status - Receipt", 28)
        d.rectangle((60, 110, 940, 520), outline=20, width=2)
        rows = [("Taxpayer", EMPLOYEE), ("PAN", PAN), ("AY", ay), ("ITR type", t["itr_form"]),
                ("Filing date", _d(t["filed_on"], "C")), ("Gross total income (Rs)", str(t["gross_total_income"])),
                ("Total income (Rs)", str(t["total_income"])), ("Status", "Successfully e-Verified"), ("Ack. no.", ACK + str(i))]
        for k, (x, y) in enumerate(rows):
            at(80, 128 + 42 * k, x); at(470, 128 + 42 * k, y)
    d.line((60, H - 90, 940, H - 90), fill=120)
    at(60, H - 76, "SYNTHETIC SPECIMEN - not a real document. Taxpayer, PAN and figures are invented.", 19)
    return im

def worn(im, look, seed):
    buf = io.BytesIO()
    if look == "clean":
        im.save(buf, "PNG")
        return buf.getvalue(), "png"
    r = random.Random(seed)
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

def manifest(sha):
    out = {}
    for sid, st in SETS.items():
        e = "png" if st["look"] == "clean" else "jpg"
        out[sid] = {"layout": st["layout"], "look": st["look"], "type": st["type"], "facts": st["facts"],
                    "problems": st.get("problems", []), "notices": st.get("notices", []),
                    "returns": [{"image": f"img/{sid}-{t['assessment_year']}.{e}", "sha256": sha.get(f"{sid}-{t['assessment_year']}.{e}"),
                                 "fields": t} for t in truth(sid)]}
    return {"as_on": AS_ON, "synthetic": True, "sets": out}

def main():
    IMG.mkdir(exist_ok=True)
    sha = {}
    for sid, st in SETS.items():
        for i, t in enumerate(truth(sid)):
            data, e = worn(draw(sid, i), st["look"], f"{sid}-{i}")
            name = f"{sid}-{t['assessment_year']}.{e}"
            (IMG / name).write_bytes(data)
            sha[name] = hashlib.sha256(data).hexdigest()
    (ROOT / "expected.json").write_text(json.dumps(manifest(sha), indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(sha)} returns in {len(SETS)} sets")

if __name__ == "__main__":
    main()
