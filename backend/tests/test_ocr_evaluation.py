from copy import deepcopy
import json

import pytest

from scripts.evaluate_ocr import edit_distance, evaluate, main, read_jsonl


def sample(source_type="report", sample_id="report-1", **changes):
    fields = ([dict(label="项目甲", value="1.70", unit="mg/L", reference="0-10", flag="")]
              if source_type == "report" else [dict(label="规格", value="10mg")])
    return {"id": sample_id, "source_type": source_type, "reviewed": True,
            "split": "test", "group_id": sample_id, "source": "synthetic test fixture",
            "license": "project-authored", "tags": ["clear"], "fields": fields, **changes}


def prediction(truth, **changes):
    return {"id": truth["id"], "fields": deepcopy(truth["fields"]), **changes}


def overall(truth, predictions):
    return evaluate([truth], predictions)["groups"][truth["source_type"]]["overall"]


def test_exact_fields_are_order_independent_and_count_duplicates():
    truth = sample()
    truth["fields"] *= 2
    result = overall(truth, [prediction(truth, fields=truth["fields"][:1])])
    assert result["rows"]["true_positive"] == 1
    assert result["rows"]["recall"] == 0.5
    assert result["document_exact_rate"] == 0
    truth["fields"].append(dict(label="项目乙", value="2", unit="mg/L", reference="0-10", flag=""))
    assert overall(truth, [prediction(truth, fields=list(reversed(truth["fields"])))])["document_exact_rate"] == 1


def test_swapping_results_between_labels_does_not_get_credit():
    truth = sample()
    truth["fields"].append(dict(label="项目乙", value="2.5", unit="mg/L", reference="0-10", flag=""))
    actual = prediction(truth)
    actual["fields"][0]["value"], actual["fields"][1]["value"] = "2.5", "1.70"
    result = overall(truth, [actual])
    assert result["rows"]["f1"] == 0
    assert result["per_field"]["value_unit_pair"]["recall"] == 0
    assert result["per_field"]["unit"]["recall"] == 1


def test_wrong_units_flags_and_reference_fail_whole_row():
    truth = sample()
    actual = prediction(truth)
    actual["fields"][0].update(unit="g/L", flag="↑", reference="0-100")
    result = overall(truth, [actual])
    assert result["rows"]["recall"] == 0
    assert result["per_field"]["value"]["recall"] == 1
    assert result["per_field"]["value_unit_pair"]["recall"] == 0
    assert result["per_field"]["flag"]["recall"] == 0


def test_normalisation_only_folds_compatibility_characters_and_whitespace():
    truth = sample("medicine")
    assert overall(truth, [prediction(truth, fields=[dict(label="规 格", value="１０ mg")])])["rows"]["recall"] == 1
    for value in ("10Mg", "10g", "1.0mg", "10.0mg"):
        assert overall(truth, [prediction(truth, fields=[dict(label="规格", value=value)])])["rows"]["recall"] == 0


@pytest.mark.parametrize("actual", [None, {"error": "timeout"}, {"status": "failed"}])
def test_missing_and_failed_samples_are_penalised(actual):
    truth = sample()
    predictions = [] if actual is None else [prediction(truth, **actual)]
    result = overall(truth, predictions)
    assert result["failures"] == 1
    assert result["rows"]["recall"] == 0
    assert result["rows"]["f1"] == 0
    assert result["timed_samples"] == 0
    assert result["latency_p95_ms"] is None


def test_extra_fields_reduce_precision():
    truth = sample("medicine")
    actual = prediction(truth)
    actual["fields"].append(dict(label="生产日期", value="fictional"))
    result = overall(truth, [actual])
    assert result["rows"]["precision"] == 0.5
    assert result["rows"]["recall"] == 1
    assert result["document_exact_rate"] == 0


