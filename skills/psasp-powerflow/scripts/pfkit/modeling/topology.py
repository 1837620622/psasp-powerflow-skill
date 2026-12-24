"""Islands, missing parameters, duplicate nodes and voltage level conflicts."""
from __future__ import annotations


def _find(parent, x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def active(model, mode=None):
    out = set(mode["out"]) if mode else set()
    pick = {}
    for kind in ("lines", "transformers", "sources", "generators", "loads"):
        pick[kind] = [x for x in model[kind] if x.get("in_service", True) and x["id"] not in out
                      and x["id"].split("#")[0] not in out and x.get("parent") not in out]
    return pick


def islands(model, mode=None):
    on = active(model, mode)
    parent = {b["id"]: b["id"] for b in model["buses"]}
    for x in on["lines"]:
        parent[_find(parent, x["from"])] = _find(parent, x["to"])
    for x in on["transformers"]:
        parent[_find(parent, x["hv"])] = _find(parent, x["lv"])
    groups = {}
    for b in model["buses"]:
        groups.setdefault(_find(parent, b["id"]), []).append(b["id"])
    fed = {x["bus"] for x in on["sources"] + on["generators"]}
    return [dict(buses=sorted(g), energized=bool(fed & set(g))) for g in groups.values()]


def check_model(model):
    errors, warnings = [], []
    buses = {b["id"]: b for b in model["buses"]}
    for x in model["lines"]:
        a, b = buses[x["from"]]["kv"], buses[x["to"]]["kv"]
        if abs(a - b) / max(a, b) > 0.1:
            errors.append(f"线路 {x['id']} 两端电压等级冲突 {a:g}/{b:g} kV")
        per_km = x["x1_ohm"] / x["length_km"]
        if not 0.05 <= per_km <= 0.6:
            warnings.append(f"线路 {x['id']} 单位正序电抗 {per_km:.3f} Ω/km 超出常见架空线和电缆范围")
        if x["x0_ohm"] < x["x1_ohm"]:
            warnings.append(f"线路 {x['id']} 零序电抗小于正序电抗，请核对参数")
    for t in model["transformers"]:
        if not t.get("parent") and buses[t["hv"]]["kv"] <= buses[t["lv"]]["kv"]:
            errors.append(f"变压器 {t['id']} 高压侧电压不高于低压侧")
    for t in model.get("transformers3", []):
        if min(t["star_uk_pct"].values()) < 0:
            warnings.append(f"三绕组变压器 {t['id']} 星形等值有负电抗 {t['star_uk_pct']}，属正常现象，请核对短路电压")
    seen = {}
    for x in model["lines"]:
        key = tuple(sorted((x["from"], x["to"])))
        seen.setdefault(key, []).append(x["id"])
    paired = {lid for m in model.get("mutuals", []) for lid in m["pair"]}
    for key, items in seen.items():
        if len(items) > 1 and not set(items) <= paired:
            warnings.append(f"母线 {key[0]} 与 {key[1]} 间有平行线路 {items}，未给零序互感 mutuals，按无互感计算")
    names = {}
    for b in [b for b in model["buses"] if not b.get("internal")]:
        names.setdefault(b["name"], []).append(b["id"])
    for name, items in names.items():
        if len(items) > 1:
            warnings.append(f"母线名称重复 {name}: {items}")
    connected = {x[k] for x in model["lines"] for k in ("from", "to")} | \
        {x[k] for x in model["transformers"] for k in ("hv", "lv")}
    for b in model["buses"]:
        if b["id"] not in connected and len(model["buses"]) > 1 and not b.get("internal"):
            warnings.append(f"母线 {b['id']} 没有连接任何支路")
    by_mode = []
    for mode in model["modes"]:
        # A disconnected three-winding star point alone is not a physical island.
        parts = [g for g in islands(model, mode) if any(not buses[b].get("internal") for b in g["buses"])]
        dead = [g["buses"] for g in parts if not g["energized"]]
        if dead and mode["kind"] == "maintenance":
            warnings.append(f"检修方式 {mode['name']} 下 {dead} 失电，短路计算跳过这些母线")
        elif dead:
            errors.append(f"运行方式 {mode['name']} 存在无电源孤岛 {dead}")
        by_mode.append(dict(mode=mode["name"], islands=len(parts), unenergized=dead))
    for p in model["protections"]:
        if "line" in p and p.get("ct") is None:
            warnings.append(f"保护 {p['id']} 未给 CT 变比，只给出一次值")
        if "overcurrent" in p["types"] and "line" in p and not p.get("max_load_a"):
            warnings.append(f"保护 {p['id']} 缺少最大负荷电流，电流Ⅲ段无法整定")
    return dict(ok=not errors, errors=errors, warnings=warnings, modes=by_mode,
                counts={k: len(model.get(k, [])) for k in ("buses", "lines", "mutuals", "transformers",
                                                            "transformers3", "sources", "generators", "loads",
                                                            "modes", "protections")})
