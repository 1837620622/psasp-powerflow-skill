"""Run a real OpenLoadFlow benchmark and export the software's native SVG."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "psasp-powerflow" / "scripts"))
from pfkit.powsybl import run
from pfkit.common import check, seal

if __name__ == "__main__":
    dest = Path("out/powsybl")
    dest.mkdir(exist_ok=False, parents=True)
    result = run(None, dest, {})
    check(result["buses"] == 14 and result["converged"], "IEEE14 did not solve")
    seal(dest, "ieee14", result["source"])
    print(json.dumps(result, ensure_ascii=False, indent=2))
