"""Headless converter from PSASP pure-AC LF cards or grid.json models to IEC XIIDM 1.17 XML.

This module performs pure electrical data translation only (zero diagram drawing).
The generated `network.xiidm` can be solved and drawn headlessly by the real
industrial engine PowSyBl (`OpenLoadFlow` + `PowSyBl Diagram`) without opening
any desktop GUI window, and includes `psasp_to_powsybl_mapping.json` for strict
cross-engine result comparison via `psasp_compare`.
"""
from __future__ import annotations

import hashlib
import importlib.util
import math
import os
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from . import native
from .common import check, digest, save

XIIDM_NS = "http://www.powsybl.org/schema/iidm/1_17"
SLT_NS = "http://www.powsybl.org/schema/iidm/ext/slack_terminal/1_5"


def _fmt(value: float) -> str:
    if not math.isfinite(value):
        return "0.0"
    if abs(value) == 0.0:
        return "0.0"
    return f"{value:.8g}"


def _attr(text) -> str:
    return escape(str(text), {'"': "&quot;", "'": "&apos;"})


def _xml_id(raw: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(raw)).strip("_-") or "E"
    if not cleaned[0].isalpha() and cleaned[0] != "_":
        return f"N_{cleaned}"
    return cleaned


class _UniqueIdAllocator:
    """Deterministic XML ID sanitizer that guarantees uniqueness even when distinct raw IDs sanitize identically."""
    def __init__(self):
        self._raw_to_id: dict[str, str] = {}
        self._used: set[str] = set()

    def get(self, raw: str, *, prefix: str = "") -> str:
        key = f"{prefix}{raw}"
        if key in self._raw_to_id:
            return self._raw_to_id[key]
        base = _xml_id(key)
        cand = base
        if cand in self._used:
            tag = hashlib.sha256(key.encode("utf-8")).hexdigest()[:6]
            cand = f"{base}_{tag}"
            n = 2
            while cand in self._used:
                cand = f"{base}_{tag}_{n}"
                n += 1
        self._used.add(cand)
        self._raw_to_id[key] = cand
        return cand


def _voltage_band(nominal_kv: float, v35: tuple[float, float], v20: tuple[float, float]) -> tuple[float, float]:
    if nominal_kv >= 35.0:
        return nominal_kv * v35[0], nominal_kv * v35[1]
    if 0.0 < nominal_kv <= 0.3:
        return nominal_kv * 0.90, nominal_kv * 1.07
    return nominal_kv * v20[0], nominal_kv * v20[1]


class _UnionFind:
    def __init__(self, items):
        self.parent = {x: x for x in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


_POWSYBL_CHECK_CODE = (
    "import sys, pypowsybl as pp\n"
    "xml = sys.stdin.buffer.read().decode('utf-8')\n"
    "net = pp.network.load_from_string('network.xiidm', xml)\n"
    "if len(net.get_buses()) <= 0:\n"
    "    raise SystemExit('XIIDM 未包含任何母线')\n"
)


def _validate_with_powsybl(xml_text: str) -> tuple[bool, str | None]:
    if importlib.util.find_spec("pypowsybl") is None:
        return False, "当前环境未安装可选组件 pypowsybl，已跳过加载预检"
    env = os.environ.copy()
    env.setdefault("OPENBLAS_NUM_THREADS", "1")
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c", _POWSYBL_CHECK_CODE],
            input=xml_text.encode("utf-8"),
            capture_output=True,
            timeout=30,
            check=False,
            env=env,
        )
        if proc.returncode == 0:
            return True, None
        detail = (proc.stderr or proc.stdout).decode("utf-8", errors="replace").strip()
        tail = detail.splitlines()[-1] if detail else f"exit={proc.returncode}"
        return False, f"pypowsybl 加载预检失败：{tail}"
    except Exception as exc:  # pragma: no cover - surfaced explicitly
        return False, f"pypowsybl 加载预检失败：{exc}"


def _safe_band(val, default):
    if val is None:
        return default
    check(isinstance(val, (list, tuple)) and len(val) == 2
          and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in val)
          and 0.5 <= float(val[0]) < float(val[1]) <= 1.5,
          "电压限值须为 [vmin, vmax]（标幺值，0.5 ≤ vmin < vmax ≤ 1.5）")
    return (float(val[0]), float(val[1]))


