"""
Real-time arrival data from the MTA's GTFS-RT subway feeds.

Every feed is queried (concurrently) and filtered to the configured platforms, so
rerouted trains (e.g. F trains running on the C line) show up without any route
configuration. Each feed is cached independently: if one feed fails, its last good
data keeps being served until it is older than STALE_CACHE_MAX_SECONDS, while the
other feeds stay fresh.

Arrivals are stored as absolute timestamps, so minutes-away are computed at render
time and keep counting down correctly even while data is being served from cache.
"""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import requests
from nyct_gtfs.compiled_gtfs import gtfs_realtime_pb2

logger = logging.getLogger(__name__)

_BASE_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/nyct%2F"

# One feed per line group; together they cover every subway route.
FEED_URLS = tuple(
    _BASE_URL + name
    for name in ("gtfs", "gtfs-ace", "gtfs-bdfm", "gtfs-g", "gtfs-jz", "gtfs-nqrw", "gtfs-l", "gtfs-si")
)


@dataclass(frozen=True)
class Arrival:
    """A predicted arrival of one train at one of the watched platforms."""

    route_id: str
    stop_id: str
    timestamp: float  # Unix epoch seconds

    @property
    def direction(self):
        """'N' or 'S', taken from the platform's stop ID suffix."""
        return self.stop_id[-1]

    def minutes_away(self, now):
        return int((self.timestamp - now) // 60)


def parse_feed(data, stop_ids):
    """Extract arrivals at the given platforms from a serialized GTFS-RT FeedMessage."""
    message = gtfs_realtime_pb2.FeedMessage()
    message.ParseFromString(data)

    arrivals = []
    for entity in message.entity:
        if not entity.HasField("trip_update"):
            continue
        trip_update = entity.trip_update
        for update in trip_update.stop_time_update:
            if update.stop_id not in stop_ids:
                continue
            # Origin terminals only carry a departure time
            if update.HasField("arrival") and update.arrival.time:
                timestamp = update.arrival.time
            elif update.HasField("departure") and update.departure.time:
                timestamp = update.departure.time
            else:
                continue
            arrivals.append(Arrival(trip_update.trip.route_id, update.stop_id, float(timestamp)))
    return arrivals


# Feed health, as reported by ArrivalFetcher.health()
HEALTH_OK = "ok"
HEALTH_NO_DATA = "no_data"  # a feed that serves the watched stops is failing; others work
HEALTH_OFFLINE = "offline"  # every feed is failing, which points at our own connection


class _FeedState:
    def __init__(self):
        self.arrivals = []
        self.fetched_at = None  # time.monotonic() of last success
        self.failing = False
        self.serves_stops = False  # has this feed ever had trains at the watched stops?


class ArrivalFetcher:
    """Fetches and caches arrivals for a set of platforms across all MTA feeds."""

    def __init__(self, stop_ids, cache_ttl=15, stale_max=300, timeout=10, feed_urls=FEED_URLS):
        self.stop_ids = frozenset(stop_ids)
        self.cache_ttl = cache_ttl
        self.stale_max = stale_max
        self.timeout = timeout
        self.feed_urls = tuple(feed_urls)

        self._states = {url: _FeedState() for url in self.feed_urls}
        self.routes_seen = set()  # every route seen at the watched stops since startup
        self._last_refresh = None
        self._local = threading.local()
        self._pool = ThreadPoolExecutor(max_workers=len(self.feed_urls), thread_name_prefix="feed")

    def _session(self):
        # One keep-alive session per worker thread (requests.Session is not guaranteed thread-safe)
        session = getattr(self._local, "session", None)
        if session is None:
            session = self._local.session = requests.Session()
        return session

    def _fetch_one(self, url):
        response = self._session().get(url, timeout=self.timeout)
        response.raise_for_status()
        return parse_feed(response.content, self.stop_ids)

    def refresh(self):
        """Fetch every feed concurrently, keeping the previous data for any feed that fails."""
        self._last_refresh = time.monotonic()
        futures = {url: self._pool.submit(self._fetch_one, url) for url in self.feed_urls}
        for url, future in futures.items():
            state = self._states[url]
            name = url.rsplit("%2F", 1)[-1]
            try:
                state.arrivals = future.result()
                state.fetched_at = time.monotonic()
                if state.arrivals:
                    state.serves_stops = True
                    self.routes_seen.update(a.route_id for a in state.arrivals)
                if state.failing:
                    logger.info(f"Feed {name} recovered")
                state.failing = False
            except Exception as e:
                # Warn once per outage rather than on every refresh
                log = logger.debug if state.failing else logger.warning
                log(f"Feed {name} failed: {e}")
                state.failing = True

    def arrivals(self, now=None, max_minutes=None):
        """
        Return upcoming arrivals sorted by time, refreshing the feeds if the cache has expired.

        Only arrivals between 1 and max_minutes away (inclusive) are returned.
        """
        mono = time.monotonic()
        if self._last_refresh is None or mono - self._last_refresh >= self.cache_ttl:
            self.refresh()
            mono = time.monotonic()

        now = time.time() if now is None else now
        upper = float("inf") if max_minutes is None else max_minutes
        result = [
            arrival
            for state in self._states.values()
            if state.fetched_at is not None and mono - state.fetched_at <= self.stale_max
            for arrival in state.arrivals
            if 1 <= arrival.minutes_away(now) <= upper
        ]
        return sorted(result, key=lambda a: a.timestamp)

    def health(self):
        """Classify the current state of the feeds (see the HEALTH_* constants)."""
        states = self._states.values()
        if all(s.failing for s in states):
            return HEALTH_OFFLINE
        if any(s.failing and s.serves_stops for s in states):
            return HEALTH_NO_DATA
        return HEALTH_OK

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
