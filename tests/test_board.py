import unittest

from board import (
    STATUS_NO_DATA,
    STATUS_NO_SERVICE,
    STATUS_NO_TRAINS,
    STATUS_OFFLINE,
    STATUS_OK,
    TrainView,
    build_row,
)
from train_times import HEALTH_NO_DATA, HEALTH_OFFLINE, HEALTH_OK, AlertSnapshot, Arrival

NOW = 1_800_000_000.0


class TestBuildRow(unittest.TestCase):
    def test_trains_split_by_direction_with_delays(self):
        arrivals = [Arrival("C", "A44N", NOW + 60 * m) for m in (2, 4, 6)] + [Arrival("A", "A44S", NOW + 300)]
        alerts = AlertSnapshot(delays={"C": {"N": ["Uptown C delayed"]}})
        north = build_row("N", "Ma", arrivals, NOW, 2, alerts, HEALTH_OK)
        south = build_row("S", "Bk", arrivals, NOW, 2, alerts, HEALTH_OK)
        self.assertEqual(north.status, STATUS_OK)
        self.assertEqual(north.trains, (TrainView("C", 2, True), TrainView("C", 4, True)))
        self.assertEqual(south.trains, (TrainView("A", 5, False),))

    def test_empty_row_status(self):
        cases = [
            (HEALTH_OFFLINE, AlertSnapshot(), STATUS_OFFLINE),
            (HEALTH_NO_DATA, AlertSnapshot(), STATUS_NO_DATA),
            (HEALTH_OK, AlertSnapshot(suspended={"N"}), STATUS_NO_SERVICE),
            (HEALTH_OK, AlertSnapshot(suspended={"S"}), STATUS_NO_TRAINS),
            (HEALTH_OK, AlertSnapshot(suspended={None}), STATUS_NO_SERVICE),
            (HEALTH_OK, AlertSnapshot(), STATUS_NO_TRAINS),
        ]
        for health, alerts, expected in cases:
            with self.subTest(health=health, suspended=alerts.suspended):
                self.assertEqual(build_row("N", "Ma", [], NOW, 3, alerts, health).status, expected)


if __name__ == "__main__":
    unittest.main()
