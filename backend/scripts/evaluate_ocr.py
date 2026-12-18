"""Score local OCR predictions against manually reviewed JSONL annotations."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
import unicodedata


REPORT_KEYS = ("label", "value", "unit", "reference", "flag")
MEDICINE_KEYS = ("label", "value")


def normalise(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).split())


def read_jsonl(path: Path, *, allow_empty: bool = False) -> list[dict]:
    records = []
    ids = set()
    with path.open(encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError(f"{path.name}:{line_number}: expected an object")
            sample_id = record.get("id")
            if not isinstance(sample_id, str) or not sample_id.strip() or sample_id in ids:
                raise ValueError(f"{path.name}:{line_number}: missing or duplicate id")
            ids.add(sample_id)
            records.append(record)
    if not records and not allow_empty:
        raise ValueError(f"{path.name}: empty input")
    return records


def validate_fields(fields: object, source_type: str, *, annotation: bool) -> list[dict]:
    if not isinstance(fields, list):
        raise ValueError("fields must be a list")
    keys = REPORT_KEYS if source_type == "report" else MEDICINE_KEYS
    for field in fields:
        if not isinstance(field, dict):
            raise ValueError("each field must be an object")
        required = keys if annotation else MEDICINE_KEYS
        if any(key not in field for key in required):
            raise ValueError(f"missing required field keys: {required}")
        if any(not isinstance(field.get(key, ""), str) for key in keys):
            raise ValueError("field values must be strings; preserve decimal precision and units")
        if not normalise(field["label"]):
            raise ValueError("field label cannot be empty")
    return fields


def validate_samples(samples: list[dict], *, require_reviewed: bool = True) -> None:
    group_splits = {}
    sample_ids = set()
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError("samples must be objects")
        sample_id = sample.get("id")
        if not isinstance(sample_id, str) or not sample_id.strip() or sample_id in sample_ids:
            raise ValueError("missing or duplicate sample id")
        sample_ids.add(sample_id)
        if sample.get("source_type") not in ("report", "medicine"):
            raise ValueError("source_type must be report or medicine")
        if require_reviewed and sample.get("reviewed") is not True:
            raise ValueError(f"{sample['id']}: annotations must be manually reviewed")
        if sample.get("split") not in ("dev", "test"):
            raise ValueError("split must be dev or test")
        for key in ("group_id", "source", "license"):
            if not isinstance(sample.get(key), str) or not sample[key].strip():
                raise ValueError(f"{sample['id']}: missing {key}")
        group = sample["group_id"]
        if group in group_splits and group_splits[group] != sample["split"]:
            raise ValueError(f"group {group!r} leaks across dev/test splits")
        group_splits[group] = sample["split"]
        tags = sample.get("tags", [])
        if not isinstance(tags, list) or any(not isinstance(tag, str) or not tag for tag in tags):
            raise ValueError("tags must be a list of nonempty strings")
        validate_fields(sample.get("fields"), sample["source_type"], annotation=True)
        if "text" in sample and not isinstance(sample["text"], str):
            raise ValueError("reference text must be a string")


def counts(expected: Counter, predicted: Counter) -> dict:
    return {"true_positive": sum((expected & predicted).values()),
            "expected": sum(expected.values()), "predicted": sum(predicted.values())}


def finish_counts(totals: dict) -> dict:
    tp, expected, predicted = (totals[key] for key in ("true_positive", "expected", "predicted"))
    return {**totals, "precision": tp / predicted if predicted else None,
            "recall": tp / expected if expected else None,
            "f1": 2 * tp / (expected + predicted) if expected + predicted else None,
            "missing": expected - tp, "extra_or_wrong": predicted - tp}


def field_counter(fields: list[dict], keys: tuple[str, ...]) -> Counter:
    return Counter(tuple(normalise(field.get(key, "")) for key in keys) for field in fields)


def edit_distance(reference: str, prediction: str) -> int:
    if len(reference) < len(prediction):
        reference, prediction = prediction, reference
    previous = list(range(len(prediction) + 1))
    for row, expected in enumerate(reference, 1):
        current = [row]
        for column, actual in enumerate(prediction, 1):
            current.append(min(current[-1] + 1, previous[column] + 1,
                               previous[column - 1] + (expected != actual)))
        previous = current
    return previous[-1]


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def score_sample(sample: dict, prediction: dict | None) -> dict:
    source_type = sample["source_type"]
    if prediction is not None and prediction.get("source_type", prediction.get("sourceType", source_type)) != source_type:
        raise ValueError(f"{sample['id']}: prediction source type mismatch")
    failed = prediction is None or bool(prediction.get("error")) or prediction.get("status") == "failed"
    fields = [] if failed else validate_fields(prediction.get("fields"), source_type, annotation=False)
    expected = sample["fields"]
    keys = REPORT_KEYS if source_type == "report" else MEDICINE_KEYS
    rows = counts(field_counter(expected, keys), field_counter(fields, keys))
    per_field = {}
    if source_type == "report":
        for key in REPORT_KEYS[1:]:
            pair = ("label", key)
            per_field[key] = counts(field_counter(expected, pair), field_counter(fields, pair))
        pair = ("label", "value", "unit")
        per_field["value_unit_pair"] = counts(field_counter(expected, pair), field_counter(fields, pair))
    else:
        labels = sorted({normalise(field["label"]) for field in expected + fields})
        for label in labels:
            actual = [field for field in fields if normalise(field["label"]) == label]
            truth = [field for field in expected if normalise(field["label"]) == label]
            per_field[label] = counts(field_counter(truth, keys), field_counter(actual, keys))
    duration = None if prediction is None else prediction.get("elapsed_ms")
    if duration is not None and (isinstance(duration, bool) or not isinstance(duration, (int, float))
                                 or not math.isfinite(duration) or duration < 0):
        raise ValueError("elapsed_ms must be a finite nonnegative number")
    text_stats = None
    if "text" in sample and normalise(sample["text"]):
        text = ""
        if not failed:
            if "text" in prediction:
                text = prediction["text"]
            else:
                texts = prediction.get("texts", [])
                if not isinstance(texts, list) or any(not isinstance(part, str) for part in texts):
                    raise ValueError("prediction texts must be a list of strings")
                text = "\n".join(texts)
            if not isinstance(text, str):
                raise ValueError("prediction text must be a string")
        truth, actual = normalise(sample["text"]), normalise(text)
        text_stats = {"edits": edit_distance(truth, actual), "characters": len(truth)}
    return {"id": sample["id"], "source_type": source_type,
            "tags": sample.get("tags", []), "failed": failed, "elapsed_ms": duration,
            "exact_document": not failed and rows["true_positive"] == rows["expected"] == rows["predicted"],
            "rows": rows, "per_field": per_field, "text": text_stats}


def summarise(results: list[dict]) -> dict:
    totals = {"true_positive": 0, "expected": 0, "predicted": 0}
    per_field = {}
    text_edits = text_characters = text_samples = 0
    for result in results:
        for key in totals:
            totals[key] += result["rows"][key]
        for field, values in result["per_field"].items():
            target = per_field.setdefault(field, dict.fromkeys(totals, 0))
            for key in totals:
                target[key] += values[key]
        if result["text"] is not None:
            text_samples += 1
            text_edits += result["text"]["edits"]
            text_characters += result["text"]["characters"]
    durations = [result["elapsed_ms"] for result in results if result["elapsed_ms"] is not None]
    count = len(results)
    return {"samples": count, "failures": sum(result["failed"] for result in results),
            "failure_rate": sum(result["failed"] for result in results) / count if count else None,
            "document_exact_rate": sum(result["exact_document"] for result in results) / count if count else None,
            "rows": finish_counts(totals),
            "per_field": {field: finish_counts(values) for field, values in per_field.items()},
            "text_samples": text_samples, "text_characters": text_characters,
            "character_error_rate": text_edits / text_characters if text_characters else None,
            "timed_samples": len(durations), "latency_p50_ms": percentile(durations, 0.5),
            "latency_p95_ms": percentile(durations, 0.95)}


def evaluate(samples: list[dict], predictions: list[dict], split: str = "test") -> dict:
    validate_samples(samples)
    if split not in ("dev", "test"):
        raise ValueError("split must be dev or test")
    if any(prediction.get("evaluation_mode") == "smoke" for prediction in predictions):
        raise ValueError("smoke predictions cannot be used for accuracy scoring; rerun with reviewed annotations")
    sample_ids = {sample["id"] for sample in samples}
    by_id = {prediction["id"]: prediction for prediction in predictions}
    if len(by_id) != len(predictions):
        raise ValueError("duplicate prediction ids")
    if set(by_id) - sample_ids:
        raise ValueError("predictions contain ids outside the manifest")
    selected = [sample for sample in samples if sample["split"] == split]
    if not selected:
        raise ValueError(f"no samples in split {split!r}")
    results = [score_sample(sample, by_id.get(sample["id"])) for sample in selected]
    groups = {}
    for source_type in ("report", "medicine"):
        typed = [result for result in results if result["source_type"] == source_type]
        if not typed:
            continue
        tags = sorted({tag for result in typed for tag in result["tags"]})
        groups[source_type] = {"overall": summarise(typed),
                               "by_tag": {tag: summarise([r for r in typed if tag in r["tags"]]) for tag in tags}}
    return {"schema_version": 1, "split": split, "groups": groups,
            "failed_ids": [r["id"] for r in results if r["failed"]],
            "non_exact_ids": [r["id"] for r in results if not r["exact_document"]]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("dev", "test"), default="test")
    parser.add_argument("--run-label", required=True, help="model/configuration/revision identifier")
    args = parser.parse_args(argv)
    try:
        if args.output.resolve() in (args.manifest.resolve(), args.predictions.resolve()):
            raise ValueError("output must not overwrite inputs")
        if not args.run_label.strip():
            raise ValueError("run label cannot be blank")
        result = evaluate(read_jsonl(args.manifest), read_jsonl(args.predictions, allow_empty=True), args.split)
        result.update({"run_label": args.run_label,
                       "created_at": datetime.now(timezone.utc).isoformat(),
                       "manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
                       "predictions_sha256": hashlib.sha256(args.predictions.read_bytes()).hexdigest()})
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
    except (ValueError, OSError) as exc:
        print(f"Evaluation failed: {exc}", file=sys.stderr)
        return 2
    print(f"Evaluation saved to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
