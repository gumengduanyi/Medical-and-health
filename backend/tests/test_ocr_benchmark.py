from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import run_ocr_benchmark as benchmark
from scripts.evaluate_ocr import evaluate, main as evaluate_main, read_jsonl


def manifest_sample(**changes):
    return {"id": "fixture", "source_type": "medicine", "reviewed": True,
            "split": "test", "group_id": "fixture-group",
            "source": "synthetic test fixture", "license": "project-authored",
            "image": "box.png", "fields": [{"label": "规格", "value": "10mg"}],
            **changes}


def test_runner_uses_isolated_database_and_keeps_only_ocr_outputs(tmp_path, monkeypatch):
    image = tmp_path / "box.png"
    image.write_bytes(b"synthetic fixture, not a real image")
    def fake_run(command, **kwargs):
        assert command[-2:] == [str(image), "medicine"]
        assert kwargs["env"]["DATABASE_URL"] == "sqlite://"
        assert kwargs["env"]["OCR_TIMEOUT_SECONDS"] == "300"
        assert kwargs["env"]["OCR_MEDICINE_TIMEOUT_SECONDS"] == "300"
        assert kwargs["cwd"] == benchmark.BACKEND_DIR
        return SimpleNamespace(returncode=0, stdout='engine log\n' + json.dumps({"fields": [], "texts": []}))
    monkeypatch.setattr(benchmark.subprocess, "run", fake_run)
    record = benchmark.run_sample(manifest_sample(), image, 300)
    assert record["status"] == "succeeded"
    assert record["elapsed_ms"] >= 0
    assert len(record["image_sha256"]) == 64
    assert "storedFile" not in record


@pytest.mark.parametrize("response", [
    SimpleNamespace(returncode=1, stdout="private engine details"),
    SimpleNamespace(returncode=0, stdout="not json"),
    SimpleNamespace(returncode=0, stdout=""),
    SimpleNamespace(returncode=0, stdout='[]'),
    SimpleNamespace(returncode=0, stdout='{}'),
])
def test_worker_failure_is_recorded_without_raw_logs(tmp_path, monkeypatch, response):
    image = tmp_path / "box.png"
    image.write_bytes(b"fixture")
    monkeypatch.setattr(benchmark.subprocess, "run", lambda *a, **kw: response)
    record = benchmark.run_sample(manifest_sample(), image, 300)
    assert record["status"] == "failed"
    assert "private" not in json.dumps(record)
    assert record["elapsed_ms"] >= 0


@pytest.mark.parametrize("name", ["../outside.png", "missing.png", "", "/outside.png"])
def test_runner_rejects_missing_and_outside_images(tmp_path, name):
    with pytest.raises(ValueError):
        benchmark.image_path(manifest_sample(image=name), tmp_path)


def test_runner_rejects_symlink_escape(tmp_path):
    root = tmp_path / "images"
    root.mkdir()
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"fixture")
    (root / "box.png").symlink_to(outside)
    with pytest.raises(ValueError):
        benchmark.image_path(manifest_sample(), root)


def test_cli_retains_failed_samples_and_refuses_overwrite(tmp_path, monkeypatch):
    truth = manifest_sample()
    image = tmp_path / "box.png"
    image.write_bytes(b"fixture")
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(json.dumps(truth), encoding="utf-8")
    output = tmp_path / "predictions.jsonl"
    def fake_sample(sample, path, timeout):
        return {"id": sample["id"], "status": "failed", "error": "worker_exit_1", "elapsed_ms": 50}
    monkeypatch.setattr(benchmark, "run_sample", fake_sample)
    args = ["--manifest", str(manifest), "--image-root", str(tmp_path), "--output", str(output)]
    assert benchmark.main(args) == 0
    result = evaluate([truth], read_jsonl(output))
    assert result["groups"]["medicine"]["overall"]["failure_rate"] == 1
    original = output.read_bytes()
    assert benchmark.main(args) == 2
    assert output.read_bytes() == original
    for target in (manifest, image):
        args[args.index("--output") + 1] = str(target)
        assert benchmark.main(args) == 2


@pytest.mark.parametrize("timeout", ["0", "29", "1201"])
def test_cli_rejects_invalid_engine_timeout(tmp_path, timeout):
    assert benchmark.main(["--manifest", str(tmp_path / "unused"), "--image-root", str(tmp_path),
                           "--output", str(tmp_path / "out"), "--timeout", timeout]) == 2


