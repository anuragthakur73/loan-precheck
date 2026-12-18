# Week 9 S5: the README is what a stranger reads first, so its numbers and links are tested like code.
# Every relative link in the READMEs resolves; the README's eval and banker figures are the ones the code produces
# today; the example-report index lists every example and nothing else.
import pathlib, re
import pytest
from eval import run_eval as E, banker as B, recorded
from precheck.rules import SnapshotRules
from scripts import build_reports

ROOT = pathlib.Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
DOCS = ["README.md", "golden/README.md", "banker/README.md", "docs/reports/index.md", "docs/case-study.md", "docs/governance/inventory.md", "docs/governance.md"]

@pytest.mark.parametrize("doc", DOCS)
def test_relative_links_resolve(doc):
    path = ROOT / doc
    text = path.read_text(encoding="utf-8")
    links = [u for u in re.findall(r"\]\(([^)\s]+)\)", text) if not re.match(r"[a-z]+:", u) and not u.startswith("#")]
    missing = [u for u in links if not (path.parent / u.split("#")[0]).exists()]
    assert not missing, (doc, missing)

def test_readme_golden_figures_are_the_evals():
    rules = SnapshotRules()
    m = E.score(E.run_all(rules, recorded.RecordedOneA()), rules)
    rv, n = E.reviewed()
    for figure in (f"| Missed pending items (incl. \"officer to confirm\") | {m['missed_pending']} of {m['pending_expected']} |",
                   f"| Wrongly passed files | {m['wrongly_passed']} of {m['runs']} |",
                   f"| Check accuracy | {m['checks_right']} / {m['checks_expected']} |",
                   f"| Status accuracy | {m['status_right']} / {m['runs']} |",
                   f"| Results citing the rule version | {m['results_cited']} / {m['results']} |",
                   f"| Options that fail when re-checked | {m['options_failing']} of {m['options_shown']} |",
                   f"reviewed one by one by a banker ({rv} of {n})",
                   f"{n} files and {m['runs']} expected results"):
        assert figure in README, figure

def test_readme_banker_figures_are_the_banker_scores():
    s = B.score(B.run_all(SnapshotRules(), recorded.RecordedOneA(B.RECORDING)))
    for figure in (f"{s['files']} files written by a banker",
                   f"| Status agrees | {s['status_ok']} of {s['files']} |",
                   f"| Missing items found | {s['missing_found']} of {s['missing_expected']} |",
                   f"| Passed where the banker did not | {len(s['passed_where_banker_did_not'])} |",
                   f"| Stricter than the banker | {len(s['stricter'])} |"):
        assert figure in README, figure

def test_report_index_lists_every_example_and_only_those():
    files = build_reports.build()
    for name in ("index.md", "index.html"):
        listed = set(re.findall(r"(F\d+b?)\.html", files[name]))
        assert listed == set(build_reports.EXAMPLES), (name, listed)
    on_disk = {p.name for p in (ROOT / "docs" / "reports").iterdir()}
    assert on_disk == set(files), on_disk ^ set(files)      # nothing stale is published

def test_readme_first_screen_figures_are_the_evals():
    """Week 10: the three numbers under the GIF are what a recruiter reads first, so they are the eval's own."""
    rules = SnapshotRules()
    m = E.score(E.run_all(rules, recorded.RecordedOneA()), rules)
    _, n = E.reviewed()
    first = README.split("## 1.")[0]
    assert f"**{m['checks_right']} / {m['checks_expected']}** rule checks right on {n} hand-checked files" in first
    assert f"**{m['wrongly_passed']} of {m['runs']}** files wrongly passed" in first
    assert "docs/demo/loan-precheck-demo.gif" in first and "docs/demo/loan-precheck-demo.mp4" in first

def test_readme_section_links_resolve():
    heads = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^#+ (.+)$", README, re.M)}
    for a in re.findall(r"\]\(#([^)]+)\)", README):
        assert a in heads, a

@pytest.mark.parametrize("doc", DOCS)
def test_tables_are_not_split_by_blank_lines(doc):
    """10 Dec: three blank lines inside README's 'What is where' table turned its last five rows into one paragraph."""
    text = (ROOT / doc).read_text(encoding="utf-8")
    assert not re.search(r"^\|.*\|\n(?:[ \t]*\n)+\|", text, re.M), doc


# Week 12 S4: the case study is public and cited in interviews, so its figures are the eval's own, like the README's.
CASE = (ROOT / "docs" / "case-study.md").read_text(encoding="utf-8")

def test_case_study_is_linked_from_the_readme_first_screen():
    assert "](docs/case-study.md)" in README.split("## 1.")[0]

def test_case_study_golden_figures_are_the_evals():
    rules = SnapshotRules()
    m = E.score(E.run_all(rules, recorded.RecordedOneA()), rules)
    rv, n = E.reviewed()
    assert rv == n                                    # the case study says every golden file was reviewed
    for figure in (f"{n} loan files, {m['runs']} checks by date, {m['checks_right']} / {m['checks_expected']} rule checks agree",
                   f"{m['wrongly_passed']} of {m['runs']} (a gate on every push)",
                   f"**Golden files** ({n} files, {m['runs']} checks by date)",
                   f"signed off by the banker ({rv} of {n})",
                   f"{m['status_right']} of {m['runs']} statuses, {m['checks_right']} of {m['checks_expected']} rule checks; "
                   f"{m['missed_pending']} of {m['pending_expected']} pending items missed; "
                   f"{m['wrongly_passed']} of {m['runs']} files wrongly passed; "
                   f"{m['options_failing']} of {m['options_shown']} options failing their re-check"):
        assert figure in CASE, figure

def test_case_study_banker_figures_are_the_banker_scores():
    s = B.score(B.run_all(SnapshotRules(), recorded.RecordedOneA(B.RECORDING)))
    figure = (f"Status agrees on {s['status_ok']} of {s['files']}; {s['missing_found']} of {s['missing_expected']} "
              f"missing items found; {len(s['passed_where_banker_did_not'])} files passed where the banker did not; "
              f"{len(s['stricter'])} stricter")
    assert figure in CASE, figure
    assert f"**Banker set** ({s['files']} files, B01–B{s['files']:02d})" in CASE

def test_case_study_section_links_resolve():
    heads = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^#+ (.+)$", CASE, re.M)}
    for a in re.findall(r"\]\(#([^)]+)\)", CASE):
        assert a in heads, a
    assert "../README.md#3-how-it-decides" in CASE and "## 3. How it decides" in README
