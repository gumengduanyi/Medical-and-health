from __future__ import annotations

import json
import re
import subprocess
import tempfile
import textwrap
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any

from fastapi import UploadFile

from app.core.config import settings
from app.schemas.models import (
    MedicalRecord,
    MedicalRecordItem,
    Medicine,
    OcrConfirmRequest,
    OcrConfirmResponse,
)
from app.services import data_store
from app.services.upload_service import detect_image_type


class OcrCapacityError(RuntimeError):
    pass


OCR_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr-job")
OCR_JOB_SLOTS = BoundedSemaphore(settings.ocr_max_pending_jobs)
OCR_JOBS: dict[str, dict[str, Any]] = {}
OCR_JOBS_LOCK = Lock()
MAX_RETAINED_OCR_JOBS = 500
MAX_OCR_IMAGE_SIZE = 15 * 1024 * 1024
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


def _save_upload(file: UploadFile) -> Path:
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


def _run_ppstructure(image_path: Path, source_type: str = "report") -> dict[str, Any]:
    script = textwrap.dedent(
        """
        import json
        import sys
        from pathlib import Path

        import cv2
        from PIL import Image, UnidentifiedImageError
        from paddleocr import PPStructureV3


        def safe_call(obj, method_name, *args):
            method = getattr(obj, method_name, None)
            if not callable(method):
                return False
            try:
                method(*args)
                return True
            except Exception:
                return False


        image_path = Path(sys.argv[1])
        output_dir = Path(sys.argv[2])
        visual_dir = output_dir / 'visual'
        visual_dir.mkdir(parents=True, exist_ok=True)

        max_pixels = int(sys.argv[8])
        try:
            with Image.open(image_path) as source:
                width, height = source.size
                if width * height > max_pixels:
                    raise ValueError(f'图片像素数超过上限 {max_pixels}: {width}x{height}')
        except UnidentifiedImageError:
            pass

        cv2.setNumThreads(1)
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f'图片读取失败: {image_path}')

        # OCR 对小字和低对比度照片更敏感，先做轻量放大并限制最长边。
        height, width = image.shape[:2]
        max_side = int(sys.argv[3])
        use_orientation = sys.argv[4] == '1'
        use_unwarping = sys.argv[5] == '1'
        scale = min(2.0, max_side / max(height, width))
        if abs(scale - 1.0) > 0.01:
            interpolation = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=interpolation)
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        lightness, a_channel, b_channel = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        image = cv2.cvtColor(cv2.merge((clahe.apply(lightness), a_channel, b_channel)), cv2.COLOR_LAB2BGR)

        use_tables = sys.argv[7] == '1'
        engine_options = {
            'use_table_recognition': use_tables,
            'use_doc_orientation_classify': use_orientation,
            'use_doc_unwarping': use_unwarping,
        }
        if not use_tables:
            engine_options.update({
                'use_formula_recognition': False,
                'use_chart_recognition': False,
                'use_seal_recognition': False,
                'use_region_detection': False,
                'layout_detection_model_name': None,
                'text_detection_model_name': 'PP-OCRv5_mobile_det',
                'text_recognition_model_name': 'PP-OCRv5_mobile_rec',
                'use_textline_orientation': False,
            })
        engine = PPStructureV3(**engine_options)
        result = engine.predict(
            image,
            use_table_recognition=use_tables,
            use_doc_orientation_classify=use_orientation,
            use_doc_unwarping=use_unwarping,
            use_e2e_wireless_table_rec_model=use_tables,
        )

        first = result[0] if result else None
        if first is not None:
            safe_call(first, 'save_to_img', str(visual_dir))
            safe_call(first, 'save_to_html', str(visual_dir))
            safe_call(first, 'save_to_xlsx', str(visual_dir))

        def json_default(value):
            if hasattr(value, 'tolist'):
                return value.tolist()
            return str(value)

        serializable = json.loads(json.dumps(result, ensure_ascii=False, default=json_default))
        if len(sys.argv) > 6 and sys.argv[6] == '1':
            (output_dir / 'engine.json').write_text(json.dumps(serializable, ensure_ascii=False), encoding='utf-8')
        print(json.dumps(serializable, ensure_ascii=False))
        """
    )
    output_dir = image_path.parent / f"{image_path.stem}_structure"
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".py", encoding="utf-8", delete=False) as script_file:
        script_file.write(script)
        script_path = Path(script_file.name)

    try:
        completed = subprocess.run(
            [settings.ocr_python, str(script_path), str(image_path), str(output_dir),
             str(settings.ocr_max_side), "1" if settings.ocr_use_orientation else "0",
             "1" if settings.ocr_use_unwarping else "0",
              "1" if settings.ocr_save_engine_result else "0",
             "1" if source_type != "medicine" else "0",
             str(settings.ocr_max_image_pixels)],
            capture_output=True,
            text=True,
            timeout=settings.ocr_timeout_seconds,
            check=False,
        )
    finally:
        script_path.unlink(missing_ok=True)

    if completed.returncode != 0:
        error_output = (completed.stderr or completed.stdout or "").strip()
        detail = error_output[-2000:] if error_output else "无错误输出"
        raise RuntimeError(f"OCR 引擎执行失败（退出码 {completed.returncode}）：{detail}")

    stdout = completed.stdout.strip().splitlines()
    if not stdout:
        raise RuntimeError("PaddleOCR 没有返回识别结果")
    return {"raw": json.loads(stdout[-1]), "output_dir": str(output_dir)}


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


