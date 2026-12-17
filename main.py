"""
NYC Subway Clock - Main application
Displays real-time subway arrival times on an LED matrix
"""
import logging
import signal
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from config import Config
from display import DisplayManager
from train_times import ArrivalFetcher

logger = logging.getLogger(__name__)

# Set by the signal handlers; also used as an interruptible sleep
shutdown = threading.Event()


def setup_logging():
    """Log to a rotating file and to stdout (which systemd sends to the journal)."""
    log_file = Path(Config.LOG_FILE)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler = RotatingFileHandler(
        log_file, maxBytes=Config.LOG_MAX_BYTES, backupCount=Config.LOG_BACKUP_COUNT
    )
    file_handler.setFormatter(formatter)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, Config.LOG_LEVEL, logging.INFO))
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)


def _handle_shutdown_signal(signum, frame):
    logger.info(f"Received {signal.Signals(signum).name}, shutting down...")
    shutdown.set()


def split_by_direction(arrivals, now, limit):
    """Split arrivals into (northbound, southbound) lists of (route_id, minutes), at most `limit` each."""
    rows = {"N": [], "S": []}
    for arrival in arrivals:
        row = rows[arrival.direction]
        if len(row) < limit:
            row.append((arrival.route_id, arrival.minutes_away(now)))
    return rows["N"], rows["S"]


def main():
    setup_logging()
    logger.info("NYC Subway Clock starting")

    signal.signal(signal.SIGTERM, _handle_shutdown_signal)
    signal.signal(signal.SIGINT, _handle_shutdown_signal)

    try:
        Config.validate()
    except ValueError as e:
        logger.error(str(e))
        sys.exit(1)

    logger.info(f"Watching stops {Config.STOP_IDS}")

    fetcher = ArrivalFetcher(
        Config.STOP_IDS,
        cache_ttl=Config.CACHE_TTL_SECONDS,
        stale_max=Config.STALE_CACHE_MAX_SECONDS,
        timeout=Config.HTTP_TIMEOUT_SECONDS,
    )
    try:
        display_manager = DisplayManager()
    except Exception:
        logger.exception("Failed to initialize display")
        sys.exit(1)

    try:
        while not shutdown.is_set():
            try:
                now = time.time()
                arrivals = fetcher.arrivals(now=now, max_minutes=Config.MAX_MINUTES_AWAY)
                north, south = split_by_direction(arrivals, now, Config.MAX_TRAINS_PER_DIRECTION)
                display_manager.update_display(north, south)
            except Exception:
                logger.exception("Unexpected error in main loop")
            shutdown.wait(Config.DISPLAY_REFRESH_CYCLE)
    finally:
        display_manager.cleanup()
        fetcher.close()

    logger.info("NYC Subway Clock shutdown complete")


if __name__ == "__main__":
    main()
