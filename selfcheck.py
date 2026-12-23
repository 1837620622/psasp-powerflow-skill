"""Run the bundled example through the public interfaces. No PSASP activation."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
SKILL = Path(__file__).resolve().parent / "skills" / "psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))

from pfkit.common import check, load, new_run, save, seal, verify
from pfkit.service import ASSETS, Service


def run(root, render=False):
    app = Service(root)
    report = new_run(app.root, "selfcheck")
    def opt(key):
        return load(ASSETS / "options" / (key + ".json"))

    archive = {}
    def step(label, name, *args, **kwargs):
        result = app.call(name, *args, **kwargs)
        folder = app.resolve(result["run"])
        check(verify(folder)["ok"], f"{name} 校验失败")
        archive[label] = result["run"]
        if render and name in ("demo", "topology", "margin"):
            stem = {"demo": "flow", "topology": "topology", "margin": "margin"}[name]
            for ext in ("svg", "png", "pdf"):
                check((folder / f"{stem}.{ext}").is_file(),
                      f"{stem}.{ext} 缺失，请检查 Inkscape、Chromium 或本轮 summary.json")
        return result

    base = step("flow", "demo", render=render)
    check(abs(base["summary"]["loss_mw"] - .86106858674) < 1e-7, "环网损耗回归失败")
    check(base["view"]["arrows"] == 8, "方向校验失败")
    completed = base["run"]
    case = completed + "/case.json"
    for kind in ("geo", "singleline"):
        step(kind, "topology", completed, options=opt(kind), render=render)
    step("margin", "margin", case, options=opt("margin"), render=render)
    template = step("template", "template")
    sheet = step("excel", "excel", template["run"] + "/case.xlsx")
    check(sheet["input_hash"] == base["input_hash"], "Excel 往返不一致")
    diff = step("compare", "diff", completed, other=sheet["run"])
    check(diff["changed"] == 0, "结果发生变化")
    audit = step("audit", "audit", completed, other=completed+"/results.xlsx", options=opt("audit"))
    check(audit["status"] == "MATCH", "工作簿导出验证失败")
    for key in ("scenarios", "dispatch", "regulate", "fault3", "sensitivity", "harmonics",
                "per_unit", "smib", "small_signal"):
        item = step(key, key, None if key in ("smib", "small_signal", "per_unit") else case,
                    options=opt(key))
        check(item["rows"], f"{key} 无结果")
        if key in ("dispatch", "regulate"):
            check(item["best"] is not None, f"{key} 缺少可行组合")
    summary = dict(ok=True, source="independent-ac", native_tested=False,
                   render_required=render, runs=archive, summary=base["summary"])
    save(report / "index.json", summary)
    seal(report, "selfcheck", "independent-ac")
    print(json.dumps({"index": (report/"index.json").relative_to(app.root).as_posix(), **summary},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", default="work")
    cli.add_argument("--render", action="store_true", help="require PNG and PDF for all four views")
    opts = cli.parse_args()
    run(opts.root, opts.render)
