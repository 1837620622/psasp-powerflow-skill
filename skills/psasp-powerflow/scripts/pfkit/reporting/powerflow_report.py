"""Academic power-flow balance audit, GB/T 12325 voltage assessment and full-stack Word/Excel/LaTeX report builder."""
from __future__ import annotations

import io
import math
import re
from pathlib import Path

from ..common import check, number
from . import excel, latex
from .word import Document

_CN_SECTION = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")
_INVALID_SHEET_RE = re.compile(r"[:\\/?*\[\]]")


def _safe_sheet_name(book, base_name: str, suffix: str) -> str:
    """Sanitize and deduplicate an Excel sheet name within Excel's 31-character rules."""
    cleaned = _INVALID_SHEET_RE.sub("_", excel.clean_text(base_name or "工况")).strip().strip("'") or "工况"
    max_base = max(1, 31 - len(suffix))
    cand = f"{cleaned[:max_base]}{suffix}"
    existing = {s.casefold() for s in book.sheetnames}
    if cand.casefold() not in existing:
        return cand
    for seq in range(2, 100):
        tag = f"_{seq}"
        limit = max(1, 31 - len(suffix) - len(tag))
        alt = f"{cleaned[:limit]}{tag}{suffix}"
        if alt.casefold() not in existing:
            return alt
    return cand[:31]


def _sec_title(index: int, text: str) -> str:
    prefix = _CN_SECTION[index - 1] if 1 <= index <= len(_CN_SECTION) else str(index)
    return f"{prefix}、{text}"


def _case_ref(label: str) -> str:
    txt = str(label or "运行工况").strip()
    return txt if txt.endswith("工况") else f"{txt}工况"


def _validate_v_limits(overrides: dict | None) -> dict[str, tuple[float, float]] | None:
    if overrides is None:
        return None
    check(isinstance(overrides, dict), "v_limits 须为字典，例如 {'110': [0.95, 1.05]}")
    cleaned: dict[str, tuple[float, float]] = {}
    for k, val in overrides.items():
        check(isinstance(k, str) and k.strip(), "v_limits 键须为非空字符串")
        check(isinstance(val, (list, tuple)) and len(val) == 2, f"v_limits[{k!r}] 须为 [下限, 上限] 二元列表")
        lo, hi = number(val[0]), number(val[1])
        check(0.5 <= lo < hi <= 2.0, f"v_limits[{k!r}] 须满足 0.5 <= 下限 < 上限 <= 2.0")
        cleaned[k] = (lo, hi)
    return cleaned


def _default_voltage_band(kv_base: float, overrides: dict | None = None) -> tuple[float, float]:
    """GB/T 12325-2008 steady-state voltage deviation reference bands (p.u.).

    - 35 kV and above: |delta+| + |delta-| <= 10%, symmetric check uses ±5% (0.95–1.05).
    - 20 kV and below (three-phase, e.g. 10 kV / 6 kV / 0.38 kV): ±7% (0.93–1.07).
    - 0.22 kV single-phase: −10% to +7% (0.90–1.07).
    Callers may override any voltage level (e.g. {"110": [0.93, 1.07]}) or {"default": [...]}.
    """
    if overrides:
        keys = [str(kv_base), f"{kv_base:g}"]
        if kv_base.is_integer():
            keys.append(str(int(kv_base)))
        keys.append("default")
        for key in keys:
            if key in overrides:
                lo, hi = overrides[key]
                return number(lo), number(hi)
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
    if val is None or not isinstance(val, (int, float)) or not math.isfinite(val):
        return "—"
    if abs(val) < 0.5 * (10.0 ** (-digits)):
        val = 0.0
    return f"{val:.{digits}f}"


def _signed(val, digits: int = 3) -> str:
    if val is None or not isinstance(val, (int, float)) or not math.isfinite(val):
        return "—"
    if abs(val) < 0.5 * (10.0 ** (-digits)):
        return f"{0.0:.{digits}f}"
    return f"{val:+.{digits}f}"


