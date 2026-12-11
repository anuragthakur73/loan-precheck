# run: python -m scripts.build_reports      (Week 8 S4, ADR-004)
# Rewrites the example officer reports in docs/reports/ (Markdown + HTML) from the golden files, offline, with the
# officer saying "not yet" to every question. CI re-runs this and fails if the committed reports differ, so the
# examples always show what the code prints. One example per status, plus a car file.
# Week 9 S5: also index.md + index.html, the page that lists the examples (published to GitHub Pages by
# .github/workflows/pages.yml; the same CI diff keeps it current).
import datetime, html, json, pathlib
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G
from precheck.report import view, to_markdown, to_html, CSS, CLS
from precheck.rules import SnapshotRules
from eval.recorded import RecordedOneA

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "reports"
EXAMPLES = {"F01": "Salaried, everything in order",
            "F04": "Credit score 690: a deviation, with its approver",
            "F12": "Tenure 31 years fails (not deviable), with two deviations; the option: 30 years",
            "F13": "Self-employed, valuation report missing",
            "F08": "Car loan of Rs 11.5 lakh against a limit of Rs 10.8 lakh; the option: Rs 10.8 lakh",
            "F17": "Officer's notes: the buyer will run a clinic from the flat (read by the model)",
            "F19": "Officer's notes: part may be let to a shop, not decided - the officer confirms",
            "F36": "FOIR 70.1% with two existing loans: three options, each re-checked",
            "F39": "Loan against property: LTV 72.7% against 65%; the option: a lower loan"}

def build(rules=None) -> dict[str, str]:
    rules = rules or SnapshotRules()
    onea = RecordedOneA()                             # judgement checks: recorded 1A answers (eval/recorded.py)
    app = G.build(rules, InMemorySaver(), onea)
    files, rows = {}, []
    for gid in EXAMPLES:
        g = json.loads((ROOT / "golden" / f"{gid}.json").read_text(encoding="utf-8"))
        t = G.new_thread(gid)
        st = G.start(app, G.intake(g["file"], onea if g["file"].get("notes") else None), t)
        while (q := G.paused(app, t)):
            st = G.resume(app, t, {x["id"]: None for x in q["questions"]})
        r = st["report"]
        v = view(r, rules.in_force(r["product"], datetime.date.fromisoformat(r["as_on"])), st.get("answers", []),
                 st.get("file") or g["file"], recorded=onea.label())
        files[f"{gid}.md"], files[f"{gid}.html"] = to_markdown(v), to_html(v)
        rows.append((gid, v["product"], v["status_label"], EXAMPLES[gid], v["status"]))
    files["index.md"], files["index.html"] = index_md(rows), index_html(rows)
    return files

INTRO = ("What a branch officer sees before submitting a loan file: what is pending, every policy check with its rule "
         "version and RBI paragraph, the deviations and who approves them, and options re-checked through the same "
         "checks. Demo Bank is fictional and every file is synthetic. Each report is rebuilt from its golden file in CI, "
         "so it shows what the code prints today.")

def index_md(rows) -> str:
    out = ["# loan-precheck: example officer reports", "", INTRO, "",
           "**[Try it in your browser](https://anuragthakur73.github.io/loan-precheck/demo/)**: pick one of these files, "
           "change its figures and re-check it.", "",
           "| Report | Product | Status | The file |", "|---|---|---|---|"]
    out += [f"| [{g}]({g}.md) · [HTML]({g}.html) | {p} | {s} | {c} |" for g, p, s, c, _ in rows]
    out += ["", "Code, tests and results: [github.com/anuragthakur73/loan-precheck]"
            "(https://github.com/anuragthakur73/loan-precheck)", ""]
    return "\n".join(out)

def index_html(rows) -> str:
    e = html.escape
    trs = "".join(f'<tr><td class="nw"><a href="{e(g)}.html">{e(g)}</a></td><td>{e(p)}</td>'
                  f'<td><span class="tag {CLS[k]}">{e(s)}</span></td><td>{e(c)}</td></tr>' for g, p, s, c, k in rows)
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>loan-precheck: example officer reports</title><style>{CSS}"
            ".tag{border:1px solid;border-radius:6px;padding:1px 7px;white-space:nowrap}</style></head><body>"
            f"<h1>loan-precheck: example officer reports</h1><p class=\"sub\">{e(INTRO)}</p>"
            "<p><b><a href=\"demo/\">Try it in your browser</a></b>: pick one of these files, change its figures and "
            "re-check it.</p>"
            f"<table><tr><th>Report</th><th>Product</th><th>Status</th><th>The file</th></tr>{trs}</table>"
            "<footer>Code, tests and results: <a href=\"https://github.com/anuragthakur73/loan-precheck\">"
            "github.com/anuragthakur73/loan-precheck</a></footer></body></html>\n")

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in build().items():
        with open(OUT / name, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    print(f"wrote {len(EXAMPLES) * 2 + 2} files to {OUT.relative_to(ROOT)}")
