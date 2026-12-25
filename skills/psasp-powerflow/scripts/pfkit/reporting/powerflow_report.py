"""Academic power-flow balance audit, GB/T 12325 voltage assessment and Word/Excel report builder."""
from __future__ import annotations

import math
from pathlib import Path

from ..common import check
from . import excel
from .word import Document


def _default_voltage_band(kv_base: float, overrides: dict | None = None) -> tuple[float, float]:
    """GB/T 12325-2008 steady-state voltage deviation reference bands (p.u.).

    - 35 kV and above: |delta+| + |delta-| <= 10%, symmetric engineering check uses ±5% (0.95–1.05).
    - 20 kV and below (three-phase, e.g. 10 kV / 6 kV / 0.38 kV): ±7% (0.93–1.07).
    - 0.22 kV single-phase: −10% to +7% (0.90–1.07).
    Callers may override any voltage level (e.g. {"110": [0.93, 1.07]}) or {"default": [...]}.
    """
    if overrides:
        keys = [str(kv_base)]
        if kv_base.is_integer():
            keys.append(str(int(kv_base)))
        keys.append("default")
        for key in keys:
            if key in overrides:
                lo, hi = overrides[key]
                return float(lo), float(hi)
    if kv_base >= 35.0:
        return 0.95, 1.05
    if 0.0 < kv_base <= 0.3:
        return 0.90, 1.07
    return 0.93, 1.07


def _bus_kv(bus: dict) -> float | None:
    """Return bus voltage in kV, computing base_kv * vm when `kv` is omitted."""
    kv = bus.get("kv")
    if isinstance(kv, (int, float)):
        return float(kv)
    base_kv = bus.get("base_kv")
    vm = bus.get("vm")
    if isinstance(base_kv, (int, float)) and isinstance(vm, (int, float)):
        return round(float(base_kv) * float(vm), 4)
    return None


def _num(val, digits: int = 3) -> str:
    if val is None or not isinstance(val, (int, float)):
        return "—"
    return f"{val:.{digits}f}"


