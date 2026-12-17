import unittest
from unittest.mock import patch

from nyct_gtfs.compiled_gtfs import gtfs_realtime_pb2

from train_times import HEALTH_NO_DATA, HEALTH_OFFLINE, HEALTH_OK, Arrival, ArrivalFetcher, parse_feed

NOW = 1_800_000_000.0


def make_feed(trips):
    """trips: list of (route_id, [(stop_id, arrival_ts or None, departure_ts or None), ...])"""
    message = gtfs_realtime_pb2.FeedMessage()
    message.header.gtfs_realtime_version = "1.0"
    for i, (route_id, stops) in enumerate(trips):
        entity = message.entity.add(id=str(i))
        entity.trip_update.trip.trip_id = f"trip{i}"
        entity.trip_update.trip.route_id = route_id
        for stop_id, arrival, departure in stops:
            update = entity.trip_update.stop_time_update.add(stop_id=stop_id)
            if arrival is not None:
                update.arrival.time = int(arrival)
            if departure is not None:
                update.departure.time = int(departure)
    return message.SerializeToString()


class TestParseFeed(unittest.TestCase):
    def test_filters_to_watched_stops(self):
        data = make_feed([
            ("A", [("A43N", NOW + 60, None), ("A44N", NOW + 180, None), ("A45N", NOW + 300, None)]),
            ("C", [("A44S", NOW + 240, None)]),
            ("G", [("G26N", NOW + 120, None)]),
        ])
        arrivals = parse_feed(data, {"A44N", "A44S"})
        self.assertEqual(
            arrivals,
            [Arrival("A", "A44N", NOW + 180), Arrival("C", "A44S", NOW + 240)],
        )

    def test_origin_terminal_uses_departure_time(self):
        data = make_feed([("A", [("A44N", None, NOW + 300)])])
        self.assertEqual(parse_feed(data, {"A44N"}), [Arrival("A", "A44N", NOW + 300)])

    def test_stop_without_times_is_skipped(self):
        data = make_feed([("A", [("A44N", None, None)])])
        self.assertEqual(parse_feed(data, {"A44N"}), [])


class TestArrival(unittest.TestCase):
    def test_minutes_and_direction(self):
        arrival = Arrival("F", "A44S", NOW + 179)
        self.assertEqual(arrival.minutes_away(NOW), 2)
        self.assertEqual(arrival.direction, "S")


class TestArrivalFetcher(unittest.TestCase):
    def setUp(self):
        self.fetcher = ArrivalFetcher(["A44N", "A44S"], cache_ttl=0, stale_max=300, feed_urls=["u1", "u2"])
        self.addCleanup(self.fetcher.close)

    def test_merges_feeds_sorted_and_windowed(self):
        results = {
            "u1": [Arrival("A", "A44N", NOW + 600), Arrival("A", "A44N", NOW + 30)],
            "u2": [Arrival("F", "A44S", NOW + 120), Arrival("F", "A44S", NOW + 3600)],
        }
        with patch.object(self.fetcher, "_fetch_one", side_effect=lambda url: results[url]):
            arrivals = self.fetcher.arrivals(now=NOW, max_minutes=30)
        # <1 minute and >30 minutes are dropped
        self.assertEqual([a.route_id for a in arrivals], ["F", "A"])

    def test_failed_feed_keeps_previous_data(self):
        with patch.object(self.fetcher, "_fetch_one", side_effect=lambda url: [Arrival(url, "A44N", NOW + 300)]):
            self.fetcher.arrivals(now=NOW)

        def flaky(url):
            if url == "u1":
                raise ConnectionError("boom")
            return [Arrival("u2-new", "A44N", NOW + 400)]

        with patch.object(self.fetcher, "_fetch_one", side_effect=flaky):
            arrivals = self.fetcher.arrivals(now=NOW)
        self.assertEqual(sorted(a.route_id for a in arrivals), ["u1", "u2-new"])

    def test_stale_data_expires(self):
        self.fetcher.stale_max = 0
        with patch.object(self.fetcher, "_fetch_one", return_value=[Arrival("A", "A44N", NOW + 300)]):
            self.fetcher.refresh()
        with patch.object(self.fetcher, "_fetch_one", side_effect=ConnectionError("down")), \
                patch("train_times.fetch.time.monotonic", return_value=1e12):
            self.assertEqual(self.fetcher.arrivals(now=NOW), [])

    def test_respects_cache_ttl(self):
        self.fetcher.cache_ttl = 60
        with patch.object(self.fetcher, "_fetch_one", return_value=[]) as fetch:
            self.fetcher.arrivals(now=NOW)
            self.fetcher.arrivals(now=NOW)
        self.assertEqual(fetch.call_count, 2)  # one refresh, two feeds

    def test_health_and_routes_seen(self):
        with patch.object(self.fetcher, "_fetch_one",
                          side_effect=lambda url: [Arrival("6X", "A44N", NOW + 300)] if url == "u1" else []):
            self.fetcher.refresh()
        self.assertEqual(self.fetcher.health(), HEALTH_OK)
        self.assertEqual(self.fetcher.routes_seen, {"6X"})

        # The feed that serves our stop fails while the other works: the MTA's problem
        with patch.object(self.fetcher, "_fetch_one",
                          side_effect=lambda url: (_ for _ in ()).throw(OSError()) if url == "u1" else []):
            self.fetcher.refresh()
        self.assertEqual(self.fetcher.health(), HEALTH_NO_DATA)

        # Everything fails: probably our network
        with patch.object(self.fetcher, "_fetch_one", side_effect=OSError("no route to host")):
            self.fetcher.refresh()
        self.assertEqual(self.fetcher.health(), HEALTH_OFFLINE)


if __name__ == "__main__":
    unittest.main()
