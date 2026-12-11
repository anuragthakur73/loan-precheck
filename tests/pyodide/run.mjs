// run: node tests/pyodide/run.mjs <built demo folder> <repo root> <out.json>          (Week 11 S4, CI)
// Loads Pyodide and the wheels FROM THE BUILT SITE (the files Pages will serve), unpacks its bundle.zip, adds the
// golden files and golden_check.py, runs every golden run and the 9 demo examples, and writes the JSON.
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [site, repo, outFile] = process.argv.slice(2).map((p) => path.resolve(p));
const { loadPyodide } = await import(pathToFileURL(path.join(site, "pyodide", "pyodide.mjs")).href);
const t0 = Date.now();
const py = await loadPyodide({ indexURL: path.join(site, "pyodide") + path.sep });
const bytes = (p) => new Uint8Array(fs.readFileSync(p));
const purelib = py.runPython("import sysconfig; sysconfig.get_paths()['purelib']");
for (const w of JSON.parse(fs.readFileSync(path.join(site, "wheels.json"), "utf8")))
  py.unpackArchive(bytes(path.join(site, "wheels", w)), "wheel", { extractDir: purelib });
py.unpackArchive(bytes(path.join(site, "bundle.zip")), "zip", { extractDir: "/app" });
py.FS.mkdirTree("/app/golden");
for (const f of fs.readdirSync(path.join(repo, "golden")).filter((f) => /^F.*\.json$/.test(f)))
  py.FS.writeFile(`/app/golden/${f}`, bytes(path.join(repo, "golden", f)));
py.FS.writeFile("/app/golden_check.py", bytes(path.join(repo, "tests", "pyodide", "golden_check.py")));
const ready = Date.now() - t0;
const out = py.runPython(`
import sys, os, json, platform, pydantic
sys.path.insert(0, "/app"); os.chdir("/app")
import golden_check
json.dumps({"python": platform.python_version(), "pydantic": pydantic.VERSION, "runs": golden_check.all_runs("golden")})`);
fs.writeFileSync(outFile, out);
const n = Object.keys(JSON.parse(out).runs).length;
console.log(`pyodide ${py.version}: ready in ${ready} ms, ${n} runs in ${Date.now() - t0 - ready} ms -> ${outFile}`);
