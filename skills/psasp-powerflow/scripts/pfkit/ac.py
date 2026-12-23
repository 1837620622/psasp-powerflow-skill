"""AC power flow, injection-positive convention. All public output uses MW/Mvar."""
from __future__ import annotations

import copy
import math

import numpy as np

from .common import Problem, check, fingerprint, number


def ident(value):
    check(isinstance(value, (str, int)) and not isinstance(value, bool), "编号应为字符串或整数")
    v = str(value).strip()
    check(0 < len(v) <= 64 and all(c.isprintable() for c in v), "编号为空、过长或包含控制字符")
    return v


def expand(case):
    """Convert three pair tests on a common base to a physical star equivalent."""
    check(isinstance(case, dict), "算例需为 JSON 对象")
    for name in ("buses", "branches", "three_winding"):
        items = case.get(name, [])
        check(isinstance(items, list) and all(isinstance(b, dict) for b in items), name+" 应为对象列表")
    d = copy.deepcopy(case)
    buses = d["buses"]
    branches = d.setdefault("branches", [])
    ids = {ident(b["id"]) for b in branches}
    for t in d.pop("three_winding", []):
        key = ident(t["id"])
        check(key not in ids, f"重复支路或变压器 {key}")
        ids.add(key)
        check(isinstance(t.get("enabled", True), bool), "enabled 必须是布尔值")
        if not t.get("enabled", True):
            continue
        uid = ident(t["id"])
        check(all(isinstance(t.get(key, []), list) for key in ("buses", "taps", "ratings")),
              "绕组编号、变比、容量须为列表")
        legs = [ident(i) for i in t["buses"]]
        check(len(set(legs)) == len(legs) == 3, f"{uid} 需要高、中、低三个不同端点")
        check(all(isinstance(t[z], list) and len(t[z]) == 2 for z in ("hm","hl","ml")),
              "绕组阻抗须给出 [r,x]")
        check(len(t.get("ratings", [0]*3)) == 3, "三绕组容量应有三个值")
        hm, hl, ml = [complex(*map(number, t[z])) for z in ("hm", "hl", "ml")]
        z = [(hm + hl - ml) / 2, (hm + ml - hl) / 2, (hl + ml - hm) / 2]
        taps = list(map(number, t.get("taps", [1, 1, 1])))
        check(len(taps) == 3 and min(taps) > 0, f"{uid} 分接比错误")
        zero = [k for k, v in enumerate(z) if abs(v) < 1e-11]
        check(len(zero) <= 1, f"{uid} 两个及以上零阻抗绕组不能等值")
        if zero:
            check(taps[zero[0]] == 1, "零阻抗臂变比须为 1，不能直接合并")
            mid = legs[zero[0]]
        else:
            mid = uid + ".N"
            buses.append(dict(id=mid, type="PQ", virtual=True, name=uid + " 星点"))
        for k, a in enumerate(legs):
            if k in zero:
                continue
            check(z[k].real > -1e-10, f"{uid} 星形臂电阻为负，请核对容量基准")
            branches.append({"id": uid + "." + "HML"[k], "from": a, "to": mid,
                             "kind": "3W", "group": uid, "r": max(0, z[k].real),
                             "x": z[k].imag, "tap": taps[k],
                             "rate": t.get("ratings", [0, 0, 0])[k]})
    return d


def prepare(case):
    d = expand(case)
    base = number(d["base_mva"])
    check(0 < base <= 1e6, "base_mva 越界")
    buses = d["buses"]
    check(2 <= len(buses) <= 500, "独立求解器支持 2 至 500 个等值节点")
    index = {}
    for i, b in enumerate(buses):
        key = ident(b["id"])
        check(key not in index, f"重复母线 {key}")
        b["id"] = key
        index[key] = i
        check(isinstance(b.get("type", "PQ"), str), "母线类型应为字符串")
        b["type"] = b.get("type", "PQ").upper()
        check(b["type"] in ("PQ", "PV", "SLACK"), "未知母线类型")
        for f, default in dict(vm=1, va=0, pd=0, qd=0, pg=0, qg=0, bs=0, gs=0,
                               qmin=-1e8, qmax=1e8, vmin=0.9, vmax=1.1).items():
            b[f] = number(b.get(f, default))
        check(0 < b["vmin"] < b["vmax"] and 0 < b["vm"] < 3, f"母线 {key} 电压设置异常")
        check(b["qmin"] <= b["qmax"], f"{key} 无功范围错误")
        if b.get("kv") is not None:
            b["kv"] = number(b["kv"])
            check(b["kv"] > 0, "基准电压必须大于 0")
    slack = [i for i, b in enumerate(buses) if b["type"] == "SLACK"]
    check(len(slack) == 1, "单连通系统只允许一个平衡母线")
    y = np.diag([(b["gs"] + 1j * b["bs"]) / base for b in buses])
    edges, ids = [], set()
    neigh = [set() for b in buses]
    for e in d["branches"]:
        key = ident(e["id"])
        check(key not in ids, f"重复支路 {key}")
        ids.add(key)
        e["id"] = key
        a, b = ident(e["from"]), ident(e["to"])
        check(a in index and b in index and a != b, f"{key} 支路端点错误")
        check(isinstance(e.get("enabled", True), bool), "enabled 必须是布尔值")
        if not e.get("enabled", True):
            continue
        i, j = index[a], index[b]
        neigh[i].add(j)
        neigh[j].add(i)
        z = complex(number(e.get("r", 0)), number(e["x"]))
        check(abs(z) >= 1e-10 and z.real >= 0, f"{key} 阻抗异常，禁止自动代入极小电抗")
        tap = number(e.get("tap", 1))
        check(0 < tap < 5, f"{key} 变比不是有效的标幺值")
        t = tap * np.exp(1j * math.radians(number(e.get("shift", 0))))
        yh = 0.5j * number(e.get("b", 0))
        a11, a12 = (1 / z + yh) / abs(t)**2, -1 / (z * t.conjugate())
        a21, a22 = -1 / (z * t), 1 / z + yh
        y[i, i] += a11
        y[i, j] += a12
        y[j, i] += a21
        y[j, j] += a22
        rate = number(e.get("rate", 0))
        check(rate >= 0, "额定容量不能为负")
        edges.append((e, i, j, a11, a12, a21, a22, rate))
    visit, todo = set(slack), list(slack)
    while todo:
        nxt = neigh[todo.pop()] - visit
        todo.extend(nxt)
        visit.update(nxt)
    islands = [b["id"] for i, b in enumerate(buses) if i not in visit]
    check(not islands, f"ISLAND 无平衡电源孤岛 {islands}")
    return base, buses, y, edges, slack[0]


