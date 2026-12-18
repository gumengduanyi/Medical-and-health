"""Conservative geometry checks for medicine fields and local OCR retries."""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Callable


def entries(page: dict[str, Any] | None) -> list[dict[str, Any]]:
    if page is not None and not isinstance(page, dict):
        return []
    ocr = (page or {}).get('overall_ocr_res', {})
    if not isinstance(ocr, dict):
        return []
    texts, scores, boxes = (ocr.get(key) for key in ('rec_texts', 'rec_scores', 'rec_boxes'))
    if not all(isinstance(items, list) for items in (texts, scores, boxes)):
        return []
    if not texts or not len(texts) == len(scores) == len(boxes):
        return []
    result = []
    for index, (text, score, box) in enumerate(zip(texts, scores, boxes)):
        if (not isinstance(text, str) or not isinstance(score, (int, float))
                or isinstance(score, bool) or not math.isfinite(score) or not 0 <= score <= 1
                or not isinstance(box, (list, tuple)) or len(box) != 4
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box)
                or box[0] < 0 or box[1] < 0 or box[2] <= box[0] or box[3] <= box[1]):
            return []
        result.append({'index': index, 'text': text, 'score': score, 'box': list(box)})
    return result


def _key(text: str) -> str:
    return re.sub(r'\s+', '', text).casefold()


def associated_strength(page: dict[str, Any], name: str, validate: Callable[[str], str]) -> str:
    if not name.strip():
        return ''
    items = entries(page)
    anchors = [item for item in items if _key(item['text']) == _key(name)]
    # A name with its amount on the same detected text line has direct evidence.
    inline = []
    for item in items:
        if item['score'] < 0.95 or not item['text'].casefold().startswith(name.casefold()):
            continue
        value = validate(item['text'][len(name):].strip())
        if value:
            inline.append(value)
    if inline:
        return inline[0] if len({_key(value) for value in inline}) == 1 else ''
    candidates = []
    for anchor in anchors:
        if anchor['score'] < 0.90:
            continue
        a = anchor['box']
        height = a[3] - a[1]
        for item in items:
            value = validate(item['text'])
            if not value or item['score'] < 0.95:
                continue
            b = item['box']
            overlap = min(a[2], b[2]) - max(a[0], b[0])
            # Detector rectangles may slightly overlap even for separate printed rows.
            vertical = (overlap >= 0.35 * min(a[2] - a[0], b[2] - b[0])
                        and -0.3 * min(height, b[3] - b[1]) <= b[1] - a[3] <= 2 * height
                        and (b[1] + b[3]) / 2 > (a[1] + a[3]) / 2)
            line_overlap = min(a[3], b[3]) - max(a[1], b[1])
            horizontal = line_overlap >= 0.5 * min(height, b[3] - b[1]) and 0 <= b[0] - a[2] <= 2 * height
            if not (vertical or horizontal):
                continue
            blocked = False
            for other in items:
                if other['index'] in (anchor['index'], item['index']) or not other['text'].strip():
                    continue
                c = other['box']
                if vertical and a[3] <= (c[1] + c[3]) / 2 <= b[1]:
                    if min(a[2], b[2], c[2]) > max(a[0], b[0], c[0]):
                        blocked = True
                if horizontal and a[2] <= (c[0] + c[2]) / 2 <= b[0] and min(a[3], b[3], c[3]) > max(a[1], b[1], c[1]):
                    blocked = True
            if not blocked:
                candidates.append(value)
    return candidates[0] if candidates and len({_key(value) for value in candidates}) == 1 else ''