def audit_balance(result: dict, *, v_limits: dict | None = None, load_limit_pct: float = 80.0) -> dict:
    """Compute power balance closure, GB/T 12325 voltage compliance and branch loading stats."""
    check(isinstance(result, dict), "潮流结果须为字典对象")
    check(type(load_limit_pct) in (int, float) and 0 < load_limit_pct <= 200, "load_limit_pct 须在 (0, 200] 内")
    buses = result.get("buses") or []
    branches = result.get("branches") or []
    shunts = result.get("shunts") or []
    check(buses, "潮流结果缺少母线数据")
    real_buses = [b for b in buses if not b.get("virtual")]
    virtual_bus_count = len(buses) - len(real_buses)

    total_pg = sum(float(b.get("pg") or 0.0) for b in buses)
    total_qg = sum(float(b.get("qg") or 0.0) for b in buses)
    total_pd = sum(float(b.get("pd") or 0.0) for b in buses)
    total_qd = sum(float(b.get("qd") or 0.0) for b in buses)

    branch_loss_mw = 0.0
    branch_loss_mvar = 0.0
    loading_rows = []
    overloaded = []
    for br in branches:
        pi = br.get("pi")
        pj = br.get("pj")
        qi = br.get("qi")
        qj = br.get("qj")
        loss_p = br.get("loss")
        if loss_p is None and pi is not None and pj is not None:
            loss_p = float(pi) + float(pj)
        if loss_p is not None:
            branch_loss_mw += float(loss_p)
        if qi is not None and qj is not None:
            branch_loss_mvar += float(qi) + float(qj)
        pct = br.get("load_pct")
        if pct is not None:
            pct_f = float(pct)
            rec = dict(id=br.get("id"), kind=br.get("kind"), i=br.get("i"), j=br.get("j"),
                       circuit=br.get("circuit"), load_pct=round(pct_f, 2),
                       pi=pi, qi=qi, loss_mw=round(float(loss_p), 4) if loss_p is not None else None)
            loading_rows.append(rec)
            if pct_f >= load_limit_pct:
                overloaded.append(rec)
    loading_rows.sort(key=lambda r: r["load_pct"], reverse=True)

    shunt_loss_mw = 0.0
    shunt_loss_mvar = 0.0
    for sh in shunts:
        pi, pj = sh.get("pi"), sh.get("pj")
        qi, qj = sh.get("qi"), sh.get("qj")
        sp = sh.get("loss")
        if sp is None and pi is not None and pj is not None:
            sp = float(pi) + float(pj)
        if sp is not None:
            shunt_loss_mw += float(sp)
        if qi is not None and qj is not None:
            shunt_loss_mvar += float(qi) + float(qj)

    # Active power closure: sum(Pg) - sum(Pd) - sum(branch_loss) - sum(shunt_loss)
    balance_err_mw = total_pg - total_pd - branch_loss_mw - shunt_loss_mw
    total_loss_mw = branch_loss_mw + shunt_loss_mw
    total_loss_mvar = branch_loss_mvar + shunt_loss_mvar
    loss_pct = (total_loss_mw / total_pg * 100.0) if abs(total_pg) > 1e-9 else 0.0

    # Voltage profile & compliance (exclude virtual 3-winding transformer star nodes)
    v_violations = []
    vm_list = []
    for b in real_buses:
        vm = b.get("vm")
        if vm is None:
            continue
        vm_f = float(vm)
        kv_base = float(b.get("base_kv") or 0.0)
        if kv_base <= 0.0 and isinstance(b.get("kv"), (int, float)) and abs(vm_f) > 1e-9:
            kv_base = float(b["kv"]) / vm_f
        lo, hi = _default_voltage_band(kv_base, v_limits)
        dev_pct = (vm_f - 1.0) * 100.0
        ok = lo <= vm_f <= hi
        vm_list.append((b, vm_f, dev_pct, ok, lo, hi))
        if not ok:
            v_violations.append(dict(
                id=b.get("id"), name=b.get("name"), base_kv=round(kv_base, 3),
                vm=round(vm_f, 5), dev_pct=round(dev_pct, 3), band=[lo, hi],
            ))
    vm_max = max(vm_list, key=lambda x: x[1]) if vm_list else None
    vm_min = min(vm_list, key=lambda x: x[1]) if vm_list else None
    v_pass_rate = (sum(1 for x in vm_list if x[3]) / len(vm_list) * 100.0) if vm_list else 0.0

    balance_ok = abs(balance_err_mw) <= max(0.05, abs(total_pg) * 0.005)
    return dict(
        ok=balance_ok and not v_violations and not overloaded,
        source=result.get("source"),
        input_hash=result.get("input_hash"),
        converged=result.get("converged"),
        bus_count=len(real_buses),
        virtual_bus_count=virtual_bus_count,
        branch_count=len(branches),
        shunt_count=len(shunts),
        total_pg_mw=round(total_pg, 4),
        total_qg_mvar=round(total_qg, 4),
        total_pd_mw=round(total_pd, 4),
        total_qd_mvar=round(total_qd, 4),
        branch_loss_mw=round(branch_loss_mw, 4),
        shunt_loss_mw=round(shunt_loss_mw, 4),
        shunt_loss_mvar=round(shunt_loss_mvar, 4),
        total_loss_mw=round(total_loss_mw, 4),
        total_loss_mvar=round(total_loss_mvar, 4),
        loss_rate_pct=round(loss_pct, 3),
        balance_error_mw=round(balance_err_mw, 5),
        balance_ok=balance_ok,
        voltage_pass_rate_pct=round(v_pass_rate, 2),
        voltage_max=dict(name=vm_max[0].get("name"), vm=round(vm_max[1], 5), dev_pct=round(vm_max[2], 3)) if vm_max else None,
        voltage_min=dict(name=vm_min[0].get("name"), vm=round(vm_min[1], 5), dev_pct=round(vm_min[2], 3)) if vm_min else None,
        voltage_violations=v_violations,
        top_loaded_branches=loading_rows[:10],
        overloaded_branches=overloaded,
        load_limit_pct=float(load_limit_pct),
        voltage_standard="GB/T 12325-2008（35 kV 及以上 ±5%；20 kV 及以下三相 ±7%；0.22 kV 单相 −10%～+7%；支持 v_limits 覆盖）",
        note="有功闭合误差 = 总发电 − 总负荷 − 支路损耗 − 并联支路损耗；三绕组虚拟星点不计入真实母线及电压合格率。",
    )


