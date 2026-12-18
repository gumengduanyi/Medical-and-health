from __future__ import annotations

import math
import re
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any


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
