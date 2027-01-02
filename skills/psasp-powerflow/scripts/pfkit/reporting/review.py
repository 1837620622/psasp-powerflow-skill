"""Views shared by the review workbook and calculation notes."""
from __future__ import annotations


def direction_rows(setting):
    for entry in setting["settings"]:
        review = entry.get("zero_sequence", {}).get("direction_review")
        if not review:
            continue
        where = review["controlling_where"]
        reach = review["forward_only_range_min"]
        conclusion = "方向假设待核，未改定值"
        if review["order_inverted"]:
            conclusion = "正向假设会造成Ⅰ、Ⅱ段倒置，未改定值"
        elif review["forward_max_ka"] is None:
            conclusion = "无可用正向样本，未改定值"
        yield dict(id=entry["id"], direction={True: "正向", False: "反向", None: "未知"}[review["controlling_forward"]],
                   **where, **review, percent=None if reach is None else 100 * reach, conclusion=conclusion)


def finding_rows(setting):
    for f in setting.get("findings", []):
        where = f.get("where") or {}
        scope = "本侧电流"
        if f.get("sample_fraction") is not None:
            scope = f"距保护端 {100 * f['sample_fraction']:g}%"
        elif f.get("measured_ka") is None:
            scope = None
        yield dict(f, mode=where.get("mode"), location=where.get("location"), fault=where.get("type"),
                   sample=scope, actual=f.get("actual", f.get("value")))


OPERATING_LABELS = {
    "OVERREACH": "越区", "RESTRAINED": "未越区", "UNAVAILABLE": "无可用测量", "NO_PICKUP": "未起动",
    "UNSELECTIVE": "误切健全元件", "NOT_CLEARED": "未确认切除", "SELECTIVE": "仅切故障线路",
    "NO_ZERO_SEQUENCE_PATH": "无零序通路（不适用）", "DEENERGIZED": "不带电（跳过）", "OUT_OF_SERVICE": "已停运（跳过）",
}


def operating_rows(setting, key):
    for r in setting.get(key, ()):
        yield dict(r, conclusion=OPERATING_LABELS[r["status"]])