def build_powerflow_report(
    cases: list[dict],
    dest: Path,
    *,
    title: str = "电力系统潮流计算分析报告",
    drawings: list[dict] | None = None,
    v_limits: dict | None = None,
    load_limit_pct: float = 80.0,
) -> dict:
    """Build academic Word (three-line tables + native PNG figures) and Excel deliverables.

    Each item in `cases`: {"label": str, "result": dict}.
    Each item in `drawings` (optional, real exported PNGs only): {"path": Path, "caption": str}.
    """
    check(isinstance(cases, list) and len(cases) >= 1, "至少需要一个经核对的潮流结果")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    audits = []
    for item in cases:
        label = str(item.get("label") or "运行工况")
        res = item["result"]
        audits.append((label, res, audit_balance(res, v_limits=v_limits, load_limit_pct=load_limit_pct)))

    doc = Document(title)
    doc.heading("一、计算概况与依据", 1)
    doc.paragraph("本报告基于原生仿真软件（PSASP）导出的已核对潮流计算结果生成，所有数据均可追溯至对应输入指纹。"
                  "电网接线图及潮流分布图仅允许采用仿真软件原生导出的矢量/高清位图，不包含任何程序自绘示意图。")
    doc.table(
        ["工况名称", "结果来源", "母线数", "支路数", "收敛状态", "输入指纹（前12位）"],
        [[lbl, res.get("source") or "—", a["bus_count"], a["branch_count"],
          "收敛" if res.get("converged") else "未确认", (res.get("input_hash") or "—")[:12]]
         for lbl, res, a in audits],
        caption="计算工况与数据溯源",
    )

    doc.heading("二、全网功率平衡与网损核算", 1)
    doc.table(
        ["工况名称", "总发电/MW", "总负荷/MW", "网损/MW", "网损率/%", "平衡误差/MW", "总发电无功/Mvar", "总负荷无功/Mvar"],
        [[lbl, _num(a["total_pg_mw"], 3), _num(a["total_pd_mw"], 3), _num(a["total_loss_mw"], 3),
          _num(a["loss_rate_pct"], 2), _num(a["balance_error_mw"], 4),
          _num(a["total_qg_mvar"], 3), _num(a["total_qd_mvar"], 3)]
         for lbl, _, a in audits],
        caption="全网有功与无功功率平衡表",
    )

    doc.heading("三、母线电压水平与偏移评估", 1)
    doc.paragraph("电压限值依据 GB/T 12325-2008（35 kV 及以上按对称 ±5% 校核，20 kV 及以下三相按 ±7% 校核，0.22 kV 单相按 −10%～+7% 校核；三绕组变压器虚拟星点不纳入统计，支持通过 v_limits 覆盖）。")
    doc.table(
        ["工况名称", "最高电压母线", "最高/p.u.", "最低电压母线", "最低/p.u.", "合格率/%", "越限母线数"],
        [[lbl,
          a["voltage_max"]["name"] if a["voltage_max"] else "—",
          _num(a["voltage_max"]["vm"], 4) if a["voltage_max"] else "—",
          a["voltage_min"]["name"] if a["voltage_min"] else "—",
          _num(a["voltage_min"]["vm"], 4) if a["voltage_min"] else "—",
          _num(a["voltage_pass_rate_pct"], 2),
          len(a["voltage_violations"])]
         for lbl, _, a in audits],
        caption="母线电压质量统计（GB/T 12325-2008 参考限值）",
    )

    if len(audits) == 1:
        doc.heading("四、详细潮流结果", 1)
    else:
        doc.heading("四、各工况详细潮流结果", 1)
    for idx, (lbl, res, a) in enumerate(audits, 1):
        if len(audits) > 1:
            doc.heading(f"4.{idx} {lbl}", 2)
        bus_rows = [
            [(str(b.get("name") or b.get("id")) + ("（虚拟星点）" if b.get("virtual") else "")),
             _num(_bus_kv(b), 3), _num(b.get("vm"), 4),
             _num(b.get("deg"), 2), _num(b.get("pg"), 3), _num(b.get("qg"), 3),
             _num(b.get("pd"), 3), _num(b.get("qd"), 3)]
            for b in (res.get("buses") or [])[:120]
        ]
        doc.table(["母线", "U/kV", "U/p.u.", "相角/°", "Pg/MW", "Qg/Mvar", "Pd/MW", "Qd/Mvar"],
                  bus_rows, caption=f"{lbl}母线电压与注入功率")
        br_rows = [
            [br.get("id") or f"{br.get('i')}-{br.get('j')}", br.get("i"), br.get("j"),
             _num(br.get("pi"), 3), _num(br.get("qi"), 3),
             _num(br.get("pj"), 3), _num(br.get("qj"), 3), _num(br.get("loss"), 4)]
            for br in (res.get("branches") or [])[:120]
        ]
        doc.table(["支路", "首端", "末端", "Pi/MW", "Qi/Mvar", "Pj/MW", "Qj/Mvar", "损耗/MW"],
                  br_rows, caption=f"{lbl}支路潮流与损耗")
        if a["voltage_violations"]:
            doc.paragraph(f"{lbl} 存在 {len(a['voltage_violations'])} 处电压越限母线，详见配套 Excel 越限页。")
        if a["overloaded_branches"]:
            doc.paragraph(f"{lbl} 存在 {len(a['overloaded_branches'])} 条负载率 ≥ {load_limit_pct:g}% 的重载支路。")

    if drawings:
        doc.heading("五、原生导出潮流图", 1)
        for d in drawings:
            doc.image(Path(d["path"]), caption=str(d.get("caption") or "PSASP 原生导出潮流分布图"))

    doc_path = dest / "潮流计算分析报告.docx"
    doc.save(doc_path)

    # Excel summary workbook with live formulas on the balance sheet
    book = excel.new_book()
    bal_ws = book.create_sheet("功率平衡汇总")
    bal_ws.append([
        "工况", "总发电 MW", "总负荷 MW", "支路网损 MW", "并联损耗 MW", "网损率 %", "平衡误差 MW",
        "总发电无功 Mvar", "总负荷无功 Mvar", "无功损耗 Mvar",
        "电压合格率 %", "越限母线数", "重载支路数", "结论",
    ])
    for r_idx, (lbl, _, a) in enumerate(audits, 2):
        bal_ws.append([
            lbl, a["total_pg_mw"], a["total_pd_mw"], a["branch_loss_mw"], a["shunt_loss_mw"],
            f"=IF(ABS(B{r_idx})>0.000001, (D{r_idx}+E{r_idx})/B{r_idx}*100, 0)",
            f"=B{r_idx}-C{r_idx}-D{r_idx}-E{r_idx}",
            a["total_qg_mvar"], a["total_qd_mvar"], a["total_loss_mvar"],
            a["voltage_pass_rate_pct"], len(a["voltage_violations"]), len(a["overloaded_branches"]),
            "通过" if a["ok"] else "需复核",
        ])
    excel.finish(bal_ws, formula_columns=("F", "G"))

    for lbl, res, a in audits:
        safe = lbl[:20].replace("/", "_").replace("\\", "_")
        bus_excel_rows = [dict(b, kv=_bus_kv(b)) for b in (res.get("buses") or [])]
        excel.sheet(book, f"{safe}_母线", [
            ("编号", "id"), ("名称", "name"), ("电压 pu", "vm"), ("电压 kV", "kv"),
            ("相角 °", "deg"), ("虚拟星点", "virtual"),
            ("Pg MW", "pg"), ("Qg Mvar", "qg"), ("Pd MW", "pd"), ("Qd Mvar", "qd"),
        ], bus_excel_rows)
        excel.sheet(book, f"{safe}_支路", [
            ("支路", "id"), ("类型", "kind"), ("首端", "i"), ("末端", "j"), ("回路", "circuit"),
            ("Pi MW", "pi"), ("Qi Mvar", "qi"), ("Pj MW", "pj"), ("Qj Mvar", "qj"),
            ("损耗 MW", "loss"), ("负载率 %", "load_pct"),
        ], res.get("branches") or [])
        if a["voltage_violations"]:
            excel.sheet(book, f"{safe}_越限", [
                ("编号", "id"), ("名称", "name"), ("基准电压 kV", "base_kv"),
                ("电压 pu", "vm"), ("偏差 %", "dev_pct"), ("允许范围", "band"),
            ], a["voltage_violations"])

    xlsx_path = dest / "潮流计算汇总表.xlsx"
    book.save(xlsx_path)

    return dict(
        ok=all(a["ok"] for _, _, a in audits) and all(math.isfinite(a["balance_error_mw"]) for _, _, a in audits),
        cases=[dict(label=lbl, **a) for lbl, _, a in audits],
        files=[doc_path.name, xlsx_path.name],
        embedded_native_drawings=len(drawings or []),
        synthetic_diagrams_disabled=True,
    )
