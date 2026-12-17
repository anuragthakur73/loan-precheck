# Salary-slip reader accuracy (Week 15 S2-S3, ADR-010, ADR-011), on synthetic slips with known values.
#
#   python -m eval.slips                    scores every recording there is and compares the readers, offline
#   python -m eval.slips --write            the same into slips/RESULTS.md (a test checks it is current)
#   python -m eval.slips --record model --slips held_out --repeat 3 --env ..\bank-policy-qa\.env      reads live, then scores
#   python -m eval.slips --record ocr --slips main                                                  needs Tesseract
#
# Two sets of slips. "main": the 30 in slips/img, which the OCR rules were written on. "held_out": 18 in three other layouts,
# drawn after the OCR rules and the model's prompt were frozen (slips/held_out.py). The held-out score is the fair one.
#
# A recording (slips/recorded_<reader>[_held_out].json) keeps each reply as printed, per image SHA-256, with tokens and time,
# so the score can be recomputed and the conversion code can change without paying again. OCR also keeps the words it read, so its
# rules can be rerun without Tesseract. No accuracy figure is shown for a reader that has not been run.
#
# A wrong value and a blank are counted apart: a blank makes the officer type, a wrong one can be waved through.
# "If the officer accepted everything" shows what the confirm step is for: it runs the readings through the same checks
# as confirmed slips and counts the sets that would have put a wrong figure in the file.
import argparse, datetime, json, pathlib, platform, re, statistics
from precheck import documents as D, slip_ocr as O
from precheck.readers import PRICE_IN, PRICE_OUT, READERS
from precheck.slip_text import date, money, month, values

ROOT = pathlib.Path(__file__).resolve().parent.parent
SLIPS, RESULTS = ROOT / "slips", ROOT / "slips" / "RESULTS.md"
SETS = {"main": "expected.json", "held_out": "held_out.json"}

def expected(which: str = "main") -> dict:
    return json.loads((SLIPS / SETS[which]).read_text(encoding="utf-8"))

def recording(reader: str, which: str = "main") -> pathlib.Path:
    return SLIPS / f"recorded_{reader}{'' if which == 'main' else '_' + which}.json"

def load(reader: str, which: str) -> dict | None:
    p = recording(reader, which)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None

def judge(field: str, got, want) -> str:
    """right | wrong | blank | made_up (a value where nothing is printed)"""
    if want is None:
        return "right" if got is None else "made_up"
    if got is None:
        return "blank"
    same = D._firm(got) == D._firm(want) if field == "employer" else got == want
    return "right" if same else "wrong"

def accepted(st: dict, reads: list[dict], as_on: datetime.date) -> str:
    """One set, as if the officer pressed confirm on whatever was read: right | wrong | stopped | typed (a blank)."""
    docs = []
    for i, (s, v) in enumerate(zip(st["slips"], reads)):
        try:
            c = D.SlipFields.model_validate(v)
        except ValueError:
            return "typed"
        docs.append(D.Document(id=f"D{i + 1}", applicant=0, added_at=datetime.datetime(2027, 1, 15), sha256=s["sha256"],
                               media_type="image/png", size=1, confirmed=c))
    out = D.summarise(docs, "home_loan", as_on, {"type": "salaried"})
    if not out.ready:
        return "stopped"
    want = st["facts"] or {}
    if any(v != want.get(k) for k, v in out.facts.items()):
        return "wrong"
    return "right" if len(out.facts) == len(want) else "typed"         # a joining date it left blank