def from_lf_folder(folder: Path, dest: Path, options: dict | None = None, *,
                   slg_path: Path | None = None) -> dict:
    """Convert a pure-AC PSASP LF.L* folder into standard XIIDM 1.17 + comparison mapping."""
    opts = dict(options or {})
    allowed = {"v_band_35kv", "v_band_20kv", "validate_load", "slg", "l5_layout"}
    check(set(opts) <= allowed, f"xiidm（LF 目录模式）只接受 {sorted(allowed)}")
    v35 = _safe_band(opts.get("v_band_35kv"), (0.95, 1.05))
    v20 = _safe_band(opts.get("v_band_20kv"), (0.93, 1.07))
    l5_layout = str(opts.get("l5_layout", "auto")).lower()
    check(l5_layout in ("auto", "4", "5"), "l5_layout 仅支持 auto、4 或 5")

    data, files, case = native._source(folder)
    nodes, elements = native._topology(data, case)
    base_mva = float(case["base_mva"])
    input_hash = native._input_hash(files)

    real_bus_ids = sorted(n for n in nodes if n > 0)
    check(real_bus_ids, "LF.L1 不含有效母线")
    virtual_ids = sorted(n for n in nodes if n < 0)

    # Group transformer-connected real buses into the same IEC Substation.
    uf = _UnionFind(real_bus_ids)
    tw2_rows = []
    tw3_groups: dict[int, list[tuple[tuple[int, int, int], list[str]]]] = {}
    for key, (flag, row) in sorted(elements[3].items()):
        if not flag:
            continue
        i, j, _cid = key
        r_pu, x_pu, tap = native._values(row, 4, 3, "LF.L3")
        tap = 1.0 if tap == 0.0 else tap
        if i < 0 or j < 0:
            star = i if i < 0 else j
            tw3_groups.setdefault(star, []).append((key, row))
        else:
            uf.union(i, j)
            tw2_rows.append((key, row, r_pu, x_pu, tap, "LF.L3", 0.0, None))

    tw3_entries = []
    for star, legs in sorted(tw3_groups.items()):
        check(len(legs) == 3, f"三绕组星点 {star} 的在运支路数须为 3，实际 {len(legs)}")
        real_ends = []
        raw_legs = []
        for key, row in legs:
            i, j, _ = key
            rb = j if i < 0 else i
            real_ends.append(rb)
            r_pu, x_pu, tap = native._values(row, 4, 3, "LF.L3")
            tap = 1.0 if tap == 0.0 else tap
            u_kv = float(nodes[rb][1])
            raw_legs.append((rb, key, i < 0, r_pu, x_pu, tap, u_kv))
        for rb in real_ends[1:]:
            uf.union(real_ends[0], rb)
        # IEC IIDM ThreeWindingsTransformer references ALL leg impedances (r1..x3) to star voltage ratedU0.
        # Sort highest voltage winding first so ratedU0 = max(u_kv).
        raw_legs.sort(key=lambda item: item[6], reverse=True)
        rated_u0 = raw_legs[0][6]
        z_base0 = rated_u0 * rated_u0 / base_mva
        leg_data = []
        for rb, key, star_on_i, r_pu, x_pu, tap, u_kv in raw_legs:
            # PSASP LF.L3 places impedance on I-side and ideal 1:tap ratio on J-side (Vj/Vi = tap at no-load).
            # IIDM leg has ideal ratio ratedU0/ratedUk on external side (Side 1) and Z on star side (Side 2):
            # - If real bus is I-side (star on J): ratedUk = u_kv / tap, Z_star = z_pu * tap^2 * Z_base0.
            # - If star is I-side (real bus on J): ratedUk = u_kv * tap, Z_star = z_pu * Z_base0.
            if star_on_i:
                rated_u = u_kv * tap
                z_scale = z_base0
            else:
                rated_u = u_kv / tap
                z_scale = z_base0 * (tap * tap)
            leg_data.append(dict(bus=rb, key=key, r=r_pu * z_scale, x=x_pu * z_scale,
                                 rated_u=rated_u, u_kv=u_kv))
        tw3_entries.append((star, rated_u0, leg_data))

    substations: dict[int, list[int]] = {}
    for b in real_bus_ids:
        substations.setdefault(uf.find(b), []).append(b)

    def _opt_num(row, idx):
        if len(row) <= idx or not row[idx].strip():
            return None
        try:
            v = native.number(row[idx].strip())
            return float(v) if math.isfinite(v) else None
        except Exception:
            return None

    # Parse active generators (LF.L5) and loads (LF.L6).
    l5_active_rows = []
    for idx, row in enumerate(native._rows(data, "LF.L5"), 1):
        flag = native._int(row[0])
        if not flag:
            continue
        bus_no = native._int(row[1])
        check(bus_no in nodes and bus_no > 0, f"LF.L5 第 {idx} 行引用了无效母线 {bus_no}")
        l5_active_rows.append((idx, bus_no, row))

    # Decide 4-col vs 5-col LF.L5 layout at file level to prevent per-row drift when 5-col qg falls in [0.5, 1.5].
    def _is_int_val(v):
        return v is not None and float(int(v)) == v

    if l5_layout == "5":
        use_5col = True
    elif l5_layout == "4":
        use_5col = False
    elif not l5_active_rows or any(len(r) < 7 for _, _, r in l5_active_rows):
        use_5col = False
    else:
        can_5 = all(
            _is_int_val(_opt_num(r, 2)) and _opt_num(r, 2) >= 1
            and _is_int_val(_opt_num(r, 3)) and _opt_num(r, 3) in (-1.0, 0.0, 1.0)
            and (_opt_num(r, 6) is not None and (0.0 <= _opt_num(r, 6) <= 2.0))
            for _, _, r in l5_active_rows
        )
        can_4 = all(
            _is_int_val(_opt_num(r, 2)) and _opt_num(r, 2) in (-1.0, 0.0, 1.0)
            and (_opt_num(r, 5) is not None and (0.0 <= _opt_num(r, 5) <= 2.0))
            for _, _, r in l5_active_rows
        )
        if can_5 and not can_4:
            use_5col = True
        elif can_4 and not can_5:
            use_5col = False
        elif can_5 and can_4:
            has_slack_4 = any(_opt_num(r, 2) == 0.0 for _, _, r in l5_active_rows)
            has_slack_5 = any(_opt_num(r, 3) == 0.0 for _, _, r in l5_active_rows)
            if has_slack_5 and not has_slack_4:
                use_5col = True
            elif has_slack_4 and not has_slack_5:
                use_5col = False
            else:
                v5_in = all(_opt_num(r, 6) is not None and 0.5 <= _opt_num(r, 6) <= 1.5 for _, _, r in l5_active_rows)
                v4_in = all(_opt_num(r, 5) is not None and 0.5 <= _opt_num(r, 5) <= 1.5 for _, _, r in l5_active_rows)
                if v5_in and not v4_in:
                    use_5col = True
                elif v4_in and not v5_in:
                    use_5col = False
                else:
                    check(False, "无法唯一自动判定 LF.L5 为 4 列还是 5 列布局，请显式传入 l5_layout='4' 或 '5'")
        else:
            use_5col = False

    gens_by_bus: dict[int, list[dict]] = {}
    slack_bus: int | None = None
    slack_gen_id: str | None = None
    for _idx, bus_no, row in l5_active_rows:
        col_ctrl = 3 if use_5col else 2
        col_pg = 4 if use_5col else 3
        ctrl = native._int(row[col_ctrl])
        pg_pu, qg_pu, v0_pu = native._values(row, col_pg, 3, "LF.L5")
        if v0_pu <= 0.0 or v0_pu > 2.0:
            v0_pu = 1.0
        gid = f"G{bus_no}_{len(gens_by_bus.get(bus_no, [])) + 1}"
        is_slack = ctrl == 0
        # In PSASP LF.L5: ctrl == 0 is slack (Vθ), ctrl < 0 (e.g. -1) is PV, ctrl > 0 (e.g. 1) is PQ.
        is_pv = ctrl <= 0
        pg_mw = pg_pu * base_mva
        qg_mvar = qg_pu * base_mva
        # Read Qmax/Qmin/Pmax/Pmin (columns after theta0: col_pg + 4..7) when explicitly populated.
        qmax_pu = _opt_num(row, col_pg + 4)
        qmin_pu = _opt_num(row, col_pg + 5)
        pmax_pu = _opt_num(row, col_pg + 6)
        pmin_pu = _opt_num(row, col_pg + 7)
        qmax = qmax_pu * base_mva if (qmax_pu is not None and qmin_pu is not None and qmax_pu >= qmin_pu) else 99999.0
        qmin = qmin_pu * base_mva if (qmax_pu is not None and qmin_pu is not None and qmax_pu >= qmin_pu) else -99999.0
        pmax = pmax_pu * base_mva if (pmax_pu is not None and pmin_pu is not None and pmax_pu >= pmin_pu) else 99999.0
        pmin = pmin_pu * base_mva if (pmax_pu is not None and pmin_pu is not None and pmax_pu >= pmin_pu) else -99999.0
        if is_slack and pmax == pmin:
            pmax, pmin = 99999.0, -99999.0
        if pg_mw > pmax:
            pmax = max(pmax, abs(pg_mw) * 1.5 + 100.0)
        if pg_mw < pmin:
            pmin = min(pmin, -abs(pg_mw) * 1.5 - 100.0)
        g = dict(id=gid, bus=bus_no, ctrl=ctrl, is_slack=is_slack,
                 reg=is_pv, pg=pg_mw, qg=qg_mvar,
                 min_p=pmin, max_p=pmax, min_q=qmin, max_q=qmax,
                 target_v=v0_pu * float(nodes[bus_no][1]))
        gens_by_bus.setdefault(bus_no, []).append(g)
        if is_slack and slack_bus is None:
            slack_bus = bus_no
            slack_gen_id = gid

    # Fallback: pick first generator as slack if none coded 0.
    if slack_bus is None and gens_by_bus:
        first_b = sorted(gens_by_bus)[0]
        slack_bus = first_b
        slack_gen_id = gens_by_bus[first_b][0]["id"]
        gens_by_bus[first_b][0]["reg"] = True
        gens_by_bus[first_b][0]["is_slack"] = True

    loads_by_bus: dict[int, list[dict]] = {}
    total_pd_mw = 0.0
    for idx, row in enumerate(native._rows(data, "LF.L6"), 1):
        flag = native._int(row[0])
        if not flag:
            continue
        bus_no = native._int(row[1])
        check(bus_no in nodes and bus_no > 0, f"LF.L6 第 {idx} 行引用了无效母线 {bus_no}")
        pl_pu, ql_pu = native._values(row, 4, 2, "LF.L6")
        lid = f"LD{bus_no}_{len(loads_by_bus.get(bus_no, [])) + 1}"
        loads_by_bus.setdefault(bus_no, []).append(dict(id=lid, p0=pl_pu * base_mva, q0=ql_pu * base_mva))
        total_pd_mw += pl_pu * base_mva

    # Estimate initial slack active power when zero so OpenLoadFlow's default
    # distributed-slack outer loop always converges cleanly.
    slack_est_note = None
    if slack_bus is not None and slack_gen_id is not None:
        other_pg = sum(
            g["pg"]
            for bl in gens_by_bus.values()
            for g in bl
            if g["id"] != slack_gen_id
        )
        for g in gens_by_bus.get(slack_bus, []):
            if g["id"] == slack_gen_id and abs(g["pg"]) < 1e-9 and abs(total_pd_mw - other_pg) > 1e-6:
                g["pg"] = round(total_pd_mw - other_pg, 4)
                if g["pg"] > g["max_p"]:
                    g["max_p"] = g["pg"] + 1000.0
                if g["pg"] < g["min_p"]:
                    g["min_p"] = g["pg"] - 1000.0
                slack_est_note = f"已为平衡节点 {slack_gen_id} 预估初始出力 {g['pg']} MW 以适配 OpenLoadFlow 分布式平衡"

    # Parse active AC lines (LF.L2) and same-bus shunts.
    lines_out = []
    shunts_by_bus: dict[int, list[dict]] = {}
    line_map: dict[str, str] = {}
    promoted_l2_notes: list[str] = []
    for key, (flag, row) in sorted(elements[2].items()):
        if not flag:
            continue
        i, j, cid = key
        r_pu, x_pu, b_half_pu = native._values(row, 4, 3, "LF.L2")
        u1 = float(nodes[i][1])
        u2 = float(nodes[j][1])
        z_base = u1 * u1 / base_mva
        if i == j:
            # Same-bus shunt branch: PSASP encodes shunt capacitors/reactors either
            # via series impedance (R + jX, negative X for capacitor) or via B/2.
            denom = r_pu * r_pu + x_pu * x_pu
            if denom > 1e-12:
                g_pu = r_pu / denom
                b_pu = -x_pu / denom + b_half_pu * 2.0
            else:
                g_pu = 0.0
                b_pu = b_half_pu * 2.0
            g_siemens = g_pu / z_base if abs(z_base) > 1e-12 else 0.0
            b_siemens = b_pu / z_base if abs(z_base) > 1e-12 else 0.0
            sh_id = f"SH{i}_{cid}"
            shunts_by_bus.setdefault(i, []).append(dict(id=sh_id, g=g_siemens, b=b_siemens))
            continue
        limit_a = None
        if len(row) > 13 and row[13].strip():
            try:
                imax_ka = float(native.number(row[13].strip()))
                if math.isfinite(imax_ka) and imax_ka > 0.0:
                    limit_a = imax_ka * 1000.0
            except Exception:
                limit_a = None
        if abs(u1 - u2) > 1e-3:
            # Cross-voltage branch encoded in LF.L2 -> emit as 2W transformer with non-colliding TL prefix
            uf.union(i, j)
            tw2_rows.append((key, row, r_pu, x_pu, 1.0, "LF.L2", b_half_pu, limit_a))
            promoted_l2_notes.append(f"LF.L2 跨压支路 L{i}_{j}_{cid}（{u1:g}/{u2:g} kV）已按双绕组变 TL{i}_{j}_{cid} 转换")
            continue
        lid = f"L{i}_{j}_{cid}"
        line_map[lid] = lid
        lines_out.append(dict(
            id=lid, i=i, j=j,
            r=r_pu * z_base, x=x_pu * z_base,
            b_half=(b_half_pu / z_base) if abs(z_base) > 1e-12 else 0.0,
            limit_a=limit_a,
        ))

    # Re-group substations in case a cross-voltage LF.L2 line was promoted to transformer.
    substations = {}
    for b in real_bus_ids:
        substations.setdefault(uf.find(b), []).append(b)

    # Index 2W and 3W transformers by substation root.
    tw2_by_sub: dict[int, list[dict]] = {}
    tx_map: dict[str, str] = {}
    for key, _row, r_pu, x_pu, tap, origin, b_half_pu, limit_a in tw2_rows:
        i, j, cid = key
        u1, u2 = float(nodes[i][1]), float(nodes[j][1])
        # Verified against real PSASP 7.4.1 TESTPRO (error < 1e-6): PSASP LF.L3 places
        # series impedance on Side I and ideal 1:tap ratio on Side J (Vj/Vi = tap at no-load).
        # Converting to IEC IIDM (ideal ratio on Side 1, Z on Side 2): ratedU1 = U1/tap,
        # ratedU2 = U2, Z_side2 = z_pu * tap^2 * (U2^2 / base_mva).
        z_base2 = (u2 * u2 / base_mva) * (tap * tap)
        tid = f"T{i}_{j}_{cid}" if origin == "LF.L3" else f"TL{i}_{j}_{cid}"
        if origin == "LF.L3":
            tx_map[tid] = tid
        b_siemens = (b_half_pu / z_base2) if (abs(b_half_pu) > 1e-12 and abs(z_base2) > 1e-12) else 0.0
        tw2_by_sub.setdefault(uf.find(i), []).append(dict(
            id=tid, i=i, j=j, r=r_pu * z_base2, x=x_pu * z_base2,
            b=b_siemens * 2.0, limit_a=limit_a,
            rated_u1=u1 / tap, rated_u2=u2,
        ))

    tw3_by_sub: dict[int, list[tuple[str, float, list[dict]]]] = {}
    for star, rated_u0, legs in tw3_entries:
        tid = f"T3_{abs(star)}"
        tw3_by_sub.setdefault(uf.find(legs[0]["bus"]), []).append((tid, rated_u0, legs))

    # Build clean IEC XIIDM 1.17 XML (zero external references).
    net_id = _xml_id(case.get("case_name") or folder.name or "PSASP_AC")
    xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<iidm:network xmlns:iidm="{XIIDM_NS}" xmlns:slt="{SLT_NS}" '
        f'id="{_attr(net_id)}" caseDate="2026-01-01T00:00:00.000Z" '
        'forecastDistance="0" sourceFormat="PSASP-LF" '
        'minimumValidationLevel="STEADY_STATE_HYPOTHESIS">',
    ]
    sub_ids, vl_ids = [], []
    for s_root, bus_list in sorted(substations.items()):
        sid = f"S{s_root}"
        sub_ids.append(sid)
        top_bus = max(sorted(bus_list), key=lambda bid: (float(nodes[bid][1]), -bid))
        sname = _attr(str(nodes[top_bus][0]).strip() or sid)
        xml.append(f'    <iidm:substation id="{sid}" name="{sname}">')
        for b in sorted(bus_list):
            vlid = f"VL{b}"
            vl_ids.append(vlid)
            nom_v = float(nodes[b][1])
            lo_v, hi_v = _voltage_band(nom_v, v35, v20)
            bname = _attr(str(nodes[b][0]).strip() or f"Bus{b}")
            xml.append(
                f'        <iidm:voltageLevel id="{vlid}" name="{bname}" nominalV="{_fmt(nom_v)}" '
                f'lowVoltageLimit="{_fmt(lo_v)}" highVoltageLimit="{_fmt(hi_v)}" '
                'topologyKind="BUS_BREAKER">'
            )
            xml.append('            <iidm:busBreakerTopology>')
            xml.append(f'                <iidm:bus id="B{b}" name="{bname}"/>')
            xml.append('            </iidm:busBreakerTopology>')
            for g in gens_by_bus.get(b, []):
                reg_str = "true" if g["reg"] else "false"
                tv_attr = f' targetV="{_fmt(g["target_v"])}"' if g["reg"] else ""
                xml.append(
                    f'            <iidm:generator id="{g["id"]}" energySource="OTHER" '
                    f'minP="{_fmt(g["min_p"])}" maxP="{_fmt(g["max_p"])}" voltageRegulatorOn="{reg_str}" '
                    f'targetP="{_fmt(g["pg"])}"{tv_attr} targetQ="{_fmt(g["qg"])}" '
                    f'bus="B{b}" connectableBus="B{b}">'
                )
                xml.append(
                    f'                <iidm:minMaxReactiveLimits minQ="{_fmt(g["min_q"])}" '
                    f'maxQ="{_fmt(g["max_q"])}"/>'
                )
                xml.append('            </iidm:generator>')
            for ld in loads_by_bus.get(b, []):
                xml.append(
                    f'            <iidm:load id="{ld["id"]}" loadType="UNDEFINED" '
                    f'p0="{_fmt(ld["p0"])}" q0="{_fmt(ld["q0"])}" '
                    f'bus="B{b}" connectableBus="B{b}"/>'
                )
            for sh in shunts_by_bus.get(b, []):
                xml.append(
                    f'            <iidm:shuntCompensator id="{sh["id"]}" sectionCount="1" '
                    f'voltageRegulatorOn="false" bus="B{b}" connectableBus="B{b}">'
                )
                g_attr = f' gPerSection="{_fmt(sh["g"])}"' if abs(sh.get("g", 0.0)) > 1e-12 else ""
                xml.append(
                    f'                <iidm:shuntLinearModel bPerSection="{_fmt(sh["b"])}"{g_attr} '
                    'maximumSectionCount="1"/>'
                )
                xml.append('            </iidm:shuntCompensator>')
            xml.append('        </iidm:voltageLevel>')
        for t in tw2_by_sub.get(s_root, []):
            b_attr = f' b="{_fmt(t["b"])}"' if abs(t.get("b", 0.0)) > 1e-12 else ""
            if t.get("limit_a"):
                xml.append(
                    f'        <iidm:twoWindingsTransformer id="{t["id"]}" '
                    f'r="{_fmt(t["r"])}" x="{_fmt(t["x"])}"{b_attr} '
                    f'ratedU1="{_fmt(t["rated_u1"])}" ratedU2="{_fmt(t["rated_u2"])}" '
                    f'voltageLevelId1="VL{t["i"]}" bus1="B{t["i"]}" connectableBus1="B{t["i"]}" '
                    f'voltageLevelId2="VL{t["j"]}" bus2="B{t["j"]}" connectableBus2="B{t["j"]}">'
                )
                xml.append(f'            <iidm:currentLimits1 permanentLimit="{_fmt(t["limit_a"])}"/>')
                xml.append(f'            <iidm:currentLimits2 permanentLimit="{_fmt(t["limit_a"])}"/>')
                xml.append('        </iidm:twoWindingsTransformer>')
            else:
                xml.append(
                    f'        <iidm:twoWindingsTransformer id="{t["id"]}" '
                    f'r="{_fmt(t["r"])}" x="{_fmt(t["x"])}"{b_attr} '
                    f'ratedU1="{_fmt(t["rated_u1"])}" ratedU2="{_fmt(t["rated_u2"])}" '
                    f'voltageLevelId1="VL{t["i"]}" bus1="B{t["i"]}" connectableBus1="B{t["i"]}" '
                    f'voltageLevelId2="VL{t["j"]}" bus2="B{t["j"]}" connectableBus2="B{t["j"]}"/>'
                )
        for tid, rated_u0, legs in tw3_by_sub.get(s_root, []):
            l1, l2, l3 = legs
            xml.append(
                f'        <iidm:threeWindingsTransformer id="{tid}" '
                f'r1="{_fmt(l1["r"])}" x1="{_fmt(l1["x"])}" ratedU1="{_fmt(l1["rated_u"])}" '
                f'r2="{_fmt(l2["r"])}" x2="{_fmt(l2["x"])}" ratedU2="{_fmt(l2["rated_u"])}" '
                f'r3="{_fmt(l3["r"])}" x3="{_fmt(l3["x"])}" ratedU3="{_fmt(l3["rated_u"])}" '
                f'ratedU0="{_fmt(rated_u0)}" '
                f'voltageLevelId1="VL{l1["bus"]}" bus1="B{l1["bus"]}" connectableBus1="B{l1["bus"]}" '
                f'voltageLevelId2="VL{l2["bus"]}" bus2="B{l2["bus"]}" connectableBus2="B{l2["bus"]}" '
                f'voltageLevelId3="VL{l3["bus"]}" bus3="B{l3["bus"]}" connectableBus3="B{l3["bus"]}"/>'
            )
        xml.append('    </iidm:substation>')

    for ln in lines_out:
        b_attr = ""
        if abs(ln["b_half"]) > 1e-12:
            b_attr = f' b1="{_fmt(ln["b_half"])}" b2="{_fmt(ln["b_half"])}"'
        if ln["limit_a"]:
            xml.append(
                f'    <iidm:line id="{ln["id"]}" r="{_fmt(ln["r"])}" x="{_fmt(ln["x"])}"{b_attr} '
                f'voltageLevelId1="VL{ln["i"]}" bus1="B{ln["i"]}" connectableBus1="B{ln["i"]}" '
                f'voltageLevelId2="VL{ln["j"]}" bus2="B{ln["j"]}" connectableBus2="B{ln["j"]}">'
            )
            xml.append(f'        <iidm:currentLimits1 permanentLimit="{_fmt(ln["limit_a"])}"/>')
            xml.append(f'        <iidm:currentLimits2 permanentLimit="{_fmt(ln["limit_a"])}"/>')
            xml.append('    </iidm:line>')
        else:
            xml.append(
                f'    <iidm:line id="{ln["id"]}" r="{_fmt(ln["r"])}" x="{_fmt(ln["x"])}"{b_attr} '
                f'voltageLevelId1="VL{ln["i"]}" bus1="B{ln["i"]}" connectableBus1="B{ln["i"]}" '
                f'voltageLevelId2="VL{ln["j"]}" bus2="B{ln["j"]}" connectableBus2="B{ln["j"]}"/>'
            )
    if slack_bus is not None and slack_gen_id is not None:
        xml.append(f'    <iidm:extension id="VL{slack_bus}">')
        xml.append(f'        <slt:slackTerminal id="{slack_gen_id}"/>')
        xml.append('    </iidm:extension>')
    xml.append('</iidm:network>')
    xml_text = "\n".join(xml) + "\n"

    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    xiidm_path = dest / "network.xiidm"
    xiidm_path.write_text(xml_text, encoding="utf-8")

    mapping = dict(
        reference=str(slack_bus if slack_bus is not None else real_bus_ids[0]),
        buses={str(b): f"B{b}" for b in real_bus_ids},
        lines=line_map,
        transformers=tx_map,
        tolerance=dict(kV=0.05, deg=0.1, MW=0.05, Mvar=0.05),
    )
    mapping_path = dest / "psasp_to_powsybl_mapping.json"
    save(mapping_path, mapping)

    files_out = [xiidm_path.name, mapping_path.name]
    positions_file = None
    slg_matched = 0
    if slg_path is not None:
        from . import slg as slg_mod

        pos_info = slg_mod.extract_bus_positions(Path(slg_path))
        by_no = {int(p["bus_no"]): p for p in pos_info["positions"]}
        # Only fall back to bus-name matching when the name is unique across both SLG and LF buses
        # to prevent stacking different voltage levels that share the same station name.
        slg_name_counts: dict[str, int] = {}
        for p in pos_info["positions"]:
            nm = str(p["name"]).strip()
            if nm:
                slg_name_counts[nm] = slg_name_counts.get(nm, 0) + 1
        lf_name_counts: dict[str, int] = {}
        for b in real_bus_ids:
            nm = str(nodes[b][0]).strip()
            if nm:
                lf_name_counts[nm] = lf_name_counts.get(nm, 0) + 1
        by_name = {
            str(p["name"]).strip(): p
            for p in pos_info["positions"]
            if str(p["name"]).strip() and slg_name_counts.get(str(p["name"]).strip()) == 1
        }
        matched_rows = []
        for b in real_bus_ids:
            bname = str(nodes[b][0]).strip()
            src_pos = by_no.get(b)
            if src_pos is None and bname and lf_name_counts.get(bname) == 1:
                src_pos = by_name.get(bname)
            if src_pos is not None:
                matched_rows.append(dict(
                    id=f"VL{b}",
                    bus_no=b,
                    name=bname or f"Bus{b}",
                    x=src_pos["x"],
                    y=src_pos["y"],
                    legend_shift_x=src_pos["legend_shift_x"],
                    legend_shift_y=src_pos["legend_shift_y"],
                    legend_connection_shift_x=src_pos["legend_connection_shift_x"],
                    legend_connection_shift_y=src_pos["legend_connection_shift_y"],
                ))
        if matched_rows:
            pos_path = dest / "nad_positions.json"
            save(pos_path, dict(
                source="psasp-slg-geometry",
                slg_name=Path(slg_path).name,
                scale=pos_info["scale"],
                matched_buses=len(matched_rows),
                total_buses=len(real_bus_ids),
                positions=matched_rows,
            ))
            positions_file = pos_path.name
            slg_matched = len(matched_rows)
            files_out.append(pos_path.name)

    loaded_ok, load_note = (False, None)
    if opts.get("validate_load", True):
        loaded_ok, load_note = _validate_with_powsybl(xml_text)

    notes = []
    if slack_est_note:
        notes.append(slack_est_note)
    notes.extend(promoted_l2_notes)
    if virtual_ids:
        notes.append(f"已将 {len(tw3_entries)} 台三绕组变压器（虚拟星点 {virtual_ids}）无损合并为 IEC threeWindingsTransformer")
    if positions_file:
        notes.append(f"已从 {Path(slg_path).name} 提取 {slg_matched}/{len(real_bus_ids)} 条母线真实几何坐标写入 {positions_file}")
    if load_note:
        notes.append(load_note)
    return dict(
        source="psasp-lf-to-xiidm",
        ok=True,
        input_hash=input_hash,
        xiidm_file=xiidm_path.name,
        xiidm_sha256=digest(xiidm_path),
        mapping_file=mapping_path.name,
        positions_file=positions_file,
        slg_matched_buses=slg_matched,
        substation_ids=sub_ids,
        voltage_level_ids=vl_ids,
        slack_bus=f"B{slack_bus}" if slack_bus is not None else None,
        counts=dict(
            buses=len(real_bus_ids),
            substations=len(sub_ids),
            lines=len(lines_out),
            transformers_2w=sum(len(v) for v in tw2_by_sub.values()),
            transformers_3w=len(tw3_entries),
            generators=sum(len(v) for v in gens_by_bus.values()),
            loads=sum(len(v) for v in loads_by_bus.values()),
            shunts=sum(len(v) for v in shunts_by_bus.values()),
        ),
        powsybl_load_verified=loaded_ok,
        files=files_out,
        notes=notes,
        synthetic_diagrams_disabled=True,
    )


