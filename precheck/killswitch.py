# Kill switches (Week 15 S2, ADR-010; the same idea as 1A's, RBI draft model-risk guidance: ability to stop the model).
# KILL_SWITCH stops every model this service calls itself; KILL_SWITCH_MODEL_READER stops only the slip reader. Each works
# as an environment variable set to 1, or as a file of that name in the repo folder - the file works without a restart.
import os, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

def off(component: str, folder: pathlib.Path = ROOT) -> bool:
    return any(os.environ.get(n) == "1" or (folder / n).exists() for n in ("KILL_SWITCH", f"KILL_SWITCH_{component.upper()}"))
