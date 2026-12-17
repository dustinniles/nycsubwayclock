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

from board import DIRECTIONS, build_row
from config import Config
from display import DisplayManager
# Import everything up front: with MATRIX_DROP_PRIVILEGES on, rgbmatrix drops root to the
# "daemon" user once the matrix starts, and that user can't read a project kept under /root.
from home_assistant import HomeAssistantBridge
from train_times import AlertsFetcher, ArrivalFetcher

logger = logging.getLogger(__name__)

# Set by the signal handlers
shutdown = threading.Event()
# Wakes the main loop early: on shutdown, or when Home Assistant sends a command
wake = threading.Event()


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
    wake.set()


def apply_commands(bridge, display_manager):
    """Apply display/brightness commands queued by the Home Assistant bridge."""
    while not bridge.commands.empty():
        kind, value = bridge.commands.get_nowait()
        if kind == "display":
            display_manager.set_power(value)
        elif kind == "brightness":
            display_manager.set_brightness(value)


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
    alerts_fetcher = AlertsFetcher(
        Config.STOP_IDS, refresh_seconds=Config.ALERTS_REFRESH_SECONDS, timeout=Config.HTTP_TIMEOUT_SECONDS
    )
    labels = {"N": Config.DIRECTION_NORTH_LABEL, "S": Config.DIRECTION_SOUTH_LABEL}
    try:
        display_manager = DisplayManager()
    except Exception:
        logger.exception("Failed to initialize display")
        sys.exit(1)

    bridge = None
    if Config.MQTT_HOST:
        bridge = HomeAssistantBridge(Config, labels)
        bridge.on_command = wake.set
        bridge.start()

    try:
        while not shutdown.is_set():
            try:
                if bridge:
                    apply_commands(bridge, display_manager)
                alerts = alerts_fetcher.current()
                now = time.time()
                arrivals = fetcher.arrivals(now=now, max_minutes=Config.MAX_MINUTES_AWAY)
                health = fetcher.health()
                rows = [
                    build_row(d, labels[d], arrivals, now, Config.MAX_TRAINS_PER_DIRECTION, alerts, health)
                    for d in DIRECTIONS
                ]
                display_manager.update_display(*rows)
                if bridge:
                    bridge.publish_state(
                        rows, alerts, fetcher.routes_seen, display_manager.power, display_manager.brightness
                    )
            except Exception:
                logger.exception("Unexpected error in main loop")
            wake.wait(Config.DISPLAY_REFRESH_CYCLE)
            wake.clear()
    finally:
        if bridge:
            bridge.stop()
        display_manager.cleanup()
        fetcher.close()

    logger.info("NYC Subway Clock shutdown complete")


if __name__ == "__main__":
    main()
