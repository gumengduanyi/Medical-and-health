import hashlib
import io
import json
from pathlib import Path
import tarfile

import pytest

from scripts import prepare_ocr_models as models


def model_archive():
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for name in ("inference.yml", "inference.pdiparams", "inference.json"):
            content = b"test fixture"
            item = tarfile.TarInfo("fixture/" + name)
            item.size = len(content)
            archive.addfile(item, io.BytesIO(content))
    return stream.getvalue()


def root(tmp_path):
    for name in ("official_models", "archives", "staging", "provenance"):
        (tmp_path / name).mkdir()
    return tmp_path


class Response(io.BytesIO):
    def __init__(self, content, length=None):
        super().__init__(content)
        self.headers = {"Content-Length": str(len(content) if length is None else length)}


def test_download_extract_reuse_and_cleanup(tmp_path, monkeypatch):
    destination = root(tmp_path)
    archive = model_archive()
    calls = []

    def download(request, **kwargs):
        calls.append(request.full_url)
        return Response(archive)

    monkeypatch.setattr(models, "urlopen", download)
    name = models.MODELS[0]
    result = models.prepare_model(name, destination)
    assert models.complete_model(destination / "official_models" / name)
    assert result["archive_sha256"] == hashlib.sha256(archive).hexdigest()
    assert result["archive_bytes"] == len(archive)
    assert result["url"].startswith(models.BASE_URL)
    assert json.loads((destination / "provenance" / (name + ".json")).read_text()) == result
    assert not list((destination / "archives").iterdir())
    assert not list((destination / "staging").iterdir())
    assert models.prepare_model(name, destination) == result
    assert len(calls) == 1


@pytest.mark.parametrize("path,kind", [("../escape", tarfile.REGTYPE),
    ("/absolute", tarfile.REGTYPE), ("fixture/link", tarfile.SYMTYPE),
    ("fixture/hardlink", tarfile.LNKTYPE), ("fixture/device", tarfile.CHRTYPE)])
def test_unsafe_archive_members_rejected(path, kind):
    item = tarfile.TarInfo(path)
    item.type = kind
    with pytest.raises(ValueError, match="unsafe"):
        models.validate_members([item])


def test_expansion_limit_is_checked(monkeypatch):
    monkeypatch.setattr(models, "MAX_ARCHIVE_BYTES", 10)
    item = tarfile.TarInfo("large")
    item.size = 31
    with pytest.raises(ValueError, match="expanded"):
        models.validate_members([item])


def test_existing_archive_is_not_removed_on_collision(tmp_path, monkeypatch):
    destination = root(tmp_path)
    name = models.MODELS[0]
    path = destination / "archives" / (name + "_infer.tar")
    path.write_bytes(b"existing download")
    monkeypatch.setattr(models, "urlopen", lambda *a, **kw: Response(model_archive()))
    with pytest.raises(FileExistsError):
        models.prepare_model(name, destination)
    assert path.read_bytes() == b"existing download"


def test_truncated_download_cleans_only_its_own_temporary_files(tmp_path, monkeypatch):
    destination = root(tmp_path)
    archive = model_archive()
    monkeypatch.setattr(models, "urlopen", lambda *a, **kw: Response(archive, len(archive) + 1))
    with pytest.raises(ValueError, match="length"):
        models.prepare_model(models.MODELS[0], destination)
    assert not list((destination / "archives").iterdir())
    assert not list((destination / "staging").iterdir())
    assert not list((destination / "official_models").iterdir())


def test_incomplete_existing_models_and_unknown_names_are_not_replaced(tmp_path):
    destination = root(tmp_path)
    target = destination / "official_models" / models.MODELS[0]
    target.mkdir()
    (target / "keep.txt").write_text("original")
    with pytest.raises(ValueError, match="incomplete"):
        models.prepare_model(models.MODELS[0], destination)
    assert (target / "keep.txt").read_text() == "original"
    with pytest.raises(ValueError, match="dependency list"):
        models.prepare_model("../outside", destination)


def test_oversize_download_rejected_before_file_write(tmp_path, monkeypatch):
    destination = root(tmp_path)
    monkeypatch.setattr(models, "MAX_ARCHIVE_BYTES", 8)
    monkeypatch.setattr(models, "urlopen", lambda *a, **kw: Response(b"fixture", length=9))
    with pytest.raises(ValueError, match="limit"):
        models.prepare_model(models.MODELS[0], destination)
    assert not list((destination / "archives").iterdir())
