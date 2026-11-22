from __future__ import annotations

import json
import logging
import math
import re
import shutil
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

from fastapi import UploadFile
from sqlalchemy import and_, delete, func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.member_scope import CURRENT_MEMBER, self_member_id
from app.db.models import OcrJobORM, OcrQueueLockORM, UploadAssetORM
from app.schemas.models import (
    MedicalRecord,
    MedicalRecordItem,
    Medicine,
    OcrConfirmRequest,
    OcrConfirmResponse,
)
from app.services import data_store
from app.services.medicine_ocr_regions import associated_strength
from app.services.ocr_process import run_resident_ocr
from app.services.upload_service import detect_image_type


class OcrCapacityError(RuntimeError):
    pass


MAX_RETAINED_OCR_JOBS = 500
OCR_JOB_RETENTION = timedelta(hours=24)
MAX_OCR_ATTEMPTS = 3
MAX_OCR_RESULT_BYTES = 8 * 1024 * 1024
MAX_OCR_IMAGE_SIZE = 15 * 1024 * 1024
logger = logging.getLogger(__name__)
OCR_WORKER_STOP = Event()
OCR_WORKER_THREAD: Thread | None = None
OCR_WORKER_LOCK = Lock()
OCR_EXTENSIONS = {
    "jpeg": ".jpg",
    "png": ".png",
    "gif": ".gif",
    "webp": ".webp",
    "heic": ".heic",
}


def _safe_filename(name: str | None, detected_type: str = "jpeg") -> str:
    suffix = Path(name or "upload.jpg").suffix.lower()
    expected = OCR_EXTENSIONS.get(detected_type, ".jpg")
    allowed = {expected, ".jpeg" if expected == ".jpg" else expected}
    if suffix not in allowed:
        suffix = expected
    return f"ocr_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{suffix}"


