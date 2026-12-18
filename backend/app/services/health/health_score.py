import re
from datetime import date
from decimal import Decimal, InvalidOperation

from app.services.platform import data_store


_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
_INTERVAL = re.compile(rf"^\s*({_NUMBER})\s*(?:~|～|至|—|-)\s*({_NUMBER})\s*$")
_UPPER_BOUND = re.compile(rf"^\s*(<=|<|≤)\s*({_NUMBER})\s*$")
_LOWER_BOUND = re.compile(rf"^\s*(>=|>|≥)\s*({_NUMBER})\s*$")
_DISCLAIMER = "仅统计每项最近一次已确认结果，且报告提供了数值、单位和参考范围的指标；这是参考范围内率，不代表整体健康状况或医学诊断。"


def _number(value: str) -> Decimal | None:
    try:
        parsed = Decimal(value.strip())
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _in_reference_range(value: str, reference: str) -> bool | None:
    actual = _number(value)
    if actual is None:
        return None

    interval = _INTERVAL.fullmatch(reference)
    if interval:
        lower, upper = _number(interval.group(1)), _number(interval.group(2))
        if lower is None or upper is None or lower > upper:
            return None
        return lower <= actual <= upper

    upper_bound = _UPPER_BOUND.fullmatch(reference)
    if upper_bound:
        limit = _number(upper_bound.group(2))
        if limit is None:
            return None
        return actual <= limit if upper_bound.group(1) in ("<=", "≤") else actual < limit

    lower_bound = _LOWER_BOUND.fullmatch(reference)
    if lower_bound:
        limit = _number(lower_bound.group(2))
        if limit is None:
            return None
        return actual >= limit if lower_bound.group(1) in (">=", "≥") else actual > limit

    return None


def calculate_reference_range_score(records: list[dict]) -> dict:
    latest: dict[tuple[str, str], dict] = {}
    confirmed = sorted(
        (record for record in records if str(record.get("status", "")).strip() in ("已确认", "confirmed")),
        key=lambda record: (str(record.get("date", "")), str(record.get("id", ""))),
        reverse=True,
    )
    for record in confirmed:
        for item in record.get("items", []):
            label = str(item.get("label", "")).strip()
            if not label:
                continue
            unit = str(item.get("unit", "")).strip()
            key = (label.casefold(), re.sub(r"\s+", "", unit).casefold())
            latest.setdefault(key, {**item, "label": label, "unit": unit, "date": str(record.get("date", ""))})

    scored_items = []
    unscored_items = []
    for item in latest.values():
        value = str(item.get("value", "")).strip()
        reference = str(item.get("reference", "")).strip()
        reasons = []
        if not value:
            reasons.append("缺少数值")
        elif _number(value) is None:
            reasons.append("结果不是可比较的数值")
        if not item["unit"]:
            reasons.append("缺少单位")
        if not reference:
            reasons.append("缺少参考范围")
        try:
            date.fromisoformat(item["date"][:10])
        except (TypeError, ValueError):
            reasons.append("缺少有效检测日期")

        within_range = None if reasons else _in_reference_range(value, reference)
        if within_range is None and not reasons:
            reasons.append("参考范围格式无法解析")
        if reasons:
            unscored_items.append({"label": item["label"], "date": item["date"], "reason": "、".join(reasons)})
            continue

        scored_items.append({
            "label": item["label"],
            "value": value,
            "unit": item["unit"],
            "reference": reference,
            "date": item["date"],
            "within_range": within_range,
        })

    in_range_count = sum(1 for item in scored_items if item["within_range"])
    scored_count = len(scored_items)
    return {
        "score": round(in_range_count * 100 / scored_count) if scored_count else None,
        "available": scored_count > 0,
        "scored_count": scored_count,
        "in_range_count": in_range_count,
        "out_of_range_count": scored_count - in_range_count,
        "latest_count": len(latest),
        "unscored_count": len(unscored_items),
        "items": scored_items,
        "unscored_items": unscored_items,
        "disclaimer": _DISCLAIMER,
    }


def get_reference_range_score(owner_id: str) -> dict:
    if not owner_id:
        return calculate_reference_range_score([])
    return calculate_reference_range_score(data_store.list_records(owner_id))