def from_grid_model(model_path: Path, dest: Path, options: dict | None = None) -> dict:
    """Convert a validated grid.json/XLSX/CSV model into IEC XIIDM 1.17 for headless PowSyBl studies."""
    from .modeling import equipment, topology
    from .modeling.network import load_model

    opts = dict(options or {})
    allowed = {"mode", "v_band_35kv", "v_band_20kv", "validate_load"}
    check(set(opts) <= allowed, f"xiidm（电网模型模式）只接受 {sorted(allowed)}")
    v35 = _safe_band(opts.get("v_band_35kv"), (0.95, 1.05))
    v20 = _safe_band(opts.get("v_band_20kv"), (0.93, 1.07))

    m = load_model(model_path)
    report = topology.check_model(m)
    check(report["ok"], f"电网模型存在错误，禁止导出 XIIDM：{'；'.join(report['errors'][:5])}")
    mode_name = opts.get("mode")
    mode = next((x for x in m["modes"] if x["name"] == mode_name), None) if mode_name else m["modes"][0]
    check(mode is not None, f"未知运行方式：{mode_name}")
    on = topology.active(m, mode)
    base_mva = float(m["base_mva"])
    buses = {b["id"]: b for b in m["buses"]}
    active_branch_buses = (
        {ln["from"] for ln in on["lines"]}
        | {ln["to"] for ln in on["lines"]}
        | {t["hv"] for t in on["transformers"]}
        | {t["lv"] for t in on["transformers"]}
    )
    bus_ids = [b["id"] for b in m["buses"] if not b.get("internal") or b["id"] in active_branch_buses]

    # Group transformer-connected buses into substations.
    uf = _UnionFind(bus_ids)
    for t in on["transformers"]:
        uf.union(t["hv"], t["lv"])
    for t3 in on.get("transformers3", []):
        uf.union(t3["hv"], t3["mv"])
        uf.union(t3["hv"], t3["lv"])

    substations: dict[str, list[str]] = {}
    for bid in bus_ids:
        substations.setdefault(uf.find(bid), []).append(bid)

    bus_alloc = _UniqueIdAllocator()
    elem_alloc = _UniqueIdAllocator()
    sub_alloc = _UniqueIdAllocator()
    bus_xid = {bid: bus_alloc.get(str(bid)) for bid in bus_ids}

    gens_by_bus: dict[str, list[dict]] = {}
    slack_bus: str | None = None
    slack_gen_id: str | None = None
    for s in on["sources"]:
        gid = elem_alloc.get(str(s["id"]), prefix="SRC_")
        kv = float(buses[s["bus"]]["kv"])
        gens_by_bus.setdefault(s["bus"], []).append(
            dict(id=gid, reg=True, pg=0.0, qg=0.0, target_v=kv)
        )
        if slack_bus is None:
            slack_bus = s["bus"]
            slack_gen_id = gid
    for g in on["generators"]:
        gid = elem_alloc.get(str(g["id"]), prefix="GEN_")
        kv = float(buses[g["bus"]]["kv"])
        gens_by_bus.setdefault(g["bus"], []).append(
            dict(id=gid, reg=True, pg=float(g.get("p_mw", 0.0)), qg=0.0, target_v=kv)
        )
        if slack_bus is None:
            slack_bus = g["bus"]
            slack_gen_id = gid

    loads_by_bus: dict[str, list[dict]] = {}
    total_pd_mw = 0.0
    for ld in on["loads"]:
        loads_by_bus.setdefault(ld["bus"], []).append(
            dict(id=elem_alloc.get(str(ld["id"]), prefix="LD_"), p0=float(ld["p_mw"]), q0=float(ld["q_mvar"]))
        )
        total_pd_mw += float(ld["p_mw"])
    if slack_bus is not None and slack_gen_id is not None:
        other_pg = sum(
            g["pg"] for bl in gens_by_bus.values() for g in bl if g["id"] != slack_gen_id
        )
        for g in gens_by_bus.get(slack_bus, []):
            if g["id"] == slack_gen_id and abs(g["pg"]) < 1e-9 and abs(total_pd_mw - other_pg) > 1e-6:
                g["pg"] = round(total_pd_mw - other_pg, 4)

    # Note: topology.active() already expands grid-model 3-winding transformers into
    # an internal star bus plus three 2-winding legs in on["transformers"].
    tw2_by_sub: dict[str, list[dict]] = {}
    for t in on["transformers"]:
        z1 = equipment.transformer(t, base_mva)["z1"]
        u_hv, u_lv = float(buses[t["hv"]]["kv"]), float(buses[t["lv"]]["kv"])
        z_base2 = u_lv * u_lv / base_mva
        tid = elem_alloc.get(str(t["id"]), prefix="T_")
        tw2_by_sub.setdefault(uf.find(t["hv"]), []).append(dict(
            id=tid, hv=bus_xid[t["hv"]], lv=bus_xid[t["lv"]],
            r=z1.real * z_base2, x=z1.imag * z_base2, rated_u1=u_hv, rated_u2=u_lv,
        ))

    lines_out = []
    for ln in on["lines"]:
        z = equipment.line(ln, buses, base_mva)
        u_kv = float(buses[ln["from"]]["kv"])
        z_base = u_kv * u_kv / base_mva
        lid = elem_alloc.get(str(ln["id"]), prefix="L_")
        limit_a = float(ln["rated_a"]) if ln.get("rated_a") else None
        lines_out.append(dict(
            id=lid, i=bus_xid[ln["from"]], j=bus_xid[ln["to"]],
            r=z["z1"].real * z_base, x=z["z1"].imag * z_base,
            b_half=(z["b1"] / 2.0) / z_base if abs(z_base) > 1e-12 else 0.0,
            limit_a=limit_a,
        ))

    net_id = _xml_id(m["name"])
    xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<iidm:network xmlns:iidm="{XIIDM_NS}" xmlns:slt="{SLT_NS}" '
        f'id="{_attr(net_id)}" caseDate="2026-01-01T00:00:00.000Z" '
        'forecastDistance="0" sourceFormat="PSASP-GRID-MODEL" '
        'minimumValidationLevel="STEADY_STATE_HYPOTHESIS">',
    ]
    sub_ids, vl_ids = [], []
    for s_root, blist in sorted(substations.items()):
        sid = sub_alloc.get(str(s_root), prefix="S_")
        sub_ids.append(sid)
        top_bid = max(blist, key=lambda bid: float(buses[bid]["kv"]))
        sname = _attr(str(buses[top_bid]["name"]))
        xml.append(f'    <iidm:substation id="{sid}" name="{sname}">')
        for bid in blist:
            xid = bus_xid[bid]
            vlid = f"VL_{xid}"
            vl_ids.append(vlid)
            nom_v = float(buses[bid]["kv"])
            lo_v, hi_v = _voltage_band(nom_v, v35, v20)
            bname = _attr(str(buses[bid]["name"]))
            xml.append(
                f'        <iidm:voltageLevel id="{vlid}" name="{bname}" nominalV="{_fmt(nom_v)}" '
                f'lowVoltageLimit="{_fmt(lo_v)}" highVoltageLimit="{_fmt(hi_v)}" '
                'topologyKind="BUS_BREAKER">'
            )
            xml.append('            <iidm:busBreakerTopology>')
            xml.append(f'                <iidm:bus id="B_{xid}" name="{bname}"/>')
            xml.append('            </iidm:busBreakerTopology>')
            for g in gens_by_bus.get(bid, []):
                xml.append(
                    f'            <iidm:generator id="{g["id"]}" energySource="OTHER" '
                    f'minP="-99999.0" maxP="99999.0" voltageRegulatorOn="true" '
                    f'targetP="{_fmt(g["pg"])}" targetV="{_fmt(g["target_v"])}" targetQ="0.0" '
                    f'bus="B_{xid}" connectableBus="B_{xid}">'
                )
                xml.append('                <iidm:minMaxReactiveLimits minQ="-99999.0" maxQ="99999.0"/>')
                xml.append('            </iidm:generator>')
            for ld in loads_by_bus.get(bid, []):
                xml.append(
                    f'            <iidm:load id="{ld["id"]}" loadType="UNDEFINED" '
                    f'p0="{_fmt(ld["p0"])}" q0="{_fmt(ld["q0"])}" '
                    f'bus="B_{xid}" connectableBus="B_{xid}"/>'
                )
            xml.append('        </iidm:voltageLevel>')
        for t in tw2_by_sub.get(s_root, []):
            xml.append(
                f'        <iidm:twoWindingsTransformer id="{t["id"]}" '
                f'r="{_fmt(t["r"])}" x="{_fmt(t["x"])}" '
                f'ratedU1="{_fmt(t["rated_u1"])}" ratedU2="{_fmt(t["rated_u2"])}" '
                f'voltageLevelId1="VL_{t["hv"]}" bus1="B_{t["hv"]}" connectableBus1="B_{t["hv"]}" '
                f'voltageLevelId2="VL_{t["lv"]}" bus2="B_{t["lv"]}" connectableBus2="B_{t["lv"]}"/>'
            )
        xml.append('    </iidm:substation>')

    for ln in lines_out:
        b_attr = f' b1="{_fmt(ln["b_half"])}" b2="{_fmt(ln["b_half"])}"' if abs(ln["b_half"]) > 1e-12 else ""
        if ln["limit_a"]:
            xml.append(
                f'    <iidm:line id="{ln["id"]}" r="{_fmt(ln["r"])}" x="{_fmt(ln["x"])}"{b_attr} '
                f'voltageLevelId1="VL_{ln["i"]}" bus1="B_{ln["i"]}" connectableBus1="B_{ln["i"]}" '
                f'voltageLevelId2="VL_{ln["j"]}" bus2="B_{ln["j"]}" connectableBus2="B_{ln["j"]}">'
            )
            xml.append(f'        <iidm:currentLimits1 permanentLimit="{_fmt(ln["limit_a"])}"/>')
            xml.append(f'        <iidm:currentLimits2 permanentLimit="{_fmt(ln["limit_a"])}"/>')
            xml.append('    </iidm:line>')
        else:
            xml.append(
                f'    <iidm:line id="{ln["id"]}" r="{_fmt(ln["r"])}" x="{_fmt(ln["x"])}"{b_attr} '
                f'voltageLevelId1="VL_{ln["i"]}" bus1="B_{ln["i"]}" connectableBus1="B_{ln["i"]}" '
                f'voltageLevelId2="VL_{ln["j"]}" bus2="B_{ln["j"]}" connectableBus2="B_{ln["j"]}"/>'
            )
    if slack_bus is not None and slack_gen_id is not None:
        xml.append(f'    <iidm:extension id="VL_{bus_xid[slack_bus]}">')
        xml.append(f'        <slt:slackTerminal id="{slack_gen_id}"/>')
        xml.append('    </iidm:extension>')
    xml.append('</iidm:network>')
    xml_text = "\n".join(xml) + "\n"

    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    xiidm_path = dest / "network.xiidm"
    xiidm_path.write_text(xml_text, encoding="utf-8")

    loaded_ok, load_note = (False, None)
    if opts.get("validate_load", True):
        loaded_ok, load_note = _validate_with_powsybl(xml_text)

    notes = [f"导出运行方式：{mode['name']}"]
    if load_note:
        notes.append(load_note)
    return dict(
        source="grid-model-to-xiidm",
        ok=True,
        mode=mode["name"],
        xiidm_file=xiidm_path.name,
        xiidm_sha256=digest(xiidm_path),
        substation_ids=sub_ids,
        voltage_level_ids=vl_ids,
        slack_bus=f"B_{bus_xid[slack_bus]}" if slack_bus is not None else None,
        transformers_3w_original=len(m.get("transformers3", [])),
        counts=dict(
            buses=len(bus_ids),
            substations=len(sub_ids),
            lines=len(lines_out),
            transformers_2w=sum(len(v) for v in tw2_by_sub.values()),
            transformers_3w=0,
            generators=sum(len(v) for v in gens_by_bus.values()),
            loads=sum(len(v) for v in loads_by_bus.values()),
        ),
        powsybl_load_verified=loaded_ok,
        files=[xiidm_path.name],
        notes=notes,
        synthetic_diagrams_disabled=True,
    )