def solve(case, *, tol=1e-9, max_iter=35):
    """Polar, damped Newton iterations. Enforce Q bounds with reversible PV/PQ switching."""
    base, buses, y, edges, slack = prepare(case)
    check(1e-12 <= tol <= 1e-6 and 1 <= max_iter <= 200, "收敛精度或迭代次数越界")
    def vec(k):
        return np.array([b[k] for b in buses], dtype=float)

    theta, vm = np.deg2rad(vec("va")), vec("vm")
    p = (vec("pg") - vec("pd")) / base
    q = (vec("qg") - vec("qd")) / base
    pv = {k for k, b in enumerate(buses) if b["type"] == "PV"}
    non = np.array([i for i in range(len(buses)) if i != slack], dtype=int)
    steps, active, visited = [], {}, set()
    iterations = 0

    def score(a, m):
        v = m * np.exp(1j * a)
        s = v * np.conj(y @ v)
        gap = np.r_[p[non] - s.real[non], q[pq] - s.imag[pq]]
        return v, s, gap, float(np.max(np.abs(gap)))

    for _ in range(4 * len(pv) + 2):
        state = tuple(sorted((i, item["q_after"]) for i, item in active.items()))
        check(state not in visited, "PV/PQ 限值切换循环，未找到一致解")
        visited.add(state)
        pq = np.array([i for i in non if i not in pv], dtype=int)
        for k in range(max_iter + 1):
            v, s, gap, err = score(theta, vm)
            worst = np.r_[non, pq][int(np.argmax(abs(gap)))]
            steps.append(dict(iteration=len(steps), mismatch_pu=err, bus=buses[worst]["id"]))
            if err < tol:
                break
            check(k < max_iter and math.isfinite(err), f"未收敛，最大失配 {err:.3g} pu")
            c = v[:, None] * np.conj(y * v[None, :])
            da = 1j * (np.diag(s) - c)
            dm = (np.diag(s) + c) / vm[None, :]
            jac = np.block([[da.real[np.ix_(non, non)], dm.real[np.ix_(non, pq)]],
                            [da.imag[np.ix_(pq, non)], dm.imag[np.ix_(pq, pq)]]])
            try:
                dx = np.linalg.solve(jac, gap)
            except np.linalg.LinAlgError as exc:
                raise Problem("奇异雅可比矩阵，请检查孤岛与支路阻抗") from exc
            for alpha in 0.5 ** np.arange(12):
                a, m = theta.copy(), vm.copy()
                a[non] += alpha * dx[:len(non)]
                m[pq] += alpha * dx[len(non):]
                if m.min() > 0.02 and m.max() < 3 and score(a, m)[3] < err:
                    iterations += 1
                    theta, vm = a, m
                    break
            else:
                raise Problem(f"未收敛，阻尼步长耗尽，检查 {buses[worst]['id']} 附近的功率与参数")
        violations = []
        for i in sorted(pv):
            b = buses[i]
            qnow = float(s[i].imag * base + b["qd"])
            target = min(b["qmax"], max(b["qmin"], qnow))
            if abs(target - qnow) > 1e-6:
                violations.append((abs(target - qnow), i, target, qnow))
        if violations:
            # Resolve one controller at a time. Neighbouring units can leave saturation.
            _, i, target, before = max(violations)
            active[i] = dict(bus=buses[i]["id"], q_before=before, q_after=target)
            q[i] = (target - buses[i]["qd"]) / base
            pv.remove(i)
            continue
        release = []
        for i, record in active.items():
            b = buses[i]
            if b["qmin"] == b["qmax"]:
                continue
            sign = 1 if record["q_after"] == b["qmax"] else -1
            err_v = sign * (vm[i] - b["vm"])
            if err_v > 1e-7:
                release.append((err_v, i))
        if not release:
            break
        _, i = max(release)
        pv.add(i)
        del active[i]
        vm[i] = buses[i]["vm"]
    else:
        raise Problem("PV/PQ 限值切换次数过多")
    changes = list(active.values())

    flows, bal = [], np.zeros(len(buses), complex)
    for e, i, j, aa, ab, ba, bb, rate in edges:
        si = base * v[i] * (aa * v[i] + ab * v[j]).conjugate()
        sj = base * v[j] * (ba * v[i] + bb * v[j]).conjugate()
        bal[i] += si
        bal[j] += sj
        flows.append(dict(id=e["id"], i=buses[i]["id"], j=buses[j]["id"],
                          kind=e.get("kind", "line"), pi=float(si.real), qi=float(si.imag),
                          pj=float(sj.real), qj=float(sj.imag), loss=float((si+sj).real),
                          load_pct=float(100*max(abs(si), abs(sj))/rate) if rate else None))
    mismatch = abs(bal + (vec("gs") - 1j * vec("bs")) * vm**2 - s * base)
    check(max(mismatch) < max(1e-6, base * 1e-9), "支路回代不平衡")
    rows = []
    warnings = []
    for i, b in enumerate(buses):
        kv = b.get("kv")
        row = dict(id=b["id"], name=b.get("name", b["id"]), base_kv=kv, vm=float(vm[i]),
                   kv=float(vm[i]*kv) if kv else None, deg=float(np.rad2deg(theta[i])),
                   type="SLACK" if i == slack else "PV" if i in pv else "PQ",
                   pg=float(s.real[i] * base + b["pd"]), qg=float(s.imag[i] * base + b["qd"]),
                   pd=b["pd"], qd=b["qd"], vmin=b["vmin"], vmax=b["vmax"],
                   virtual=bool(b.get("virtual")))
        if not row["virtual"] and not b["vmin"] <= vm[i] <= b["vmax"]:
            warnings.append(f"母线 {b['id']} 电压越限")
        if i == slack and not b["qmin"]-1e-6 <= row["qg"] <= b["qmax"]+1e-6:
            warnings.append(f"平衡机 {b['id']} 无功越限")
        rows.append(row)
    warnings += [f"支路 {f['id']} 过载" for f in flows if (f["load_pct"] or 0) > 100.000001]
    loss = sum(e["loss"] for e in flows)
    shunts = float(vec("gs") @ (vm**2))
    balance = sum(b["pg"]-b["pd"] for b in rows) - loss - shunts
    check(abs(balance) <= 1e-5, "有功网损回算不符")
    return dict(source="independent-ac", title=case.get("title", "交流潮流"), converged=True,
                base_mva=base, input_hash=fingerprint(case), buses=rows, branches=flows,
                summary=dict(loss_mw=loss, shunt_mw=shunts, residual_mw=balance,
                             max_mismatch_pu=err, iterations=iterations,
                             min_vm=min(b["vm"] for b in rows if not b["virtual"]),
                             max_vm=max(b["vm"] for b in rows if not b["virtual"])),
                warnings=warnings, trace=steps, q_limits=changes)