def test_empty_predictions_are_scored_as_failures(tmp_path):
    manifest, predictions, output = (tmp_path / name for name in ("truth.jsonl", "predictions.jsonl", "score.json"))
    manifest.write_text(json.dumps(manifest_sample()), encoding="utf-8")
    predictions.write_text("", encoding="utf-8")
    assert evaluate_main(["--manifest", str(manifest), "--predictions", str(predictions),
                          "--output", str(output), "--run-label", "empty-fixture"]) == 0
    assert json.loads(output.read_text())["groups"]["medicine"]["overall"]["failure_rate"] == 1
    with pytest.raises(ValueError, match="empty"):
        read_jsonl(predictions)


def test_direct_evaluation_rejects_duplicate_samples():
    truth = manifest_sample()
    with pytest.raises(ValueError, match="duplicate"):
        evaluate([truth, deepcopy(truth)], [])


@pytest.mark.parametrize("code", sorted(benchmark.WORKER_ERRORS))
def test_structured_worker_errors_are_preserved_without_raw_logs(tmp_path, monkeypatch, code):
    image = tmp_path / "box.png"
    image.write_bytes(b"fixture")
    result = {"status": "failed", "error": code, "diagnostic": "private details"}
    monkeypatch.setattr(benchmark.subprocess, "run", lambda *a, **kw:
                        SimpleNamespace(returncode=0, stdout=json.dumps(result)))
    record = benchmark.run_sample(manifest_sample(), image, 300)
    assert record["status"] == "failed" and record["error"] == code
    assert "private" not in json.dumps(record)


def test_unknown_worker_error_is_not_copied_to_results(tmp_path, monkeypatch):
    image = tmp_path / "box.png"
    image.write_bytes(b"fixture")
    result = {"status": "failed", "error": "private exception message"}
    monkeypatch.setattr(benchmark.subprocess, "run", lambda *a, **kw:
                        SimpleNamespace(returncode=0, stdout=json.dumps(result)))
    record = benchmark.run_sample(manifest_sample(), image, 300)
    assert record["error"] == "worker_execution_or_result_error"
    assert "private" not in json.dumps(record)


@pytest.mark.parametrize("error,code", [
    (benchmark.subprocess.TimeoutExpired("fixture", 1), "engine_timeout"),
    (FileNotFoundError("fixture"), "engine_dependency_missing"),
    (ModuleNotFoundError("fixture"), "worker_dependency_missing"),
    (RuntimeError("fixture"), "engine_execution_failed"),
    (ValueError("fixture"), "worker_execution_or_result_error"),
])
def test_worker_exception_codes(error, code):
    assert benchmark.failure_code(error) == code


def test_smoke_predictions_cannot_be_scored_as_accuracy():
    truth = manifest_sample()
    with pytest.raises(ValueError, match="smoke"):
        evaluate([truth], [{"id": truth["id"], "fields": truth["fields"], "evaluation_mode": "smoke"}])


def test_unreviewed_smoke_requires_dev_split_and_marks_predictions(tmp_path, monkeypatch):
    manifest = tmp_path / "candidates.jsonl"
    output = tmp_path / "smoke.jsonl"
    truth = manifest_sample(reviewed=False, split="dev", fields=[])
    manifest.write_text(json.dumps(truth), encoding="utf-8")
    (tmp_path / "box.png").write_bytes(b"fixture")
    calls = []

    def fake_sample(sample, image, timeout):
        calls.append(sample["id"])
        return {"id": sample["id"], "fields": [], "status": "succeeded"}

    monkeypatch.setattr(benchmark, "run_sample", fake_sample)
    args = ["--manifest", str(manifest), "--image-root", str(tmp_path), "--output", str(output)]
    assert benchmark.main(args + ["--split", "dev"]) == 2
    assert benchmark.main(args + ["--smoke"]) == 2
    assert not calls
    assert benchmark.main(args + ["--smoke", "--split", "dev", "--limit", "1"]) == 0
    saved = read_jsonl(output)
    assert saved[0]["evaluation_mode"] == "smoke"
    assert calls == [truth["id"]]
    assert json.loads(manifest.read_text())["reviewed"] is False


@pytest.mark.parametrize("extra", [["--limit", "1"], ["--smoke", "--split", "dev", "--limit", "0"]])
def test_runner_rejects_invalid_limit_mode_before_reading_inputs(tmp_path, extra):
    assert benchmark.main(["--manifest", str(tmp_path / "unused"),
                           "--image-root", str(tmp_path), "--output", str(tmp_path / "output"), *extra]) == 2
