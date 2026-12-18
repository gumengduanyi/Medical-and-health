from __future__ import annotations

import math
import re
from typing import Any

from app.services.medicines.medicine_ocr_regions import associated_strength


_MEDICINE_LABELS = {
    "药品名称": ("药品名称", "藥品名稱", "药品名", "藥品名", "中文品名", "英文品名", "drug name", "medicine name", "product name"),
    "通用名称": ("通用名称", "通用名稱", "通用名", "generic name"),
    "商品名称": ("商品名称", "商品名稱", "商品名", "brand name", "trade name"),
    "规格": ("规格", "規格", "strength", "specification", "concentration"),
    "用法用量": ("用法用量", "dosage and administration", "directions for use"),
    "用法": ("用法", "directions"),
    "用量": ("用量", "dosage"),
    "有效期": ("有效期至", "有效期限", "有效期", "expiry date", "expiration date", "expiry", "expires", "exp. date", "exp date", "exp"),
    "生产日期": ("生产日期", "生產日期", "製造日期", "制造日期", "manufacturing date", "mfg. date", "mfg date", "mfg"),
    "批准文号": ("批准文号", "批准文號", "許可證字號", "许可证字号", "藥品許可證字號", "approval no", "approval number", "registration no", "registration number", "licence no", "license no"),
    "生产厂家": ("生产厂家", "生產廠家", "製造廠", "制造厂", "manufacturer", "manufactured by"),
    "生产企业": ("生产企业", "生產企業"),
    "制造商": ("制造商", "製造商"),
    "上市许可持有人": ("上市许可持有人", "上市許可持有人", "marketing authorisation holder", "marketing authorization holder"),
    "委托生产企业": ("委托生产企业", "委託生產企業"),
    "批号": ("产品批号", "產品批號", "批号", "批號", "batch number", "batch no", "lot number", "lot no", "lot"),
}
_MEDICINE_ALIAS = {re.sub(r"\s+", "", alias).casefold(): label
                   for label, aliases in _MEDICINE_LABELS.items() for alias in aliases}
_MEDICINE_LABEL_PATTERN = re.compile(
    r"(?<![A-Za-z\u4e00-\u9fff])(?:" + "|".join(
        re.escape(alias).replace(r"\ ", r"\s+") + (r"(?=[\s:：.]|$)" if alias.isascii() else "")
        + (r"(?!\s+form\b)" if alias == "dosage" else "")
        for alias in sorted((a for values in _MEDICINE_LABELS.values() for a in values), key=len, reverse=True)
    ) + r")\.?", re.IGNORECASE,
)
_MEDICINE_AMOUNT = r"\d+(?:[.,]\d+)?\s*(?:mcg|mg|[μµu]g|gm|g|ml|c\.?c\.?|毫克|微克|公克|克|毫升|%)(?=$|[^A-Za-z]|[xX]\s*\d)"
_MEDICINE_STRENGTH = re.compile(
    rf"{_MEDICINE_AMOUNT}(?:\s*/\s*(?:{_MEDICINE_AMOUNT}|\d*\s*(?:ml|片|粒|錠|tablet|capsule)))?"
    r"(?:\s*[×x*]\s*\d+\s*(?:片|粒|錠|袋|瓶|支|包|tablets?|capsules?)?)?", re.IGNORECASE,
)
_MEDICINE_CONTEXT = re.compile(
    r"用法|用量|注意|禁忌|成分|每\s*\d|本品|含有|不良反|保存|贮藏|貯藏|生产|生產|製造|制造|印刷|送審|校[对對]|版面|地址|"
    r"\b(?:ingredients?|contains?|each|dosage|directions?|adults?|children|take|storage|warning|manufactur\w*|pharmaceutical|laboratories|expiry|exp|gmp)\b",
    re.IGNORECASE,
)
_MEDICINE_FORM = re.compile(
    r"(?:肠溶片|腸溶片|缓释片|緩釋片|缓释錠|緩釋錠|胶囊|膠囊|颗粒|顆粒|口服液|注射液|滴眼液|浣肠液|浣腸液|软膏|軟膏|乳膏|片|錠|丸|散|液|油)$"
)
_MEDICINE_ENGLISH_FORM = re.compile(
    r"\s+(?:(?:film[- ]coated|enteric[- ]coated|extended[- ]release|oral)\s+)?"
    r"(?:tablets?|capsules?|solution|suspension|cream|ointment|powder|drops|injection)$", re.IGNORECASE,
)
_MEDICINE_APPROVAL = re.compile(
    r"(?:[国國][药藥][准準]字\s*[A-Za-z]\s*\d{8}|(?:[衛卫][署部]|[內内][衛卫])[\u4e00-\u9fff]{0,8}字\s*第?\s*\d{4,8}\s*[號号]?)"
)
_MEDICINE_NAME_LABELS = ("药品名称", "通用名称", "商品名称")
_MEDICINE_MULTI_MESSAGE = "检测到多个药品名称，未自动合并字段；请只拍摄一件药品并重新识别。"
_MEDICINE_CLASSIFICATION = re.compile(
    r"^(?:(?:OTC|Rx)(?![A-Za-z])|[甲乙]类非处方药|[甲乙]類非處方藥|"
    r"非处方药|非處方藥|处方药|處方藥|外用|内服|內服|医保|醫保|保健食品)",
    re.IGNORECASE,
)
_MEDICINE_DISPLAY_NOISE = re.compile(
    r"\b(?:pharmacy|medicine|pain|fever|faster|effective|relief|original|coated|"
    r"sample|professional|sale|trade|mark|retard|keep|reach|children|only|brand)\b",
    re.IGNORECASE,
)


