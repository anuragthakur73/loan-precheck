# Week 11 S4: runs inside Pyodide (Node, tests/pyodide/run.mjs) AND inside CPython (tests/pyodide/compare.py), each
# from the demo's own bundle.zip, so both sides run exactly the code the browser gets. Every golden run (54 files,
# 59 dates) through the browser's path - flow.check(), the officer saying "not yet" to every question, recorded 1A
# answers for notes - to the report dict, Markdown and HTML; demo.run() for the 9 examples; and (Week 12) every golden
# file without notes entered through the blank-file form, blank.run(), with "not available yet" to every question.
import datetime, json, pathlib
from precheck import flow as F
from precheck.rules import SnapshotRules
from precheck.report import view, to_markdown, to_html
from eval.recorded import RecordedOneA

def _plain(x):
    return json.loads(json.dumps(x, default=str, sort_keys=True))

def all_runs(golden_dir) -> dict:
    rules, onea, out = SnapshotRules(), RecordedOneA(), {}
    for p in sorted(pathlib.Path(golden_dir).glob("F*.json")):
        g = json.loads(p.read_text(encoding="utf-8"))
        o = onea if g["file"].get("notes") else None
        for e in g["expected"]:
            d = datetime.date.fromisoformat(e["as_on"])
            r = F.check(g["file"], rules, o, None, as_on=d)
            asked = [q["id"] for q in r.get("questions", [])]
            if asked:
                r = F.check(g["file"], rules, o, {q: None for q in asked}, as_on=d)
            rep = r["report"]
            v = view(rep, rules.in_force(rep["product"], d), r["answers"], r["file"], recorded=onea.label())
            out[f"{g['golden_id']}@{e['as_on']}"] = {"asked": asked, "report": _plain(rep), "md": to_markdown(v),
                                                     "html": to_html(v), "expected_status": e.get("status")}
    import demo, blank
    for gid in json.loads(demo.examples()):
        out[f"demo:{gid['id']}"] = json.loads(demo.run(gid["id"]))
    for p in sorted(pathlib.Path(golden_dir).glob("F*.json")):
        f = json.loads(p.read_text(encoding="utf-8"))["file"]
        if not f.get("notes"):
            out[f"blank:{f['file_id']}"] = blank_rounds(blank, f)
    return out

def leaves(x, p=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from leaves(v, f"{p}.{k}" if p else k)
    elif isinstance(x, list) and x and isinstance(x[0], dict):
        for i, v in enumerate(x):
            yield from leaves(v, f"{p}[{i}]")
    else:
        yield p, x

def form_values(f) -> dict:
    """A golden file as the blank form's values ({path: value})."""
    return {k: v for k, v in leaves({k: v for k, v in f.items() if k not in ("file_id", "product", "as_on", "documents")})
            if v is not None and not k.endswith(".role")}

def blank_rounds(blank, f) -> dict:
    """blank.run() as the page drives it: every question left 'not available yet', round after round."""
    co, deferred = len(f["applicants"]) - 1, []
    values, docs = json.dumps(form_values(f)), json.dumps(f.get("documents", []))
    for _ in range(10):
        r = json.loads(blank.run(f["product"], co, values, docs, json.dumps(deferred)))
        if not r["questions"]:
            return r
        deferred += [q["id"] for q in r["questions"]]
    raise RuntimeError(f"{f['file_id']}: questions did not end")