def score(rec: dict, exp: dict) -> dict:
    """rec: {"reads": {sha: [{"printed"|"error", "tokens_in", "tokens_out", "ms"}, ...]}}"""
    fields = {f: dict.fromkeys(("right", "wrong", "blank", "made_up"), 0) for f in D.FIELDS}
    looks, misses, sets, calls, unread, steady = {}, [], {}, [], 0, []
    runs = max((len(r) for r in rec["reads"].values()), default=0)
    for sid, st in exp["sets"].items():
        per_run = [[] for _ in range(runs)]
        for s in st["slips"]:
            reads = rec["reads"].get(s["sha256"], [])
            vals = [values(r.get("printed") or {}) for r in reads]
            for k in range(runs):
                v = vals[k] if k < len(vals) else dict.fromkeys(D.FIELDS)
                per_run[k].append(v)
                if k >= len(reads) or reads[k].get("error"):
                    unread += 1
                for f in D.FIELDS:
                    j = judge(f, v[f], s["fields"][f])
                    fields[f][j] += 1
                    look = looks.setdefault(st["look"], [0, 0])
                    look[0] += j == "right"; look[1] += 1
                    if j != "right":
                        misses.append({"slip": s["image"], "run": k + 1, "field": f, "kind": j, "got": v[f], "want": s["fields"][f],
                                       "printed": ((reads[k].get("printed") or {}).get(f) if k < len(reads) else None)})
            calls += reads
            steady.append(all(v == vals[0] for v in vals) if vals else False)
        for k in range(runs):
            r = accepted(st, per_run[k], datetime.date.fromisoformat(exp["as_on"]))
            sets[r] = sets.get(r, 0) + 1
    n = sum(sum(c.values()) for c in fields.values())
    used = [c for c in calls if c.get("tokens_in") is not None]
    timed = [c["ms"] for c in calls if not c.get("error")]
    cost = [(c["tokens_in"] * PRICE_IN + c["tokens_out"] * PRICE_OUT) / 1e6 for c in used]
    return {"runs": runs, "slips": sum(len(s["slips"]) for s in exp["sets"].values()), "values": n, "fields": fields,
            "right": sum(c["right"] for c in fields.values()), "looks": looks, "misses": misses, "sets": sets, "unread": unread,
            "steady": sum(steady), "cost_total": sum(cost), "cost_per_slip": sum(cost) / len(cost) if cost else None,
            "ms_median": int(statistics.median(timed)) if timed else None, "ms_max": max(timed, default=None)}

def unfound(rec: dict, exp: dict) -> tuple[int, int]:
    """OCR, first run: of the values left blank, how many are there in the words it read (the rules didn't know the label, or
    didn't trust it)? The rest it could not read. -> (there, blank)"""
    there = blank = 0
    for st in exp["sets"].values():
        for s in st["slips"]:
            r = rec["reads"][s["sha256"]][0]
            got, lines = values(r.get("printed") or {}), [O.text(ln) for ln in r.get("lines") or []]
            for f, want in s["fields"].items():
                if want is None or got[f] is not None:
                    continue
                blank += 1
                there += any(D._firm(want) in D._firm(x) if f == "employer" else month(x) == want if f == "pay_month"
                             else any(money(w) == want for w in x.split()) if f in ("net_pay", "gross_pay")
                             else any(date(m[0]) == want for m in re.finditer(O.DATE, x, re.I)) for x in lines)
    return there, blank

def together(a: dict, b: dict, exp: dict) -> dict:
    """Both readers' first run on each slip: is a value they agree on right, and does a mistake show as a difference?"""
    out = {"agree_right": 0, "agree_wrong": 0, "differ": 0}
    for st in exp["sets"].values():
        for s in st["slips"]:
            x, y = (values((r["reads"].get(s["sha256"], [{}])[0]).get("printed") or {}) for r in (a, b))
            for f in D.FIELDS:
                same = judge(f, x[f], y[f]) == "right" and not (x[f] is None and s["fields"][f] is not None)      # both blank: to type
                ok = judge(f, x[f], s["fields"][f]) == "right"
                out["differ" if not same else "agree_right" if ok else "agree_wrong"] += 1
    return out