def plan_regions(page: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
    if not 1 <= limit <= 3:
        raise ValueError('Local OCR retries are limited to one through three regions')
    items = entries(page)
    if not items:
        return []
    median = sorted(item['box'][3] - item['box'][1] for item in items)[len(items) // 2]
    candidates = []
    for item in items:
        text, box = item['text'], item['box']
        if not 2 <= len(text.strip()) <= 60 or not re.search(r'[A-Za-z\u4e00-\u9fff]', text):
            continue
        if re.search(r'日期|地址|公司|说明|說明|\b(?:batch|expiry|manufacturer|directions|warning|street)\b', text, re.IGNORECASE):
            continue
        height = box[3] - box[1]
        if not 0.35 <= item['score'] < 0.95 or height < median:
            continue
        candidates.append((height * (1.1 - item['score']), item))
    selected = []
    for _, item in sorted(candidates, key=lambda pair: (-pair[0], pair[1]['index'])):
        b = item['box']
        if any(min(b[2], a['box'][2]) > max(b[0], a['box'][0])
               and min(b[3], a['box'][3]) > max(b[1], a['box'][1]) for a in selected):
            continue
        selected.append(item)
        if len(selected) == limit:
            break
    return selected


def recognise_regions(image: Any, page: dict[str, Any], recognizer: Any, model: str) -> list[dict[str, Any]]:
    import cv2
    import numpy as np

    if model not in ('mobile', 'server'):
        raise ValueError('Unsupported local recognition model')
    if not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[2] != 3:
        raise ValueError('Local OCR requires a three-channel image')
    height, width = image.shape[:2]
    if page.get('width') != width or page.get('height') != height:
        raise ValueError('OCR page dimensions do not match the supplied image frame')
    result = []
    for region in plan_regions(page):
        x1, y1, x2, y2 = region['box']
        if x2 > width or y2 > height:
            raise ValueError('OCR crop coordinates do not match the supplied image frame')
        padding = max(2, round((y2 - y1) * 0.08))
        bounds = [max(0, math.floor(x1) - padding), max(0, math.floor(y1) - padding),
                  min(width, math.ceil(x2) + padding), min(height, math.ceil(y2) + padding)]
        crop = image[bounds[1]:bounds[3], bounds[0]:bounds[2]].copy()
        crops, variants = [], []
        for angle in (0, 90, 180, 270):
            rotated = np.ascontiguousarray(np.rot90(crop, angle // 90))
            scale = min(2.0, 1600 / max(rotated.shape[:2]))
            if scale != 1:
                rotated = cv2.resize(rotated, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
            crops.append(rotated)
            variants.append((angle, 'original'))
            if angle == 0:
                gray = cv2.cvtColor(rotated, cv2.COLOR_BGR2GRAY)
                gray = cv2.createCLAHE(clipLimit=2, tileGridSize=(8, 8)).apply(gray)
                crops.append(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
                variants.append((angle, 'contrast'))
        predictions = list(recognizer.predict(crops, batch_size=1))
        if len(predictions) != len(variants):
            raise ValueError('Crop recognizer did not return every requested variant')
        alternatives = []
        for prediction, (angle, variant) in zip(predictions, variants):
            data = prediction.json
            if callable(data):
                data = data()
            if isinstance(data, str):
                import json
                data = json.loads(data)
            if not isinstance(data, dict):
                raise ValueError('Invalid crop recognition result')
            data = data.get('res', data)
            if not isinstance(data, dict):
                raise ValueError('Invalid crop recognition result')
            text, score = data.get('rec_text'), data.get('rec_score')
            if not isinstance(text, str) or not isinstance(score, (int, float)) or isinstance(score, bool) or not math.isfinite(score) or not 0 <= score <= 1:
                raise ValueError('Invalid crop recognition result')
            alternatives.append({'text': text, 'score': float(score), 'rotationCCW': angle, 'variant': variant})
        result.append({'sourceIndex': region['index'], 'box': bounds, 'originalText': region['text'],
                       'originalScore': region['score'], 'model': model, 'alternatives': alternatives,
                       'cropSha256': hashlib.sha256(crop.tobytes()).hexdigest(),
                       'needsReview': True, 'applied': False})
    return result