def _save_upload(file: UploadFile | None) -> Path:
    if file is None:
        raise ValueError("请上传需要识别的图片")

    content = file.file.read()
    if not content:
        raise ValueError("上传的图片为空")
    if len(content) > MAX_OCR_IMAGE_SIZE:
        raise ValueError("图片大小不能超过 15MB")

    detected_type = detect_image_type(content)
    if detected_type is None:
        raise ValueError("仅支持有效图片文件")

    output_dir = Path(settings.ocr_output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    image_path = output_dir / _safe_filename(file.filename, detected_type)
    image_path.write_bytes(content)
    return image_path


def _run_ppstructure(image_path: Path, source_type: str = "report", output_dir: Path | None = None) -> dict[str, Any]:
    output_dir = output_dir or image_path.parent / f"{image_path.stem}_structure"
    return run_resident_ocr(settings.ocr_python, "report", image_path, output_dir, {
        "max_side": settings.ocr_max_side, "max_pixels": settings.ocr_max_image_pixels,
        "save_engine_result": settings.ocr_save_engine_result,
        "use_orientation": settings.ocr_use_orientation,
        "use_unwarping": settings.ocr_use_unwarping, "use_tables": source_type != "medicine",
    }, settings.ocr_timeout_seconds)


def _extract_texts(page: dict[str, Any]) -> list[str]:
    ocr = page.get("overall_ocr_res", {})
    texts = ocr.get("rec_texts", [])
    boxes = ocr.get("rec_boxes", [])
    if len(boxes) == len(texts) and all(
        isinstance(box, (list, tuple)) and len(box) == 4
        and all(isinstance(value, (int, float)) for value in box)
        and box[2] > box[0] and box[3] > box[1] for box in boxes
    ):
        rows: list[list[int]] = []
        for index in sorted(range(len(texts)), key=lambda i: (boxes[i][1] + boxes[i][3]) / 2):
            box = boxes[index]
            center = (box[1] + box[3]) / 2
            if rows:
                anchor = boxes[rows[-1][0]]
                anchor_center = (anchor[1] + anchor[3]) / 2
                same_row = abs(center - anchor_center) <= min(box[3] - box[1], anchor[3] - anchor[1]) * 0.5
            else:
                same_row = False
            if same_row:
                rows[-1].append(index)
            else:
                rows.append([index])
        texts = [texts[i] for row in rows for i in sorted(row, key=lambda i: boxes[i][0])]
    cleaned: list[str] = []
    for text in texts:
        value = re.sub(r"\s+", " ", str(text)).strip()
        if value:
            cleaned.append(value)
    return cleaned


def _normalise_generated_html(output_dir: str) -> None:
    style = """
<meta charset="utf-8"><style>
body { margin: 24px; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; color: #17231F; }
table { border-collapse: collapse; min-width: 860px; width: 100%; }
th, td { border: 1px solid #DDE7E1; padding: 10px 12px; text-align: left; }
th { background: #E1F3ED; color: #0E7F72; font-weight: 600; }
tr:nth-child(even) td { background: #F7FBF9; }
</style>""".strip()
    for html_path in Path(output_dir).rglob("*.html"):
        content = html_path.read_text(encoding="utf-8")
        if "<meta charset=" not in content and "<html><body>" in content:
            content = content.replace("<html><body>", f"<html><head>{style}</head><body>", 1)
        html_path.write_text(content, encoding="utf-8")


def _extract_ocr_scores(page: dict[str, Any]) -> list[float]:
    scores = page.get("overall_ocr_res", {}).get("rec_scores", [])
    values = []
    for score in scores:
        try:
            values.append(float(score))
        except (TypeError, ValueError):
            continue
    return values


def _extract_layout_boxes(page: dict[str, Any]) -> list[dict[str, Any]]:
    boxes = page.get("layout_det_res", {}).get("boxes", [])
    return [
        {
            "label": str(item.get("label", "")),
            "score": round(float(item.get("score", 0.0)), 3),
            "coordinate": item.get("coordinate", []),
        }
        for item in boxes
        if isinstance(item, dict)
    ]


def _field_status(label: str, value: str, reference: str = "") -> str:
    try:
        number = float(value.lstrip("<≤>≥").replace(",", ""))
    except ValueError:
        return "normal"

    match = re.search(r"([0-9.,]+)\s*[~～至-]\s*([0-9.,]+)", reference)
    if not match:
        return "warning" if any(key in label for key in ("血压", "血糖", "胆固醇")) else "normal"
    low, high = float(match.group(1).replace(",", "")), float(match.group(2).replace(",", ""))
    return "warning" if number < low or number > high else "normal"


_NUMBER_PATTERN = r"[<≤>≥]?[+-]?[0-9]+(?:[.,][0-9]+)?(?:[eE][+-]?[0-9]+)?"
_NUMERIC_VALUE = re.compile(rf"^{_NUMBER_PATTERN}$")
_REFERENCE_RANGE = re.compile(r"[<≤>]?[0-9.,]+\s*[~～至-]\s*[<≤>]?[0-9.,]+")


def _numeric_token(text: str) -> bool:
    return bool(_NUMERIC_VALUE.fullmatch(text.strip()))


def _reference_token(text: str) -> bool:
    return bool(_REFERENCE_RANGE.fullmatch(text.strip()))


def _normalise_unit(text: str) -> str:
    return re.sub(r"\s+", "", text).strip()


def _unit_token(text: str) -> bool:
    value = _normalise_unit(text)
    return bool(value) and not re.search(r"[\u4e00-\u9fff]", value) and bool(
        re.fullmatch(r"[A-Za-zμΩ%/·^0-9-]+", value)
    )


def _field_from_inline_text(text: str) -> tuple[str, str, str, str] | None:
    match = re.fullmatch(
        rf"(?P<label>[^\s:：]+)[\s:：]+(?P<value>{_NUMBER_PATTERN})\s*"
        r"(?:↑|↓|高|低)?\s*"
        r"(?P<reference>[0-9.,]+\s*[~～至-]\s*[0-9.,]+)?\s*"
        r"(?P<unit>[A-Za-zμΩ%/·^0-9-]+)?",
        text.strip(),
    )
    if not match:
        return None
    return (
        match.group("label").strip(),
        match.group("value").strip(),
        (match.group("reference") or "").strip(),
        _normalise_unit(match.group("unit") or ""),
    )


def _extract_report_fields(texts: list[str]) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    for index, text in enumerate(texts):
        inline = _field_from_inline_text(text)
        label = text
        value = ""
        reference = ""
        unit = ""
        flag = ""
        if not re.search(r"[\u4e00-\u9fff]", label) or re.search(
            r"日期|姓名|性别|年龄|报告|样本|检验项目|参考范围|单位|结果|标记|第\d+页|[（(]\d+项[）)]", label
        ):
            continue
        if inline:
            label, value, reference, unit = inline
            flag_match = re.search(r"↑|↓|高|低", text[len(label):])
            flag = flag_match.group() if flag_match else ""
        else:
            for offset in range(1, min(6, len(texts) - index)):
                candidate = texts[index + offset]
                if (
                    re.search(r"[\u4e00-\u9fff]", candidate)
                    and not _numeric_token(candidate)
                    and not _reference_token(candidate)
                    and candidate not in ("高", "低")
                ):
                    break
                if candidate in ("↑", "↓", "高", "低"):
                    flag = candidate
                if _reference_token(candidate):
                    reference = candidate
                elif not value and _numeric_token(candidate):
                    value = candidate
                elif _unit_token(candidate):
                    unit = _normalise_unit(candidate)
        if value and re.search(r"[\u4e00-\u9fff]", label):
            fields.append(
                {
                    "label": label,
                    "value": value,
                    "reference": reference,
                    "unit": unit,
                    "flag": flag,
                    "status": "warning" if flag else _field_status(label, value, reference),
                }
            )
        if len(fields) >= 100:
            break
    return fields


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


def _medicine_name_candidate(value: str) -> str:
    value = value.strip(" \"'“”‘’®™-—:：,，")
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
                if index + 1 < len(lines) and not _MEDICINE_LABEL_PATTERN.search(lines[index + 1]):
                    value = lines[index + 1]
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
    form_candidates = [line for index, line in enumerate(lines)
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
        repeated_names = [line for line in lines if _medicine_name_candidate(line)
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


class _ReportTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.row: list[str] = []
        self.cell: list[str] | None = None
        self.unsupported = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self.rows.append([])
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.cell = []
            if any(key in ("rowspan", "colspan") and value not in (None, "1") for key, value in attrs):
                self.unsupported = True
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_data(self, data: str) -> None:
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(re.sub(r"\s+", " ", "".join(self.cell)).strip())
            self.cell = None
        elif tag == "tr":
            self.rows.append(self.row)
            self.row = []


_TABLE_HEADERS = {
    "label": {"检验项目", "检测项目", "项目名称", "指标名称", "项目", "test", "testname", "analyte"},
    "value": {"结果", "检验结果", "检测结果", "测定值", "检测值", "结果值", "result", "currentresult"},
    "unit": {"单位", "结果单位", "unit", "units"},
    "reference": {"参考范围", "参考区间", "参考值", "正常范围", "refinterval", "referenceinterval", "referencerange"},
    "flag": {"标记", "异常标记", "异常提示", "提示", "异常", "flag", "flags"},
}


def _fields_from_table_html(content: str) -> list[dict[str, Any]]:
    parser = _ReportTableParser()
    parser.feed(content)
    if parser.unsupported:
        return []
    columns: dict[str, int] = {}
    fields: list[dict[str, Any]] = []
    for row in parser.rows:
        if not row:
            columns = {}
            continue
        mapped = {}
        ambiguous = False
        for index, cell in enumerate(row):
            header = re.sub(r"\s+", "", cell).strip("：:").casefold()
            for key, aliases in _TABLE_HEADERS.items():
                if header in aliases:
                    ambiguous = ambiguous or key in mapped
                    mapped[key] = index
        if "label" in mapped and "value" in mapped:
            columns = {} if ambiguous else mapped
            continue
        if not columns or max(columns.values()) >= len(row):
            continue
        item = {key: row[columns[key]].strip() if key in columns else ""
                for key in _TABLE_HEADERS}
        flag = re.search(r"↑|↓|高|低|[HL]$", item["value"])
        if flag:
            item["flag"] = item["flag"] or flag.group()
            item["value"] = (item["value"][:flag.start()] + item["value"][flag.end():]).strip()
        if not item["label"] or not _numeric_token(item["value"]):
            continue
        item["unit"] = _normalise_unit(item["unit"])
        if item["unit"] not in ("", "1") and (
            _numeric_token(item["unit"]) or _reference_token(item["unit"])
            or re.search(r"\b\d{1,4}/\d{1,2}/\d{2,4}\b", item["unit"])
        ):
            continue
        if re.search(r"\b\d{1,4}/\d{1,2}/\d{2,4}\b", item["reference"]):
            continue
        if item["flag"] not in ("", "↑", "↓", "高", "低", "H", "L"):
            item["flagNeedsReview"] = True
        item["status"] = "warning" if item["flag"] else _field_status(
            item["label"], item["value"], item["reference"]
        )
        fields.append(item)
        if len(fields) >= 100:
            break
    return fields


def _table_html_from_geometry(table: dict[str, Any]) -> str | None:
    cells = table.get("cell_box_list")
    ocr = table.get("table_ocr_pred")
    if not isinstance(cells, list) or not 2 <= len(cells) <= 1000 or not isinstance(ocr, dict):
        return None
    texts, polygons = ocr.get("rec_texts"), ocr.get("rec_polys")
    if not isinstance(texts, list) or not isinstance(polygons, list) or not texts or len(texts) != len(polygons) or len(texts) > 3000:
        return None

    def coordinate(value: Any) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    if any(not isinstance(box, (list, tuple)) or len(box) != 4
           or not all(coordinate(v) for v in box) or box[2] <= box[0] or box[3] <= box[1] for box in cells):
        return None
    rows: list[list[int]] = []
    for index in sorted(range(len(cells)), key=lambda i: (cells[i][1] + cells[i][3]) / 2):
        box = cells[index]
        if rows:
            anchor = cells[rows[-1][0]]
            same_row = abs((box[1] + box[3] - anchor[1] - anchor[3]) / 2) <= min(box[3] - box[1], anchor[3] - anchor[1]) * 0.5
        else:
            same_row = False
        if same_row:
            rows[-1].append(index)
        else:
            rows.append([index])
    rows = [sorted(row, key=lambda i: cells[i][0]) for row in rows]
    if len(rows) < 2 or len(rows[0]) < 2 or any(len(row) != len(rows[0]) for row in rows):
        return None
    for row in rows:
        if any(cells[left][2] > cells[right][0] + min(cells[left][2] - cells[left][0], cells[right][2] - cells[right][0]) * 0.15
               for left, right in zip(row, row[1:])):
            return None
        for index, header_index in zip(row, rows[0]):
            box, header = cells[index], cells[header_index]
            if min(box[2], header[2]) - max(box[0], header[0]) < min(box[2] - box[0], header[2] - header[0]) * 0.5:
                return None
    assigned: dict[int, list[tuple[float, float, str]]] = {i: [] for i in range(len(cells))}
    for text, polygon in zip(texts, polygons):
        if not isinstance(text, str) or not isinstance(polygon, (list, tuple)) or len(polygon) != 4:
            return None
        if any(not isinstance(point, (list, tuple)) or len(point) != 2 or not all(coordinate(v) for v in point) for point in polygon):
            return None
        xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
        if max(xs) <= min(xs) or max(ys) <= min(ys):
            return None
        if not text.strip():
            continue
        x, y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        matches = [i for i, b in enumerate(cells) if b[0] <= x <= b[2] and b[1] <= y <= b[3]]
        if len(matches) != 1:
            return None
        assigned[matches[0]].append((y, x, text))
    rendered_rows = []
    for row in rows:
        values = [escape(" ".join(t[2] for t in sorted(assigned[i]))) for i in row]
        rendered_rows.append("<tr>" + "".join("<td>" + value + "</td>" for value in values) + "</tr>")
    return "<table>" + "".join(rendered_rows) + "</table>"


def _extract_table_fields(page: dict[str, Any], output_dir: str) -> list[dict[str, Any]]:
    tables = page.get("table_res_list", [])
    contents = []
    for table in tables:
        if not isinstance(table, dict):
            continue
        geometry_html = _table_html_from_geometry(table)
        if geometry_html is not None and _fields_from_table_html(geometry_html):
            contents.append(geometry_html)
        elif isinstance(table.get("pred_html"), str):
            contents.append(table["pred_html"])
    if not contents:
        contents = [path.read_text(encoding="utf-8")
                    for path in sorted(Path(output_dir).rglob("*.html"))]
    return [field for content in contents for field in _fields_from_table_html(content)][:100]


def _run_text_ocr(image_path: Path, output_dir: Path | None = None) -> dict[str, Any]:
    output_dir = output_dir or image_path.parent / f"{image_path.stem}_ocr"
    return run_resident_ocr(settings.ocr_python, "medicine", image_path, output_dir, {
        "max_side": settings.ocr_max_side, "max_pixels": settings.ocr_max_image_pixels,
        "save_engine_result": settings.ocr_save_engine_result,
        "use_orientation": settings.ocr_medicine_use_orientation,
        "crop_model": settings.ocr_medicine_crop_model,
    }, settings.ocr_medicine_timeout_seconds)


def _scan_image_path(image_path: Path, original_filename: str = "", source_type: str = "report",
                     output_dir: Path | None = None) -> dict[str, Any]:
    runner = _run_text_ocr if source_type == "medicine" else _run_ppstructure
    result = runner(image_path) if output_dir is None else runner(image_path, output_dir=output_dir)
    pages = result["raw"]
    page = pages[0] if pages else {}
    texts = _extract_texts(page)
    ocr_scores = _extract_ocr_scores(page)
    boxes = _extract_layout_boxes(page)
    table_scores = [box["score"] for box in boxes if box["label"] == "table"]
    if source_type == "medicine":
        extracted = _extract_medicine_fields(texts, page)
        medicine_conflict = any(field.get("reviewReason") == "multiple_medicine_names" for field in extracted)
        selected_name = next((field for label in ("通用名称", "药品名称", "商品名称")
                              for field in extracted if field.get("label") == label), None)
        fields = ([{"label": "药品名称", "value": selected_name["value"], "status": "pending"}]
                  if selected_name is not None and not medicine_conflict else [])
        if fields:
            for output_label, aliases in (
                ("规格", ("规格",)),
                ("生产厂家", ("生产企业", "生产厂家", "制造商", "委托生产企业")),
            ):
                candidate = next((field for label in aliases for field in extracted
                                  if field.get("label") == label and str(field.get("value", "")).strip()), None)
                if candidate is not None:
                    fields.append({"label": output_label, "value": candidate["value"], "status": "pending"})
    else:
        fields = _extract_table_fields(page, result["output_dir"])
        text_fields = _extract_report_fields(texts)
        if fields:
            for field in fields:
                matches = [candidate for candidate in text_fields
                           if candidate["label"] == field["label"] and candidate["value"] == field["value"]]
                if len(matches) == 1 and matches[0].get("flag"):
                    if not field["flag"]:
                        field["flag"] = matches[0]["flag"]
                        field["flagSource"] = "ocr_text"
                        field["status"] = "warning"
                    elif field["flag"] != matches[0]["flag"]:
                        field["flagNeedsReview"] = True
        else:
            fields = text_fields
    score_groups = [score for score in ocr_scores if score > 0]
    if score_groups:
        confidence = round(sum(score_groups) / len(score_groups) * 100)
    elif table_scores:
        confidence = round(sum(table_scores) / len(table_scores) * 100)
    else:
        confidence = 0

    if source_type != "medicine":
        _normalise_generated_html(result["output_dir"])
    response = {
        "id": image_path.stem,
        "sourceType": source_type,
        "confidence": confidence,
        "fields": fields,
        "texts": texts,
        "localRecognition": page.get("localRecognition", []) if source_type == "medicine" else [],
        "layout": boxes,
        "ocrScores": [round(score, 3) for score in ocr_scores[:200]],
        "page": {
            "width": page.get("width"),
            "height": page.get("height"),
            "angle": page.get("doc_preprocessor_res", {}).get("angle"),
        },
        "file": original_filename or image_path.name,
        "storedFile": str(image_path),
        "outputDir": result["output_dir"],
        "message": (
            _MEDICINE_MULTI_MESSAGE if source_type == "medicine" and medicine_conflict
            else (("已提取药名及可识别的规格、厂家候选，请对照药盒核对；缺失项及其他信息请手动填写。" if fields
                   else "未能可靠提取药盒药名，请单独拍摄药盒正面或手动填写。") if source_type == "medicine"
                  else "PaddleOCR PPStructureV3 识别完成，请核对后再入库。")
        ),
    }
    if source_type == "medicine":
        response.update(extractionScope="medicine_identity", needsReview=True,
                        reviewReason="multiple_medicine_names" if medicine_conflict else ("" if fields else "name_not_found"))
    return response


def scan_upload(file: UploadFile, source_type: str = "report") -> dict[str, Any]:
    image_path = _save_upload(file)
    return _scan_image_path(image_path, file.filename or image_path.name, source_type)


def _db_now(session: Session) -> datetime:
    clock = func.utc_timestamp() if session.get_bind().dialect.name == "mysql" else func.current_timestamp()
    return session.scalar(select(clock))


def _db_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def _queue_transaction():
    from app.db.session import SessionLocal
    with SessionLocal.begin() as session:
        # SQLite ignores FOR UPDATE; take its writer lock before reading capacity or leases.
        if session.get_bind().dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            if session.get(OcrQueueLockORM, 1) is None:
                session.add(OcrQueueLockORM(id=1))
                session.flush()
        else:
            if session.get(OcrQueueLockORM, 1, with_for_update=True) is None:
                raise RuntimeError("OCR queue lock is missing; run the database migrations")
            session.execute(select(OcrQueueLockORM.id).where(OcrQueueLockORM.id == 1).with_for_update())
        yield session


def _public_job(job: OcrJobORM) -> dict[str, Any]:
    payload = {
        "jobId": job.id,
        "status": job.status,
        "sourceType": job.source_type,
        "createdAt": _db_iso(job.created_at),
        "startedAt": _db_iso(job.started_at),
        "completedAt": _db_iso(job.completed_at),
        "message": {
            "queued": "OCR 任务已创建",
            "processing": "OCR 识别中",
            "succeeded": "OCR 识别完成",
            "failed": "OCR 识别失败",
        }.get(job.status, "OCR 任务状态未知"),
    }
    if job.result_json:
        payload["result"] = json.loads(job.result_json)
    if job.error:
        payload["error"] = job.error
    return payload


def _queue_capacity_available(session: Session) -> bool:
    active = session.scalar(select(func.count()).select_from(OcrJobORM).where(
        OcrJobORM.status.in_(("queued", "processing"))))
    return active < settings.ocr_max_pending_jobs


def _prune_ocr_jobs_db(session: Session) -> None:
    session.flush()
    terminal = OcrJobORM.status.in_(("succeeded", "failed"))
    session.execute(delete(OcrJobORM).where(terminal,
                    OcrJobORM.completed_at <= _db_now(session) - OCR_JOB_RETENTION))
    while old_ids := list(session.scalars(select(OcrJobORM.id).where(terminal)
                            .order_by(OcrJobORM.completed_at.desc(), OcrJobORM.id.desc())
                            .offset(MAX_RETAINED_OCR_JOBS).limit(MAX_RETAINED_OCR_JOBS))):
        session.execute(delete(OcrJobORM).where(OcrJobORM.id.in_(old_ids)))


def _claim_next_job() -> dict[str, Any] | None:
    with _queue_transaction() as session:
        now = _db_now(session)
        processing = OcrJobORM.status == "processing"
        active = session.scalar(select(func.count()).select_from(OcrJobORM).where(
            processing, OcrJobORM.lease_until > now))
        if active >= settings.ocr_max_pending_jobs:
            return None
        session.execute(delete(OcrJobORM).where(
            OcrJobORM.status.in_(("succeeded", "failed")),
            OcrJobORM.completed_at <= now - OCR_JOB_RETENTION))
        expired = and_(processing, or_(OcrJobORM.lease_until <= now, OcrJobORM.lease_until.is_(None)))
        exhausted = list(session.scalars(select(OcrJobORM).where(expired, OcrJobORM.attempts >= MAX_OCR_ATTEMPTS)))
        for job in exhausted:
            job.status = "failed"
            job.error = "OCR 任务多次中断，请重新上传"
            job.completed_at = now
            job.lease_until = None
            job.lease_token = ""
        session.flush()
        job = session.scalar(select(OcrJobORM).where(or_(OcrJobORM.status == "queued", expired))
                             .order_by(OcrJobORM.created_at, OcrJobORM.id).limit(1))
        if job is None:
            return None
        asset = session.get(UploadAssetORM, job.image_filename)
        if asset is None:
            job.status = "failed"
            job.error = "OCR 上传资产不存在"
            job.completed_at = now
            job.lease_until = None
            job.lease_token = ""
            return None
        token = uuid.uuid4().hex
        timeout = settings.ocr_medicine_timeout_seconds if job.source_type == "medicine" else settings.ocr_timeout_seconds
        job.status = "processing"
        job.started_at = now
        job.lease_until = now + timedelta(seconds=timeout + 60)
        job.lease_token = token
        job.attempts += 1
        return {"id": job.id, "token": token, "image_path": job.image_filename,
                "original_filename": job.original_filename, "source_type": job.source_type}


def _finish_claimed_job(claim: dict[str, Any], result_json: str = "", error: str = "") -> bool:
    with _queue_transaction() as session:
        now = _db_now(session)
        job = session.scalar(select(OcrJobORM).where(
            OcrJobORM.id == claim["id"], OcrJobORM.lease_token == claim["token"],
            OcrJobORM.status == "processing", OcrJobORM.lease_until > now))
        if job is None:
            logger.warning("Discarding stale OCR result for job %s", claim["id"])
            return False
        job.completed_at = now
        job.lease_until = None
        job.lease_token = ""
        if error:
            job.status = "failed"
            job.error = error[:255]
        else:
            job.status = "succeeded"
            job.result_json = result_json
            job.error = ""
        _prune_ocr_jobs_db(session)
    return True


def _release_claim(claim: dict[str, Any]) -> None:
    with _queue_transaction() as session:
        job = session.scalar(select(OcrJobORM).where(
            OcrJobORM.id == claim["id"], OcrJobORM.lease_token == claim["token"],
            OcrJobORM.status == "processing"))
        if job is not None:
            job.status = "queued"
            job.lease_token = ""
            job.lease_until = None
            job.attempts -= 1


def _run_persisted_job(claim: dict[str, Any]) -> None:
    image_path = Path(settings.ocr_output_dir) / claim["image_path"]
    output_dir = image_path.parent / f"{image_path.stem}_{claim['token']}"
    error = ""
    result_json = ""
    try:
        result = _scan_image_path(image_path, claim["original_filename"], claim["source_type"], output_dir=output_dir)
        result["storedFile"] = f"{settings.api_prefix}/upload/assets/{image_path.name}"
        result["outputDir"] = ""
        result_json = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if len(result_json.encode("utf-8")) > MAX_OCR_RESULT_BYTES:
            raise ValueError("OCR result exceeds the persistence size limit")
    except Exception:
        logger.exception("OCR job %s failed", claim["id"])
        error = "OCR 识别失败，请重新上传或手动填写"
    finally:
        try:
            shutil.rmtree(output_dir)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("Could not remove temporary OCR output for job %s", claim["id"], exc_info=True)
    if OCR_WORKER_STOP.is_set():
        _release_claim(claim)
    else:
        _finish_claimed_job(claim, result_json, error)


def _job_dispatch_loop() -> None:
    last_pruned = time.monotonic()
    while not OCR_WORKER_STOP.is_set():
        try:
            if time.monotonic() - last_pruned >= 60:
                with _queue_transaction() as session:
                    _prune_ocr_jobs_db(session)
                last_pruned = time.monotonic()
            claim = _claim_next_job()
            if claim is None:
                OCR_WORKER_STOP.wait(0.5)
            elif OCR_WORKER_STOP.is_set():
                _release_claim(claim)
            else:
                _run_persisted_job(claim)
        except SQLAlchemyError:
            logger.exception("OCR queue database operation failed; leases will recover unfinished jobs")
            OCR_WORKER_STOP.wait(2)


def start_scan_job_worker() -> None:
    global OCR_WORKER_THREAD
    with OCR_WORKER_LOCK:
        if OCR_WORKER_THREAD is not None and OCR_WORKER_THREAD.is_alive():
            if OCR_WORKER_STOP.is_set():
                raise RuntimeError("Previous OCR queue worker is still stopping")
            return
        with _queue_transaction() as session:
            _prune_ocr_jobs_db(session)
        OCR_WORKER_STOP.clear()
        OCR_WORKER_THREAD = Thread(target=_job_dispatch_loop, name="ocr-queue", daemon=True)
        OCR_WORKER_THREAD.start()


def shutdown_scan_job_worker() -> None:
    global OCR_WORKER_THREAD
    from app.services.ocr_process import shutdown_ocr_workers
    with OCR_WORKER_LOCK:
        thread = OCR_WORKER_THREAD
        OCR_WORKER_STOP.set()
        shutdown_ocr_workers()
        if thread is not None:
            thread.join(timeout=10)
            if thread.is_alive():
                raise RuntimeError("OCR queue worker did not stop within 10 seconds")
        OCR_WORKER_THREAD = None


def submit_scan_job(file: UploadFile | None, source_type: str = "report", owner_id: str = "") -> dict[str, Any]:
    if not owner_id:
        raise ValueError("OCR 上传需要已登录用户")
    if source_type not in {"report", "medicine"}:
        raise ValueError("不支持的 OCR 图片类型")
    scope = CURRENT_MEMBER.get()
    if scope is not None and scope.owner_id != owner_id:
        raise PermissionError("Account does not match selected member")
    member_id = scope.member_id if scope is not None else self_member_id(owner_id)
    if file is not None and len(file.filename or "") > 255:
        raise ValueError("图片文件名过长")
    with _queue_transaction() as session:
        if not _queue_capacity_available(session):
            raise OcrCapacityError("OCR 正在处理其他任务，请稍后重试")
    image_path = None
    try:
        image_path = _save_upload(file)
        job_id = uuid.uuid4().hex
        with _queue_transaction() as session:
            if not _queue_capacity_available(session):
                raise OcrCapacityError("OCR 正在处理其他任务，请稍后重试")
            session.add(UploadAssetORM(
                id=image_path.name, owner_id=owner_id, filename=image_path.name,
                url=f"{settings.api_prefix}/upload/assets/{image_path.name}",
                size=image_path.stat().st_size, content_type="image/jpeg" if image_path.suffix.lower() in {".jpg", ".jpeg"} else f"image/{image_path.suffix.lstrip('.')}",
            ))
            session.flush()
            job = OcrJobORM(id=job_id, owner_id=owner_id, member_id=member_id,
                                  source_type=source_type, image_filename=image_path.name,
                                  original_filename=file.filename or image_path.name, status="queued",
                                  created_at=_db_now(session), lease_token="", attempts=0, result_json="", error="")
            session.add(job)
            response = _public_job(job)
    except Exception:
        if image_path is not None:
            image_path.unlink(missing_ok=True)
        raise
    return response


def get_scan_job(job_id: str, owner_id: str) -> dict[str, Any]:
    from app.db.session import SessionLocal
    scope = CURRENT_MEMBER.get()
    member_id = scope.member_id if scope is not None else self_member_id(owner_id)
    with SessionLocal() as session:
        job = session.scalar(select(OcrJobORM).where(OcrJobORM.id == job_id,
                             OcrJobORM.owner_id == owner_id, OcrJobORM.member_id == member_id))
        if (not owner_id or scope is not None and scope.owner_id != owner_id or job is None
                or job.completed_at is not None and job.completed_at <= _db_now(session) - OCR_JOB_RETENTION):
            raise KeyError(job_id)
        return _public_job(job)


def _field_value(fields: list[dict[str, Any]], labels: tuple[str, ...]) -> str:
    for field in fields:
        label = str(field.get("label", ""))
        if any(name in label for name in labels):
            return str(field.get("value", "")).strip()
    return ""


def _record_content(payload: OcrConfirmRequest) -> str:
    lines = []
    for field in payload.fields:
        label = str(field.get("label", "")).strip()
        value = str(field.get("value", "")).strip()
        reference = str(field.get("reference", "")).strip()
        status = str(field.get("status", "")).strip()
        if label and value:
            suffix = f"，参考范围 {reference}" if reference else ""
            warning = "，需关注" if status == "warning" else ""
            lines.append(f"{label}：{value}{suffix}{warning}")
    if not lines and payload.texts:
        lines = payload.texts[:20]

    source_note = f"来源图片：{payload.stored_file}" if payload.stored_file else "来源：OCR 上传识别"
    return "；".join(lines + [source_note])


def _record_items(payload: OcrConfirmRequest) -> list[MedicalRecordItem]:
    items: list[MedicalRecordItem] = []
    for field in payload.fields:
        label = str(field.get("label", "")).strip()
        value = str(field.get("value", "")).strip()
        if not label or not value or label == "识别文本":
            continue
        items.append(
            MedicalRecordItem(
                label=label,
                value=value,
                unit=str(field.get("unit", "")).strip(),
                reference=str(field.get("reference", "")).strip(),
                status=str(field.get("status", "normal")).strip() or "normal",
            )
        )
    return items


def confirm_ocr_result(payload: OcrConfirmRequest, owner_id: str = "") -> OcrConfirmResponse:
    source_type = payload.source_type
    if not payload.confirmed:
        raise ValueError("请先确认 OCR 字段后再归档")
    if not payload.fields and not payload.texts:
        raise ValueError("没有可确认的 OCR 结果")
    if source_type == "medicine":
        if payload.review_reason == "multiple_medicine_names" or any(field.get("reviewReason") == "multiple_medicine_names" for field in payload.fields):
            raise ValueError(_MEDICINE_MULTI_MESSAGE)
        joined_text = " ".join(payload.texts)
        name = _field_value(payload.fields, ("药品名称", "通用名称", "商品名称"))
        if not name:
            raise ValueError("请核对并填写药品名称后再归档")
        if not owner_id:
            raise ValueError("药品归档需要已登录用户")
        from app.services import medicine_management
        medicine = medicine_management.create_medicine(
            owner_id, Medicine(
                name=name[:80],
                dose=_field_value(payload.fields, ("用法用量", "用法", "用量")),
                specification=_field_value(payload.fields, ("规格",)),
                batch_number=_field_value(payload.fields, ("批号", "产品批号")),
                manufacturer=_field_value(payload.fields, ("生产企业", "生产厂家", "上市许可持有人", "委托生产企业", "制造商")),
                approval_number=_field_value(payload.fields, ("批准文号",)),
                stock=0,
                expire=_field_value(payload.fields, ("有效期",)),
                risk=f"OCR 确认入库，原文：{joined_text[:120]}",
                imagePath=payload.stored_file,
                ocrOutputDir=payload.output_dir,
            )
        )
        message = "OCR 药品已确认入库；说明书候选仍需单独审核和导入。"
        return OcrConfirmResponse(
            sourceType="medicine",
            medicine=medicine,
            message=message,
        )

    from datetime import date
    try:
        record_date = date.fromisoformat(payload.record_date).isoformat()
    except ValueError as exc:
        raise ValueError("请核对检查日期，使用 YYYY-MM-DD") from exc
    title = payload.title or "OCR 识别报告"
    record = data_store.create_record(
        MedicalRecord(
            owner_id=owner_id,
            title=title[:80],
            date=record_date,
            status="已确认",
            content=_record_content(payload),
            items=_record_items(payload),
        ),
        owner_id=owner_id,
    )
    return OcrConfirmResponse(sourceType=source_type, record=record, message="OCR 报告已确认入库。")