def _extract_medicine_fields(texts: list[str]) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    labelled_keywords = (
        "药品名称",
        "通用名称",
        "商品名称",
        "用法用量",
        "用法",
        "用量",
        "规格",
        "有效期",
        "生产日期",
        "批准文号",
        "生产企业",
        "生产厂家",
        "上市许可持有人",
        "委托生产企业",
        "制造商",
    )

    def add_field(label: str, value: str) -> None:
        value = re.sub(r"\s+", " ", value).strip(" ：:：")
        if value and not any(item["label"] == label for item in fields):
            fields.append({"label": label, "value": value, "status": "pending"})

    for text in texts:
        for keyword in labelled_keywords:
            match = re.search(rf"{re.escape(keyword)}\s*[：:]?\s*(.+)", text)
            if match:
                add_field(keyword, match.group(1))
                break

    name_field = next((item for item in fields if item["label"] in ("药品名称", "通用名称", "商品名称")), None)
    if name_field is None:
        ignored = (
            "用法",
            "用量",
            "规格",
            "有效期",
            "生产日期",
            "批准文号",
            "生产企业",
            "生产厂家",
            "上市许可持有人",
            "委托生产企业",
            "制造商",
            "注意事项",
            "禁忌",
        )
        strength = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?\s*(?:mg|mcg|µg|μg|g|ml|毫克|微克|克|毫升)\b", re.IGNORECASE)
        for index, text in enumerate(texts):
            match = strength.search(text)
            if not match:
                continue
            preceding = text[:match.start()].strip(" -—:：,，") or (texts[index - 1] if index else "")
            candidate_match = re.search(r"([\u4e00-\u9fff][\u4e00-\u9fffA-Za-z·（）()-]{1,79}|[A-Za-z][A-Za-z'-]{3,79})$", preceding.strip())
            if candidate_match:
                candidate = candidate_match.group(1)
                if not any(keyword in candidate for keyword in ignored):
                    add_field("药品名称", candidate[:80])
                    break
        if not any(item["label"] == "药品名称" for item in fields):
            dosage_forms = ("肠溶片", "缓释片", "胶囊", "颗粒", "口服液", "注射液", "滴眼液", "软膏", "乳膏", "片", "丸")
            candidate = next((text for text in texts if 2 <= len(text) <= 80
                              and text.endswith(dosage_forms)
                              and not any(keyword in text for keyword in ignored)), "")
            if candidate:
                add_field("药品名称", candidate)

    name = next((item["value"] for item in fields if item["label"] in ("药品名称", "通用名称", "商品名称")), "")
    if name and not any(item["label"] == "规格" for item in fields):
        for index, text in enumerate(texts):
            if name.casefold() not in text.casefold():
                continue
            suffix = text[text.casefold().find(name.casefold()) + len(name):]
            nearby = suffix or (texts[index + 1] if index + 1 < len(texts) else "")
            match = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?\s*(?:mg|mcg|µg|μg|g|ml|毫克|微克|克|毫升))\s*", nearby, re.IGNORECASE)
            if match:
                add_field("规格", match.group(1).replace(" ", ""))
                break

    if texts:
        add_field("识别文本", " ".join(texts)[:240])
    return fields[:10]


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
    "label": {"检验项目", "检测项目", "项目名称", "指标名称", "项目"},
    "value": {"结果", "检验结果", "检测结果", "测定值", "检测值", "结果值"},
    "unit": {"单位", "结果单位"},
    "reference": {"参考范围", "参考区间", "参考值", "正常范围"},
    "flag": {"标记", "异常标记", "异常提示", "提示", "异常"},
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
        for index, cell in enumerate(row):
            header = re.sub(r"\s+", "", cell).strip("：:")
            for key, aliases in _TABLE_HEADERS.items():
                if header in aliases:
                    mapped[key] = index
        if "label" in mapped and "value" in mapped:
            columns = mapped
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
        if item["flag"] not in ("", "↑", "↓", "高", "低", "H", "L"):
            item["flagNeedsReview"] = True
        item["status"] = "warning" if item["flag"] else _field_status(
            item["label"], item["value"], item["reference"]
        )
        fields.append(item)
        if len(fields) >= 100:
            break
    return fields


