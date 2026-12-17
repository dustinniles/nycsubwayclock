"""
MTA subway service alerts (delays, suspensions) from the MTA's GTFS-RT alerts feed.

The JSON flavor of the feed is used because it includes the MTA's own alert type
("Delays", "Planned - Suspended", ...), which the plain GTFS-RT protobuf lacks.
"""
import logging
import re
import time
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)

ALERTS_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/camsys%2Fsubway-alerts.json"

DELAY_TYPES = {"Delays"}
# GTFS direction_id: 0 = northbound, 1 = southbound
_DIRECTIONS = {"0": "N", "1": "S"}
_TEXT_DIRECTIONS = {"uptown": "N", "downtown": "S"}


def base_route(route_id):
    """Collapse express variants into their line: 6X -> 6, FX -> F."""
    return route_id[:-1] if len(route_id) > 1 and route_id.endswith("X") else route_id


def _is_suspension(alert_type):
    return "Suspended" in alert_type or alert_type == "No Scheduled Service"


def _is_active(alert, now):
    periods = alert.get("active_period") or [{}]
    # A missing or zero end means the alert is open-ended
    return any(
        int(p.get("start") or 0) <= now < (int(p["end"]) if p.get("end") else float("inf"))
        for p in periods
    )


def _headline(alert):
    for translation in alert.get("header_text", {}).get("translation", []):
        if translation.get("language") == "en":
            return translation.get("text", "").strip()
    return ""


@dataclass
class AlertSnapshot:
    """Active alerts relevant to the clock."""

    # route -> {direction ('N', 'S', or None for both): [headlines]}
    delays: dict = field(default_factory=dict)
    # directions ('N', 'S', or None for both) with suspended/no service at the watched stations
    suspended: set = field(default_factory=set)

    def is_delayed(self, route_id, direction):
        by_direction = self.delays.get(base_route(route_id), {})
        return None in by_direction or direction in by_direction

    def delay_headlines(self, route_id):
        by_direction = self.delays.get(base_route(route_id), {})
        return sorted({h for headlines in by_direction.values() for h in headlines})

    def is_suspended(self, direction):
        return None in self.suspended or direction in self.suspended


def parse_alerts(data, station_ids, now=None):
    """
    Build an AlertSnapshot from the alerts feed JSON.

    station_ids are parent station IDs (platform IDs without the N/S suffix), which is
    how the alerts feed identifies stops.
    """
    now = time.time() if now is None else now
    snapshot = AlertSnapshot()
    for entity in data.get("entity", []):
        alert = entity.get("alert", {})
        alert_type = alert.get("transit_realtime.mercury_alert", {}).get("alert_type", "")
        if not alert_type or not _is_active(alert, now):
            continue

        headline = _headline(alert)
        if alert_type in DELAY_TYPES:
            # Fall back to "Uptown"/"Downtown" in the text when no direction is tagged
            text_dir = None
            match = re.search(r"\b(uptown|downtown)\b", headline, re.IGNORECASE)
            if match:
                text_dir = _TEXT_DIRECTIONS[match.group(1).lower()]
            for informed in alert.get("informed_entity", []):
                route = informed.get("route_id")
                if not route:
                    continue
                direction = _DIRECTIONS.get(str(informed.get("direction_id")), text_dir)
                headlines = snapshot.delays.setdefault(base_route(route), {}).setdefault(direction, [])
                if headline not in headlines:
                    headlines.append(headline)
        elif _is_suspension(alert_type):
            for informed in alert.get("informed_entity", []):
                if informed.get("stop_id") in station_ids:
                    snapshot.suspended.add(_DIRECTIONS.get(str(informed.get("direction_id"))))
    return snapshot


class AlertsFetcher:
    """Polls the alerts feed, keeping the last good snapshot through brief failures."""

    def __init__(self, stop_ids, refresh_seconds=60, stale_max=1800, timeout=10, url=ALERTS_URL):
        self.station_ids = frozenset(s[:-1] for s in stop_ids)
        self.refresh_seconds = refresh_seconds
        self.stale_max = stale_max
        self.timeout = timeout
        self.url = url
        self._session = requests.Session()
        self._snapshot = AlertSnapshot()
        self._last_attempt = None
        self._fetched_at = None
        self._failing = False

    def refresh(self):
        self._last_attempt = time.monotonic()
        try:
            response = self._session.get(self.url, timeout=self.timeout)
            response.raise_for_status()
            self._snapshot = parse_alerts(response.json(), self.station_ids)
            self._fetched_at = time.monotonic()
            if self._failing:
                logger.info("Alerts feed recovered")
            self._failing = False
        except Exception as e:
            (logger.debug if self._failing else logger.warning)(f"Alerts feed failed: {e}")
            self._failing = True

    def current(self):
        """Return the latest snapshot, refreshing if due. Empty if the data is too old to trust."""
        mono = time.monotonic()
        if self._last_attempt is None or mono - self._last_attempt >= self.refresh_seconds:
            self.refresh()
            mono = time.monotonic()
        if self._fetched_at is None or mono - self._fetched_at > self.stale_max:
            return AlertSnapshot()
        return self._snapshot
