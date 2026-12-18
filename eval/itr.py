# ITR reader accuracy (Week 15 S5, ADR-013), on the 15 synthetic returns with known values (itr/expected.json). Model only.
#
#   python -m eval.itr                                                  scores the recording, offline
#   python -m eval.itr --record --repeat 3 --env ..\bank-policy-qa\.env   reads the returns live (the images go to the provider)
#
# Same rules as eval/slips.py: every reply kept as printed per image SHA-256; wrong and blank counted apart; "if the officer
# accepted everything" runs the readings through the same checks as confirmed returns. No figure until a live run.
import argparse, datetime, json, pathlib, platform, statistics
from precheck import documents as D
from precheck.readers import ITR_VERSION, ItrModelReader, PRICE_IN, PRICE_OUT
from precheck.slip_text import itr_values

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIR, RECORDING = ROOT / "itr", ROOT / "itr" / "recorded_model.json"

def expected() -> dict:
    return json.loads((DIR / "expected.json").read_text(encoding="utf-8"))

def judge(got, want) -> str:
    if got is None:
        return "blank"
    return "right" if got == want else "wrong"

def accepted(st: dict, reads: list[dict], as_on: datetime.date) -> str:
    """One applicant's returns, as if the officer confirmed whatever was read: right | wrong | stopped | typed.
    'right' also when the checks stop it for the reason they should (a set built to be stopped)."""
    docs = []
    for i, (r, v) in enumerate(zip(st["returns"], reads)):
        try:
            c = D.ItrFields.model_validate(v)
        except ValueError:
            return "typed"
        docs.append(D.Document(id=f"D{i + 1}", type="itr", applicant=0, added_at=datetime.datetime(2027, 1, 15),
                               sha256=r["sha256"], media_type="image/png", size=1, confirmed=c))
    out = D.summarise_itr(docs, "home_loan", as_on, {"type": st["type"]})
    if not out.ready:
        return "right" if st["facts"] is None and [p.code for p in out.problems] == st["problems"] else "stopped"
    return "right" if out.facts == st["facts"] else "wrong"

def score(rec: dict, exp: dict) -> dict:
    fields = {f: dict.fromkeys(("right", "wrong", "blank"), 0) for f in D.ITR_FIELDS}
    misses, sets, calls, unread, steady = [], {}, [], 0, 0
    runs = max((len(v) for v in rec["reads"].values()), default=0)
    as_on = datetime.date.fromisoformat(exp["as_on"])
    for st in exp["sets"].values():
        per_run = [[] for _ in range(runs)]
        for r in st["returns"]:
            reads = rec["reads"].get(r["sha256"], [])
            vals = [itr_values(x.get("printed") or {}) for x in reads]
            steady += bool(vals) and all(v == vals[0] for v in vals)
            calls += reads
            for k in range(runs):
                v = vals[k] if k < len(vals) else dict.fromkeys(D.ITR_FIELDS)
                unread += k >= len(reads) or bool(reads[k].get("error"))
                per_run[k].append(v)
                for f in D.ITR_FIELDS:
                    want = r["fields"][f]
                    j = judge(v[f], want)
                    fields[f][j] += 1
                    if j != "right":
                        misses.append(f"{r['image']} run {k + 1} {f}: {j}, read {v[f]!r}, should be {want!r}")
        for k in range(runs):
            res = accepted(st, per_run[k], as_on)
            sets[res] = sets.get(res, 0) + 1
    used = [c for c in calls if c.get("tokens_in") is not None]
    cost = [(c["tokens_in"] * PRICE_IN + c["tokens_out"] * PRICE_OUT) / 1e6 for c in used]
    return {"runs": runs, "values": sum(sum(c.values()) for c in fields.values()), "right": sum(c["right"] for c in fields.values()),
            "fields": fields, "misses": misses, "sets": sets, "unread": unread, "steady": steady,
            "cost_per_doc": sum(cost) / len(cost) if cost else None,
            "ms_median": int(statistics.median(c["ms"] for c in used)) if used else None}

def show(rec: dict, m: dict) -> str:
    out = [f"ITR model reader on 15 synthetic returns, {m['runs']} run(s): {rec['source']}"]
    if rec.get("prompt_version") != ITR_VERSION:
        out.append(f"  STALE: recorded with {rec.get('prompt_version')}, the code now has {ITR_VERSION}; record again")
    out += [f"  values right   {m['right']}/{m['values']} = {100 * m['right'] / max(m['values'], 1):.1f}%",
            f"  {'field':<20}{'right':>7}{'wrong':>7}{'blank':>7}"]
    out += [f"  {f:<20}{c['right']:>7}{c['wrong']:>7}{c['blank']:>7}" for f, c in m["fields"].items()]
    out.append(f"  returns with the same values every run: {m['steady']} of 15; reads that failed: {m['unread']}")
    out.append("  if the officer accepted everything (applicants x runs): " + ", ".join(
        f"{m['sets'].get(k, 0)} {t}" for k, t in (("right", "right"), ("stopped", "stopped by the checks"),
                                                  ("typed", "left a blank to type"), ("wrong", "WRONG FIGURE IN THE FILE"))))
    if m["cost_per_doc"] is not None:
        out.append(f"  cost USD {m['cost_per_doc']:.5f} a return; time {m['ms_median'] / 1000:.1f} s median")
    return "\n".join(out + (["", "  not right:"] + ["    " + x for x in m["misses"]] if m["misses"] else []))

def record(reader, repeat: int, exp: dict, today: str) -> dict:
    reads = {}
    for st in exp["sets"].values():
        for r in st["returns"]:
            data = (DIR / r["image"]).read_bytes()
            for _ in range(repeat):
                x = reader.read(data, "image/png" if r["image"].endswith("png") else "image/jpeg")
                if x.error in ("switched off", "no API key"):
                    raise SystemExit(f"nothing recorded: {x.error}")
                reads.setdefault(r["sha256"], []).append({"image": r["image"], "printed": reader.last, "error": x.error,
                                                          "tokens_in": x.tokens_in, "tokens_out": x.tokens_out, "ms": x.ms})
            print(f"  {r['image']}: " + ", ".join(y["error"] or "read" for y in reads[r["sha256"]]))
    if all(y["error"] for v in reads.values() for y in v):
        raise SystemExit("nothing recorded: every call failed")
    return {"source": f"live: {reader.model}, recorded {today} on {platform.system()}", "model": reader.model,
            "prompt_version": reader.version, "repeat": repeat, "reads": reads}

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="read the 15 synthetic returns live (sends the images to the provider)")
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
        rec = record(ItrModelReader(), a.repeat, exp, datetime.date.today().isoformat())
        RECORDING.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    elif not RECORDING.is_file():
        print("No live run recorded yet, so there is no accuracy figure. Run with --record (needs an API key).")
        return
    else:
        rec = json.loads(RECORDING.read_text(encoding="utf-8"))
    print(show(rec, score(rec, exp)))

if __name__ == "__main__":
    main()
