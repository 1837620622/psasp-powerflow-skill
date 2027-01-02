"""Preserve PSASP evidence, inspect electrical data and run validated native cases."""
from __future__ import annotations

from collections import Counter
from decimal import Decimal
import os
from pathlib import Path

from . import native
from .common import check, digest, number, save, table


def snapshot(folder, dest):
    data, files = native._snapshot(folder)
    check(data, "没有可保全的 LF 输入、结果或日志")
    copy = dest / "Temp"
    copy.mkdir()
    for key, body in data.items():
        path = copy / key
        path.write_bytes(body)
        ts = files[key]["mtime_ns"]
        os.utime(path, ns=(ts, ts))
        check(digest(path) == files[key]["sha256"], "保存时内容发生变化")
    check(native._snapshot(folder)[1] == files, "归档时作业发生变化，请在写盘完成后重试")
    return dict(source="psasp-snapshot", files=files, input_hash=native._input_hash(files),
                snapshot="Temp", count=len(files), includes_proprietary_data=True)


def diagnose(folder, max_age_hours=168, allow_dc=False):
    state = native.inspect_temp(folder, max_age_hours=max_age_hours, allow_dc=allow_dc)
    issues = []
    def issue(code, detail, action, severity="error"):
        issues.append(dict(code=code, severity=severity, detail=detail, next_step=action))
    for message in state.get("issues", []):
        category, action = "FORMAT", "核对当前版本、文件前缀及作业身份"
        if any(s in message for s in ("过", "早于", "日期", "时钟")):
            category, action = "AGE", "保留原目录时间戳，从同一作业重新取整套结果"
        if any(s in message for s in ("不收敛", "未收敛", "失配", "成功标志")):
            category, action = "SOLVER", "对照 LF.CAL、末次失配及界面收敛信息，不继续引用旧结果"
        if any(s in message for s in ("缺少", "缺失", "空白")):
            category, action = "INCOMPLETE", "检查是否导出到另一作业或 Temp 尚未写完"
        if "功率全部为零" in message:
            category, action = "ALL_ZERO", "核对空载工况、选中作业及重新计算时间"
        issue(category, message, action)
    components, isolated, zero = [], [], []
    if state.get("ready_to_run"):
        data, files = native._snapshot(folder)
        case = state["case"]
        check(state["files"] == files, "诊断期间输入或结果已改变")
        nodes, elements = native._topology(data, case)
        graph = {n: set() for n in nodes}
        for k, entries in elements.items():
            for (i, j, circuit), (flag, row) in entries.items():
                if not flag or i == j:
                    continue
                graph[i].add(j)
                graph[j].add(i)
                if len(row) > 5:
                    try:
                        if all(number(x) == 0 for x in row[4:6]):
                            zero.append([k, i, j, circuit])
                    except ValueError:
                        issue("FORMAT", f"LF.L{k} 支路 ({i}, {j}, {circuit}) 阻抗列不是有效数值",
                              "核对原始参数卡 R/X 列格式，勿留空或混入非数值字符")
        left = set(graph)
        while left:
            seed = left.pop()
            todo, found = [seed], [seed]
            while todo:
                for neighbor in graph[todo.pop()]:
                    if neighbor in left:
                        left.remove(neighbor)
                        found.append(neighbor)
                        todo.append(neighbor)
            components.append(sorted(found))
        isolated = [group[0] for group in components if len(group) == 1]
        if len(components) > 1:
            issue("ISLAND", f"有 {len(components)} 个交流连通分区，孤立节点 {isolated[:12]}",
                  "逐分区检查开断状态及平衡电源，排除合法的停用分区", "warning")
        if zero:
            issue("ZERO_Z", str(zero[:10]), "核对零阻抗母联或星形臂，勿自动代入小数", "warning")
        repeated = [name for name, n in Counter(v[0] for v in nodes.values()).items() if n > 1]
        if repeated:
            issue("NAME_COLLISION", str(repeated[:10]), "报表按唯一编号核对", "warning")
    for note in state.get("warnings", []):
        if state.get("stale") and "归档时效" in note:
            issue("AGE", note, "保留原目录时间戳，核对历史作业日期", "warning")
        else:
            issue("UNCONFIRMED", note, "请与界面核对", "warning")
    return dict(source="psasp-diagnostics", ok=not any(i["severity"] == "error" for i in issues),
                issues=issues, components=components, isolated=isolated, zero_impedance=zero,
                input_hash=state.get("input_hash"), case=state.get("case"),
                recurring_buses=state.get("recurring_buses", {}), trace=state.get("trace", []),
                max_age_hours=state.get("max_age_hours"), stale=state.get("stale"),
                verified_simulation=False)


