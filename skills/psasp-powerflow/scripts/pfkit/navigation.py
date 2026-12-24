"""Resolve one observed PSASP menu or button. No synthetic UI, keystrokes or solver."""
from __future__ import annotations

import os
import re
import time
import unicodedata
from pathlib import Path

from .common import check, fingerprint
from .desktop import TOKEN_TTL, desktop

# Match whole captions. These are language hints, never installed-version command IDs.
_CAPTIONS = {
    "power_flow": ("潮流", "潮流计算", "潮流計算", "交流潮流计算", "交流潮流計算",
                   "Power Flow", "Load Flow", "Power Flow Calculation", "Load Flow Calculation",
                   "Run Power Flow", "Run Load Flow"),
    "static_security": ("静态安全", "靜態安全", "静态安全分析", "靜態安全分析", "静态安全计算",
                        "靜態安全計算", "静态安全扫描", "靜態安全掃描", "Static Security Analysis",
                        "Static Security", "Contingency Analysis"),
    "transient": ("暂态稳定", "暫態穩定", "暂态稳定分析", "暫態穩定分析", "暂态稳定计算",
                  "暫態穩定計算", "暂态稳定仿真", "暫態穩定模擬", "Transient Stability",
                  "Transient Stability Analysis", "Transient Stability Simulation"),
    "short_circuit": ("短路", "短路计算", "短路計算", "短路电流计算", "短路電流計算",
                      "Short Circuit", "Short Circuit Calculation", "Short-Circuit Analysis",
                      "Short Circuit Analysis"),
    "small_signal": ("小扰动", "小擾動", "小扰动稳定", "小擾動穩定", "小干扰稳定分析",
                     "小干擾穩定分析", "小扰动稳定分析", "小擾動穩定分析", "小扰动稳定计算",
                     "小擾動穩定計算", "Small Signal Stability", "Small-Signal Stability",
                     "Small Signal Stability Analysis", "Small-Signal Stability Analysis"),
    "voltage_control": ("调压", "調壓", "电压调整", "電壓調整", "电压调节", "電壓調節",
                        "无功电压调整", "無功電壓調整", "调压计算", "調壓計算",
                        "Voltage Control", "Voltage Regulation"),
    "voltage_stability": ("电压稳定", "電壓穩定", "电压稳定分析", "電壓穩定分析",
                          "电压稳定计算", "電壓穩定計算", "Voltage Stability",
                          "Voltage Stability Analysis"),
    "losses": ("网损", "網損", "网损分析", "網損分析", "网损计算", "網損計算", "线损计算",
               "線損計算", "Network Losses", "Loss Analysis", "Loss Calculation", "Power Losses"),
    "harmonics": ("谐波", "諧波", "谐波分析", "諧波分析", "谐波计算", "諧波計算",
                  "谐波潮流计算", "諧波潮流計算", "Harmonic Analysis", "Harmonics", "Harmonic Load Flow"),
    "opf": ("最优潮流", "最優潮流", "最优潮流计算", "最優潮流計算", "优化潮流", "優化潮流",
            "Optimal Power Flow", "Optimal Load Flow", "OPF", "Optimal Power Flow (OPF)"),
    "export_diagram": ("导出当前图", "匯出目前圖形", "匯出當前圖", "导出当前图形", "匯出當前圖形", "導出當前圖形", "導出當前圖", "導出圖形", "導出圖片",
                       "图形导出", "圖形匯出", "导出图形", "匯出圖形", "导出图片", "匯出圖片",
                       "导出EMF文件", "导出矢量文件", "保存EMF", "保存为EMF",
                       "图形另存为", "圖形另存為", "保存为图片", "儲存為圖片",
                       "Export Diagram", "Export Current Diagram", "Export Picture", "Export Image",
                       "Export Graphics", "Save As Picture", "Save Diagram As", "Save As Image"),
    "export_report": ("报表输出", "短路报表输出", "短路作业报表输出", "批处理报表输出", "导出到Word",
                      "导出测值数据到Excel", "输出至文件", "Report Output", "Export Report"),
    "display_settings": ("颜色和宽度", "图面内容", "单位和格式", "显示设置", "短路结果显示设置",
                         "网格", "图幅尺寸", "Display Settings", "Page Setup"),
    "curve": ("线路短路电流曲线", "报表曲线", "曲线", "Curve Viewer", "Short Circuit Curve"),
}


