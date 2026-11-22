"""Prepare missing PaddleOCR 3.5 report models in a separate local cache."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile
from urllib.request import Request, urlopen

BASE_URL = "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0"
MODELS = (
    "PP-DocBlockLayout", "PP-OCRv5_server_det", "PP-OCRv5_server_rec",
    "PP-LCNet_x1_0_textline_ori", "PP-LCNet_x1_0_table_cls",
    "SLANeXt_wired", "SLANet_plus", "RT-DETR-L_wired_table_cell_det",
    "RT-DETR-L_wireless_table_cell_det", "PP-FormulaNet_plus-L",
)
MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024


def validate_members(members: list[tarfile.TarInfo]) -> None:
    for member in members:
        path = PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts or not (member.isfile() or member.isdir()):
            raise ValueError("archive contains an unsafe path or non-regular entry")
    if sum(member.size for member in members) > 3 * MAX_ARCHIVE_BYTES:
        raise ValueError("expanded archive exceeds size limit")


def complete_model(path: Path) -> bool:
    return ((path / "inference.yml").is_file()
            and (path / "inference.pdiparams").is_file()
            and any((path / name).is_file() for name in ("inference.json", "inference.pdmodel")))


def prepare_model(name: str, root: Path) -> dict:
    if name not in MODELS:
        raise ValueError("model is not in the installed baseline dependency list")
    target = root / "official_models" / name
    record_path = root / "provenance" / (name + ".json")
    if target.exists():
        if not complete_model(target) or not record_path.is_file():
            raise ValueError(f"{name}: existing model is incomplete or lacks download provenance")
        return json.loads(record_path.read_text(encoding="utf-8"))
    archive = root / "archives" / (name + "_infer.tar")
    url = BASE_URL + "/" + name + "_infer.tar"
    staging = root / "staging" / name
    if staging.exists():
        raise ValueError(f"{name}: previous staging exists; inspect it before retrying")
    digest = hashlib.sha256()
    size = 0
    archive_created = False
    staging_created = False
    try:
        with urlopen(Request(url, headers={"User-Agent": "local-ocr-baseline/1.0"}), timeout=90) as response:
            expected = int(response.headers["Content-Length"]) if response.headers.get("Content-Length") else None
            if expected is not None and expected > MAX_ARCHIVE_BYTES:
                raise ValueError("archive exceeds download limit")
            with archive.open("xb") as stream:
                archive_created = True
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_ARCHIVE_BYTES:
                        raise ValueError("archive exceeds download limit")
                    digest.update(chunk)
                    stream.write(chunk)
            if expected is not None and size != expected:
                raise ValueError("archive length does not match server metadata")
        staging.mkdir()
        staging_created = True
        with tarfile.open(archive) as package:
            validate_members(package.getmembers())
            package.extractall(staging, filter="data")
        candidates = [path.parent for path in staging.rglob("inference.yml") if complete_model(path.parent)]
        if len(candidates) != 1:
            raise ValueError("archive must contain exactly one complete inference model")
        candidates[0].rename(target)
        record = {"model": name, "url": url, "archive_bytes": size,
                  "archive_sha256": digest.hexdigest(),
                  "downloaded_at": datetime.now(timezone.utc).isoformat(),
                  "checksum_scope": "locally measured integrity, not publisher-signed verification"}
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"Prepared {name}: {size} bytes", flush=True)
        return record
    finally:
        if archive_created:
            archive.unlink(missing_ok=True)
        if staging_created and staging.exists():
            shutil.rmtree(staging)


def prepare(root: Path) -> list[dict]:
    for directory in ("official_models", "archives", "staging", "provenance"):
        (root / directory).mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as executor:
        records = list(executor.map(lambda name: prepare_model(name, root), MODELS))
    (root / "report-model-downloads.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        records = prepare(args.destination)
    except (OSError, ValueError, tarfile.TarError) as exc:
        print(f"Model preparation failed: {exc}")
        return 2
    print(f"Prepared {len(records)} baseline models in isolated cache")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
