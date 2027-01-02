"""Uniform pass/fail records for sensitivity and reach checks."""
from __future__ import annotations


def judge(name, value, required, *, unit="", higher=True, basis=""):
    margin = value - required if higher else required - value
    return dict(name=name, value=round(value, 3), actual=value, threshold=required, margin=margin,
                required=(">=" if higher else "<=") + f"{required:g}{unit}", ok=margin >= 0, basis=basis)


def summarize(results):
    rows = []
    for item in results:
        for kind in ("overcurrent", "zero_sequence", "distance", "transformer", "recloser",
                     "bus_differential", "pilot_differential"):
            block = item.get(kind)
            if not block:
                continue
            for stage in block.get("stages", []):
                for c in stage.get("checks", []):
                    row = dict(protection=item["id"], kind=block["name"], stage=stage["stage"],
                               key=stage.get("key"), check=c["name"], value=c["value"], required=c["required"],
                               ok=c["ok"], basis=c.get("basis", ""))
                    row.update({k: c[k] for k in ("actual", "threshold", "margin") if k in c})
                    if not c["ok"]:
                        _add_evidence(row, stage)
                    rows.append(row)
    return rows


def _add_evidence(row, stage):
    if "iset_ka" in stage:
        row["iset_ka"] = stage["iset_ka"]
    key = row["key"]
    if key in ("I2", "I02") or (key in ("I3", "I03") and row["check"] == "近后备灵敏系数"):
        row["where"] = stage.get("where")
        field = "I0_min_ka" if key.startswith("I0") else "Ik2_min_ka"
        row["measured_ka"] = stage.get("values", {}).get(field)
    if key in ("I1", "I01") and row["check"] == "最小保护范围":
        row["where"] = dict(mode=stage["range_min_mode"])
        row["quantity"] = "range_fraction"


def _near_sample(ctx, row):
    # When several modes give zero reach, show the least favourable measured current.
    p = ctx.prot[row["protection"]]
    kind, field = ("1ph", "i3i0_ka") if row["key"] == "I01" else ("2ph", "imax_ka")
    spot = ctx.along(p, 0.001)
    study = getattr(ctx, "study", None)
    modes = [m for m in ctx.protection_modes(p) if study is None or p.get("at") is None or study.energized(m, p["at"])]
    if not modes:
        return
    amps, mode = min((ctx.through(p, ctx.fault(m, spot, kind), field), m) for m in modes)
    row.update(where=dict(mode=mode, location=spot, type=kind), measured_ka=amps, sample_fraction=0.001)


def findings(ctx, failed):
    """Index the original failures, combining only the duplicated phase-I minimum reach check."""
    rows, ranges = [], {}
    for index, check in enumerate(failed, 1):
        if check.get("item") == "保护死区" and check["kind"] == "电流Ⅰ段" and check["upstream"] in ranges:
            ranges[check["upstream"]]["records"].append(index)
            continue
        row = dict(check, records=[index])
        if "upstream" in row:
            row.update(protection=row["upstream"], check=row["item"], basis=row["detail"])
        if row.get("quantity") == "range_fraction":
            if row["key"] == "I1":
                ranges[row["protection"]] = row
            if row.get("actual") == 0:
                _near_sample(ctx, row)
        rows.append(row)
    return rows
