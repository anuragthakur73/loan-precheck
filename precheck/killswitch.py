# Kill switches (Week 15 S2, ADR-010; Week 16 S2, ADR-015. RBI model-risk guidance, final 3 Dec 2026, para 56: kill switch;
# RAAI Guidance 2026, paras 101-103, 162-164: suspension and tested fallback to a manual process).
# Every switch read here is in governance/inventory.json (Week 16 S1, ADR-014); tests/test_governance.py checks it.
# KILL_SWITCH stops every component this service runs; KILL_SWITCH_<COMPONENT> stops one: MODEL_READER (salary slips),
# ITR_READER, OCR_READER, BUREAU, JUDGEMENT_CHECKS, MASKING. Each works as an environment variable set to 1, or as a file of
# that name in the repo folder - the file works without a restart. Read before every call.
import os, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

def _on(name: str, folder: pathlib.Path) -> bool:
    return os.environ.get(name) == "1" or (folder / name).exists()

def global_off(folder: pathlib.Path = ROOT) -> bool:
    return _on("KILL_SWITCH", folder)

def own_off(component: str, folder: pathlib.Path = ROOT) -> bool:
    return _on(f"KILL_SWITCH_{component.upper()}", folder)

def off(component: str, folder: pathlib.Path = ROOT) -> bool:
    return global_off(folder) or own_off(component, folder)