def audit_balance(result: dict, *, v_limits: dict | None = None, load_limit_pct: float = 80.0) -> dict:
    """Compute power balance closure, GB/T 12325 voltage compliance and branch loading stats."""
    check(isinstance(result, dict), "潮流结果须为字典对象")
    v_limits = _validate_v_limits(v_limits)
    check(type(load_limit_pct) in (int, float) and not isinstance(load_limit_pct, bool)
          and math.isfinite(load_limit_pct) and 0 < load_limit_pct <= 200, "load_limit_pct 须在 (0, 200] 内")
    buses = result.get("buses") or []
    branches = result.get("branches") or []
    shunts = result.get("shunts") or []
    dc_lines = result.get("dc_lines") or []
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
    max_loss_branch = None
    for br in branches:
        pi = br.get("pi")
        pj = br.get("pj")
        qi = br.get("qi")
        qj = br.get("qj")
        loss_p = br.get("loss")
        if loss_p is None and pi is not None and pj is not None:
            loss_p = float(pi) + float(pj)
        if loss_p is not None:
            lp = float(loss_p)
            branch_loss_mw += lp
            if max_loss_branch is None or lp > max_loss_branch["loss_mw"]:
                max_loss_branch = dict(id=br.get("id") or f"{br.get('i')}-{br.get('j')}", loss_mw=round(lp, 4))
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

    dc_loss_mw = sum(float(dc.get("loss_mw") or 0.0) for dc in dc_lines)

    # Active power closure: sum(Pg) - sum(Pd) - sum(branch_loss) - sum(shunt_loss) - sum(dc_loss)
    balance_err_mw = total_pg - total_pd - branch_loss_mw - shunt_loss_mw - dc_loss_mw
    total_loss_mw = branch_loss_mw + shunt_loss_mw + dc_loss_mw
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
            kv_base = round(float(b["kv"]) / vm_f, 3)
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

    converged_flag = result.get("converged")
    converged_ok = True if converged_flag is None else bool(converged_flag)
    balance_ok = abs(balance_err_mw) <= max(0.05, abs(total_pg) * 0.005)
    return dict(
        ok=converged_ok and balance_ok and not v_violations and not overloaded,
        source=result.get("source"),
        input_hash=result.get("input_hash"),
        converged=result.get("converged"),
        bus_count=len(real_buses),
        virtual_bus_count=virtual_bus_count,
        branch_count=len(branches),
        shunt_count=len(shunts),
        dc_count=len(dc_lines),
        total_pg_mw=round(total_pg, 4),
        total_qg_mvar=round(total_qg, 4),
        total_pd_mw=round(total_pd, 4),
        total_qd_mvar=round(total_qd, 4),
        branch_loss_mw=round(branch_loss_mw, 4),
        shunt_loss_mw=round(shunt_loss_mw, 4),
        shunt_loss_mvar=round(shunt_loss_mvar, 4),
        dc_loss_mw=round(dc_loss_mw, 4),
        total_loss_mw=round(total_loss_mw, 4),
        total_loss_mvar=round(total_loss_mvar, 4),
        loss_rate_pct=round(loss_pct, 3),
        balance_error_mw=0.0 if abs(round(balance_err_mw, 5)) == 0.0 else round(balance_err_mw, 5),
        balance_ok=balance_ok,
        voltage_pass_rate_pct=round(v_pass_rate, 2),
        voltage_max=dict(name=vm_max[0].get("name"), vm=round(vm_max[1], 5), dev_pct=round(vm_max[2], 3)) if vm_max else None,
        voltage_min=dict(name=vm_min[0].get("name"), vm=round(vm_min[1], 5), dev_pct=round(vm_min[2], 3)) if vm_min else None,
        voltage_violations=v_violations,
        top_loaded_branches=loading_rows[:10],
        overloaded_branches=overloaded,
        max_loss_branch=max_loss_branch,
        load_limit_pct=float(load_limit_pct),
        voltage_standard="GB/T 12325-2008（35 kV 及以上 ±5%；20 kV 及以下三相 ±7%；0.22 kV 单相 −10%～+7%；支持 v_limits 覆盖）",
        note="有功闭合误差 = 总发电 − 总负荷 − 交流支路损耗 − 并联支路损耗 − 直流损耗；三绕组虚拟星点不计入实体母线及电压合格率。",
    )


def _bus_key(bus: dict) -> str:
    return str(bus.get("id") if bus.get("id") is not None else bus.get("name"))


def _compare_pair(
    left_label: str,
    left_res: dict,
    left_audit: dict,
    right_label: str,
    right_res: dict,
    right_audit: dict,
) -> dict:
    """Compute bus voltage delta and branch flow / loss deltas between two verified cases."""
    lbuses = {_bus_key(b): b for b in (left_res.get("buses") or []) if not b.get("virtual")}
    rbuses = {_bus_key(b): b for b in (right_res.get("buses") or []) if not b.get("virtual")}
    bus_deltas = []
    for key, lb in lbuses.items():
        rb = rbuses.get(key)
        if not rb or lb.get("vm") is None or rb.get("vm") is None:
            continue
        v1, v2 = float(lb["vm"]), float(rb["vm"])
        dv = v2 - v1
        bus_deltas.append(dict(
            id=key,
            name=str(lb.get("name") or key),
            base_kv=lb.get("base_kv"),
            vm_left=round(v1, 5),
            vm_right=round(v2, 5),
            delta_vm=round(dv, 5),
            delta_pct=round(dv * 100.0, 3),
        ))
    bus_deltas.sort(key=lambda r: abs(r["delta_vm"]), reverse=True)

    lbrs = {str(br.get("id") or f"{br.get('i')}-{br.get('j')}"): br for br in (left_res.get("branches") or [])}
    rbrs = {str(br.get("id") or f"{br.get('i')}-{br.get('j')}"): br for br in (right_res.get("branches") or [])}
    branch_deltas = []
    for bid, lbr in lbrs.items():
        rbr = rbrs.get(bid)
        if not rbr or lbr.get("pi") is None or rbr.get("pi") is None:
            continue
        p1, p2 = float(lbr["pi"]), float(rbr["pi"])
        lp1 = float(lbr["loss"]) if lbr.get("loss") is not None else None
        lp2 = float(rbr["loss"]) if rbr.get("loss") is not None else None
        branch_deltas.append(dict(
            id=bid,
            pi_left=round(p1, 3),
            pi_right=round(p2, 3),
            delta_pi=round(p2 - p1, 3),
            loss_left=round(lp1, 4) if lp1 is not None else None,
            loss_right=round(lp2, 4) if lp2 is not None else None,
            delta_loss=round(lp2 - lp1, 4) if (lp1 is not None and lp2 is not None) else None,
        ))
    branch_deltas.sort(key=lambda r: abs(r["delta_pi"]), reverse=True)

    loss_before = left_audit["total_loss_mw"]
    loss_after = right_audit["total_loss_mw"]
    loss_reduction_mw = round(loss_before - loss_after, 4)
    loss_reduction_pct = round(loss_reduction_mw / loss_before * 100.0, 2) if abs(loss_before) > 1e-9 else 0.0
    vmin_before = left_audit["voltage_min"]["vm"] if left_audit["voltage_min"] else None
    vmin_after = right_audit["voltage_min"]["vm"] if right_audit["voltage_min"] else None
    vmax_before = left_audit["voltage_max"]["vm"] if left_audit["voltage_max"] else None
    vmax_after = right_audit["voltage_max"]["vm"] if right_audit["voltage_max"] else None
    return dict(
        left_label=left_label,
        right_label=right_label,
        loss_before_mw=loss_before,
        loss_after_mw=loss_after,
        loss_delta_mw=round(loss_after - loss_before, 4),
        loss_reduction_mw=loss_reduction_mw,
        loss_reduction_pct=loss_reduction_pct,
        vmin_before=vmin_before,
        vmin_after=vmin_after,
        vmin_delta=round(vmin_after - vmin_before, 5) if (vmin_before is not None and vmin_after is not None) else None,
        vmax_before=vmax_before,
        vmax_after=vmax_after,
        vmax_delta=round(vmax_after - vmax_before, 5) if (vmax_before is not None and vmax_after is not None) else None,
        pass_rate_before=left_audit["voltage_pass_rate_pct"],
        pass_rate_after=right_audit["voltage_pass_rate_pct"],
        pass_rate_delta=round(right_audit["voltage_pass_rate_pct"] - left_audit["voltage_pass_rate_pct"], 2),
        violations_before=len(left_audit["voltage_violations"]),
        violations_after=len(right_audit["voltage_violations"]),
        q_gen_before=left_audit["total_qg_mvar"],
        q_gen_after=right_audit["total_qg_mvar"],
        q_loss_before=left_audit["total_loss_mvar"],
        q_loss_after=right_audit["total_loss_mvar"],
        bus_deltas=bus_deltas,
        branch_deltas=branch_deltas,
    )


