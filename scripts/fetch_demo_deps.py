# run: python -m scripts.fetch_demo_deps [--out build/wheels]      (Week 11 S4; CI and Pages, never inside the tests)
# Downloads the 5 pinned wheels the browser demo installs (web/pins.json: PyPI URL + SHA-256) and refuses any file
# whose hash differs. Pyodide itself comes from npm: `npm ci --prefix web` (web/package-lock.json, exact version).
import argparse, hashlib, json, pathlib, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent

def fetch(out: pathlib.Path) -> None:
    pins = json.loads((ROOT / "web" / "pins.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    for name, digest in pins["wheels"].items():
        dst = out / name
        if not (dst.is_file() and hashlib.sha256(dst.read_bytes()).hexdigest() == digest):
            with urllib.request.urlopen(pins["urls"][name], timeout=60) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise SystemExit(f"{name}: downloaded file does not match the SHA-256 in web/pins.json")
            dst.write_bytes(data)
        print(f"ok  {name}")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=ROOT / "build" / "wheels", type=pathlib.Path)
    fetch(ap.parse_args().out)