def _caption(text):
    value = unicodedata.normalize("NFKC", text).strip()
    value = re.sub(r"(?:\.{3}|…)$", "", value).strip()
    value = re.sub(r"\(&[a-zA-Z0-9]\)$", "", value)
    value = re.sub(r"(?<!&)&(?!&)", "", value).replace("&&", "&")
    return " ".join(value.casefold().removesuffix("...").split())


_NAMES = {name: frozenset(map(_caption, labels)) for name, labels in _CAPTIONS.items()}


def _language(text, context):
    for sample in (text, context):
        if re.search(r"[計靜態暫穩電壓調優諧擾動網損匯圖檔儲導運執]", sample):
            return "zh-Hant"
        if re.search(r"[计静态暂稳电压调优谐扰动网损汇图档储导运执]", sample):
            return "zh-Hans"
        if re.search(r"[\u4e00-\u9fff]", sample):
            continue
        if re.search(r"[A-Za-z]", sample) and not re.search(r"[\u4e00-\u9fff]", text):
            return "en"
    return "zh" if re.search(r"[\u4e00-\u9fff]", text + context) else "unknown"


def _request(options):
    check(isinstance(options, dict) and set(options) <= {"intent", "selector", "hwnd"},
          "菜单计划只接受 intent、selector 和 hwnd")
    intent = options.get("intent")
    check(isinstance(intent, str) and intent in _NAMES, "不支持的 intent，请核对原生菜单用途")
    selector = options.get("selector")
    if isinstance(selector, str):
        selector = {"path": selector}
    if selector is not None:
        check(isinstance(selector, dict) and set(selector) in ({"path"}, {"label"}),
              "selector 需指定完整菜单 path 或按钮 label")
        text = next(iter(selector.values()))
        check(isinstance(text, str) and text.strip() and text.isprintable() and len(text) <= 4096,
              "请提供 controls 中实际显示的完整文字")
    hwnd = options.get("hwnd")
    check(hwnd is None or type(hwnd) is int and hwnd > 0, "hwnd 必须是正整数")
    return intent, selector, hwnd


def _resolve(state, intent, selector):
    check(state.get("application") == "psasp" and state.get("source") == "PSASP_WINDOW",
          "只接受已校验的 PSASP 窗口")
    rows = []
    for menu in state["menus"]:
        rows.append(("path", menu["path"], "command", menu))
    for control in state["controls"]:
        if control["role"] == "button" and control["label"]:
            rows.append(("label", control["label"], "control", control))
    hits = []
    for field, text, key, row in rows:
        leaf = text.rsplit(" / ", 1)[-1] if field == "path" else text
        if selector is None:
            if _caption(leaf) not in _NAMES[intent]:
                continue
        elif selector.get(field) != text:
            continue
        hits.append(dict(action="menu" if field == "path" else "invoke", display_name=text,
                         enabled=row["enabled"], **{key: row[key]}))
    total = len(hits)
    result = dict(source="PSASP_WINDOW", application="psasp", intent=intent, selector=selector,
                  hwnd=state["hwnd"], token=state["token"], title=state["title"],
                  file_version=state["file_version"], active=state["active"],
                  language=_language("", state["title"]), executable=False, plan=None,
                  status="ambiguous" if hits else "not_found", matches=total,
                  candidates=hits[:20], verified_simulation=False)
    if total != 1:
        result["next_steps"] = ["在当前窗口查看 controls，核对完整菜单路径或按钮标签，再生成计划。"]
        return result
    hit = hits[0]
    result.update(hit, language=_language(hit["display_name"], state["title"]))
    leaf = hit["display_name"].rsplit(" / ", 1)[-1]
    if selector and any(_caption(leaf) in names for name, names in _NAMES.items() if name != intent):
        result["status"] = "intent_mismatch"
        result["next_steps"] = ["所选命令与声明的用途冲突，请核对实际菜单及 intent。"]
        return result
    if hit["action"] == "menu" and sum(r["command"] == hit["command"] for r in state["menus"]) != 1:
        result["status"] = "ambiguous_command"
        return result
    if not hit["enabled"] or not state["enabled"]:
        result["status"] = "disabled"
        return result
    frozen = dict(hit, intent=intent, selector=selector, hwnd=state["hwnd"], title=state["title"],
                  pid=state["pid"], process_start_filetime=state["process_start_filetime"],
                  file_version=state["file_version"], token=state["token"], language=result["language"])
    frozen["plan_id"] = fingerprint(frozen)
    result.update(status="planned", executable=True, plan=frozen,
                  next_steps=["核对窗口、作业和完整命令，将目标窗口置前，需要时确认执行。"])
    return result