def _extract_table_fields(page: dict[str, Any], output_dir: str) -> list[dict[str, Any]]:
    tables = page.get("table_res_list", [])
    contents = [table["pred_html"] for table in tables
                if isinstance(table, dict) and isinstance(table.get("pred_html"), str)]
    if not contents:
        contents = [path.read_text(encoding="utf-8")
                    for path in sorted(Path(output_dir).rglob("*.html"))]
    return [field for content in contents for field in _fields_from_table_html(content)][:100]


def _run_text_ocr(image_path: Path) -> dict[str, Any]:
    script = textwrap.dedent(
        """
        import json
        import sys
        from pathlib import Path

        import cv2
        import numpy as np
        from PIL import Image, UnidentifiedImageError
        from paddleocr import PaddleOCR

        image_path = Path(sys.argv[1])
        output_dir = Path(sys.argv[2])
        output_dir.mkdir(parents=True, exist_ok=True)
        max_pixels = int(sys.argv[5])
        try:
            with Image.open(image_path) as source:
                width, height = source.size
                if width * height > max_pixels:
                    raise ValueError(f'图片像素数超过上限 {max_pixels}: {width}x{height}')
        except UnidentifiedImageError:
            pass

        cv2.setNumThreads(1)
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError(f'图片读取失败: {image_path}')

        height, width = image.shape[:2]
        max_side = int(sys.argv[3])
        scale = min(2.0, max_side / max(height, width))
        if abs(scale - 1.0) > 0.01:
            interpolation = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=interpolation)
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        lightness, a_channel, b_channel = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        image = cv2.cvtColor(cv2.merge((clahe.apply(lightness), a_channel, b_channel)), cv2.COLOR_LAB2BGR)

        engine = PaddleOCR(
            lang='ch',
            ocr_version='PP-OCRv5',
            text_detection_model_name='PP-OCRv5_mobile_det',
            text_recognition_model_name='PP-OCRv5_mobile_rec',
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        predictions = engine.predict(
            image,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        pages = []
        for prediction in predictions or []:
            data = prediction.json if hasattr(prediction, 'json') else prediction
            if callable(data):
                data = data()
            if isinstance(data, str):
                data = json.loads(data)
            data = data.get('res', data) if isinstance(data, dict) else {}
            texts = data.get('rec_texts', [])
            scores = data.get('rec_scores', [])
            raw_boxes = data.get('rec_boxes', data.get('rec_polys', []))
            boxes = []
            for raw_box in raw_boxes:
                points = np.asarray(raw_box).reshape(-1, 2)
                if points.size < 4:
                    continue
                boxes.append([
                    float(points[:, 0].min()), float(points[:, 1].min()),
                    float(points[:, 0].max()), float(points[:, 1].max()),
                ])
            pages.append({
                'width': int(data.get('img_width', image.shape[1])),
                'height': int(data.get('img_height', image.shape[0])),
                'overall_ocr_res': {
                    'rec_texts': texts,
                    'rec_scores': scores,
                    'rec_boxes': boxes if len(boxes) == len(texts) else [],
                },
            })

        serializable = json.loads(json.dumps(pages, ensure_ascii=False, default=lambda value: value.tolist() if hasattr(value, 'tolist') else str(value)))
        if sys.argv[4] == '1':
            (output_dir / 'engine.json').write_text(json.dumps(serializable, ensure_ascii=False), encoding='utf-8')
        print(json.dumps(serializable, ensure_ascii=False))
        """
    )
    output_dir = image_path.parent / f"{image_path.stem}_ocr"
    with tempfile.NamedTemporaryFile("w", suffix=".py", encoding="utf-8", delete=False) as script_file:
        script_file.write(script)
        script_path = Path(script_file.name)

    try:
        completed = subprocess.run(
            [settings.ocr_python, str(script_path), str(image_path), str(output_dir),
             str(settings.ocr_max_side), "1" if settings.ocr_save_engine_result else "0",
             str(settings.ocr_max_image_pixels)],
            capture_output=True,
            text=True,
            timeout=settings.ocr_medicine_timeout_seconds,
            check=False,
        )
    finally:
        script_path.unlink(missing_ok=True)

    if completed.returncode != 0:
        error_output = (completed.stderr or completed.stdout or "").strip()
        detail = error_output[-2000:] if error_output else "无错误输出"
        raise RuntimeError(f"PaddleOCR 文本识别失败（退出码 {completed.returncode}）：{detail}")

    stdout = completed.stdout.strip().splitlines()
    if not stdout:
        raise RuntimeError("PaddleOCR 没有返回文本识别结果")
    return {"raw": json.loads(stdout[-1]), "output_dir": str(output_dir)}


