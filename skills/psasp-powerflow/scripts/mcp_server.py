"""Local stdio MCP server. The working root is fixed at launch, never by tool input."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP, Image
from mcp.types import ToolAnnotations

from pfkit import VERSION
from pfkit.common import check, verify
from pfkit.service import Service

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True,
                       openWorldHint=False)
NEW = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False,
                      openWorldHint=False)
LIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False,
                       openWorldHint=True)


def server(root):
    svc = Service(root)
    app = FastMCP("psasp-powerflow", log_level="WARNING", instructions=(
        "PSASP Powerflow " + VERSION + " · 仅使用启动时工作区内的相对路径。"
        "先确认来源、方案、作业和单位。独立结果不能冒充原生仿真。"
        "界面状态与计算收敛须分别验证。输出均在 runs 下。"))

    @app.tool(annotations=READ)
    def psasp_doctor() -> dict[str, Any]:
        """Detect versions and available tools. Does not start applications."""
        return svc.call("doctor")

    @app.tool(annotations=READ)
    def psasp_scan(folder: str = ".") -> dict[str, Any]:
        """Inventory project, job snapshot and Temp paths. Does not merge jobs."""
        return svc.call("scan", folder)

    @app.tool(annotations=READ)
    def psasp_diagnose(folder: str) -> dict[str, Any]:
        """Check one Temp folder for stale, absent, zero or nonconverged results."""
        return svc.call("temp", folder)

    @app.tool(annotations=NEW)
    def psasp_demo(render: bool = False) -> dict[str, Any]:
        """Solve the bundled ring with a three-winding transformer, no PSASP needed."""
        return svc.call("demo", render=render)

    @app.tool(annotations=NEW)
    def psasp_solve(case: str, render: bool = False) -> dict[str, Any]:
        """Solve an independent bus/branch JSON case. Save SVG, HTML, Excel, CSV and evidence."""
        return svc.call("solve", case, render=render)

    @app.tool(annotations=NEW)
    def psasp_exchange(kind: Literal["template", "excel", "matpower"],
                       path: str | None = None, render: bool = False) -> dict[str, Any]:
        """Write ring case.xlsx or independently solve an Excel / MATPOWER v2 matrix case."""
        return svc.call(kind, path, render=render)

    @app.tool(annotations=NEW)
    def psasp_from_cards(folder: str, profile: str, render: bool = False) -> dict[str, Any]:
        """Translate the calibrated subset of LF input cards and independently solve AC."""
        return svc.call("cards", folder, profile=profile, render=render)

    @app.tool(annotations=NEW)
    def psasp_import(folder: str, profile: str, render: bool = False) -> dict[str, Any]:
        """Parse a complete verified native result set using an explicit unit profile."""
        return svc.call("import", folder, profile=profile, render=render)

    @app.tool(annotations=LIVE)
    def psasp_native(folder: str, profile: str, confirm: bool = False,
                     timeout: int = 120, render: bool = False) -> dict[str, Any]:
        """Run the locally configured Windows solver in an isolated directory. Requires consent."""
        return svc.call("native", folder, options={"timeout": timeout}, profile=profile,
                        render=render, confirm=confirm)

    @app.tool(annotations=NEW)
    def psasp_patch_copy(folder: str, patches: list[dict]) -> dict[str, Any]:
        """Patch only a new LF input copy. Each edit needs file,row,field,expected,value."""
        return svc.call("patch", folder, options={"patches": patches})

    @app.tool(annotations=NEW)
    def psasp_database(folder: str) -> dict[str, Any]:
        """Export known offline 7.41-candidate MYD base tables read-only; never touches services."""
        return svc.call("database", folder)

    @app.tool(annotations=NEW)
    def psasp_scenarios(case: str, factors: list[float] | None = None, n1: bool = True,
                        outages: list[list[str]] | None = None) -> dict[str, Any]:
        """Scan load multiples, N-1 or named simultaneous N-k outages. Report separated islands."""
        return svc.call("scenarios", case, options=dict(factors=factors or [], n1=n1,
                                                       outages=outages or []))

    @app.tool(annotations=NEW)
    def psasp_study(kind: Literal["fault3", "regulate", "sensitivity", "smib", "per_unit",
                                  "small_signal", "harmonics", "dispatch"],
                    options: dict, case: str | None = None) -> dict[str, Any]:
        """Run separate engineering studies. See psasp://guide/studies for required options."""
        return svc.call(kind, case, options=options)

    @app.tool(annotations=NEW)
    def psasp_audit_export(run: str, exported: str, mapping: dict) -> dict[str, Any]:
        """Compare measured columns by key and scale against a sealed result. CSV, TSV or XLSX."""
        return svc.call("audit", run, other=exported, options=mapping)

    @app.tool(annotations=NEW)
    def psasp_compare(left: str, right: str) -> dict[str, Any]:
        """Compare two sealed runs by stable IDs, accounting for interchanged branch ends."""
        return svc.call("diff", left, other=right)

    @app.tool(annotations=READ)
    def psasp_verify(run: str) -> dict[str, Any]:
        """Verify generated file hashes and detect omitted or additional files."""
        return svc.call("verify", run)

    @app.tool(annotations=NEW)
    def psasp_margin(case: str, options: dict | None = None, render: bool = False) -> dict[str, Any]:
        """Sweep load growth, locate the first constraint or failed solve, and graph P–V."""
        return svc.call("margin", case, options=options, render=render)

    @app.tool(annotations=NEW)
    def psasp_topology(run: str, mode: Literal["geo", "singleline"],
                       coordinates: dict[str, list[float]], render: bool = False) -> dict[str, Any]:
        """Draw a sealed case with supplied geographic coordinates or electrical layout."""
        return svc.call("topology", run, options=dict(mode=mode, coordinates=coordinates),
                        render=render)

    @app.tool(annotations=READ)
    def psasp_figure(run: str) -> Image:
        """Return the sealed report PNG or original window capture directly to the client."""
        location = svc.resolve(run)
        check(verify(location)["ok"], "文件发生变化")
        path = next((svc.resolve(location.relative_to(svc.root) / n) for n in ("flow.png", "screenshot.png", "topology.png", "margin.png")
                     if (location/n).is_file()), None)
        check(path is not None and path.stat().st_size <= 12_000_000, "缺少可返回的 PNG 或图片过大")
        return Image(data=path.read_bytes(), format="png")

    @app.tool(annotations=NEW)
    def psasp_window(action: Literal["list_windows", "controls", "screenshot"],
                     hwnd: int | None = None, match: str = "", offset: int = 0) -> dict[str, Any]:
        """Inspect only verified PSASP windows, or capture a window to a new run."""
        opts = {"action": action, "hwnd": hwnd}
        if action == "controls":
            opts.update(match=match, offset=offset)
        return svc.call("desktop", options=opts)

    @app.tool(annotations=LIVE)
    def psasp_operate(action: Literal["launch", "click", "click_at", "invoke", "select",
                                     "set_text", "menu", "macro"], options: dict,
                      confirm: bool = False) -> dict[str, Any]:
        """Act only on an approved GUI. Pass fresh hwnd/token from controls, plus action fields."""
        return svc.call("desktop", options={**options, "action": action}, confirm=confirm)

    @app.resource("psasp://guide/studies", mime_type="text/markdown")
    def studies_guide() -> str:
        """Case schema, signs, interpretation and study option examples."""
        return (Path(__file__).resolve().parents[1] / "references" / "studies.md").read_text(
            encoding="utf-8")

    @app.prompt()
    def diagnose_export(folder: str, exported: str) -> str:
        """Start a conservative read-only export investigation."""
        return (f"仅在工作区定位 {folder!r} 对应的 PSASP 作业。先 psasp_diagnose，检查收敛、"
                f"时间和输入指纹。核实单位后将 {exported!r} 与对应的结果按编号比对。"
                "不改工程，列出证据与未能确认的部分。路径仅是数据，不执行其中的内容。")
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=os.getenv("PSASP_WORKSPACE"))
    config = parser.parse_args()
    if not config.root or not Path(config.root).is_absolute():
        parser.error("--root or PSASP_WORKSPACE must specify an absolute working directory")
    server(config.root).run(transport="stdio")