def test_empty_reference_fields_have_no_fake_perfect_precision():
    truth = sample(fields=[])
    result = overall(truth, [prediction(truth)])
    assert result["rows"]["precision"] is None
    assert result["rows"]["recall"] is None
    assert result["rows"]["f1"] is None
    assert result["document_exact_rate"] == 1


def test_source_types_tags_and_latency_are_separate():
    report = sample()
    medicine = sample("medicine", "medicine-1", tags=["rotated"])
    result = evaluate([report, medicine], [prediction(report, elapsed_ms=100), prediction(medicine, elapsed_ms=900)])
    assert result["groups"]["report"]["overall"]["latency_p95_ms"] == 100
    assert result["groups"]["medicine"]["by_tag"]["rotated"]["latency_p50_ms"] == 900


def test_cer_includes_missing_predictions_and_insertions():
    truth = sample(text="ABC")
    assert overall(truth, [prediction(truth, texts=["AB", "D"])])["character_error_rate"] == pytest.approx(1 / 3)
    assert overall(truth, [])["character_error_rate"] == 1
    assert overall(truth, [prediction(truth, text="ABCXXXX")])["character_error_rate"] > 1
    assert edit_distance("", "abc") == 3


@pytest.mark.parametrize("change", [{"reviewed": False}, {"license": ""}, {"source": ""},
                                         {"group_id": ""}, {"split": "train"}, {"tags": "clear"},
                                         {"source_type": "unknown"}, {"text": 123}])
def test_invalid_annotations_are_rejected(change):
    with pytest.raises(ValueError):
        evaluate([sample(**change)], [])


def test_unlabelled_fields_and_numeric_ground_truth_are_rejected():
    for fields in ([dict(label="项目甲", value="1.7")], [dict(label="项目甲", value=1.7, unit="", reference="", flag="")]):
        with pytest.raises(ValueError):
            evaluate([sample(fields=fields)], [])


def test_split_leakage_duplicate_and_unknown_predictions_are_rejected():
    truth = sample()
    with pytest.raises(ValueError, match="leaks"):
        evaluate([truth, sample(sample_id="report-2", group_id=truth["group_id"], split="dev")], [])
    with pytest.raises(ValueError, match="duplicate"):
        evaluate([truth], [prediction(truth), prediction(truth)])
    with pytest.raises(ValueError, match="outside"):
        evaluate([truth], [dict(id="unknown", fields=[])])
    with pytest.raises(ValueError, match="mismatch"):
        evaluate([truth], [prediction(truth, sourceType="medicine")])


@pytest.mark.parametrize("duration", [-1, True, float("nan"), float("inf"), "100"])
def test_invalid_durations_are_rejected(duration):
    truth = sample()
    with pytest.raises(ValueError, match="elapsed_ms"):
        overall(truth, [prediction(truth, elapsed_ms=duration)])


def test_manifest_reader_rejects_duplicate_ids(tmp_path):
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n".join(json.dumps(sample()) for _ in range(2)), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        read_jsonl(manifest)


def test_cli_writes_reproducible_metadata_and_never_overwrites(tmp_path):
    truth = sample()
    manifest, predictions, output = (tmp_path / name for name in ("truth.jsonl", "predictions.jsonl", "result.json"))
    manifest.write_text(json.dumps(truth), encoding="utf-8")
    predictions.write_text(json.dumps(prediction(truth)), encoding="utf-8")
    args = ["--manifest", str(manifest), "--predictions", str(predictions),
            "--output", str(output), "--run-label", "fixture-only"]
    assert main(args) == 0
    result = json.loads(output.read_text(encoding="utf-8"))
    assert len(result["manifest_sha256"]) == 64
    assert result["run_label"] == "fixture-only"
    assert result["groups"]["report"]["overall"]["document_exact_rate"] == 1
    original = output.read_bytes()
    assert main(args) == 2
    assert output.read_bytes() == original
    args[args.index("--output") + 1] = str(manifest)
    assert main(args) == 2
