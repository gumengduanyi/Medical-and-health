"""Run with python -m app.notification_worker, separately from the API."""
import logging
import signal
import threading

from app.core.config import settings
from app.core.observability import configure_logging
from app.db.session import init_db
from app.services.notifications.notification_service import configuration_diagnostics, run_once


def main():
    configure_logging()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    init_db()
    if settings.notifications_enabled:
        errors = configuration_diagnostics()
        if errors:
            logging.error("Notifications are enabled but unavailable; configure: %s", ", ".join(errors))
        else:
            logging.info("Notification configuration is available")
    else:
        logging.info("Notifications are disabled (NOTIFICATIONS_ENABLED=false)")
    while not stop.is_set():
        try:
            run_once()
        except Exception:
            logging.error("Notification poll failed; retrying next interval")
        stop.wait(settings.notification_poll_seconds)


if __name__ == "__main__":
    main()
