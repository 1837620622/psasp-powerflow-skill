"""双工况原生结果核对，供 CLI 与 MCP 共同调用。"""
from . import native
from .common import check, inside


PAIR = ["最大负荷潮流分布图", "最小负荷潮流分布图"]


def _check_load_records(data, nodes):
    """用已核对的 LF.L6 / LF.LP6 母线号和负荷号布局检查是否漏掉负荷。"""
    inputs = {}
    for row in native._rows(data, "LF.L6"):
        check(len(row) >= 6, "LF.L6 负荷记录不齐")
        status, bus, circuit = map(native._int, row[:3])
        key = (bus, circuit)
        check(status in (0, 1) and bus in nodes and bus > 0 and key not in inputs,
              "LF.L6 负荷状态、母线或编号异常")
        inputs[key] = status
    results = set()
    for row in native._rows(data, "LF.LP6"):
        check(len(row) >= 4, "LF.LP6 负荷记录不齐")
        key = tuple(map(native._int, row[:2]))
        check(key in inputs and key not in results, "LF.LP6 存在未匹配的负荷或重复编号")
        if not inputs[key]:
            check(native._values(row, 2, 2, "LF.LP6") == (0, 0), "停运负荷返回非零功率")
        results.add(key)
    check(any(inputs.values()) and {k for k, flag in inputs.items() if flag} <= results,
          "LF.LP6 缺少投运负荷结果")


def inspect_pair(base, maximum, minimum):
    """只比较同一基准、同一接线、同一原始功率单位下的两套交流作业。"""
    check(maximum and minimum, "分别指定 --max-temp 和 --min-temp 对应的原生结果目录")
    cases, networks = [], []
    for label, folder in zip(PAIR, (maximum, minimum), strict=True):
        data, files = native._snapshot(inside(base, folder))
        raw = native._read_raw(data, files)
        case = raw["evidence"]["case"]
        check(case["case_name"], "请先核实两套 LF.L0 的作业名")
        nodes, _ = native._topology(data, case)
        _check_load_records(data, nodes)
        indexed = {str(i): dict(pg=None, qg=None, pd=None, qd=None) for i in nodes}
        native._source_rows(data, indexed, 1)
        loads = [row["pd"] for row in indexed.values() if row["pd"] is not None]
        check(loads, "缺少 LF.LP6 实际负荷，无法检查工况顺序")
        branches = sorted((e["card"], e["i"], e["j"], e["circuit"]) for e in raw["branches"])
        networks.append((case["base_mva"], nodes, branches))
        cases.append(dict(drawing=label, name=case["case_name"], case_no=case["case_no"],
                          input_hash=raw["input_hash"], base_mva=case["base_mva"],
                          load_raw=sum(loads), last_iteration=raw["trace"][-1] if raw["trace"] else None,
                          result_hashes={k: v["sha256"] for k, v in files.items() if k in native.RESULTS}))
    a, b = cases
    check(networks[0] == networks[1], "两套作业基准、母线或支路不同，请分别核实")
    check(a["input_hash"] != b["input_hash"], "两份作业输入指纹相同")
    check((a["case_no"], a["name"]) != (b["case_no"], b["name"]), "两份作业身份相同")
    check(a["load_raw"] > b["load_raw"], "最大负荷未高于最小负荷，请核对结果目录及功率单位")
    return cases


def recheck_pair(base, maximum, minimum, cases, receipt):
    """保留接收文件和封存结果，发现作业变化时撤销收齐结论。"""
    receipt.update(expected_cases=cases, units_verified=False)
    try:
        check(inspect_pair(base, maximum, minimum) == cases, "收图期间作业内容发生变化，需重新核对")
        receipt["cases_unchanged"] = True
    except (ValueError, OSError, IndexError) as exc:
        receipt.update(ok=False, cases_unchanged=False)
        receipt["warnings"].append(f"两套原生结果须重新检查：{exc}")
    return receipt