def _scan_image_path(image_path: Path, original_filename: str = "", source_type: str = "report") -> dict[str, Any]:
    result = _run_text_ocr(image_path) if source_type == "medicine" else _run_ppstructure(image_path)
    pages = result["raw"]
    page = pages[0] if pages else {}
    texts = _extract_texts(page)
    ocr_scores = _extract_ocr_scores(page)
    boxes = _extract_layout_boxes(page)
    table_scores = [box["score"] for box in boxes if box["label"] == "table"]
    if source_type == "medicine":
        fields = _extract_medicine_fields(texts)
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
    return {
        "id": image_path.stem,
        "sourceType": source_type,
        "confidence": confidence,
        "fields": fields,
        "texts": texts,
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
            "PaddleOCR 纯文本识别完成，请核对后再入库。"
            if source_type == "medicine"
            else "PaddleOCR PPStructureV3 识别完成，请核对后再入库。"
        ),
    }


def scan_upload(file: UploadFile, source_type: str = "report") -> dict[str, Any]:
    image_path = _save_upload(file)
    return _scan_image_path(image_path, file.filename or image_path.name, source_type)


def _utc_now() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


def _update_job(job_id: str, **changes: Any) -> None:
    with OCR_JOBS_LOCK:
        OCR_JOBS[job_id].update(changes)