def show(rec: dict, m: dict) -> str:
    pct = lambda a, b: f"{a}/{b} = {100 * a / b:.1f}%"
    reader = rec.get("reader", "model")
    now, then = READERS[reader].version, rec.get("prompt_version")
    out = [f"{NAMES[reader]} on {m['slips']} synthetic slips, {m['runs']} run(s): {rec['source']}"]
    if then != now:
        out.append(f"  STALE: recorded with {then}, the code now has {now}; record again")
    out += ["", f"  values right          {pct(m['right'], m['values'])}",
            f"  {'field':<18}{'right':>7}{'wrong':>7}{'blank':>7}{'made up':>9}"]
    out += [f"  {f:<18}{c['right']:>7}{c['wrong']:>7}{c['blank']:>7}{c['made_up']:>9}" for f, c in m["fields"].items()]
    out += ["", "  by image: " + " · ".join(f"{k} {pct(a, b)}" for k, (a, b) in sorted(m["looks"].items())),
            f"  slips with the same values every run: {m['steady']} of {m['slips']}; reads that failed: {m['unread']}",
            "  if the officer accepted everything (sets x runs): " + ", ".join(f"{m['sets'].get(k, 0)} {t}" for k, t in (
                ("right", "right"), ("stopped", "stopped by the checks"), ("typed", "left a blank to type"),
                ("wrong", "WRONG FIGURE IN THE FILE")))]
    if m["ms_median"] is not None:
        cost = "no charge per slip" if m["cost_per_slip"] is None else f"cost USD {m['cost_per_slip']:.5f} a slip, USD {m['cost_total']:.4f} in all"
        out.append(f"  {cost}; time {m['ms_median'] / 1000:.1f} s median, {m['ms_max'] / 1000:.1f} s longest")
    if m["misses"]:
        out += ["", "  not right:"] + [f"    {x['slip']} run {x['run']} {x['field']}: {x['kind']}, read {x['got']!r} "
                                        f"(as printed: {x['printed']!r}), should be {x['want']!r}" for x in m["misses"]]
    return "\n".join(out)

NAMES = {"model": "Model reader", "ocr": "OCR reader"}

def record(name: str, reader, repeat: int, exp: dict, today: str) -> dict:
    reads = {}
    for st in exp["sets"].values():
        for s in st["slips"]:
            data = (SLIPS / s["image"]).read_bytes()
            for _ in range(repeat):
                r = reader.read(data, "image/png" if s["image"].endswith("png") else "image/jpeg")
                if r.error in ("switched off", "no API key", "Tesseract is not installed"):
                    raise SystemExit(f"nothing recorded: {r.error}")
                reads.setdefault(s["sha256"], []).append(
                    {"image": s["image"], "printed": reader.last, "error": r.error, "tokens_in": r.tokens_in,
                     "tokens_out": r.tokens_out, "ms": r.ms}
                    | ({"lines": reader.last_lines} if name == "ocr" else {}))
                engine = r.by.rsplit(" ", 1)[0]
            print(f"  {s['image']}: " + ", ".join(x["error"] or "read" for x in reads[s["sha256"]]))
    if all(x["error"] for v in reads.values() for x in v):
        raise SystemExit("nothing recorded: every call failed")
    return {"source": f"live: {engine}, recorded {today} on {platform.system()}", "reader": name, "model": engine,
            "prompt_version": reader.version, "repeat": repeat, "reads": reads}