def _summarize_n1(
    n1_results: list[dict],
    *,
    v_limits: dict | None = None,
    load_limit_pct: float = 80.0,
) -> list[dict]:
    """Build standardized N-1 static security contingency matrix from verified results."""
    rows = []
    for idx, item in enumerate(n1_results, 1):
        outage = str(item.get("outage") or item.get("label") or f"开断-{idx}")
        res = item.get("result")
        converged = bool(item.get("converged", res.get("converged", False) if isinstance(res, dict) else False))
        if isinstance(res, dict) and converged and res.get("buses"):
            aud = audit_balance(res, v_limits=v_limits, load_limit_pct=load_limit_pct)
            top = aud["top_loaded_branches"][0] if aud["top_loaded_branches"] else None
            rows.append(dict(
                outage=outage,
                converged=True,
                min_bus=aud["voltage_min"]["name"] if aud["voltage_min"] else "—",
                min_vm=aud["voltage_min"]["vm"] if aud["voltage_min"] else None,
                max_bus=aud["voltage_max"]["name"] if aud["voltage_max"] else "—",
                max_vm=aud["voltage_max"]["vm"] if aud["voltage_max"] else None,
                v_violations=len(aud["voltage_violations"]),
                max_branch=top["id"] if top else "—",
                max_load_pct=top["load_pct"] if top else None,
                overloaded_count=len(aud["overloaded_branches"]),
                status="通过" if (not aud["voltage_violations"] and not aud["overloaded_branches"]) else "越限",
            ))
        else:
            status = "不收敛" if not converged else str(item.get("status") or "越限")
            rows.append(dict(
                outage=outage,
                converged=converged,
                min_bus=str(item.get("min_bus") or "—"),
                min_vm=item.get("min_vm"),
                max_bus=str(item.get("max_bus") or "—"),
                max_vm=item.get("max_vm"),
                v_violations=int(item.get("v_violations") or 0),
                max_branch=str(item.get("max_branch") or "—"),
                max_load_pct=item.get("max_load_pct"),
                overloaded_count=int(item.get("overloaded_count") or 0),
                status=status,
            ))
    return rows


def _prepare_native_drawing(src_path: Path, dest: Path, index: int, dpi: int) -> tuple[Path, bool]:
    """Validate and prepare a real software-exported drawing (.png/.bmp/.emf/.svg) for Word embedding."""
    check(src_path.is_file(), f"插图文件不存在：{src_path.name}")
    ext = src_path.suffix.lower()
    raw = src_path.read_bytes()
    from .. import deliver
    if ext == ".png":
        deliver._check_content(".png", raw)
        return src_path, False
    if ext == ".bmp":
        deliver._check_content(".bmp", raw)
        try:
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError("将原生 BMP 转为 Word 内嵌 PNG 需安装 Pillow") from exc
        with Image.open(io.BytesIO(raw)) as im:
            buf = io.BytesIO()
            im.convert("RGB").save(buf, format="PNG", dpi=(dpi, dpi))
            png_bytes = buf.getvalue()
        deliver._check_content(".png", png_bytes)
    elif ext == ".emf":
        png_bytes, _ = deliver.render_emf_to_png(raw, dpi=dpi)
    elif ext == ".svg":
        png_bytes, _ = deliver.render_svg_to_png(raw, dpi=dpi)
    else:
        raise ValueError(f"仅支持嵌入真实软件原生导出的 PNG、BMP、EMF 或 SVG 图纸，不支持 {ext}")
    out = dest / f"figure-{index:02d}-{src_path.stem}.png"
    out.write_bytes(png_bytes)
    return out, True


