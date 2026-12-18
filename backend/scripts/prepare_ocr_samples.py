"""Download a bounded public OCR development set; never mark labels reviewed."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


SOURCES = {
    "medicine": {"dataset": "twinkle-ai/tw-drug-labels-vision",
                 "revision": "d882d4457ed957bed68a112a593cea279864a99b", "license": "CC BY 4.0 (dataset declaration; original source terms require review)"},
    "report": {"dataset": "ClinOCR-Bench/ClinOCR-Bench",
               "revision": "b1b1a42f87f7ff4c4d104f812f98652a69975125", "license": "MIT"},
}
MAX_RESPONSE = 16 * 1024 * 1024


def fetch(url: str) -> bytes:
    if urlsplit(url).scheme != "https":
        raise ValueError("public downloads require HTTPS")
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent": "local-ocr-benchmark/1.0"}), timeout=60) as response:
                if urlsplit(response.url).scheme != "https":
                    raise ValueError("download redirected away from HTTPS")
                data = response.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE:
                raise ValueError("public response exceeds 16 MiB limit")
            return data
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("unreachable download state")


def viewer_rows(source: dict, config: str, *, first: bool = False, length: int = 2) -> list[dict]:
    params = {"dataset": source["dataset"], "config": config, "split": "train"}
    if not first:
        params.update(offset=0, length=length)
    endpoint = "first-rows" if first else "rows"
    payload = json.loads(fetch("https://datasets-server.huggingface.co/" + endpoint + "?" + urlencode(params)))
    return payload["rows"]


def save_image(image: dict, source: dict, destination: Path) -> tuple[str, int]:
    url = image["src"]
    parsed = urlsplit(url)
    if parsed.hostname != "datasets-server.huggingface.co" or source["revision"] not in parsed.path:
        raise ValueError("viewer asset revision/host differs from pinned source; review before updating pins")
    data = fetch(url)
    if not (data.startswith(b"\xff\xd8\xff") or data.startswith(b"\x89PNG\r\n\x1a\n")):
        raise ValueError("expected a JPEG or PNG image, not an error page")
    with destination.open("xb") as stream:
        stream.write(data)
    return hashlib.sha256(data).hexdigest(), len(data)


def prepare(destination: Path, cartons: int = 4, report_per_subset: int = 2) -> dict:
    if not 1 <= cartons <= 4 or not 1 <= report_per_subset <= 4:
        raise ValueError("cartons must be 1-4; report-per-subset must be 1-4")
    destination.mkdir(parents=True, exist_ok=False)
    images = destination / "images"
    images.mkdir()
    provenance = destination / "provenance"
    provenance.mkdir()
    for kind, source in SOURCES.items():
        card = fetch(f"https://huggingface.co/datasets/{source['dataset']}/raw/{source['revision']}/README.md")
        (provenance / f"{kind}-dataset-card.txt").write_bytes(card)
    candidates = []
    total_bytes = 0
    medicine = SOURCES["medicine"]
    rows = [entry for entry in viewer_rows(medicine, "default", first=True)
            if entry["row"].get("source_type") == "carton"][:cartons]
    if len(rows) < cartons:
        raise ValueError("not enough carton records in bounded preview; no full-dataset fallback")
    for entry in rows:
        row = entry["row"]
        group = "tw-carton-" + hashlib.sha256(str(row["license_id"]).encode()).hexdigest()[:16]
        candidate_fields = [{"label": label, "value": row[key]} for key, label in
                            (("drug_name_zh", "药品名称"), ("strength", "规格"),
                             ("manufacturer", "生产厂家"), ("license_id", "批准文号"))
                            if isinstance(row.get(key), str) and row[key].strip()]
        for page_index, image in enumerate(row.get("images", [])[:2], 1):
            sample_id = f"tw-carton-r{entry['row_idx']}-p{page_index}"
            digest, size = save_image(image, medicine, images / f"{sample_id}.jpg")
            total_bytes += size
            candidates.append({"id": sample_id, "source_type": "medicine", "image": f"{sample_id}.jpg",
                               "reviewed": False, "split": "dev", "group_id": group,
                               "source": f"https://huggingface.co/datasets/{medicine['dataset']}",
                               "revision": medicine["revision"], "license": medicine["license"],
                               "tags": ["traditional_chinese", "pdf_rendered", "carton"], "fields": [],
                               "candidate_fields": candidate_fields, "candidate_origin": "upstream OCR+LLM; document-wide, not verified per page",
                               "source_urls": row.get("source_urls", []), "image_sha256": digest,
                               "asset_url": image["src"].split("?")[0]})
    report = SOURCES["report"]
    for subset in ("tables", "rotated"):
        rows = viewer_rows(report, subset, length=report_per_subset)
        if len(rows) != report_per_subset:
            raise ValueError("incomplete clinical exemplar response")
        for entry in rows:
            row = entry["row"]
            sample_id = f"clin-{subset}-r{entry['row_idx']}"
            digest, size = save_image(row["image"], report, images / f"{sample_id}.jpg")
            total_bytes += size
            candidates.append({"id": sample_id, "source_type": "report", "image": f"{sample_id}.jpg",
                               "reviewed": False, "split": "dev", "group_id": f"clin-template-{row['template']}",
                               "source": f"https://huggingface.co/datasets/{report['dataset']}",
                               "revision": report["revision"], "license": report["license"],
                               "tags": ["synthetic", "english", subset], "fields": [],
                               "candidate_text": row["ground_truth"],
                               "candidate_origin": "upstream human-audited transcription; field rows not labelled",
                               "upstream_split": "train", "upstream_id": row["doc_id"],
                               "image_sha256": digest, "asset_url": row["image"]["src"].split("?")[0]})
    manifest = destination / "candidates.jsonl"
    with manifest.open("x", encoding="utf-8") as stream:
        for sample in candidates:
            stream.write(json.dumps(sample, ensure_ascii=False) + "\n")
    summary = {"created_at": datetime.now(timezone.utc).isoformat(), "sources": SOURCES,
               "samples": len(candidates), "medicine_images": sum(s["source_type"] == "medicine" for s in candidates),
               "report_images": sum(s["source_type"] == "report" for s in candidates),
               "downloaded_image_bytes": total_bytes, "unique_image_hashes": len({s["image_sha256"] for s in candidates}),
               "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
               "reviewed_samples": 0, "usage": "development smoke tests only; not a reviewed accuracy baseline",
               "attribution": ["Twinkle AI / TFDA; dataset declares CC BY 4.0; verify original source terms before redistribution",
                               "ClinOCR-Bench: Enshuo Hsu, Jin Zhou, Kirk Roberts; MIT; retain source license"]}
    (destination / "download-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True, help="new local directory; existing directories are never overwritten")
    parser.add_argument("--cartons", type=int, default=4)
    parser.add_argument("--report-per-subset", type=int, default=2)
    args = parser.parse_args(argv)
    try:
        result = prepare(args.destination, args.cartons, args.report_per_subset)
    except (OSError, ValueError, KeyError) as exc:
        print(f"Sample preparation failed: {exc}")
        return 2
    print(json.dumps({key: result[key] for key in ("samples", "medicine_images", "report_images", "downloaded_image_bytes", "reviewed_samples")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