def compare() -> str:
    """slips/RESULTS.md: every reader on every set, from the recordings."""
    pct = lambda a, b: f"{100 * a / b:.1f}%"
    out = ["# Salary-slip readers compared", "", "Written by `python -m eval.slips --write` from the recordings; do not edit. Synthetic slips only: "
           "these figures say nothing about real ones.", ""]
    for which, title in (("held_out", "Held-out slips: 18, three layouts drawn after the rules and the prompt were frozen"),
                         ("main", "Main slips: 30, the ones the OCR rules were written on")):
        exp, got = expected(which), {r: load(r, which) for r in READERS}
        out += [f"## {title}", "", "| | " + " | ".join(NAMES[r] for r in READERS) + " |", "|---|" + "---|" * len(READERS)]
        m = {r: score(rec, exp) if rec else None for r, rec in got.items()}
        total = lambda x, k: sum(c[k] for c in x["fields"].values())
        rows = [("Engine and version", lambda r, x: f"{got[r]['model']}, {got[r]['prompt_version']}"),
                ("Runs", lambda r, x: str(x["runs"])),
                ("**Values right**", lambda r, x: f"**{x['right']}/{x['values']} = {pct(x['right'], x['values'])}**"),
                ("Wrong or made up", lambda r, x: str(total(x, "wrong") + total(x, "made_up"))),
                ("Left blank", lambda r, x: str(total(x, "blank")))]
        rows += [(f"Right: {f.replace('_', ' ')}", lambda r, x, f=f: f"{x['fields'][f]['right']}/{sum(x['fields'][f].values())}") for f in D.FIELDS]
        rows += [(f"Right: {k} images", lambda r, x, k=k: pct(*x["looks"][k])) for k in sorted({s["look"] for s in exp["sets"].values()})]
        rows += [("**If the officer accepted everything: sets with a wrong figure in the file**",
                  lambda r, x: f"**{x['sets'].get('wrong', 0)} of {sum(x['sets'].values())}**"),
                 ("Sets he would have to type something in", lambda r, x: str(x["sets"].get("typed", 0))),
                 ("Cost a slip (USD)", lambda r, x: "0" if x["cost_per_slip"] is None else f"{x['cost_per_slip']:.5f}"),
                 ("Median time a slip", lambda r, x: f"{x['ms_median'] / 1000:.1f} s"),
                 ("Does the image leave the machine?", lambda r, x: {"model": "yes, name and PAN included", "ocr": "no"}[r])]
        for label, f in rows:
            out.append(f"| {label} | " + " | ".join(f(r, m[r]) if m[r] else "not run yet" for r in READERS) + " |")
        if got["ocr"]:
            there, blank = unfound(got["ocr"], exp)
            out += ["", f"**Why OCR leaves blanks (one run):** of {blank} blanks, Tesseract had read the value in {there}, and the rules did "
                    f"not know its label or did not trust it. In the other {blank - there} it could not read the value."]
        if all(got.values()):
            t = together(*got.values(), exp)
            n = sum(t.values())
            out += ["", f"**Both together (first runs):** they agree on {t['agree_right'] + t['agree_wrong']} of {n} values; "
                    f"{t['agree_wrong']} of those are wrong. On the other {t['differ']} they differ or are blank."]
        for r in READERS:
            if m[r] and (w := [x for x in m[r]["misses"] if x["kind"] in ("wrong", "made_up")]):
                out += ["", f"{NAMES[r]}, wrong or made up:", ""] + [
                    f"- `{x['slip']}` run {x['run']}, {x['field'].replace('_', ' ')}: read `{x['got']}`, should be `{x['want']}`" for x in w]
        out.append("")
    return "\n".join(out)

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", choices=list(READERS), help="read the slips now (model: sends the synthetic images to the provider)")
    ap.add_argument("--slips", choices=list(SETS), default="main")
    ap.add_argument("--repeat", type=int, default=1, choices=range(1, 6))
    ap.add_argument("--env", type=pathlib.Path, help="a .env file with ANTHROPIC_API_KEY")
    ap.add_argument("--write", action="store_true", help="write slips/RESULTS.md")
    a = ap.parse_args(argv)
    if a.record:
        if a.env:
            if not a.env.is_file():
                raise SystemExit(f"no such file: {a.env}")
            from dotenv import load_dotenv
            load_dotenv(a.env)
        rec = record(a.record, READERS[a.record](), a.repeat, expected(a.slips), datetime.date.today().isoformat())
        recording(a.record, a.slips).write_text(json.dumps(rec, ensure_ascii=False, indent=None if a.record == "ocr" else 1) + "\n",
                                                encoding="utf-8", newline="\n")
    for which in SETS if not a.record else [a.slips]:
        for r in READERS if not a.record else [a.record]:
            rec = load(r, which)
            print(f"\n[{which}] " + (show(rec, score(rec, expected(which))) if rec else f"{NAMES[r]}: not run yet, so no accuracy figure"))
    if a.write or a.record:
        RESULTS.write_text(compare(), encoding="utf-8", newline="\n")

if __name__ == "__main__":
    main()