def write_result(dest: Path, result: dict):
    from .audit import workbook
    check(result["source"] in ("psasp-native", "psasp-import") and result["converged"] is True,
          "只收录通过结构和收敛检查的 PSASP 结果")
    save(dest / "result.json", result)
    for key in ("buses", "branches", "shunts", "trace"):
        table(dest / (key + ".csv"), result.get(key, []))
    if result.get("dc_lines"):
        table(dest / "dc_lines.csv", result["dc_lines"])
    workbook(dest, result)
    return dict(source=result["source"], summary=result["summary"], converged=True,
                warnings=result["warnings"], input_hash=result["input_hash"],
                buses=len(result["buses"]), branches=len(result["branches"]),
                verified_simulation=result["source"] == "psasp-native")


def expand_plan(folder, options):
    """Create explicit, reviewable LF edits. No load flow is calculated here."""
    check(set(options) <= {"load_factors", "n1", "cases", "outages", "allow_dc"} and options, "批量配置不完整")
    allow_dc = bool(options.get("allow_dc", False))
    check(type(options.get("allow_dc", False)) is bool, "allow_dc 必须为布尔值")
    data, files, info = native._source(folder, allow_dc=allow_dc)
    initial = native._input_hash(files)
    items = []
    raw_cases = options.get("cases", [])
    check(isinstance(raw_cases, list), "cases 须为列表")
    for case in raw_cases:
        check(isinstance(case, dict) and set(case) == {"name", "patches"}, "cases 需 name 和 patches")
        check(isinstance(case["name"], str) and case["name"].isprintable()
              and 1 <= len(case["name"]) <= 80, "工况名格式错误")
        check(isinstance(case["patches"], list) and case["patches"], "修改项不能为空")
        items.append(dict(case))
    factors = options.get("load_factors", [])
    check(isinstance(factors, list) and len(factors) <= 50, "负荷倍率列表最多 50 项")
    for factor in factors:
        check(0 < number(factor) <= 5, "负荷倍率须在 0 与 5 之间")
        edits = []
        for row, r in enumerate(native._rows(data, "LF.L6"), 1):
            if not r or r[0] != "1":
                continue
            check(len(r) >= 6, "LF.L6 负荷列不齐")
            for field, value in zip(("pl", "ql"), r[4:6], strict=True):
                number(value)
                new = Decimal(value.upper().replace("D", "E")) * Decimal(str(number(factor)))
                edits.append(dict(file="LF.L6", row=row, field=field, expected=value, value=str(new)))
        check(edits, "未识别投运的恒功率负荷记录")
        items.append(dict(name=f"load-{factor}", patches=edits))
    outages = options.get("outages", [])
    check(isinstance(outages, list) and type(options.get("n1", False)) is bool, "开断项格式错误")
    eligible = {i: row for i,row in enumerate(native._rows(data, "LF.L2"), 1)
                if row[0] == "1" and native._int(row[1]) != native._int(row[2])}
    if options.get("n1"):
        outages = outages + [[i] for i in eligible]
    for group in outages:
        check(isinstance(group, list) and group and all(type(i) is int and i in eligible for i in group)
              and len(set(group)) == len(group), "开断项须为投运的跨母线 LF.L2 行号列表")
        items.append(dict(name="out-" + "-".join(map(str, group)), patches=[
            dict(file="LF.L2", row=i, field="in_service", expected=1, value=0) for i in group]))
    check(1 <= len(items) <= 100, "每批可生成 1 至 100 个工况，请分组")
    check(len(set(i["name"] for i in items)) == len(items), "工况名重复，请区分开断组合")
    return initial, items


