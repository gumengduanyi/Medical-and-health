from __future__ import annotations

import atexit
import json
import logging
import os
import selectors
import subprocess
import time
import uuid
from pathlib import Path
from threading import Lock
from typing import Any

logger = logging.getLogger(__name__)
MAX_RESPONSE_BYTES = 32 * 1024 * 1024


class ResidentOcrWorker:
    def __init__(self, python: str, kind: str, worker_path: Path | None = None):
        self.python = python
        self.kind = kind
        self.worker_path = worker_path or Path(__file__).with_name("ocr_worker.py")
        self._lock = Lock()
        self._state_lock = Lock()
        self._process: subprocess.Popen | None = None
        self._config: dict[str, Any] | None = None
        self._closed = False

    @staticmethod
    def _terminate(process: subprocess.Popen) -> None:
        if process.poll() is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        else:
            process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()

    def _discard(self, process: subprocess.Popen) -> None:
        with self._state_lock:
            if self._process is not process:
                return
            self._process = None
            self._config = None
        self._terminate(process)

    def close(self) -> None:
        with self._state_lock:
            self._closed = True
            process, self._process = self._process, None
            self._config = None
        if process is not None:
            self._terminate(process)

    def _get_process(self, config: dict[str, Any]) -> subprocess.Popen:
        with self._state_lock:
            if self._closed:
                raise RuntimeError("OCR worker is shutting down")
            if self._process is not None:
                if self._process.poll() is None and self._config == config:
                    return self._process
                self._terminate(self._process)
                self._process = None
            self._process = subprocess.Popen(
                [self.python, "-u", str(self.worker_path), self.kind],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                bufsize=0,
            )
            self._config = dict(config)
            return self._process

    def execute(self, image_path: Path, output_dir: Path, config: dict[str, Any], timeout: float) -> dict[str, Any]:
        with self._lock:
            process = self._get_process(config)
            request_id = uuid.uuid4().hex
            payload = {"id": request_id, "image_path": str(image_path.resolve()),
                       "output_dir": str(output_dir.resolve()), "config": config}
            started = time.monotonic()
            diagnostics = bytearray()
            response = bytearray()
            try:
                process.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode())
                process.stdin.flush()
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ, "response")
                    selector.register(process.stderr, selectors.EVENT_READ, "log")
                    while True:
                        remaining = timeout - (time.monotonic() - started)
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired([self.python, str(self.worker_path), self.kind], timeout)
                        with self._state_lock:
                            if self._closed:
                                raise RuntimeError("OCR worker is shutting down")
                        for key, _ in selector.select(min(remaining, .2)):
                            chunk = os.read(key.fileobj.fileno(), 65536)
                            if key.data == "log":
                                if not chunk:
                                    selector.unregister(key.fileobj)
                                diagnostics.extend(chunk)
                                del diagnostics[:-8192]
                                continue
                            if not chunk:
                                raise RuntimeError("OCR worker exited without a result")
                            response.extend(chunk)
                            if len(response) > MAX_RESPONSE_BYTES:
                                raise RuntimeError("OCR worker response exceeds size limit")
                            if b"\n" not in response:
                                continue
                            message = json.loads(response)
                            if not isinstance(message, dict) or message.get("id") != request_id:
                                raise RuntimeError("OCR worker response does not match request")
                            if message.get("error"):
                                raise RuntimeError(f"OCR worker failed: {message['error']}")
                            if not isinstance(message.get("raw"), list):
                                raise RuntimeError("OCR worker returned invalid pages")
                            return {"raw": message["raw"], "output_dir": str(output_dir),
                                    "worker": message.get("worker", {})}
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                logger.warning("OCR %s worker failed (%s); restarting on next request", self.kind, type(exc).__name__)
                self._discard(process)
                if isinstance(exc, (RuntimeError, subprocess.TimeoutExpired)):
                    if diagnostics and str(exc) == "OCR worker exited without a result":
                        raise RuntimeError("OCR worker exited without a result: "
                                           + diagnostics.decode("utf-8", errors="replace")[-2000:]) from exc
                    raise
                raise RuntimeError("OCR worker communication failed") from exc


_WORKERS: dict[str, ResidentOcrWorker] = {}
_WORKERS_LOCK = Lock()
_STOPPING = False


def run_resident_ocr(python: str, kind: str, image_path: Path, output_dir: Path,
                     config: dict[str, Any], timeout: float) -> dict[str, Any]:
    if kind not in {"medicine", "report"}:
        raise ValueError("Unsupported OCR worker type")
    with _WORKERS_LOCK:
        if _STOPPING:
            raise RuntimeError("OCR workers are shutting down")
        worker = _WORKERS.get(kind)
        if worker is None or worker.python != python:
            if worker is not None:
                worker.close()
            worker = ResidentOcrWorker(python, kind)
            _WORKERS[kind] = worker
    return worker.execute(image_path, output_dir, config, timeout)


def start_ocr_workers() -> None:
    global _STOPPING
    with _WORKERS_LOCK:
        _STOPPING = False


def shutdown_ocr_workers() -> None:
    global _STOPPING
    with _WORKERS_LOCK:
        _STOPPING = True
        workers = list(_WORKERS.values())
        _WORKERS.clear()
    for worker in workers:
        worker.close()


atexit.register(shutdown_ocr_workers)
