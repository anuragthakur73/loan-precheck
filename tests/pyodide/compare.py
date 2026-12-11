# run: python -m tests.pyodide.compare <pyodide.json>      (Week 11 S4, CI, after tests/pyodide/run.mjs)
# Runs the same golden_check.py under CPython from the same bundle (python -I: no repo on the path) and compares:
# every golden run's report, Markdown and HTML, and the demo's 9 examples, must be identical; every status must
# also equal the golden file's expected status. Exit 1 on any difference.
import io, json, pathlib, shutil, subprocess, sys, tempfile, zipfile
from scripts import build_demo

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent

def cpython_runs() -> dict:
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        zipfile.ZipFile(io.BytesIO(build_demo.bundle())).extractall(d)
        shutil.copytree(ROOT / "golden", d / "golden", ignore=shutil.ignore_patterns("*.py", "__pycache__"))
        shutil.copyfile(ROOT / "tests" / "pyodide" / "golden_check.py", d / "golden_check.py")
        code = ("import sys, os, json; sys.path.insert(0, sys.argv[1]); os.chdir(sys.argv[1]); import golden_check; "
                "print(json.dumps(golden_check.all_runs('golden')))")
        out = subprocess.run([sys.executable, "-I", "-c", code, str(d)], capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

def compare(browser: dict, cpython: dict) -> list[str]:
    bad = []
    if browser.keys() != cpython.keys():
        bad.append(f"different runs: {sorted(browser.keys() ^ cpython.keys())}")
    for k in sorted(browser.keys() & cpython.keys()):
        a, b = browser[k], cpython[k]
        for part in sorted(set(a) | set(b)):
            if a.get(part) != b.get(part):
                bad.append(f"{k}: {part} differs")
        if not k.startswith(("demo:", "blank:")) and a["report"]["status"] != a["expected_status"]:
            bad.append(f"{k}: status {a['report']['status']} != expected {a['expected_status']}")
    return bad

def main(path: str) -> int:
    doc = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    br, cp = doc["runs"], cpython_runs()
    bad = compare(br, cp)
    gold = [k for k in br if not k.startswith(("demo:", "blank:"))]
    blanks = [k for k in br if k.startswith("blank:")]
    checks = sum(len(br[k]["report"]["checks"]) for k in gold)
    print(f"Browser (Pyodide, Python {doc['python']}, pydantic {doc['pydantic']}) vs CPython {sys.version.split()[0]}:")
    print(f"  golden runs {len(gold)}, checks {checks}, demo examples {len(br) - len(gold) - len(blanks)}, "
          f"blank-form files {len(blanks)}; differences {len(bad)}")
    for b in bad[:30]:
        print("  DIFF", b)
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