def perturb(case, factor=1.0, outages=()):
    d = copy.deepcopy(case)
    factor = number(factor)
    check(0 <= factor <= 10, "负荷系数应在 0 至 10 之间")
    for b in d["buses"]:
        for k in ("pd", "qd"):
            b[k] = factor * number(b.get(k, 0))
    todo = set(map(ident, outages))
    for e in d.get("branches", []) + d.get("three_winding", []):
        if ident(e["id"]) in todo:
            e["enabled"] = False
            todo.remove(ident(e["id"]))
    check(not todo, "开断对象不存在")
    return d


def scenarios(case, factors, outages, n1):
    check(isinstance(n1, bool) and isinstance(factors, list) and isinstance(outages, list),
          "负荷系数、开断组合应为列表，n1 应为布尔值")
    check(all(isinstance(group, list) and group and len(set(map(ident, group))) == len(group)
              for group in outages), "开断组合须为非空编号列表的列表")
    solve(case)
    cases = [(f"x{number(f):g}", f, []) for f in factors]
    if n1:
        outages = list(outages) + [[str(e["id"])] for e in
                   case.get("branches", []) + case.get("three_winding", []) if e.get("enabled", True)]
    cases += [("out " + " + ".join(map(str, a)), 1, a) for a in outages]
    check(0 < len(cases) <= 500, "场景数量需要在 1 至 500 之间")
    results = []
    for name, ratio, out in cases:
        try:
            r = solve(perturb(case, ratio, out))
            results.append(dict(case=name, status="LIMIT" if r["warnings"] else "OK",
                                **r["summary"], detail=" / ".join(r["warnings"])))
        except Problem as exc:
            results.append(dict(case=name, status="ISLAND" if str(exc).startswith("ISLAND")
                                else "FAILED", detail=str(exc)))
    return results
