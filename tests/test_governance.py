# Week 16 S1 (ADR-014): the component inventory is checked like code. RBI MRM guidance (final, 3 Dec 2026) para 20: no model is
# used unless it is in the inventory. Each test below plants one fault in a copy of the inventory or of the code and expects
# precheck.governance to name it; the first test expects the real repo to have none.
import copy, json, shutil
import pytest
from precheck import governance as G

INV = G.load()

def _with(**change):
    inv = copy.deepcopy(INV)
    cid = change.pop("cid")
    c = next(c for c in inv["components"] if c["id"] == cid)
    for k, v in change.items():
        if k.startswith("roles_"):
            c["roles"][k[6:]] = v
        elif v is ...:
            del c[k]
        else:
            c[k] = v
    return inv

def test_the_repo_has_no_inventory_problems():
    assert G.problems() == []

def test_the_page_is_generated_from_the_json():
    assert G.TABLE.read_text(encoding="utf-8") == G.render(), "run: python -m precheck.governance"

def test_every_component_is_on_the_page_once():
    page = G.TABLE.read_text(encoding="utf-8")
    for c in INV["components"]:
        assert page.count(f"(`{c['id']}`)") == 2, c["id"]          # main table + findings heading

def test_models_and_non_models_follow_rbi_illustration_3():
    by = {c["id"]: c["is_model"] for c in INV["components"]}
    assert by["precheck_engine"] is False and by["options_search"] is False          # fixed criteria: not a model
    assert all(by[i] for i in ("model_reader", "itr_reader", "judgement_checks"))     # generative AI: models

# --- planted faults: each must be found -------------------------------------------------------------------------------
FAULTS = [
    ("a field removed", dict(cid="model_reader", tier_basis=...), "missing tier_basis"),
    ("a model without a tier", dict(cid="model_reader", tier=None), "needs a tier"),
    ("a made-up tier", dict(cid="ocr_reader", tier="critical"), "needs a tier"),
    ("a non-model tiered", dict(cid="bureau", tier="low"), "only models are tiered"),
    ("no materiality", dict(cid="options_search", materiality="maybe"), "materiality"),
    ("no owner", dict(cid="itr_reader", roles_owner=None), "no owner"),
    ("validator = developer", dict(cid="model_reader", roles_validator="Anurag"), "validator is the developer"),
    ("missing validator hidden", dict(cid="model_reader", findings=["No approver"]), "no validator"),
    ("missing approver hidden", dict(cid="ocr_reader", findings=["No independent validation"]), "no approver"),
    ("an in-house model with no switch", dict(cid="ocr_reader", switch=None), "needs a kill switch"),
    ("a 1A-backed model with no switch", dict(cid="masking", switch=None), "needs a kill switch"),
    ("two readers sharing a switch", dict(cid="itr_reader", switch="model_reader"), "itr_reader' is in the code but no entry"),
    ("a review more than a year out", dict(cid="bureau", next_review="2028-12-18"), "within a year"),
    ("review before commissioning", dict(cid="bureau", next_review="2026-01-01"), "within a year"),
    ("a bad date", dict(cid="bureau", commissioned="18-12-2026"), "YYYY-MM-DD"),
    ("code that does not exist", dict(cid="bureau", code=["precheck/nowhere.py"]), "not found"),
    ("a link to nothing", dict(cid="masking", downstream=["chatbot"]), "unknown component"),
    ("no fallback", dict(cid="bureau", fallback=""), "no fallback"),
    ("a model with no validation", dict(cid="itr_reader", validation=[]), "no validation result"),
    ("a wrong prompt version", dict(cid="model_reader", version="slip-v0"), "the code runs 'slip-v1'"),
    ("a wrong rules version", dict(cid="ocr_reader", version="ocr-v2"), "the code runs 'ocr-v1'"),
    ("a wrong model", dict(cid="itr_reader", engine="Anthropic Claude Sonnet"), "the code calls claude-haiku-5-5"),
    ("an unknown status", dict(cid="bureau", status="paused"), "status"),
    ("a switch the code never reads", dict(cid="options_search", switch="options"), "not read anywhere"),
    ("a module not listed", dict(cid="judgement_checks", code=["precheck/onea.py"]), "precheck/judge.py uses a 1A answer"),
]

