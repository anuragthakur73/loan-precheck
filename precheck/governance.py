# Component inventory (Week 16 S1, ADR-014). RBI Guidance on Regulatory Principles for Model Risk Management, 2026 (final,
# 3 Dec 2026): no model may be used unless it is in the inventory (para 20), with at least the fields of para 21; tiers are
# reviewed at least once a year (para 17); the validator is independent of the developer (para 7(8)).
# problems() checks the inventory against those rules AND against the code: a module that calls a model, a reader version or a
# kill switch the inventory does not list is a problem. tests/test_governance.py fails on any problem.
# python -m precheck.governance writes docs/governance/inventory.md from governance/inventory.json.
import datetime, json, pathlib, re

ROOT = pathlib.Path(__file__).resolve().parent.parent
INVENTORY = ROOT / "governance" / "inventory.json"
TABLE = ROOT / "docs" / "governance" / "inventory.md"

REQUIRED = ("id", "name", "status", "is_model", "model_basis", "kind", "source", "engine", "version", "code", "purpose",
            "not_for", "autonomy", "tier", "tier_basis", "roles", "switch", "switch_note", "fallback", "personal_data_out",
            "upstream", "downstream", "commissioned", "next_review", "validation", "findings")
ROLES = ("owner", "developer", "validator", "approver")
TIERS = ("high", "medium", "low")
STATUS = ("active", "off by default", "decommissioned")
OUTSIDE = "other service (1A)"           # its models are in 1A's own inventory; this one records the dependency

# What in a module's source means it uses a model (or 1A's). A module with any of these must be in some entry's "code".
# Calls, not mentions: comments are removed before matching (a report heading naming 1A is not a call).
USES = {"model API": re.compile(r"\bimport anthropic\b|\.messages\.create\("),
        "OCR engine": re.compile(r"subprocess\.run\(\s*\[\s*command\(\)|shutil\.which\(\s*[\"']tesseract"),
        "1A answer": re.compile(r"\.answer\("),
        "1A mask": re.compile(r"\.mask\(")}
SWITCH = re.compile(r"killswitch\.off\(\s*[\"']([a-z_]+)[\"']")

def load(path: pathlib.Path = INVENTORY) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))

def _date(s):
    return datetime.date.fromisoformat(s)

def entry_problems(c: dict, ids: set[str], root: pathlib.Path = ROOT) -> list[str]:
    """What is wrong with one entry on its own (paras 7, 17, 21)."""
    cid = c.get("id", "?")
    out = [f"{cid}: missing {k}" for k in REQUIRED if k not in c]
    if out:
        return out
    if c["status"] not in STATUS:
        out.append(f"{cid}: status {c['status']!r}")
    if set(c["roles"]) != set(ROLES):
        out.append(f"{cid}: roles must be exactly {ROLES}")
    elif not c["roles"]["owner"]:
        out.append(f"{cid}: no owner")
    finds = " ".join(c["findings"]).lower()
    if c["is_model"]:
        if c["tier"] not in TIERS:
            out.append(f"{cid}: a model needs a tier ({'/'.join(TIERS)})")
        v, d = c["roles"]["validator"], c["roles"]["developer"]
        if not v and "independent validation" not in finds:
            out.append(f"{cid}: no validator and no finding saying so")
        if v and d and v.split()[0] == d.split()[0]:
            out.append(f"{cid}: the validator is the developer (para 7(8))")
        if not c["roles"]["approver"] and "approv" not in finds:
            out.append(f"{cid}: no approver and no finding saying so")
        if c["switch"] is None and c["source"] != OUTSIDE:
            out.append(f"{cid}: a model in this service needs a kill switch")
        if c["switch"] is None and "switch" not in finds:
            out.append(f"{cid}: no switch of its own and no finding saying so")
        if not c["validation"]:
            out.append(f"{cid}: a model with no validation result")
    else:
        if c["tier"] is not None:
            out.append(f"{cid}: only models are tiered; give materiality")
        if c.get("materiality") not in ("material", "not material"):
            out.append(f"{cid}: materiality must be 'material' or 'not material'")
    try:
        start, nxt = _date(c["commissioned"]), _date(c["next_review"])
        if not start < nxt <= start + datetime.timedelta(days=366):
            out.append(f"{cid}: next review must fall within a year of commissioning (para 17)")
    except (TypeError, ValueError):
        out.append(f"{cid}: dates must be YYYY-MM-DD")
    for f in c["code"]:
        if not (root / f).is_file():
            out.append(f"{cid}: code {f} not found")
    for other in c["upstream"] + c["downstream"]:
        if other not in ids:
            out.append(f"{cid}: links to unknown component {other}")
    if not c["fallback"]:
        out.append(f"{cid}: no fallback")
    return out

