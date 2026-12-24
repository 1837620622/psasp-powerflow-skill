"""Uniform pass/fail records for sensitivity and reach checks."""
from __future__ import annotations


def judge(name, value, required, *, unit="", higher=True, basis=""):
    ok = value >= required if higher else value <= required
    return dict(name=name, value=round(value, 3), required=(">=" if higher else "<=") + f"{required:g}{unit}",
                ok=bool(ok), basis=basis)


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
                    rows.append(dict(protection=item["id"], kind=block["name"], stage=stage["stage"],
                                     check=c["name"], value=c["value"], required=c["required"],
                                     ok=c["ok"], basis=c.get("basis", "")))
    return rows
