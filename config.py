"""
Configuration management for NYC Subway Clock.
Loads settings from environment variables (and an optional .env file) with sensible defaults.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

_ROOT = Path(__file__).parent

# Load environment variables from the project's .env file, regardless of the working directory
load_dotenv(_ROOT / ".env")

VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


def _bool(name, default):
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


def _path(name, default):
    """Resolve a path setting; relative paths are taken relative to the project directory."""
    path = Path(os.getenv(name, default)).expanduser()
    return str(path if path.is_absolute() else _ROOT / path)


class Config:
    """Centralized configuration for the subway clock application."""

    # Stations to watch. All MTA GTFS-RT feeds are queried, so any train stopping
    # at these stops (including rerouted trains) will appear.
    STOP_IDS: list = [s.strip().upper() for s in os.getenv("STOP_IDS", "A44N,A44S").split(",") if s.strip()]
    MAX_MINUTES_AWAY: int = int(os.getenv("MAX_MINUTES_AWAY", "30"))
    MAX_TRAINS_PER_DIRECTION: int = int(os.getenv("MAX_TRAINS_PER_DIRECTION", "3"))

    # Direction labels (2-letter borough abbreviations: Ma=Manhattan, Bk=Brooklyn, Qn=Queens, Bx=Bronx)
    # Use lowercase for the second letter; the MTA font does not include every uppercase glyph.
    DIRECTION_NORTH_LABEL: str = os.getenv("DIRECTION_NORTH_LABEL", "Ma")
    DIRECTION_SOUTH_LABEL: str = os.getenv("DIRECTION_SOUTH_LABEL", "Bk")

    # Minutes it takes to walk to the platform. Countdowns at the walk time turn green ("leave now"),
    # one minute less turns red ("run"), and trains you can't make are dimmed. 0 disables.
    WALK_MINUTES: int = int(os.getenv("WALK_MINUTES", "0"))

    # Timing (seconds)
    DISPLAY_REFRESH_CYCLE: int = int(os.getenv("DISPLAY_REFRESH_CYCLE", "5"))
    CACHE_TTL_SECONDS: int = int(os.getenv("CACHE_TTL_SECONDS", "15"))
    STALE_CACHE_MAX_SECONDS: int = int(os.getenv("STALE_CACHE_MAX_SECONDS", "300"))
    HTTP_TIMEOUT_SECONDS: int = int(os.getenv("HTTP_TIMEOUT_SECONDS", "10"))
    ALERTS_REFRESH_SECONDS: int = int(os.getenv("ALERTS_REFRESH_SECONDS", "60"))

    # Home Assistant via MQTT (disabled unless MQTT_HOST is set)
    MQTT_HOST: str = os.getenv("MQTT_HOST", "").strip()
    MQTT_PORT: int = int(os.getenv("MQTT_PORT", "1883"))
    MQTT_USERNAME: str = os.getenv("MQTT_USERNAME", "")
    MQTT_PASSWORD: str = os.getenv("MQTT_PASSWORD", "")
    MQTT_DISCOVERY_PREFIX: str = os.getenv("MQTT_DISCOVERY_PREFIX", "homeassistant")
    MQTT_BASE_TOPIC: str = os.getenv("MQTT_BASE_TOPIC", "subwayclock")

    # Matrix hardware configuration
    MATRIX_ROWS: int = int(os.getenv("MATRIX_ROWS", "32"))
    MATRIX_COLS: int = int(os.getenv("MATRIX_COLS", "64"))
    MATRIX_CHAIN_LENGTH: int = int(os.getenv("MATRIX_CHAIN_LENGTH", "2"))
    MATRIX_GPIO_SLOWDOWN: int = int(os.getenv("MATRIX_GPIO_SLOWDOWN", "4"))  # Pi 4 needs 4
    MATRIX_PWM_LSB_NANOSECONDS: int = int(os.getenv("MATRIX_PWM_LSB_NANOSECONDS", "130"))
    MATRIX_PWM_BITS: int = int(os.getenv("MATRIX_PWM_BITS", "7"))
    MATRIX_HARDWARE_MAPPING: str = os.getenv("MATRIX_HARDWARE_MAPPING", "adafruit-hat")
    MATRIX_SHOW_REFRESH_RATE: bool = _bool("MATRIX_SHOW_REFRESH_RATE", "false")
    MATRIX_BRIGHTNESS: int = int(os.getenv("MATRIX_BRIGHTNESS", "70"))  # 0-100; lower reduces power draw
    MATRIX_LIMIT_REFRESH_HZ: int = int(os.getenv("MATRIX_LIMIT_REFRESH_HZ", "0"))  # 0 = no limit
    MATRIX_DISABLE_HARDWARE_PULSING: bool = _bool("MATRIX_DISABLE_HARDWARE_PULSING", "false")
    # rgbmatrix normally switches from root to the "daemon" user after starting the panel. Off by
    # default: that user can't write the log directory (log rotation fails) or read a project kept
    # under /root. Turn on only if the project and LOG_FILE are readable/writable by "daemon".
    MATRIX_DROP_PRIVILEGES: bool = _bool("MATRIX_DROP_PRIVILEGES", "false")

    # Simulation mode (for development without LED hardware)
    SIMULATE_DISPLAY: bool = _bool("SIMULATE_DISPLAY", "false")
    # In simulation mode, also write each frame to this PNG (scaled up) if set
    SIMULATE_IMAGE_PATH: str = os.getenv("SIMULATE_IMAGE_PATH", "")

    # Font configuration
    FONT_PATH: str = _path("FONT_PATH", "MTA.ttf")
    FONT_SIZE: int = int(os.getenv("FONT_SIZE", "16"))

    # Logging configuration
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()
    LOG_FILE: str = _path("LOG_FILE", "logs/subway_clock.log")
    LOG_MAX_BYTES: int = int(os.getenv("LOG_MAX_BYTES", str(10 * 1024 * 1024)))
    LOG_BACKUP_COUNT: int = int(os.getenv("LOG_BACKUP_COUNT", "5"))

    @classmethod
    def validate(cls):
        """Validate configuration settings. Raises ValueError listing every problem found."""
        errors = []

        if not os.path.exists(cls.FONT_PATH):
            errors.append(f"Font file not found: {cls.FONT_PATH}")

        if not cls.STOP_IDS:
            errors.append("STOP_IDS is empty")
        for stop_id in cls.STOP_IDS:
            if len(stop_id) < 2 or stop_id[-1] not in "NS":
                errors.append(
                    f"Invalid STOP_ID '{stop_id}': must be a platform ID ending in N or S (e.g. A44N)"
                )

        ranges = {
            "MATRIX_BRIGHTNESS": (0, 100),
            "FONT_SIZE": (1, 64),
            "MATRIX_ROWS": (1, 128),
            "MATRIX_COLS": (1, 128),
            "MATRIX_CHAIN_LENGTH": (1, 16),
            "MAX_MINUTES_AWAY": (1, 120),
            "MAX_TRAINS_PER_DIRECTION": (1, 10),
            "WALK_MINUTES": (0, 60),
            "MQTT_PORT": (1, 65535),
        }
        for name, (lo, hi) in ranges.items():
            value = getattr(cls, name)
            if not lo <= value <= hi:
                errors.append(f"{name} must be {lo}-{hi}, got {value}")

        minimums = {
            "DISPLAY_REFRESH_CYCLE": 1,
            "CACHE_TTL_SECONDS": 0,
            "STALE_CACHE_MAX_SECONDS": 0,
            "HTTP_TIMEOUT_SECONDS": 1,
            "ALERTS_REFRESH_SECONDS": 10,
            "MATRIX_LIMIT_REFRESH_HZ": 0,
        }
        for name, lo in minimums.items():
            value = getattr(cls, name)
            if value < lo:
                errors.append(f"{name} must be >= {lo}, got {value}")

        if cls.LOG_LEVEL not in VALID_LOG_LEVELS:
            errors.append(
                f"LOG_LEVEL '{cls.LOG_LEVEL}' is not valid. "
                f"Valid levels: {', '.join(sorted(VALID_LOG_LEVELS))}"
            )

        if errors:
            raise ValueError("Configuration errors:\n" + "\n".join(f"  - {e}" for e in errors))
