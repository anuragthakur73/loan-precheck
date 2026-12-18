# run: python -m scripts.build_demo --pyodide <dir> --wheels <dir> [--out build/demo]      (Week 11 S2)
# Assembles the browser demo: web/ (page + demo.py), a bundle.zip of the code it runs (precheck/, rules_snapshot/,
# eval/recorded.py + recorded_answers.json, the example golden files) and Pyodide with the pinned wheels. Nothing here
# is committed: Pyodide and the wheels are fetched at deploy time (S4) and checked against the pins in
# web/pins.json. The examples are the ones in docs/reports (scripts/build_reports.EXAMPLES).
import argparse, hashlib, json, pathlib, shutil, zipfile
from scripts.build_reports import EXAMPLES

ROOT = pathlib.Path(__file__).resolve().parent.parent
CODE = ["precheck/__init__.py", "precheck/completeness.py", "precheck/engine.py", "precheck/flow.py",
        "precheck/judge.py", "precheck/killswitch.py", "precheck/onea.py", "precheck/options.py", "precheck/report.py", "precheck/rules.py",
        "precheck/schema.py", "eval/__init__.py", "eval/recorded.py", "eval/recorded_answers.json", "web/demo.py", "web/blank.py"]
PYODIDE = ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "pyodide-lock.json", "python_stdlib.zip"]

def examples() -> dict:
    out = {}
    for gid, caption in EXAMPLES.items():
        g = json.loads((ROOT / "golden" / f"{gid}.json").read_text(encoding="utf-8"))
        out[gid] = {"caption": caption, "file": g["file"]}
    return out

def bundle() -> bytes:
    """The code the page runs, as one zip: precheck/ and eval/ as in the repo, demo.py + examples.json at the top."""
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in CODE:
            arc = rel.removeprefix("web/")                            # demo.py, blank.py at the top
            z.writestr(zipfile.ZipInfo(arc, (2026, 1, 1, 0, 0, 0)), (ROOT / rel).read_bytes(), zipfile.ZIP_DEFLATED)
        for p in sorted((ROOT / "rules_snapshot").glob("*.json")):
            z.writestr(zipfile.ZipInfo(f"rules_snapshot/{p.name}", (2026, 1, 1, 0, 0, 0)), p.read_bytes(),
                       zipfile.ZIP_DEFLATED)
        z.writestr(zipfile.ZipInfo("examples.json", (2026, 1, 1, 0, 0, 0)),
                   json.dumps(examples(), indent=1, ensure_ascii=False), zipfile.ZIP_DEFLATED)
    return buf.getvalue()

def sha256(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()

def build(out: pathlib.Path, pyodide: pathlib.Path, wheels: pathlib.Path) -> None:
    pins = json.loads((ROOT / "web" / "pins.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "app.js"):
        shutil.copyfile(ROOT / "web" / name, out / name)
    (out / "bundle.zip").write_bytes(bundle())
    (out / "pyodide").mkdir(exist_ok=True)
    for name in PYODIDE:
        shutil.copyfile(pyodide / name, out / "pyodide" / name)
    (out / "wheels").mkdir(exist_ok=True)
    for name, digest in pins["wheels"].items():
        src = wheels / name
        if sha256(src) != digest:
            raise SystemExit(f"{name}: sha256 does not match web/pins.json")
        shutil.copyfile(src, out / "wheels" / name)
    (out / "wheels.json").write_text(json.dumps(sorted(pins["wheels"])), encoding="utf-8")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pyodide", required=True, type=pathlib.Path, help="folder holding pyodide.js etc. (npm pyodide)")
    ap.add_argument("--wheels", required=True, type=pathlib.Path, help="folder holding the pinned wheels")
    ap.add_argument("--out", default=ROOT / "build" / "demo", type=pathlib.Path)
    a = ap.parse_args()
    build(a.out, a.pyodide, a.wheels)
    print(f"demo built in {a.out}")