def _medicine_clean_value(value: str) -> str:
    return value.strip(" ：:;；|。!！[]【】")


def _medicine_strength_value(value: str) -> str:
    value = _medicine_clean_value(value)
    value = re.sub(r"^(?:每(?:瓶|盒|支|片|粒|錠)(?:装|裝|含)?|净含量|淨含量|含量)\s*[:：]?\s*", "", value)
    return value if _MEDICINE_STRENGTH.fullmatch(value) else ""


def _medicine_without_classification(value: str) -> str:
    value = value.strip(" \"'“”‘’®™-—:：,，;；()（）[]【】")
    while match := _MEDICINE_CLASSIFICATION.match(value):
        value = value[match.end():].strip(" \"'“”‘’®™-—:：,，;；()（）[]【】")
    return value


def _medicine_name_candidate(value: str) -> str:
    value = _medicine_without_classification(value)
    if (not 2 <= len(value) <= 80 or _MEDICINE_CONTEXT.search(value)
            or _MEDICINE_LABEL_PATTERN.search(value) or _MEDICINE_STRENGTH.search(value)):
        return ""
    if re.match(r"(?:vnr|ndc|ean|upc|sku|gtin)\b", value, re.IGNORECASE):
        return ""
    if re.search(r"(?:[A-Z]{2,}[a-z]+|[a-z]+[A-Z]{2,})", value):
        return ""
    if re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9·（）() -]+", value):
        if len(re.findall(r"[\u4e00-\u9fff]", value)) >= 2 and not re.search(r"[()（）]", value):
            return value
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9'’ -]{3,79}", value):
        if any(len(word) == 1 for word in re.findall(r"[A-Za-z]+", value)) and not re.search(r"[A-Za-z]\d", value):
            return ""
        if not re.fullmatch(r"(?:tablets?|capsules?|solution|suspension|cream|ointment|powder|drops|injection|net weight|net content|oral use)", value, re.IGNORECASE):
            return value
    return ""