def _check_original(folder, expected):
    # The reviewed inputs have already passed the layout checks. Compare only
    # their contents here, without opening any old solver outputs.
    _, files = native._snapshot(folder, only_inputs=True)
    check(native._input_hash(files) == expected, "运行时原始输入发生变化")


def _compute_case(folder, before, sub, record, profile, timeout):
    _check_original(folder, before)
    try:
        result = native.run_native(sub / "inputs", sub,
                                   dict(profile, expected_input_hash=record["input_hash"]),
                                   timeout=timeout)
        check(isinstance(result, dict), "原生求解器未返回可核验的结果")
    except (native.NotConverged, native.Islanded) as exc:
        record.update(status=exc.status, detail=str(exc))
        result = None
    _check_original(folder, before)
    if result is not None:
        write_result(sub, result)
        _check_original(folder, before)
        record.update(status="WARNING" if result["warnings"] else "CONVERGED",
                      detail=" / ".join(result["warnings"]), **result["summary"])


def batch(folder, dest, options, profile=None):
    from .common import fingerprint
    execute = profile is not None
    allow_dc = bool(profile.get("allow_dc", False)) if execute else bool(options.get("allow_dc", False))
    if execute:
        check(set(options) <= {"plan", "timeout", "plan_hash"}, "执行参数只接受已复核计划")
        plan = options["plan"]
        check(options.get("plan_hash") == fingerprint(plan), "计划摘要不一致")
        before = native._input_hash(native._source(folder, allow_dc=allow_dc)[1])
        check(before == plan["input_hash"], "输入已有变化，请重新制定计划")
        native._check_profile(profile)
        check(profile.get("expected_input_hash") == before, "批量计算需绑定本工况原始指纹")
        native._executable()
        items = plan["cases"]
        check(isinstance(items, list) and 1 <= len(items) <= 100, "计划大小错误")
    else:
        before, items = expand_plan(folder, options)
    rows = []
    for num, item in enumerate(items, 1):
        sub = dest / f"case-{num:03d}"
        record = dict(name=item["name"], folder=sub.name, status="PREPARED")
        try:
            receipt = (native.stage_patch(folder, sub, item["patches"], allow_dc=True)
                       if allow_dc else native.stage_patch(folder, sub, item["patches"]))
            check(receipt["before_hash"] == before, "源工程已变动，请重新生成计划")
            record.update(input_hash=receipt["after_hash"], changes=len(receipt["patches"]))
            if execute:
                check(item["after_hash"] == receipt["after_hash"], "本次输入与计划不一致")
                _compute_case(folder, before, sub, record, profile, options.get("timeout", 120))
            else:
                item["after_hash"] = receipt["after_hash"]
        except Exception as exc:
            # Retain completed rows on unexpected solver or export errors, but
            # never continue after them. User interrupts propagate normally.
            if not execute:
                raise
            record.update(status="FAILED", error_type=type(exc).__name__, detail=str(exc))
        rows.append(record)
        if record["status"] == "FAILED":
            break
    if not execute:
        _check_original(folder, before)
    plan = dict(input_hash=before, cases=items)
    save(dest / "plan.json", plan)
    statuses = ("CONVERGED", "WARNING", "NOT_CONVERGED", "ISLANDED", "FAILED") if execute else ("PREPARED",)
    counts = Counter(r["status"] for r in rows)
    unexecuted = [item["name"] for item in items[len(rows):]]
    return dict(ok=not unexecuted and not (counts.keys() & {"FAILED", "NOT_CONVERGED", "ISLANDED"}),
                source="psasp-batch" if execute else "psasp-plan", rows=rows, requested=len(items),
                status_counts={name: counts[name] for name in statuses}, unexecuted=unexecuted,
                input_hash=before, plan_hash=fingerprint(plan), completed=len(rows), executed=execute)