def build_powerflow_report(
    cases: list[dict],
    dest: Path,
    *,
    title: str = "电力系统潮流计算分析报告",
    drawings: list[dict] | None = None,
    v_limits: dict | None = None,
    load_limit_pct: float = 80.0,
    comparison_mode: str = "auto",
    n1_results: list[dict] | None = None,
    drawing_dpi: int = 300,
) -> dict:
    """Build publication-grade Word (GB/T 7713 three-line tables + native PNG figures),
    formula-backed Excel workbook and copy-ready LaTeX booktabs snippets (.tex).

    Each item in `cases`: {"label": str, "result": dict}.
    Each item in `drawings` (optional, real exported PNG/EMF/SVG only): {"path": Path, "caption": str}.
    `comparison_mode`: "auto" (dual-case delta table when >=2 cases), "compensation" (voltage/var
    regulation before/after table), or "none".
    """
    check(isinstance(cases, list) and len(cases) >= 1, "至少需要一个经核对的潮流结果")
    check(comparison_mode in ("auto", "compensation", "none"),
          "comparison_mode 仅支持 auto、compensation 或 none")
    check(drawing_dpi in (150, 300, 600), "drawing_dpi 仅支持 150、300 或 600")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)

    audits = []
    for item in cases:
        label = str(item.get("label") or "运行工况")
        res = item["result"]
        audits.append((label, res, audit_balance(res, v_limits=v_limits, load_limit_pct=load_limit_pct)))

    doc = Document(title)
    tex_blocks: list[str] = []
    sec = 0

    # 1. 计算概况与基准条件
    sec += 1
    doc.heading(_sec_title(sec, "计算条件与数据溯源"), 1)
    base_mvas = sorted({float(res["base_mva"]) for _, res, _ in audits if res.get("base_mva")})
    base_txt = " " + "、".join(f"{m:g} MVA" for m in base_mvas) if base_mvas else "按原工程设定"
    doc.paragraph(
        f"本次计算共统计 {len(audits)} 组已核对潮流工况，基准容量为{base_txt}。"
        "各工况计算结果均来自对应仿真输出文件，输入数据指纹与收敛状态见表 1。",
        indent=True,
    )
    t1_head = ["工况名称", "结果来源", "母线数", "支路数", "收敛状态", "输入指纹（前12位）"]
    t1_rows = [
        [lbl, res.get("source") or "—", a["bus_count"], a["branch_count"],
         "收敛" if res.get("converged") else "未确认", (res.get("input_hash") or "—")[:12]]
        for lbl, res, a in audits
    ]
    doc.table(t1_head, t1_rows, caption="计算工况与数据溯源",
              align=["left", "center", "right", "right", "center", "center"])
    tex_blocks.append(latex.booktabs_table(
        t1_head, t1_rows, caption="计算工况与数据溯源", label="tab:case_provenance",
        colspec="lcrrcc",
    ))

    # 2. 全网功率平衡与网损核算
    sec += 1
    doc.heading(_sec_title(sec, "全网功率平衡与网损核算"), 1)
    bal_brief = []
    for lbl, _, a in audits:
        dc_note = f"（含直流损耗 {_num(a['dc_loss_mw'], 3)} MW）" if a["dc_count"] else ""
        bal_brief.append(
            f"{_case_ref(lbl)}总有功发电 {_num(a['total_pg_mw'], 3)} MW、总有功负荷 {_num(a['total_pd_mw'], 3)} MW，"
            f"全网有功网损 {_num(a['total_loss_mw'], 3)} MW{dc_note}（网损率 {_num(a['loss_rate_pct'], 2)}%），"
            f"有功闭合残差 {_num(a['balance_error_mw'], 4)} MW"
        )
    doc.paragraph("；".join(bal_brief) + f"。详细有功与无功平衡统计列于表\u00a0{doc._table_no + 1}。", indent=True)
    t2_head = ["工况名称", "发电有功\n/MW", "负荷有功\n/MW", "有功网损\n/MW", "网损率\n/%", "平衡误差\n/MW", "发电无功\n/Mvar", "负荷无功\n/Mvar"]
    t2_rows = [
        [lbl, _num(a["total_pg_mw"], 3), _num(a["total_pd_mw"], 3), _num(a["total_loss_mw"], 3),
         _num(a["loss_rate_pct"], 2), _num(a["balance_error_mw"], 4),
         _num(a["total_qg_mvar"], 3), _num(a["total_qd_mvar"], 3)]
        for lbl, _, a in audits
    ]
    doc.table(
        t2_head, t2_rows, caption="全网有功与无功功率平衡表",
        align=["left", "right", "right", "right", "right", "right", "right", "right"],
        note="平衡误差 = 总发电 − 总负荷 − 交流支路损耗 − 并联支路损耗 − 直流损耗。",
    )
    tex_blocks.append(latex.booktabs_table(
        t2_head, t2_rows, caption="全网有功与无功功率平衡表", label="tab:power_balance",
        colspec="lrrrrrrr",
        note="平衡误差 = 总发电 - 总负荷 - 交流支路损耗 - 并联支路损耗 - 直流损耗。",
    ))

    # 3. 母线电压水平与合规校核
    sec += 1
    doc.heading(_sec_title(sec, "母线电压分布与偏移校核"), 1)
    v_sentences = []
    for lbl, _, a in audits:
        vmin = a["voltage_min"]
        vmax = a["voltage_max"]
        if vmin and vmax:
            v_desc = (
                f"{_case_ref(lbl)}实体母线电压介于 {_num(vmin['vm'], 4)} p.u.（{vmin['name']}）"
                f"至 {_num(vmax['vm'], 4)} p.u.（{vmax['name']}），合格率 {_num(a['voltage_pass_rate_pct'], 2)}%"
            )
            if a["voltage_violations"]:
                bad = "、".join(f"{v['name']}（{_num(v['vm'], 4)} p.u.，偏差 {_signed(v['dev_pct'], 2)}%）"
                                for v in a["voltage_violations"][:6])
                v_desc += f"，越限 {len(a['voltage_violations'])} 处：{bad}"
            v_sentences.append(v_desc)
    doc.paragraph(
        "依据 GB/T 12325-2008 分压等级校核稳态电压偏差（35 kV 及以上 ±5%，20 kV 及以下三相 ±7%，0.22 kV 单相 −10%～+7%，三绕组变压器虚拟星点不纳入统计）。"
        + ("；".join(v_sentences) + "。" if v_sentences else ""),
        indent=True,
    )
    t3_head = ["工况名称", "最高电压母线", "最高\n/p.u.", "最低电压母线", "最低\n/p.u.", "合格率\n/%", "越限数"]
    t3_rows = [
        [lbl,
         a["voltage_max"]["name"] if a["voltage_max"] else "—",
         _num(a["voltage_max"]["vm"], 4) if a["voltage_max"] else "—",
         a["voltage_min"]["name"] if a["voltage_min"] else "—",
         _num(a["voltage_min"]["vm"], 4) if a["voltage_min"] else "—",
         _num(a["voltage_pass_rate_pct"], 2),
         len(a["voltage_violations"])]
        for lbl, _, a in audits
    ]
    doc.table(
        t3_head, t3_rows, caption="母线电压质量统计（GB/T 12325-2008 参考限值）",
        align=["left", "left", "right", "left", "right", "right", "right"],
    )
    tex_blocks.append(latex.booktabs_table(
        t3_head, t3_rows, caption="母线电压质量统计（GB/T 12325-2008 参考限值）", label="tab:voltage_summary",
        colspec="llrlrrr",
    ))

    # 4. 详细潮流结果（保留与既有测试兼容的节标题结构）
    sec += 1
    if len(audits) == 1:
        doc.heading(_sec_title(sec, "详细潮流结果"), 1)
    else:
        doc.heading(_sec_title(sec, "各工况详细潮流结果"), 1)
    for idx, (lbl, res, a) in enumerate(audits, 1):
        if len(audits) > 1:
            doc.heading(f"{sec}.{idx} {lbl}", 2)
        notes_line = []
        if a["top_loaded_branches"]:
            top = a["top_loaded_branches"][0]
            notes_line.append(f"最重负载支路为 {top['id']}（负载率 {_num(top['load_pct'], 2)}%）")
        if a["max_loss_branch"]:
            ml = a["max_loss_branch"]
            notes_line.append(f"单支路最大有功损耗位于 {ml['id']}（{_num(ml['loss_mw'], 4)} MW）")
        if a["overloaded_branches"]:
            notes_line.append(f"负载率达到或超过 {load_limit_pct:g}% 的重载支路共 {len(a['overloaded_branches'])} 条")
        if notes_line:
            doc.paragraph(f"{_case_ref(lbl)}中，" + "，".join(notes_line) + "。", indent=True)

        buses_all = res.get("buses") or []
        bus_rows = [
            [(str(b.get("name") or b.get("id")) + ("（虚拟星点）" if b.get("virtual") else "")),
             _num(_bus_kv(b), 3), _num(b.get("vm"), 4),
             _num(b.get("deg"), 2), _num(b.get("pg"), 3), _num(b.get("qg"), 3),
             _num(b.get("pd"), 3), _num(b.get("qd"), 3)]
            for b in buses_all[:120]
        ]
        bus_note = f"共 {len(buses_all)} 条母线，表中列出前 120 条，全量明细见配套 Excel。" if len(buses_all) > 120 else None
        bus_head = ["母线", "U\n/kV", "U\n/p.u.", "相角\n/°", "Pg\n/MW", "Qg\n/Mvar", "Pd\n/MW", "Qd\n/Mvar"]
        doc.table(bus_head, bus_rows, caption=f"{lbl}母线电压与注入功率",
                  align=["left", "right", "right", "right", "right", "right", "right", "right"],
                  note=bus_note)
        tex_blocks.append(latex.booktabs_table(
            bus_head, bus_rows[:60], caption=f"{lbl}母线电压与注入功率", label=f"tab:bus_{idx}",
            colspec="lrrrrrrr",
            note=f"仅摘录前 60 条，全量见配套 Excel（共 {len(buses_all)} 条）。" if len(buses_all) > 60 else None,
        ))

        branches_all = res.get("branches") or []
        br_rows = [
            [br.get("id") or f"{br.get('i')}-{br.get('j')}", br.get("i"), br.get("j"),
             _num(br.get("pi"), 3), _num(br.get("qi"), 3),
             _num(br.get("pj"), 3), _num(br.get("qj"), 3), _num(br.get("loss"), 4)]
            for br in branches_all[:120]
        ]
        br_note = f"共 {len(branches_all)} 条支路，表中列出前 120 条，全量明细见配套 Excel。" if len(branches_all) > 120 else None
        br_head = ["支路", "首端", "末端", "Pi\n/MW", "Qi\n/Mvar", "Pj\n/MW", "Qj\n/Mvar", "损耗\n/MW"]
        doc.table(br_head, br_rows, caption=f"{lbl}支路潮流与损耗",
                  align=["left", "center", "center", "right", "right", "right", "right", "right"],
                  note=br_note)
        tex_blocks.append(latex.booktabs_table(
            br_head, br_rows[:60], caption=f"{lbl}支路潮流与损耗", label=f"tab:branch_{idx}",
            colspec="lccrrrrr",
            note=f"仅摘录前 60 条，全量见配套 Excel（共 {len(branches_all)} 条）。" if len(branches_all) > 60 else None,
        ))

        dc_all = res.get("dc_lines") or []
        if dc_all:
            dc_head = ["直流回路", "I 侧", "J 侧", "Pi_ac\n/MW", "Pj_ac\n/MW", "Id1\n/kA", "Id2\n/kA", "损耗\n/MW"]
            dc_rows = [
                [dc.get("id") or f"DC-{dc.get('i')}-{dc.get('j')}", dc.get("i"), dc.get("j"),
                 _num(dc.get("p_i_mw") if dc.get("p_i_mw") is not None else dc.get("pi_mw"), 3),
                 _num(dc.get("p_j_mw") if dc.get("p_j_mw") is not None else dc.get("pj_mw"), 3),
                 _num(dc.get("id1_ka"), 4), _num(dc.get("id2_ka"), 4), _num(dc.get("loss_mw"), 4)]
                for dc in dc_all[:120]
            ]
            dc_note = f"共 {len(dc_all)} 回直流，表中列出前 120 条，全量明细见配套 Excel。" if len(dc_all) > 120 else None
            doc.table(dc_head, dc_rows, caption=f"{lbl}直流线路潮流与损耗",
                      align=["left", "center", "center", "right", "right", "right", "right", "right"],
                      note=dc_note)
            tex_blocks.append(latex.booktabs_table(
                dc_head, dc_rows[:60], caption=f"{lbl}直流线路潮流与损耗", label=f"tab:dc_{idx}",
                colspec="lccrrrrr",
                note=f"仅摘录前 60 条，全量见配套 Excel（共 {len(dc_all)} 条）。" if len(dc_all) > 60 else None,
            ))

    # 5. 双工况对比 / 调压与无功补偿前后对比分析（按需生成）
    comparison_summary = None
    if len(audits) >= 2 and comparison_mode != "none":
        left_lbl, left_res, left_aud = audits[0]
        right_lbl, right_res, right_aud = audits[1]
        comparison_summary = _compare_pair(left_lbl, left_res, left_aud, right_lbl, right_res, right_aud)
        sec += 1
        if comparison_mode == "compensation":
            doc.heading(_sec_title(sec, "调压与无功补偿前后对比分析"), 1)
            lr_mw = comparison_summary["loss_reduction_mw"]
            lr_pct = comparison_summary["loss_reduction_pct"]
            if lr_mw >= 0:
                loss_change_txt = f"降低 {_num(lr_mw, 3)} MW，降损率 {_num(lr_pct, 2)}%"
            else:
                loss_change_txt = f"增加 {_num(-lr_mw, 3)} MW，增幅 {_num(-lr_pct, 2)}%"
            doc.paragraph(
                f"对比“{left_lbl}”与“{right_lbl}”两个已核对工况：系统最低母线电压由 "
                f"{_num(comparison_summary['vmin_before'], 4)} p.u. 变化至 {_num(comparison_summary['vmin_after'], 4)} p.u."
                f"（{_signed(comparison_summary['vmin_delta'], 4)} p.u.），电压合格率变化 "
                f"{_signed(comparison_summary['pass_rate_delta'], 2)} 个百分点；全网有功网损由 "
                f"{_num(comparison_summary['loss_before_mw'], 3)} MW 变化至 {_num(comparison_summary['loss_after_mw'], 3)} MW"
                f"（{loss_change_txt}）。",
                indent=True,
            )
            comp_head = ["指标", left_lbl, right_lbl, "变化量"]
            comp_rows = [
                ["最低母线电压 / p.u.", _num(comparison_summary["vmin_before"], 4), _num(comparison_summary["vmin_after"], 4), _signed(comparison_summary["vmin_delta"], 4)],
                ["最高母线电压 / p.u.", _num(comparison_summary["vmax_before"], 4), _num(comparison_summary["vmax_after"], 4), _signed(comparison_summary["vmax_delta"], 4)],
                ["电压合格率 / %", _num(comparison_summary["pass_rate_before"], 2), _num(comparison_summary["pass_rate_after"], 2), _signed(comparison_summary["pass_rate_delta"], 2)],
                ["电压越限母线数", comparison_summary["violations_before"], comparison_summary["violations_after"], comparison_summary["violations_after"] - comparison_summary["violations_before"]],
                ["全网有功网损 / MW", _num(comparison_summary["loss_before_mw"], 3), _num(comparison_summary["loss_after_mw"], 3), _signed(comparison_summary["loss_delta_mw"], 3)],
                ["有功降损率 / %", "—", "—", _num(comparison_summary["loss_reduction_pct"], 2)],
                ["发电总无功 / Mvar", _num(comparison_summary["q_gen_before"], 3), _num(comparison_summary["q_gen_after"], 3), _signed(comparison_summary["q_gen_after"] - comparison_summary["q_gen_before"], 3)],
                ["系统无功损耗 / Mvar", _num(comparison_summary["q_loss_before"], 3), _num(comparison_summary["q_loss_after"], 3), _signed(comparison_summary["q_loss_after"] - comparison_summary["q_loss_before"], 3)],
            ]
            doc.table(comp_head, comp_rows, caption="调压与无功补偿前后关键指标对比",
                      align=["left", "right", "right", "right"])
            tex_blocks.append(latex.booktabs_table(
                comp_head, comp_rows, caption="调压与无功补偿前后关键指标对比", label="tab:compensation_summary",
                colspec="lrrr",
            ))
        else:
            doc.heading(_sec_title(sec, "双工况运行特性对比"), 1)
            has_bus_d = bool(comparison_summary["bus_deltas"])
            has_br_d = bool(comparison_summary["branch_deltas"])
            if has_bus_d and has_br_d:
                ref_txt = f"各节点电压偏移与支路潮流变化列于表\u00a0{doc._table_no + 1}～表\u00a0{doc._table_no + 2}。"
            elif has_bus_d:
                ref_txt = f"各节点电压偏移变化列于表\u00a0{doc._table_no + 1}。"
            elif has_br_d:
                ref_txt = f"各支路潮流变化列于表\u00a0{doc._table_no + 1}。"
            else:
                ref_txt = "两工况之间未发现同编号可比实体节点或支路。"
            doc.paragraph(
                f"以“{left_lbl}”为基准对比“{right_lbl}”工况：全网有功网损变化 {_signed(comparison_summary['loss_delta_mw'], 3)} MW，"
                f"最低母线电压变化 {_signed(comparison_summary['vmin_delta'], 4)} p.u.。{ref_txt}",
                indent=True,
            )

        if comparison_summary["bus_deltas"]:
            bd_head = ["母线", f"{left_lbl} U/p.u.", f"{right_lbl} U/p.u.", "ΔU/p.u.", "ΔU/%"]
            bd_rows = [
                [r["name"], _num(r["vm_left"], 4), _num(r["vm_right"], 4), _signed(r["delta_vm"], 4), _signed(r["delta_pct"], 2)]
                for r in comparison_summary["bus_deltas"][:40]
            ]
            bd_cap = "调压/补偿前后母线电压变化对比" if comparison_mode == "compensation" else "双工况母线电压变化对比"
            doc.table(bd_head, bd_rows, caption=bd_cap, align=["left", "right", "right", "right", "right"])
            tex_blocks.append(latex.booktabs_table(
                bd_head, bd_rows[:30], caption=bd_cap, label="tab:bus_voltage_delta", colspec="lrrrr",
            ))
        if comparison_summary["branch_deltas"]:
            brd_head = ["支路", f"{left_lbl} Pi/MW", f"{right_lbl} Pi/MW", "ΔPi/MW", "Δ损耗/MW"]
            brd_rows = [
                [r["id"], _num(r["pi_left"], 3), _num(r["pi_right"], 3), _signed(r["delta_pi"], 3), _signed(r["delta_loss"], 4)]
                for r in comparison_summary["branch_deltas"][:40]
            ]
            brd_cap = "调压/补偿前后支路有功与网损对比" if comparison_mode == "compensation" else "双工况支路有功与网损对比"
            doc.table(brd_head, brd_rows, caption=brd_cap, align=["left", "right", "right", "right", "right"])
            tex_blocks.append(latex.booktabs_table(
                brd_head, brd_rows[:30], caption=brd_cap, label="tab:branch_flow_delta", colspec="lrrrr",
            ))

    # 6. N-1 开断静态安全校核与越限矩阵（按需生成）
    n1_matrix: list[dict] = []
    if n1_results:
        n1_matrix = _summarize_n1(n1_results, v_limits=v_limits, load_limit_pct=load_limit_pct)
        sec += 1
        doc.heading(_sec_title(sec, "N-1 开断静态安全校核"), 1)
        pass_n = sum(1 for r in n1_matrix if r["status"] == "通过")
        div_n = sum(1 for r in n1_matrix if not r["converged"])
        viol_n = len(n1_matrix) - pass_n - div_n
        doc.paragraph(
            f"共校核 {len(n1_matrix)} 项单一元件开断方式：通过 {pass_n} 项，越限 {viol_n} 项，不收敛 {div_n} 项。"
            f"各开断方式下的极值母线电压、最重负载支路及校核结论见表\u00a0{doc._table_no + 1}。",
            indent=True,
        )
        n1_head = ["开断元件", "收敛", "最低电压\n母线", "Umin\n/p.u.", "电压\n越限", "最重负载\n支路", "最大负载\n率/%", "结论"]
        n1_rows = [
            [r["outage"], "是" if r["converged"] else "否", r["min_bus"], _num(r["min_vm"], 4),
             r["v_violations"], r["max_branch"], _num(r["max_load_pct"], 2), r["status"]]
            for r in n1_matrix
        ]
        doc.table(
            n1_head, n1_rows, caption="N-1 开断静态安全越限矩阵",
            align=["left", "center", "left", "right", "right", "left", "right", "center"],
            note=f"支路重载阈值取 {load_limit_pct:g}%，电压限值依据 GB/T 12325-2008。",
        )
        tex_blocks.append(latex.booktabs_table(
            n1_head, n1_rows, caption="N-1 开断静态安全越限矩阵", label="tab:n1_matrix",
            colspec="lclrrlrc",
            note=f"支路重载阈值取 {load_limit_pct:g}%，电压限值依据 GB/T 12325-2008。",
        ))

    # 7. 原生导出潮流图（仅接受真实软件导出的 PNG / BMP / EMF / SVG）
    embedded_count = 0
    generated_pngs: list[str] = []
    if drawings:
        sec += 1
        doc.heading(_sec_title(sec, "系统接线图与潮流分布图"), 1)
        doc.paragraph("以下图纸均由电力系统仿真软件原生导出，未经人工或脚本重绘。", indent=True, keep_next=True)
        for d_idx, d in enumerate(drawings, 1):
            png_path, generated = _prepare_native_drawing(Path(d["path"]), dest, d_idx, drawing_dpi)
            if generated and png_path.name not in generated_pngs:
                generated_pngs.append(png_path.name)
            doc.image(png_path, caption=str(d.get("caption") or "原生导出潮流分布图"))
            embedded_count += 1

    doc_path = dest / "潮流计算分析报告.docx"
    doc.save(doc_path)

    tex_path = dest / "潮流计算三线表.tex"
    latex.write_tex_bundle(tex_blocks, tex_path, title=title)

    # Excel summary workbook with live formulas on the balance & comparison sheets
    book = excel.new_book()
    has_dc_any = any(a["dc_count"] > 0 for _, _, a in audits)
    bal_ws = book.create_sheet("功率平衡汇总")
    if has_dc_any:
        bal_ws.append([
            "工况", "总发电 MW", "总负荷 MW", "交流支路损耗 MW", "并联损耗 MW", "直流损耗 MW",
            "网损率 %", "平衡误差 MW",
            "总发电无功 Mvar", "总负荷无功 Mvar", "无功损耗 Mvar",
            "电压合格率 %", "越限母线数", "重载支路数", "结论",
        ])
        for r_idx, (lbl, _, a) in enumerate(audits, 2):
            bal_ws.append([
                excel.clean_text(lbl), a["total_pg_mw"], a["total_pd_mw"], a["branch_loss_mw"], a["shunt_loss_mw"], a["dc_loss_mw"],
                f"=IF(ABS(B{r_idx})>0.000001, (D{r_idx}+E{r_idx}+F{r_idx})/B{r_idx}*100, 0)",
                f"=B{r_idx}-C{r_idx}-D{r_idx}-E{r_idx}-F{r_idx}",
                a["total_qg_mvar"], a["total_qd_mvar"], a["total_loss_mvar"],
                a["voltage_pass_rate_pct"], len(a["voltage_violations"]), len(a["overloaded_branches"]),
                "通过" if a["ok"] else "需复核",
            ])
        excel.finish(bal_ws, formula_columns=("G", "H"))
    else:
        bal_ws.append([
            "工况", "总发电 MW", "总负荷 MW", "支路网损 MW", "并联损耗 MW", "网损率 %", "平衡误差 MW",
            "总发电无功 Mvar", "总负荷无功 Mvar", "无功损耗 Mvar",
            "电压合格率 %", "越限母线数", "重载支路数", "结论",
        ])
        for r_idx, (lbl, _, a) in enumerate(audits, 2):
            bal_ws.append([
                excel.clean_text(lbl), a["total_pg_mw"], a["total_pd_mw"], a["branch_loss_mw"], a["shunt_loss_mw"],
                f"=IF(ABS(B{r_idx})>0.000001, (D{r_idx}+E{r_idx})/B{r_idx}*100, 0)",
                f"=B{r_idx}-C{r_idx}-D{r_idx}-E{r_idx}",
                a["total_qg_mvar"], a["total_qd_mvar"], a["total_loss_mvar"],
                a["voltage_pass_rate_pct"], len(a["voltage_violations"]), len(a["overloaded_branches"]),
                "通过" if a["ok"] else "需复核",
            ])
        excel.finish(bal_ws, formula_columns=("F", "G"))

    if comparison_summary:
        cws = book.create_sheet("调压补偿前后对比" if comparison_mode == "compensation" else "双工况母线对比")
        cws.append([
            "母线",
            excel.clean_text(f"{comparison_summary['left_label']} U(pu)"),
            excel.clean_text(f"{comparison_summary['right_label']} U(pu)"),
            "ΔU(pu)", "ΔU(%)",
        ])
        for r_idx, row in enumerate(comparison_summary["bus_deltas"], 2):
            cws.append([
                excel.clean_text(row["name"]), row["vm_left"], row["vm_right"],
                f"=C{r_idx}-B{r_idx}", f"=(C{r_idx}-B{r_idx})*100",
            ])
        excel.finish(cws, formula_columns=("D", "E"))

    if n1_matrix:
        excel.sheet(book, "N-1越限矩阵", [
            ("开断元件", "outage"), ("收敛", "converged"), ("最低电压母线", "min_bus"),
            ("最低电压 pu", "min_vm"), ("最高电压母线", "max_bus"), ("最高电压 pu", "max_vm"),
            ("电压越限数", "v_violations"), ("最重负载支路", "max_branch"),
            ("最大负载率 %", "max_load_pct"), ("重载支路数", "overloaded_count"), ("结论", "status"),
        ], n1_matrix)

    for lbl, res, a in audits:
        bus_excel_rows = [dict(b, kv=_bus_kv(b)) for b in (res.get("buses") or [])]
        excel.sheet(book, _safe_sheet_name(book, lbl, "_母线"), [
            ("编号", "id"), ("名称", "name"), ("电压 pu", "vm"), ("电压 kV", "kv"),
            ("相角 °", "deg"), ("虚拟星点", "virtual"),
            ("Pg MW", "pg"), ("Qg Mvar", "qg"), ("Pd MW", "pd"), ("Qd Mvar", "qd"),
        ], bus_excel_rows)
        excel.sheet(book, _safe_sheet_name(book, lbl, "_支路"), [
            ("支路", "id"), ("类型", "kind"), ("首端", "i"), ("末端", "j"), ("回路", "circuit"),
            ("Pi MW", "pi"), ("Qi Mvar", "qi"), ("Pj MW", "pj"), ("Qj Mvar", "qj"),
            ("损耗 MW", "loss"), ("负载率 %", "load_pct"),
        ], res.get("branches") or [])
        if res.get("dc_lines"):
            dc_excel_rows = [
                dict(
                    dc,
                    p_i_mw=dc.get("p_i_mw") if dc.get("p_i_mw") is not None else dc.get("pi_mw"),
                    q_i_mvar=dc.get("q_i_mvar") if dc.get("q_i_mvar") is not None else dc.get("qi_mvar"),
                    p_j_mw=dc.get("p_j_mw") if dc.get("p_j_mw") is not None else dc.get("pj_mw"),
                    q_j_mvar=dc.get("q_j_mvar") if dc.get("q_j_mvar") is not None else dc.get("qj_mvar"),
                )
                for dc in res["dc_lines"]
            ]
            excel.sheet(book, _safe_sheet_name(book, lbl, "_直流"), [
                ("直流回路", "id"), ("I 侧", "i"), ("J 侧", "j"), ("回路", "circuit"),
                ("Pi_ac MW", "p_i_mw"), ("Qi_ac Mvar", "q_i_mvar"),
                ("Pj_ac MW", "p_j_mw"), ("Qj_ac Mvar", "q_j_mvar"),
                ("Id1 kA", "id1_ka"), ("Id2 kA", "id2_ka"), ("损耗 MW", "loss_mw"),
            ], dc_excel_rows)
        if a["voltage_violations"]:
            excel.sheet(book, _safe_sheet_name(book, lbl, "_越限"), [
                ("编号", "id"), ("名称", "name"), ("基准电压 kV", "base_kv"),
                ("电压 pu", "vm"), ("偏差 %", "dev_pct"), ("允许范围", "band"),
            ], a["voltage_violations"])

    xlsx_path = dest / "潮流计算汇总表.xlsx"
    book.save(xlsx_path)

    return dict(
        ok=all(a["ok"] for _, _, a in audits) and all(math.isfinite(a["balance_error_mw"]) for _, _, a in audits),
        cases=[dict(label=lbl, **a) for lbl, _, a in audits],
        comparison=comparison_summary,
        n1_summary=dict(
            total=len(n1_matrix),
            passed=sum(1 for r in n1_matrix if r["status"] == "通过"),
            violated=sum(1 for r in n1_matrix if r["converged"] and r["status"] != "通过"),
            diverged=sum(1 for r in n1_matrix if not r["converged"]),
        ) if n1_matrix else None,
        files=[doc_path.name, xlsx_path.name, tex_path.name, *generated_pngs],
        latex_file=tex_path.name,
        embedded_native_drawings=embedded_count,
        synthetic_diagrams_disabled=True,
    )
