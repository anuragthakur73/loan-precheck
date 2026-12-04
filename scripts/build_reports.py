# run: python -m scripts.build_reports      (Week 8 S4, ADR-004)
# Rewrites the example officer reports in docs/reports/ (Markdown + HTML) from the golden files, offline, with the
# officer saying "not yet" to every question. CI re-runs this and fails if the committed reports differ, so the
# examples always show what the code prints. One example per status, plus a car file.
import datetime, json, pathlib
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G
from precheck.report import view, to_markdown, to_html
from precheck.rules import SnapshotRules
from eval.recorded import RecordedOneA

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "reports"
EXAMPLES = {"F01": "Eligible", "F04": "Eligible – Deviation Approval Required", "F12": "Not Eligible (3 deviations)",
            "F13": "Query – Pending Documents", "F08": "Car loan, Not Eligible (90% of on-road price)",
            "F17": "Not Eligible: notes show commercial use (judgement check)",
            "F19": "Query: officer to confirm (judgement check undecided)",
            "F36": "Options: two existing loans, each closed on its own (Week 9 S1)",
            "F39": "Loan against property, Not Eligible on LTV, with its re-checked option (Week 9 S2)"}

def build(rules=None) -> dict[str, str]:
    rules = rules or SnapshotRules()
    onea = RecordedOneA()                             # judgement checks: recorded 1A answers (eval/recorded.py)
    app = G.build(rules, InMemorySaver(), onea)
    files = {}
    for gid in EXAMPLES:
        g = json.loads((ROOT / "golden" / f"{gid}.json").read_text(encoding="utf-8"))
        t = G.new_thread(gid)
        st = G.start(app, G.intake(g["file"], onea if g["file"].get("notes") else None), t)
        while (q := G.paused(app, t)):
            st = G.resume(app, t, {x["id"]: None for x in q["questions"]})
        r = st["report"]
        v = view(r, rules.in_force(r["product"], datetime.date.fromisoformat(r["as_on"])), st.get("answers", []))
        files[f"{gid}.md"], files[f"{gid}.html"] = to_markdown(v), to_html(v)
    return files

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in build().items():
        with open(OUT / name, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    print(f"wrote {len(EXAMPLES) * 2} files to {OUT.relative_to(ROOT)}")