@pytest.mark.parametrize("label,change,expect", FAULTS, ids=[f[0] for f in FAULTS])
def test_planted_fault_is_found(label, change, expect):
    found = G.problems(_with(**change))
    assert any(expect in p for p in found), (label, found)

def test_an_entry_listed_twice_is_found():
    inv = copy.deepcopy(INV)
    inv["components"].append(copy.deepcopy(inv["components"][0]))
    assert any("listed twice" in p for p in G.problems(inv))

def test_a_reader_dropped_from_the_inventory_is_found():
    inv = copy.deepcopy(INV)
    inv["components"] = [c for c in inv["components"] if c["id"] != "itr_reader"]
    assert any("itr_reader: in the code but not in the inventory" in p for p in G.problems(inv))

@pytest.fixture
def repo_copy(tmp_path):
    shutil.copytree(G.ROOT / "precheck", tmp_path / "precheck", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path

def test_new_code_calling_a_model_is_found(repo_copy):
    (repo_copy / "precheck" / "summariser.py").write_text("import anthropic\n", encoding="utf-8")
    assert "precheck/summariser.py uses a model API but is in no inventory entry" in G.code_problems(INV, repo_copy)

def test_new_code_calling_1a_is_found(repo_copy):
    (repo_copy / "precheck" / "notes2.py").write_text("def f(onea, t):\n    return onea.answer(t, 'lap', None)\n",
                                                      encoding="utf-8")
    assert any("notes2.py uses a 1A answer" in p for p in G.code_problems(INV, repo_copy))

def test_a_new_kill_switch_is_found(repo_copy):
    (repo_copy / "precheck" / "x.py").write_text("from precheck import killswitch\nkillswitch.off('summariser')\n",
                                                 encoding="utf-8")
    assert "kill switch 'summariser' is in the code but no entry has it" in G.code_problems(INV, repo_copy)

def test_a_mention_in_a_comment_is_not_a_call(repo_copy):
    (repo_copy / "precheck" / "y.py").write_text("# calls 1A /v1/answer and .mask( later\nX = 1\n", encoding="utf-8")
    assert G.code_problems(INV, repo_copy) == []

def test_the_inventory_carries_no_customer_identity():
    import re
    text = json.dumps(INV)
    assert not re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", text)              # PAN
    assert not re.search(r"\b\d{4}\s?\d{4}\s?\d{4}\b", text)           # Aadhaar-like

# --- Week 16 S4: the RBI mapping page keeps up with the inventory ------------------------------------------------------
MAPPING = (G.ROOT / "docs" / "governance.md").read_text(encoding="utf-8")

def test_the_mapping_names_every_inventory_component():
    for c in INV["components"]:
        assert f"`{c['id']}`" in MAPPING, c["id"]

def test_the_mapping_calls_the_mrm_guidance_final_and_raai_voluntary():
    assert "**Final**, 3 Dec 2026" in MAPPING and "**Voluntary** (para 4)" in MAPPING
    assert "draft guidance" not in MAPPING.lower()

def test_every_status_in_the_mapping_is_one_of_four():
    import re
    rows = [r for r in MAPPING.split("## Control by control")[1].split("## The gaps")[0].splitlines()
            if r.startswith("| ") and not r.startswith("| Control") and not r.startswith("|---")]
    assert len(rows) >= 20
    for r in rows:
        status = r.rstrip(" |").rsplit("|", 1)[1].strip()
        assert re.match(r"^(met|partial|\*\*gap\*\*|not applicable)", status), r

def test_every_gap_in_the_table_is_a_finding_or_listed_below():
    gaps = MAPPING.split("## The gaps, in one place")[1]
    for word in ("independent validation", "bias", "third-party model", "prompt-injection", "incident", "switch", "PMLA"):
        assert word in gaps, word
