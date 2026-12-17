import unittest

from train_times import base_route, parse_alerts

NOW = 1_800_000_000


def alert(alert_type, entities, text="", start=NOW - 60, end=None):
    period = {"start": start}
    if end:
        period["end"] = end
    return {"alert": {
        "active_period": [period],
        "informed_entity": entities,
        "header_text": {"translation": [{"text": text, "language": "en"},
                                        {"text": f"<p>{text}</p>", "language": "en-html"}]},
        "transit_realtime.mercury_alert": {"alert_type": alert_type},
    }}


class TestParseAlerts(unittest.TestCase):
    def test_delay_without_direction_applies_to_both(self):
        data = {"entity": [alert("Delays", [{"route_id": "C"}], "C trains are delayed")]}
        snapshot = parse_alerts(data, {"A44"}, now=NOW)
        self.assertTrue(snapshot.is_delayed("C", "N"))
        self.assertTrue(snapshot.is_delayed("C", "S"))
        self.assertFalse(snapshot.is_delayed("A", "N"))
        self.assertEqual(snapshot.delay_headlines("C"), ["C trains are delayed"])

    def test_delay_direction_from_id_or_text(self):
        data = {"entity": [
            alert("Delays", [{"route_id": "4", "direction_id": "1"}], "4 trains delayed"),
            alert("Delays", [{"route_id": "C"}], "Uptown [C] trains are running with delays"),
        ]}
        snapshot = parse_alerts(data, set(), now=NOW)
        self.assertTrue(snapshot.is_delayed("4", "S"))
        self.assertFalse(snapshot.is_delayed("4", "N"))
        self.assertTrue(snapshot.is_delayed("C", "N"))
        self.assertFalse(snapshot.is_delayed("C", "S"))

    def test_express_variants_match_their_line(self):
        data = {"entity": [alert("Delays", [{"route_id": "6"}])]}
        self.assertTrue(parse_alerts(data, set(), now=NOW).is_delayed("6X", "N"))
        self.assertEqual(base_route("FX"), "F")
        self.assertEqual(base_route("SI"), "SI")

    def test_inactive_and_other_types_ignored(self):
        data = {"entity": [
            alert("Delays", [{"route_id": "C"}], start=NOW + 3600),
            alert("Delays", [{"route_id": "A"}], start=NOW - 7200, end=NOW - 3600),
            alert("Planned - Reroute", [{"route_id": "F"}]),
        ]}
        self.assertEqual(parse_alerts(data, set(), now=NOW).delays, {})

    def test_suspension_only_counts_at_watched_station(self):
        data = {"entity": [
            alert("Planned - Part Suspended", [{"route_id": "C", "stop_id": "A44", "direction_id": "0"}]),
            alert("Planned - Suspended", [{"route_id": "L", "stop_id": "L17"}]),
        ]}
        snapshot = parse_alerts(data, {"A44"}, now=NOW)
        self.assertTrue(snapshot.is_suspended("N"))
        self.assertFalse(snapshot.is_suspended("S"))


if __name__ == "__main__":
    unittest.main()
