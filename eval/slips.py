# Salary-slip reader accuracy (Week 15 S2, ADR-010), on the 30 synthetic slips with known values (slips/expected.json).
#
#   python -m eval.slips                                    scores the recording, offline
#   python -m eval.slips --record --repeat 3 --env ..\bank-policy-qa\.env      reads the slips live, then scores
#
# The recording (slips/recorded_model.json) keeps each reply as printed, per image SHA-256, with tokens and time, so the
# score can be recomputed and the conversion code can change without paying again. There is no recording until a live run:
# no accuracy figure is shown that a model did not produce.
#
# A wrong value and a blank are counted apart: a blank makes the officer type, a wrong one can be waved through.
# "If the officer accepted everything" shows what the confirm step is for: it runs the readings through the same checks
# as confirmed slips and counts the sets that would have put a wrong figure in the file.
import argparse, datetime, json, pathlib, statistics
from precheck import documents as D
from precheck.readers import ModelReader, PROMPT_VERSION, PRICE_IN, PRICE_OUT
from precheck.slip_text import values

ROOT = pathlib.Path(__file__).resolve().parent.parent
SLIPS, RECORDING = ROOT / "slips", ROOT / "slips" / "recorded_model.json"

def expected() -> dict:
    return json.loads((SLIPS / "expected.json").read_text(encoding="utf-8"))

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
    return "right" if out.facts == st["facts"] else "wrong"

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
    cost = [(c["tokens_in"] * PRICE_IN + c["tokens_out"] * PRICE_OUT) / 1e6 for c in used]
    return {"runs": runs, "slips": sum(len(s["slips"]) for s in exp["sets"].values()), "values": n, "fields": fields,
            "right": sum(c["right"] for c in fields.values()), "looks": looks, "misses": misses, "sets": sets, "unread": unread,
            "steady": sum(steady), "cost_total": sum(cost), "cost_per_slip": sum(cost) / len(cost) if cost else None,
            "ms_median": int(statistics.median(c["ms"] for c in used)) if used else None,
            "ms_max": max((c["ms"] for c in used), default=None)}

def show(rec: dict, m: dict) -> str:
    pct = lambda a, b: f"{a}/{b} = {100 * a / b:.1f}%"
    out = [f"Model reader on {m['slips']} synthetic slips, {m['runs']} run(s): {rec['source']}"]
    if rec.get("prompt_version") != PROMPT_VERSION:
        out.append(f"  STALE: recorded with prompt {rec.get('prompt_version')}, the code now has {PROMPT_VERSION}; record again")
    out += ["", f"  values right          {pct(m['right'], m['values'])}",
            f"  {'field':<18}{'right':>7}{'wrong':>7}{'blank':>7}{'made up':>9}"]
    out += [f"  {f:<18}{c['right']:>7}{c['wrong']:>7}{c['blank']:>7}{c['made_up']:>9}" for f, c in m["fields"].items()]
    out += ["", "  by image: " + " · ".join(f"{k} {pct(a, b)}" for k, (a, b) in sorted(m["looks"].items())),
            f"  slips with the same values every run: {m['steady']} of {m['slips']}; reads that failed: {m['unread']}",
            "  if the officer accepted everything (sets x runs): " + ", ".join(f"{m['sets'].get(k, 0)} {t}" for k, t in (
                ("right", "right"), ("stopped", "stopped by the checks"), ("typed", "left a blank to type"),
                ("wrong", "WRONG FIGURE IN THE FILE")))]
    if m["cost_per_slip"] is not None:
        out.append(f"  cost USD {m['cost_per_slip']:.5f} a slip, USD {m['cost_total']:.4f} in all; time {m['ms_median'] / 1000:.1f} s "
                   f"median, {m['ms_max'] / 1000:.1f} s longest")
    if m["misses"]:
        out += ["", "  not right:"] + [f"    {x['slip']} run {x['run']} {x['field']}: {x['kind']}, read {x['got']!r} "
                                        f"(as printed: {x['printed']!r}), should be {x['want']!r}" for x in m["misses"]]
    return "\n".join(out)

def record(reader: ModelReader, repeat: int, exp: dict, today: str) -> dict:
    reads = {}
    for st in exp["sets"].values():
        for s in st["slips"]:
            data = (SLIPS / s["image"]).read_bytes()
            for _ in range(repeat):
                r = reader.read(data, "image/png" if s["image"].endswith("png") else "image/jpeg")
                if r.error in ("switched off", "no API key"):
                    raise SystemExit(f"nothing recorded: {r.error}")
                reads.setdefault(s["sha256"], []).append(
                    {"image": s["image"], "printed": reader.last, "error": r.error, "tokens_in": r.tokens_in,
                     "tokens_out": r.tokens_out, "ms": r.ms})
            print(f"  {s['image']}: " + ", ".join(x["error"] or "read" for x in reads[s["sha256"]]))
    if all(x["error"] for v in reads.values() for x in v):
        raise SystemExit("nothing recorded: every call failed")
    return {"source": f"live: {reader.model}, recorded {today}", "model": reader.model, "prompt_version": PROMPT_VERSION,
            "repeat": repeat, "reads": reads}

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="read the slips live (sends the 30 synthetic images to the model)")
    ap.add_argument("--repeat", type=int, default=1, choices=range(1, 6))
    ap.add_argument("--env", type=pathlib.Path, help="a .env file with ANTHROPIC_API_KEY")
    a = ap.parse_args(argv)
    exp = expected()
    if a.record:
        if a.env:
            if not a.env.is_file():
                raise SystemExit(f"no such file: {a.env}")
            from dotenv import load_dotenv
            load_dotenv(a.env)
        rec = record(ModelReader(), a.repeat, exp, datetime.date.today().isoformat())
        RECORDING.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    elif not RECORDING.is_file():
        print("No live run recorded yet, so there is no accuracy figure. Run with --record (needs an API key).")
        return
    else:
        rec = json.loads(RECORDING.read_text(encoding="utf-8"))
    print(show(rec, score(rec, exp)))

if __name__ == "__main__":
    main()
