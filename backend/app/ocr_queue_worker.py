"""Standalone consumer for the existing persisted OCR queue, not the OCR engine protocol."""
from pathlib import Path
import signal
import socket
import sys
from threading import Event
import time

from app.core.config import settings


def heartbeat_path() -> Path:
    return Path(settings.ocr_output_dir) / (".worker-" + socket.gethostname())


def main() -> None:
    heartbeat = heartbeat_path()
    if "--health" in sys.argv:
        try:
            healthy = time.time() - heartbeat.stat().st_mtime < 30
        except FileNotFoundError:
            healthy = False
        raise SystemExit(0 if healthy else 1)

    from app.core.observability import configure_logging
    from app.db.session import init_db
    from app.services.ocr import ocr_service
    from app.services.ocr.ocr_process import start_ocr_workers

    settings.validate_runtime()
    configure_logging()
    init_db()
    stop = Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    try:
        start_ocr_workers()
        ocr_service.start_scan_job_worker()
        heartbeat.parent.mkdir(parents=True, exist_ok=True)
        while not stop.is_set():
            thread = ocr_service.OCR_WORKER_THREAD
            if thread is None or not thread.is_alive():
                raise RuntimeError("OCR queue thread stopped unexpectedly")
            heartbeat.touch()
            stop.wait(5)
    finally:
        heartbeat.unlink(missing_ok=True)
        ocr_service.shutdown_scan_job_worker()


if __name__ == "__main__":
    main()
