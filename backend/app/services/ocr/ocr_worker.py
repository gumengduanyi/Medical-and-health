"""Isolated OCR process; stdout is reserved for the JSON-lines protocol."""

from __future__ import annotations

import importlib.util
import json
import logging
import os
from pathlib import Path
import sys
import time
from contextlib import contextmanager


def report_model_options(config: dict, cache_root: Path | None = None) -> dict:
    root = cache_root or Path(os.environ.get("PADDLE_PDX_CACHE_HOME", str(Path.home() / ".paddlex")))
    models = {"layout_detection": "PP-DocLayout_plus-L"}
    if config["use_tables"]:
        models.update({
            "region_detection": "PP-DocBlockLayout",
            "text_detection": "PP-OCRv5_server_det",
            "text_recognition": "PP-OCRv5_server_rec",
            "textline_orientation": "PP-LCNet_x1_0_textline_ori",
            "table_classification": "PP-LCNet_x1_0_table_cls",
            "wired_table_structure_recognition": "SLANeXt_wired",
            "wireless_table_structure_recognition": "SLANet_plus",
            "wired_table_cells_detection": "RT-DETR-L_wired_table_cell_det",
            "wireless_table_cells_detection": "RT-DETR-L_wireless_table_cell_det",
            "table_orientation_classify": "PP-LCNet_x1_0_doc_ori",
        })
    else:
        models.update(text_detection="PP-OCRv5_mobile_det",
                      text_recognition="PP-OCRv5_mobile_rec")
    if config["use_orientation"]:
        models["doc_orientation_classify"] = "PP-LCNet_x1_0_doc_ori"
    if config["use_unwarping"]:
        models["doc_unwarping"] = "UVDoc"
    options = {}
    missing = []
    def present(path):
        return path.is_file() and path.stat().st_size > 0
    for key, name in models.items():
        directory = root / "official_models" / name
        if not (all(present(directory / file) for file in ("inference.yml", "inference.pdiparams"))
                and any(present(directory / file) for file in ("inference.json", "inference.pdmodel"))):
            missing.append(name)
        options[key + "_model_name"] = name
        options[key + "_model_dir"] = str(directory.resolve())
    if missing:
        raise RuntimeError("Report OCR models unavailable or incomplete: " + ", ".join(sorted(set(missing)))
                           + ". Prepare and validate the report model cache before retrying; no task-time download attempted.")
    return options


@contextmanager
def ocr_stage(kind: str, stage: str, timings: dict | None = None):
    started = time.monotonic()
    status = "ok"
    print("OCR_STAGE " + json.dumps({"kind": kind, "stage": stage, "status": "started",
          "elapsed_ms": 0}), file=sys.stderr, flush=True)
    try:
        yield
    except Exception:
        status = "failed"
        raise
    finally:
        elapsed = round((time.monotonic() - started) * 1000, 3)
        if timings is not None:
            timings[stage] = elapsed
        print("OCR_STAGE " + json.dumps({"kind": kind, "stage": stage, "status": status,
              "elapsed_ms": elapsed}), file=sys.stderr, flush=True)


def json_default(value):
    return value.tolist() if hasattr(value, "tolist") else str(value)


def prediction_data(prediction):
    data = getattr(prediction, "json", prediction)
    if callable(data):
        data = data()
    if isinstance(data, str):
        data = json.loads(data)
    if not isinstance(data, dict):
        raise ValueError("OCR prediction is not a structured object")
    return data.get("res", data)


def export_report(prediction, output_dir: Path, save_debug: bool) -> None:
    visual_dir = output_dir / "visual"
    visual_dir.mkdir(exist_ok=True)
    methods = ("save_to_html", "save_to_img", "save_to_xlsx") if save_debug else ("save_to_html",)
    for name in methods:
        method = getattr(prediction, name, None)
        if callable(method):
            try:
                method(str(visual_dir))
            except Exception:
                logging.getLogger(__name__).warning("Optional OCR export failed: %s", name, exc_info=True)


