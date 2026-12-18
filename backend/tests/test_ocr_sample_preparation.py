import hashlib
import json
from urllib.error import HTTPError

import pytest

from scripts import prepare_ocr_samples as preparation
from scripts.evaluate_ocr import read_jsonl, validate_samples


def asset(source, name="page.jpg"):
    return {"src": f"https://datasets-server.huggingface.co/assets/{source['dataset']}/--/{source['revision']}/{name}?token=ephemeral"}


def mock_sources(monkeypatch):
    requests = []

    def fetch(url):
        requests.append(url)
        if "README.md" in url:
            return b"Dataset card and attribution"
        return b"\xff\xd8\xffsynthetic test fixture"

    def viewer(source, config, *, first=False, length=2):
        if first:
            return [
                {"row_idx": 0, "row": {"source_type": "leaflet"}},
                {"row_idx": 1, "row": {"source_type": "carton", "license_id": "fixture-license",
                 "drug_name_zh": "fixture name", "strength": "10mg", "manufacturer": "fixture maker",
                 "images": [asset(source), asset(source, "page2.jpg")], "source_urls": []}},
            ]
        return [{"row_idx": index, "row": {"image": asset(source), "template": "fixture-template",
                 "doc_id": f"{config}-{index}", "ground_truth": "upstream candidate text"}}
                for index in range(length)]

    monkeypatch.setattr(preparation, "fetch", fetch)
    monkeypatch.setattr(preparation, "viewer_rows", viewer)
    return requests


def test_prepare_keeps_candidate_labels_unreviewed_and_preserves_provenance(tmp_path, monkeypatch):
    requests = mock_sources(monkeypatch)
    destination = tmp_path / "public-dev"
    summary = preparation.prepare(destination, cartons=1, report_per_subset=1)
    samples = read_jsonl(destination / "candidates.jsonl")
    assert summary["samples"] == 4
    assert summary["medicine_images"] == 2
    assert summary["report_images"] == 2
    assert summary["reviewed_samples"] == 0
    assert len(list((destination / "provenance").iterdir())) == 2
    assert all(sample["reviewed"] is False and sample["split"] == "dev" for sample in samples)
    assert all(sample["fields"] == [] for sample in samples)
    assert all("?" not in sample["asset_url"] for sample in samples)
    assert samples[0]["group_id"] == samples[1]["group_id"]
    assert samples[2]["group_id"] == samples[3]["group_id"]
    assert samples[0]["candidate_fields"][0]["value"] == "fixture name"
    assert samples[2]["candidate_text"] == "upstream candidate text"
    validate_samples(samples, require_reviewed=False)
    with pytest.raises(ValueError, match="reviewed"):
        validate_samples(samples)
    for sample in samples:
        assert hashlib.sha256((destination / "images" / sample["image"]).read_bytes()).hexdigest() == sample["image_sha256"]
    assert summary["manifest_sha256"] == hashlib.sha256((destination / "candidates.jsonl").read_bytes()).hexdigest()
    original_requests = list(requests)
    with pytest.raises(FileExistsError):
        preparation.prepare(destination, cartons=1, report_per_subset=1)
    assert requests == original_requests


@pytest.mark.parametrize("cartons,reports", [(0, 1), (5, 1), (1, 0), (1, 5)])
def test_invalid_sample_limits_fail_before_writing(tmp_path, cartons, reports):
    destination = tmp_path / "invalid"
    with pytest.raises(ValueError):
        preparation.prepare(destination, cartons=cartons, report_per_subset=reports)
    assert not destination.exists()


@pytest.mark.parametrize("url", [
    "https://other.example/image.jpg",
    "https://datasets-server.huggingface.co/assets/wrong-revision/image.jpg",
])
def test_image_revision_and_host_are_checked_before_download(tmp_path, monkeypatch, url):
    def unexpected_fetch(url):
        raise AssertionError("must not fetch mismatched asset")
    monkeypatch.setattr(preparation, "fetch", unexpected_fetch)
    with pytest.raises(ValueError, match="revision/host"):
        preparation.save_image({"src": url}, preparation.SOURCES["medicine"], tmp_path / "image.jpg")


def test_error_pages_and_overwriting_are_rejected(tmp_path, monkeypatch):
    source = preparation.SOURCES["medicine"]
    path = tmp_path / "image.jpg"
    monkeypatch.setattr(preparation, "fetch", lambda url: b"<html>error</html>")
    with pytest.raises(ValueError, match="JPEG or PNG"):
        preparation.save_image(asset(source), source, path)
    assert not path.exists()
    path.write_bytes(b"original")
    monkeypatch.setattr(preparation, "fetch", lambda url: b"\xff\xd8\xfffixture")
    with pytest.raises(FileExistsError):
        preparation.save_image(asset(source), source, path)
    assert path.read_bytes() == b"original"


def test_viewer_request_is_bounded_to_train_examples(monkeypatch):
    urls = []
    monkeypatch.setattr(preparation, "fetch", lambda url: urls.append(url) or b'{"rows": []}')
    assert preparation.viewer_rows(preparation.SOURCES["report"], "tables", length=2) == []
    assert "split=train" in urls[0] and "length=2" in urls[0]
    assert "offset=0" in urls[0]


class Response:
    def __init__(self, url, content):
        self.url = url
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return self.content[:limit]


def test_fetch_rejects_insecure_urls_and_downgrades(monkeypatch):
    with pytest.raises(ValueError, match="HTTPS"):
        preparation.fetch("http://example.org/image")
    monkeypatch.setattr(preparation, "urlopen", lambda *args, **kwargs: Response("http://example.org/image", b"data"))
    with pytest.raises(ValueError, match="HTTPS"):
        preparation.fetch("https://example.org/image")


def test_fetch_caps_response_size(monkeypatch):
    monkeypatch.setattr(preparation, "MAX_RESPONSE", 8)
    monkeypatch.setattr(preparation, "urlopen", lambda *args, **kwargs: Response("https://example.org/image", b"0123456789"))
    with pytest.raises(ValueError, match="limit"):
        preparation.fetch("https://example.org/image")


def test_fetch_retries_transient_status_only(monkeypatch):
    calls, waits = [], []

    def urlopen(*args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise HTTPError("https://example.org", 503, "busy", {}, None)
        return Response("https://example.org", b"done")

    monkeypatch.setattr(preparation, "urlopen", urlopen)
    monkeypatch.setattr(preparation.time, "sleep", waits.append)
    assert preparation.fetch("https://example.org") == b"done"
    assert len(calls) == 3 and waits == [1, 2]

    def forbidden(*args, **kwargs):
        raise HTTPError("https://example.org", 403, "forbidden", {}, None)

    monkeypatch.setattr(preparation, "urlopen", forbidden)
    waits.clear()
    with pytest.raises(HTTPError):
        preparation.fetch("https://example.org")
    assert waits == []