def plan(options: dict, dest: Path) -> dict:
    """Read all controls in one verified PSASP window, without sending any action."""
    intent, selector, hwnd = _request(options)
    state = desktop("controls", {"hwnd": hwnd}, dest)
    return _resolve(state, intent, selector)


def invoke(options: dict, dest: Path) -> dict:
    """Re-read labels, then submit the original token for desktop's final snapshot check."""
    check(isinstance(options, dict) and set(options) == {"plan", "confirm"}
          and options["confirm"] is True and os.getenv("PSASP_ALLOW_UI") == "1",
          "请提供冻结的 plan，开启 PSASP_ALLOW_UI=1 并明确 confirm=true")
    frozen = options["plan"]
    check(isinstance(frozen, dict) and frozen.get("plan_id") == fingerprint(
          {k: v for k, v in frozen.items() if k != "plan_id"}), "计划缺失或已修改，请重新生成")
    token = frozen.get("token")
    check(isinstance(token, str) and re.fullmatch("[0-9a-f]{32}", token)
          and 0 <= int(time.time()) - int(token[:8], 16) <= TOKEN_TTL,
          "快照令牌已过期或无效，请重新生成计划")
    intent, selector, hwnd = _request({k: frozen.get(k) for k in ("intent", "selector", "hwnd")})
    check(hwnd is not None, "缺少计划窗口句柄")
    state = desktop("controls", {"hwnd": hwnd}, dest)
    check(state["active"], "请先将计划中的 PSASP 窗口置前，检查弹窗")
    current = _resolve(state, intent, selector)
    check(current["executable"], "目标已禁用、重名或消失，请重新生成计划")
    # Current tokens include the issuance second. Never replace the reviewed token for dispatch.
    new = dict(current["plan"], token=token)
    new.pop("plan_id")
    check(fingerprint(new) == frozen["plan_id"], "窗口、程序或命令文字已经变化，请重新生成计划")
    key = "command" if new["action"] == "menu" else "control"
    receipt = desktop(new["action"], {"hwnd": hwnd, key: new[key], "token": token,
                                     "confirm": True}, dest)
    check(receipt.get("status") == "queued", "未确认消息排队，请检查原生窗口，勿重复执行")
    steps = ["查看本次操作弹出的窗口与作业信息，按需确认后续步骤。", "用同一作业的新日志和结果文件核对执行情况。"]
    if intent == "export_diagram":
        steps = ["核对原生另存为窗口中的图名、格式与目标目录，暂时不要保存。",
                 "先用 export 监听工作区中尚不存在的目标文件。",
                 "在另存为窗口选同一文件名和格式并保存，等监听完成后核对导出记录和图面。"]
    return dict(source="PSASP_WINDOW", application="psasp", status="queued", hwnd=hwnd,
                intent=intent, plan_id=frozen["plan_id"], action=new["action"],
                display_name=new["display_name"], file_version=new["file_version"],
                language=new["language"], receipt=receipt, next_steps=steps,
                verified_simulation=False, verified_export=False)