class OcrEngine:
    def __init__(self, kind: str, config: dict):
        self.kind = kind
        self.config = config
        self.engine = None
        self.recognizer = None
        self.crop_module = None
        self.loads = 0
        self.requests = 0

    def _load(self):
        if self.engine is not None:
            return
        if self.kind == "medicine":
            from paddleocr import PaddleOCR

            self.engine = PaddleOCR(
                lang="ch", ocr_version="PP-OCRv5",
                text_detection_model_name="PP-OCRv5_mobile_det",
                text_recognition_model_name="PP-OCRv5_mobile_rec",
                use_doc_orientation_classify=self.config["use_orientation"],
                use_doc_unwarping=False, use_textline_orientation=False,
                cpu_threads=self.config.get("cpu_threads", 4),
            )
            if self.config["crop_model"] != "off":
                spec = importlib.util.spec_from_file_location(
                    "medicine_ocr_regions",
                    Path(__file__).resolve().parents[1] / "medicines" / "medicine_ocr_regions.py")
                self.crop_module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(self.crop_module)
        else:
            with ocr_stage(self.kind, "model_preflight"):
                model_options = report_model_options(self.config)
            os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
            from paddleocr import PPStructureV3

            options = {
                "use_table_recognition": self.config["use_tables"],
                "use_formula_recognition": False,
                "use_chart_recognition": False,
                "use_seal_recognition": False,
                "use_doc_orientation_classify": self.config["use_orientation"],
                "use_doc_unwarping": self.config["use_unwarping"],
                "cpu_threads": self.config.get("cpu_threads", 4),
                **model_options,
            }
            if not self.config["use_tables"]:
                options.update(
                    use_formula_recognition=False, use_chart_recognition=False,
                    use_seal_recognition=False, use_region_detection=False,
                    layout_detection_model_name=None,
                    text_detection_model_name="PP-OCRv5_mobile_det",
                    text_recognition_model_name="PP-OCRv5_mobile_rec",
                    use_textline_orientation=False,
                )
            self.engine = PPStructureV3(**options)
        self.loads += 1

    def execute(self, image_path: str, output_dir: str, rotation: int = 0) -> dict:
        import cv2
        import numpy as np
        from PIL import Image, UnidentifiedImageError

        started = time.monotonic()
        timings = {}
        image_path = Path(image_path)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        try:
            with Image.open(image_path) as source:
                width, height = source.size
                if width * height > self.config["max_pixels"]:
                    raise ValueError("Image exceeds OCR pixel limit")
        except UnidentifiedImageError:
            pass
        cv2.setNumThreads(1)
        image = cv2.imread(str(image_path))
        if image is None:
            raise ValueError("OCR image cannot be read")
        rotations = {0: None, 90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180,
                     270: cv2.ROTATE_90_COUNTERCLOCKWISE}
        if rotation not in rotations or (rotation and self.kind != "medicine"):
            raise ValueError("Unsupported OCR rotation")
        if rotation:
            image = cv2.rotate(image, rotations[rotation])
        height, width = image.shape[:2]
        scale = min(2.0, self.config["max_side"] / max(height, width))
        if abs(scale - 1.0) > 0.01:
            interpolation = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=interpolation)
        original_frame = image.copy() if self.kind == "medicine" else None
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        lightness, a_channel, b_channel = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        image = cv2.cvtColor(cv2.merge((clahe.apply(lightness), a_channel, b_channel)), cv2.COLOR_LAB2BGR)
        timings["preprocess"] = round((time.monotonic() - started) * 1000, 3)
        with ocr_stage(self.kind, "model_load", timings):
            self._load()
        if self.kind == "medicine":
            with ocr_stage(self.kind, "inference", timings):
                predictions = list(self.engine.predict(
                    image, use_doc_orientation_classify=self.config["use_orientation"],
                    use_doc_unwarping=False, use_textline_orientation=False,
                ) or [])
            pages = []
            for prediction in predictions or []:
                data = prediction_data(prediction)
                texts = data.get("rec_texts", [])
                boxes = []
                for raw_box in data.get("rec_boxes", data.get("rec_polys", [])):
                    points = np.asarray(raw_box).reshape(-1, 2)
                    if points.size < 4:
                        continue
                    boxes.append([float(points[:, 0].min()), float(points[:, 1].min()),
                                  float(points[:, 0].max()), float(points[:, 1].max())])
                page = {
                    "width": int(data.get("img_width", image.shape[1])),
                    "height": int(data.get("img_height", image.shape[0])),
                    "doc_preprocessor_res": {"angle": data.get("doc_preprocessor_res", {}).get("angle")},
                    "overall_ocr_res": {
                        "rec_texts": texts, "rec_scores": data.get("rec_scores", []),
                        "rec_boxes": boxes if len(boxes) == len(texts) else [],
                    },
                }
                if self.crop_module is not None and self.crop_module.plan_regions(page):
                    if self.recognizer is None:
                        from paddleocr import TextRecognition

                        self.recognizer = TextRecognition(
                            model_name="PP-OCRv5_" + self.config["crop_model"] + "_rec",
                            cpu_threads=self.config.get("cpu_threads", 4))
                    frame = original_frame
                    if self.config["use_orientation"]:
                        frame = prediction.get("doc_preprocessor_res", {}).get("output_img")
                        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
                            raise ValueError("Missing transformed image for orientation-aware OCR crops")
                    page["width"], page["height"] = int(frame.shape[1]), int(frame.shape[0])
                    page["localRecognition"] = self.crop_module.recognise_regions(
                        frame, page, self.recognizer, self.config["crop_model"])
                pages.append(page)
        else:
            with ocr_stage(self.kind, "inference", timings):
                pages = list(self.engine.predict(
                    image, use_table_recognition=self.config["use_tables"],
                    use_doc_orientation_classify=self.config["use_orientation"],
                    use_doc_unwarping=self.config["use_unwarping"],
                    use_e2e_wireless_table_rec_model=self.config["use_tables"],
                ))
            if pages:
                with ocr_stage(self.kind, "export", timings):
                    export_report(pages[0], output_dir, self.config["save_engine_result"])
            # PaddleX's JSON view excludes full-page image arrays while retaining table coordinates.
            with ocr_stage(self.kind, "parse", timings):
                pages = [prediction_data(page) for page in pages]
            for page in pages:
                page.setdefault("width", int(image.shape[1]))
                page.setdefault("height", int(image.shape[0]))
        raw = json.loads(json.dumps(pages, ensure_ascii=False, default=json_default))
        if self.config["save_engine_result"]:
            (output_dir / "engine.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        self.requests += 1
        return {"raw": raw, "worker": {"pid": os.getpid(), "engineLoads": self.loads,
                "requests": self.requests, "elapsedMs": round((time.monotonic() - started) * 1000, 3),
                "stageTimingsMs": timings}}


def main() -> None:
    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    kind = sys.argv[1]
    if kind not in {"medicine", "report"}:
        raise ValueError("Unsupported OCR worker type")
    engine = None
    for line in sys.stdin:
        request_id = None
        try:
            payload = json.loads(line)
            request_id = payload["id"]
            if engine is None:
                engine = OcrEngine(kind, payload["config"])
            elif engine.config != payload["config"]:
                raise ValueError("OCR configuration changed; restart worker")
            response = {"id": request_id, **engine.execute(payload["image_path"], payload["output_dir"],
                                                           payload.get("rotation", 0))}
        except Exception as exc:
            logging.getLogger(__name__).exception("OCR worker request failed")
            response = {"id": request_id, "error": f"{type(exc).__name__}: {str(exc)[:1000]}"}
        protocol.write(json.dumps(response, ensure_ascii=False) + "\n")
        protocol.flush()


if __name__ == "__main__":
    main()
