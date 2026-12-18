"""Run the existing OCR pipeline on reviewed local images without business writes."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

try:
    from .evaluate_ocr import read_jsonl, validate_samples
except ImportError:
    from evaluate_ocr import read_jsonl, validate_samples


BACKEND_DIR = Path(__file__).resolve().parents[1]
WORKER_ERRORS = frozenset({"engine_timeout", "engine_dependency_missing",
                           "worker_dependency_missing", "engine_execution_failed",
                           "worker_execution_or_result_error"})
WORKER_CODE = """
import json
from pathlib import Path
import sys
from scripts.run_ocr_benchmark import failure_code
try:
    from app.services.ocr.ocr_service import _scan_image_path
    result = _scan_image_path(Path(sys.argv[1]), source_type=sys.argv[2])
    output = {"fields": result["fields"], "texts": result["texts"]}
except Exception as exc:
    output = {"status": "failed", "error": failure_code(exc)}
print(json.dumps(output, ensure_ascii=False))
"""


def failure_code(error: Exception) -> str:
    if isinstance(error, subprocess.TimeoutExpired):
        return "engine_timeout"
    if isinstance(error, FileNotFoundError):
        return "engine_dependency_missing"
    if isinstance(error, ModuleNotFoundError):
        return "worker_dependency_missing"
    if isinstance(error, RuntimeError):
        return "engine_execution_failed"
    return "worker_execution_or_result_error"


def image_path(sample: dict, root: Path) -> Path:
    name = sample.get("image")
    if not isinstance(name, str) or not name.strip() or Path(name).is_absolute():
        raise ValueError(f"{sample['id']}: image must be a relative path")
    path = (root.resolve() / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f"{sample['id']}: image is missing or outside image root")
    return path


def run_sample(sample: dict, image: Path, timeout: int) -> dict:
    record = {"id": sample["id"], "source_type": sample["source_type"],
              "image_sha256": hashlib.sha256(image.read_bytes()).hexdigest()}
    environment = os.environ.copy()
    environment["DATABASE_URL"] = "sqlite://"
    environment["OCR_TIMEOUT_SECONDS"] = str(timeout)
    environment["OCR_MEDICINE_TIMEOUT_SECONDS"] = str(timeout)
    started = time.perf_counter()
    try:
        # Let the pipeline enforce the timeout and reap its own engine subprocess.
        completed = subprocess.run(
            [sys.executable, "-c", WORKER_CODE, str(image), sample["source_type"]],
            cwd=BACKEND_DIR, env=environment, capture_output=True, text=True, check=False,
        )
        if completed.returncode != 0:
            record.update(status="failed", error=f"worker_exit_{completed.returncode}")
        else:
            result = json.loads(completed.stdout.strip().splitlines()[-1])
            if not isinstance(result, dict):
                raise ValueError("invalid worker result")
            if result.get("status") == "failed":
                error = result.get("error")
                if not isinstance(error, str) or error not in WORKER_ERRORS:
                    raise ValueError("invalid worker error code")
                record.update(status="failed", error=error)
            else:
                if not isinstance(result.get("fields"), list) or not isinstance(result.get("texts"), list):
                    raise ValueError("invalid worker result")
                record.update(fields=result["fields"], texts=result["texts"], status="succeeded")
    except subprocess.TimeoutExpired:
        record.update(status="failed", error="worker_timeout")
    except (OSError, ValueError, IndexError):
        record.update(status="failed", error="worker_execution_or_result_error")
    record["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 3)
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--image-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("dev", "test"), default="test")
    parser.add_argument("--smoke", action="store_true", help="allow unreviewed development images for execution checks, never accuracy scoring")
    parser.add_argument("--limit", type=int, help="maximum samples, only allowed in smoke mode")
    parser.add_argument("--timeout", type=int, default=660, help="OCR engine timeout in seconds (30-1200); setup time is additional")
    args = parser.parse_args(argv)
    try:
        if not 30 <= args.timeout <= 1200:
            raise ValueError("timeout must be between 30 and 1200 seconds")
        if args.smoke and args.split != "dev":
            raise ValueError("smoke mode only accepts the dev split")
        if args.limit is not None and (not args.smoke or args.limit <= 0):
            raise ValueError("limit must be positive and is only allowed in smoke mode")
        samples = read_jsonl(args.manifest)
        validate_samples(samples, require_reviewed=not args.smoke)
        selected = [sample for sample in samples if sample["split"] == args.split]
        if not selected:
            raise ValueError(f"no samples in split {args.split!r}")
        if args.limit is not None:
            selected = selected[:args.limit]
        images = [(sample, image_path(sample, args.image_root)) for sample in selected]
        targets = {args.manifest.resolve(), *(path for _, path in images)}
        if args.output.resolve() in targets:
            raise ValueError("output must not overwrite inputs")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        failures = 0
        with args.output.open("x", encoding="utf-8") as stream:
            for index, (sample, path) in enumerate(images, 1):
                record = run_sample(sample, path, args.timeout)
                record["evaluation_mode"] = "smoke" if args.smoke else "benchmark"
                failures += record["status"] == "failed"
                stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
                stream.flush()
                print(f"{index}/{len(images)} {record['status']}", flush=True)
        purpose = "Smoke check only; not accuracy results." if args.smoke else "Score failures too."
        print(f"Predictions saved; samples={len(images)}, failures={failures}. {purpose}")
    except (OSError, ValueError) as exc:
        print(f"Benchmark failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