def code_problems(inv: dict, root: pathlib.Path = ROOT) -> list[str]:
    """What the code does that the inventory does not record (para 20)."""
    comps = inv["components"]
    listed = {f for c in comps for f in c["code"]}
    switches = {c["switch"] for c in comps if c["switch"]}
    out = []
    used_switches = set()
    for py in sorted((root / "precheck").glob("*.py")):
        rel = py.relative_to(root).as_posix()
        src = re.sub(r"(?m)#.*$", "", py.read_text(encoding="utf-8"))   # crude: also cuts '#' inside strings, never adds a call
        if rel == "precheck/governance.py":
            continue
        for what, pat in USES.items():
            if pat.search(src) and rel not in listed:
                out.append(f"{rel} uses a {what} but is in no inventory entry")
        used_switches |= set(SWITCH.findall(src))
    out += [f"kill switch {s!r} is in the code but no entry has it" for s in sorted(used_switches - switches)]
    out += [f"entry switch {s!r} is not read anywhere in the code" for s in sorted(switches - used_switches)]
    return out

def version_problems(inv: dict) -> list[str]:
    """The reader versions the code runs are the ones the inventory records (a new prompt or rule set is a new entry version)."""
    from precheck import readers as R, slip_ocr as O
    want = {"model_reader": (R.ModelReader.version, R.MODEL), "itr_reader": (R.ItrModelReader.version, R.MODEL),
            "ocr_reader": (O.RULES_VERSION, None)}
    by = {c["id"]: c for c in inv["components"]}
    out = []
    for cid, (version, model) in want.items():
        c = by.get(cid)
        if c is None:
            out.append(f"{cid}: in the code but not in the inventory")
            continue
        if c["version"] != version:
            out.append(f"{cid}: inventory says {c['version']!r}, the code runs {version!r}")
        if model and model not in c["engine"]:
            out.append(f"{cid}: the code calls {model}, the inventory names {c['engine']!r}")
    return out

def problems(inv: dict | None = None, root: pathlib.Path = ROOT) -> list[str]:
    inv = load() if inv is None else inv
    comps = inv["components"]
    ids = [c.get("id") for c in comps]
    out = [f"{i}: listed twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for c in comps:
        out += entry_problems(c, set(ids), root)
    return out + code_problems(inv, root) + version_problems(inv)

def _cell(x) -> str:
    return str(x if x not in (None, "", []) else "—").replace("|", "/").replace("\n", " ")

def render(inv: dict | None = None) -> str:
    inv = load() if inv is None else inv
    comps = inv["components"]
    lines = ["# Component inventory", "",
             f"Generated from [`governance/inventory.json`](../../governance/inventory.json) by `python -m precheck.governance` "
             f"(as of {inv['as_of']}). Do not edit by hand: `tests/test_governance.py` fails if this page and the JSON differ.",
             "", inv["about"], "",
             "| Component | Model? | Tier / materiality | Source | Version | Autonomy | Kill switch | Fallback | Personal data out |",
             "|---|---|---|---|---|---|---|---|---|"]
    for c in comps:
        lines.append("| " + " | ".join(_cell(x) for x in (
            f"**{c['name']}** (`{c['id']}`)", "yes" if c["is_model"] else "no",
            c["tier"] or c.get("materiality"), c["source"], c["version"], c["autonomy"],
            f"`{c['switch']}`" if c["switch"] else c["switch_note"], c["fallback"], c["personal_data_out"])) + " |")
    lines += ["", "## Roles, dates and links (para 21)", "",
              "| Component | Owner | Developer | Validator | Approver | Commissioned | Next review | Upstream | Downstream |",
              "|---|---|---|---|---|---|---|---|---|"]
    for c in comps:
        r = c["roles"]
        lines.append("| " + " | ".join(_cell(x) for x in (
            c["id"], r["owner"], r["developer"], r["validator"], r["approver"], c["commissioned"], c["next_review"],
            ", ".join(c["upstream"]), ", ".join(c["downstream"]))) + " |")
    lines += ["", "## Validation and findings", ""]
    for c in comps:
        lines += [f"### {c['name']} (`{c['id']}`)", "",
                  f"Why {'a model' if c['is_model'] else 'not a model'}: {c['model_basis']}.", "",
                  f"Purpose: {c['purpose']}. Not for: {c['not_for']}.", ""]
        lines += [f"- Validation: {v['what']}: {v['result']} ({v['ref']})" for v in c["validation"]]
        lines += [f"- Finding: {f}" for f in c["findings"]] or ["- Findings: none"]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"

if __name__ == "__main__":
    import sys
    bad = problems()
    if bad:
        sys.exit("inventory problems:\n  " + "\n  ".join(bad))
    TABLE.parent.mkdir(parents=True, exist_ok=True)
    TABLE.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {TABLE.relative_to(ROOT)}")