def _prune_ocr_jobs() -> None:
    with OCR_JOBS_LOCK:
        completed = [
            job_id for job_id, job in OCR_JOBS.items()
            if job.get("status") in {"succeeded", "failed"}
        ]
        excess = max(0, len(OCR_JOBS) - MAX_RETAINED_OCR_JOBS + 1)
        for job_id in completed[:excess]:
            OCR_JOBS.pop(job_id, None)


def _run_scan_job(job_id: str, image_path: Path, original_filename: str, source_type: str) -> None:
    try:
        _update_job(job_id, status="processing", startedAt=_utc_now(), message="OCR 识别中")
        result = _scan_image_path(image_path, original_filename, source_type)
        result["storedFile"] = f"{settings.api_prefix}/upload/assets/{image_path.name}"
        result["outputDir"] = ""
    except Exception as exc:
        _update_job(job_id, status="failed", error=str(exc), completedAt=_utc_now(), message="OCR 识别失败")
    else:
        _update_job(job_id, status="succeeded", result=result, completedAt=_utc_now(), message="OCR 识别完成")
    finally:
        OCR_JOB_SLOTS.release()


def submit_scan_job(file: UploadFile, source_type: str = "report", owner_id: str = "") -> dict[str, Any]:
    if not OCR_JOB_SLOTS.acquire(blocking=False):
        raise OcrCapacityError("OCR 正在处理其他任务，请稍后重试")
    if not owner_id:
        OCR_JOB_SLOTS.release()
        raise ValueError("OCR 上传需要已登录用户")
    image_path = None
    try:
        image_path = _save_upload(file)
        from app.db.models import UploadAssetORM
        from app.db.session import SessionLocal
        with SessionLocal() as session:
            session.add(UploadAssetORM(
                id=image_path.name, owner_id=owner_id, filename=image_path.name,
                url=f"{settings.api_prefix}/upload/assets/{image_path.name}",
                size=image_path.stat().st_size, content_type="image/jpeg" if image_path.suffix.lower() in {".jpg", ".jpeg"} else f"image/{image_path.suffix.lstrip('.')}",
            ))
            session.commit()
    except Exception:
        if image_path is not None:
            image_path.unlink(missing_ok=True)
        OCR_JOB_SLOTS.release()
        raise

    job_id = uuid.uuid4().hex
    job = {
        "_owner_id": owner_id,
        "jobId": job_id,
        "status": "queued",
        "sourceType": source_type,
        "createdAt": _utc_now(),
        "message": "OCR 任务已创建",
    }
    _prune_ocr_jobs()
    with OCR_JOBS_LOCK:
        OCR_JOBS[job_id] = job
    try:
        OCR_EXECUTOR.submit(_run_scan_job, job_id, image_path, file.filename or image_path.name, source_type)
    except Exception:
        with OCR_JOBS_LOCK:
            OCR_JOBS.pop(job_id, None)
        image_path.unlink(missing_ok=True)
        OCR_JOB_SLOTS.release()
        raise
    return {key: value for key, value in job.items() if not key.startswith("_")}


def get_scan_job(job_id: str, owner_id: str | None = None) -> dict[str, Any]:
    with OCR_JOBS_LOCK:
        job = OCR_JOBS.get(job_id)
        if job is None or (owner_id is not None and job.get("_owner_id") != owner_id):
            raise KeyError(job_id)
        return {key: value for key, value in job.items() if not key.startswith("_")}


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
                dose=_field_value(payload.fields, ("用法用量", "用法", "用量", "规格")),
                specification=_field_value(payload.fields, ("规格",)),
                manufacturer=_field_value(payload.fields, ("生产企业", "生产厂家", "上市许可持有人", "制造商")),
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