def _medicine_display_name(page: dict[str, Any] | None) -> str:
    if not page:
        return ""
    ocr = page.get("overall_ocr_res", {})
    if not isinstance(ocr, dict):
        return ""
    texts, scores, boxes = (ocr.get(key, []) for key in ("rec_texts", "rec_scores", "rec_boxes"))
    if (not all(isinstance(items, list) for items in (texts, scores, boxes))
            or not texts or not len(texts) == len(scores) == len(boxes)):
        return ""
    heights = []
    candidates: dict[str, tuple[float, str]] = {}
    for text, score, box in zip(texts, scores, boxes):
        if (not isinstance(box, (list, tuple)) or len(box) != 4
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box)
                or box[2] <= box[0] or box[3] <= box[1]):
            return ""
        height = box[3] - box[1]
        heights.append(height)
        if (not isinstance(text, str) or not isinstance(score, (int, float))
                or isinstance(score, bool) or not math.isfinite(score) or not 0.95 <= score <= 1):
            continue
        name = _medicine_name_candidate(text)
        if (not name or _MEDICINE_DISPLAY_NOISE.search(name)
                or not re.fullmatch(r"[A-Z][A-Za-z'-]{3,}(?: [A-Z][A-Za-z'-]{2,})*", name)):
            continue
        key = name.casefold()
        if key not in candidates or height > candidates[key][0]:
            candidates[key] = (height, name)
    if len(heights) < 3 or not candidates:
        return ""
    ordered = sorted(candidates.values(), reverse=True)
    median = sorted(heights)[len(heights) // 2]
    if ordered[0][0] < median * 1.4:
        return ""
    if len(ordered) > 1 and ordered[1][0] >= ordered[0][0] * 0.8:
        return ""
    # Prominence is supporting evidence, not a dictionary-based correction.
    return ordered[0][1]


def _extract_medicine_fields(texts: list[str], page: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    width_map = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
    lines = [re.sub(r"\s+", " ", text.translate(width_map)).strip() for text in texts if text.strip()]
    fields: list[dict[str, Any]] = []
    name_strength = ""
    conflicting_names = False

    def add_field(label: str, value: str) -> None:
        nonlocal conflicting_names
        value = _medicine_clean_value(value)
        if label == "规格":
            value = _medicine_strength_value(value)
        if label in _MEDICINE_NAME_LABELS:
            value = _medicine_name_candidate(value)
            previous = next((f["value"] for f in fields if f["label"] == label), "")
            if previous and re.sub(r"\s+", "", previous).casefold() != re.sub(r"\s+", "", value).casefold() and value:
                conflicting_names = True
        if re.search(r"[A-Za-z0-9\u4e00-\u9fff]", value) and not any(f["label"] == label for f in fields):
            fields.append({"label": label, "value": value, "status": "pending"})

    for index, line in enumerate(lines):
        matches = list(_MEDICINE_LABEL_PATTERN.finditer(line))
        for position, match in enumerate(matches):
            alias = re.sub(r"\s+", "", match.group().rstrip(".")).casefold()
            label = _MEDICINE_ALIAS[alias]
            end = matches[position + 1].start() if position + 1 < len(matches) else len(line)
            value = _medicine_clean_value(line[match.end():end])
            from_next_line = not value and not line[:match.start()].strip("[【 ") and not _medicine_clean_value(line[match.end():])
            if from_next_line:
                for following in lines[index + 1:]:
                    if _MEDICINE_LABEL_PATTERN.search(following):
                        break
                    if label in _MEDICINE_NAME_LABELS and not _medicine_without_classification(following):
                        continue
                    value = following
                    break
                if label in _MEDICINE_NAME_LABELS and not _medicine_name_candidate(value):
                    continue
                if label in ("生产厂家", "生产企业", "制造商", "上市许可持有人", "委托生产企业") and not re.search(
                    r"厂|廠|公司|製藥|制药|\b(?:pharma\w*|laborator\w*|ltd|limited|inc|company)\b", value, re.IGNORECASE
                ):
                    continue
                if label in ("用法", "用量", "用法用量") and not re.search(
                    r"服|口|外用|涂|塗|滴|注射|遵|參閱|参阅|\b(?:take|apply|use|see|refer|once|twice|daily)\b", value, re.IGNORECASE
                ):
                    continue
            if label in ("药品名称", "通用名称", "商品名称") and value:
                if _MEDICINE_STRENGTH.fullmatch(value) or not re.search(r"[A-Za-z\u4e00-\u9fff]", value):
                    continue
                strength = _MEDICINE_STRENGTH.search(value)
                if strength and strength.start() > 0:
                    add_field(label, value[:strength.start()])
                    name_strength = name_strength or re.sub(r"\s+", "", strength.group())
                    continue
            add_field(label, value)
    if name_strength:
        add_field("规格", name_strength)

    name_labels = _MEDICINE_NAME_LABELS
    visual_name = _medicine_display_name(page)
    form_candidates = [_medicine_name_candidate(line) for index, line in enumerate(lines)
                  if (_MEDICINE_FORM.search(line) or _MEDICINE_ENGLISH_FORM.search(line))
                  and _medicine_name_candidate(line)
                  and not (index and re.search(r"成分|\bingredients?\b|\bcontains?\b", lines[index - 1], re.IGNORECASE))
                  and (len(re.findall(r"[\u4e00-\u9fff]", line)) != 2
                       or (index + 1 < len(lines) and _MEDICINE_STRENGTH.fullmatch(lines[index + 1])))]
    # Detect conflicting names before applying the stricter oil-package evidence gate.
    chinese_names = {re.sub(r"\s+", "", name) for name in form_candidates
                     if len(re.findall(r"[\u4e00-\u9fff]", name)) >= 3}
    form_names = [line for line in form_candidates
                  if not line.endswith("油") or any(
                       _medicine_strength_value(item) and not item.endswith('%')
                       for item in lines)]
    if len(chinese_names) > 1:
        conflicting_names = True
    if not any(f["label"] in name_labels for f in fields):
        # Prefer standalone dosage-form names over ingredient amounts on busy packaging.
        repeated_names = [_medicine_name_candidate(line) for line in lines if _medicine_name_candidate(line)
                          and len(re.findall(r"[A-Za-z]", line)) >= 4 and lines.count(line) >= 2
                          and re.fullmatch(r"[A-Z][a-z]+(?:[ -][A-Z][a-z]+)*", line)]
        if form_names:
            add_field("药品名称", max(form_names, key=lines.count))
        elif visual_name and any(_MEDICINE_STRENGTH.search(line) or re.search(
            r"\b(?:tablets?|capsules?|caplets?|suppositories)\b", line, re.IGNORECASE
        ) for line in lines):
            add_field("药品名称", visual_name)
        elif len(set(repeated_names)) == 1:
            add_field("药品名称", repeated_names[0])
        else:
            for index, line in enumerate(lines[:-2]):
                if (_medicine_name_candidate(line)
                        and re.fullmatch(r"[A-Z][A-Za-z0-9'-]{3,79}", line)
                        and re.fullmatch(r"\([^()]+(?:tablets?|capsules?)\)", lines[index + 1], re.IGNORECASE)
                        and _MEDICINE_STRENGTH.fullmatch(lines[index + 2])):
                    add_field("药品名称", line)
                    break
            # Complete name/strength lines outrank unrelated text preceding a bare amount.
            ordered_lines = sorted(enumerate(lines), key=lambda pair: not bool(
                (match := _MEDICINE_STRENGTH.search(pair[1])) and pair[1][:match.start()].strip()
            ))
            for index, line in ordered_lines:
                if any(field['label'] in name_labels for field in fields):
                    break
                strength = _MEDICINE_STRENGTH.search(line)
                if not strength or _MEDICINE_CONTEXT.search(line):
                    continue
                prefix = line[:strength.start()].strip(" -—:：,，")
                if prefix and not _MEDICINE_STRENGTH.fullmatch(line[strength.start():]) and not re.fullmatch(
                    r"\s+(?:tablets?|capsules?|片|粒|錠)", line[strength.end():], re.IGNORECASE
                ):
                    continue
                if prefix and index and _MEDICINE_CONTEXT.search(lines[index - 1]):
                    # A separately labelled manufacturer must not suppress a real name.
                    previous = _MEDICINE_LABEL_PATTERN.match(lines[index - 1])
                    previous_label = (_MEDICINE_ALIAS[re.sub(r"\s+", "", previous.group().rstrip(".")).casefold()]
                                      if previous is not None else "")
                    if previous_label not in ("生产厂家", "生产企业", "制造商", "上市许可持有人", "委托生产企业"):
                        continue
                if not prefix and _MEDICINE_STRENGTH.fullmatch(line) and index:
                    prefix = lines[index - 1]
                    if prefix.isascii() and not re.match(r"[A-Z]", prefix):
                        continue
                candidate = _medicine_name_candidate(prefix)
                if candidate and not (not line[:strength.start()].strip() and index > 1
                                      and _MEDICINE_CONTEXT.search(lines[index - 2])):
                    add_field("药品名称", candidate)
                    break

    name = next((f["value"] for f in fields if f["label"] in name_labels), "")
    if name and not any(f["label"] == "规格" for f in fields):
        ocr_geometry = (page or {}).get("overall_ocr_res", {})
        geometry_present = isinstance(ocr_geometry, dict) and bool(ocr_geometry.get("rec_boxes"))
        if geometry_present:
            linked = associated_strength(page, name, _medicine_strength_value)
            if linked:
                add_field("规格", linked)
        for index, line in enumerate(lines):
            if geometry_present:
                break
            if name.casefold() not in line.casefold() or _MEDICINE_CONTEXT.search(line):
                continue
            start = line.casefold().find(name.casefold()) + len(name)
            nearby = line[start:].strip() or (lines[index + 1] if index + 1 < len(lines) else "")
            if (not line[start:].strip() and index + 2 < len(lines)
                    and re.fullmatch(r"\([^()]+(?:tablets?|capsules?)\)", nearby, re.IGNORECASE)):
                nearby = lines[index + 2]
            strength = _MEDICINE_STRENGTH.match(nearby)
            if strength and (strength.end() == len(nearby) or re.fullmatch(
                r"\s+(?:tablets?|capsules?|片|粒|錠)", nearby[strength.end():], re.IGNORECASE
            )):
                add_field("规格", re.sub(r"\s+", "", strength.group()))
                break

    for line in lines:
        approval = _MEDICINE_APPROVAL.search(line)
        if approval:
            add_field("批准文号", approval.group())
        if (re.fullmatch(r"[A-Za-z][A-Za-z .,&'-]{3,100}(?:CO\.?\s*,?\s*LTD\.?|INC\.?|LIMITED)", line, re.IGNORECASE)
                and re.search(r"pharma|laborator|medic", line, re.IGNORECASE)):
            add_field("生产厂家", line)
    if lines:
        add_field("识别文本", " ".join(lines)[:240])
    if conflicting_names:
        return [{"label": "识别文本", "value": " ".join(lines)[:240], "status": "pending",
                 "needsReview": True, "reviewReason": "multiple_medicine_names"}]
    return fields
