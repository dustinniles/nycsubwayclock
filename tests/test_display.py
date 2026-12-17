import unittest

from config import Config
from display import ROUTE_COLORS, DisplayManager, route_style
from main import split_by_direction
from train_times import Arrival

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)


class SimConfig(Config):
    SIMULATE_DISPLAY = True
    SIMULATE_IMAGE_PATH = ""
    MATRIX_COLS = 64
    MATRIX_CHAIN_LENGTH = 2
    MATRIX_ROWS = 32
    FONT_SIZE = 16
    DIRECTION_NORTH_LABEL = "Ma"
    DIRECTION_SOUTH_LABEL = "Bk"


class TestRouteStyle(unittest.TestCase):
    def test_every_route_in_the_feeds_has_a_color(self):
        for route in ["1", "2", "3", "4", "5", "6", "7", "A", "C", "E", "B", "D", "F", "M",
                      "G", "J", "Z", "L", "N", "Q", "R", "W", "SI"]:
            self.assertIn(route, ROUTE_COLORS)

    def test_express_uses_base_route_and_diamond(self):
        letter, fill, _, express = route_style("7X")
        self.assertEqual((letter, express), ("7", True))
        self.assertEqual(fill, route_style("7")[1])
        self.assertFalse(route_style("7")[3])

    def test_shuttles_are_gray_s(self):
        for route in ("GS", "FS", "H"):
            letter, fill, _, _ = route_style(route)
            self.assertEqual(letter, "S")
            self.assertEqual(fill, route_style("S")[1])

    def test_yellow_routes_use_dark_text(self):
        self.assertEqual(route_style("Q")[2], BLACK)
        self.assertEqual(route_style("A")[2], WHITE)


class TestDisplayManager(unittest.TestCase):
    def setUp(self):
        self.dm = DisplayManager(SimConfig)

    def test_trains_never_overlap_label(self):
        many = [("A", 12), ("C", 15), ("A", 18), ("C", 22), ("A", 25)]
        image = self.dm.render(many, [])
        label_end = self.dm._text_width("Ma")
        gap = range(label_end, label_end + self.dm.space_width)
        for x in gap:
            for y in range(SimConfig.FONT_SIZE):
                self.assertEqual(image.getpixel((x, y)), BLACK, f"pixel ({x},{y}) drawn in label gap")

    def test_trains_are_right_justified(self):
        image = self.dm.render([("A", 5)], [])
        rightmost = max(x for x in range(self.dm.width) for y in range(16) if image.getpixel((x, y)) != BLACK)
        self.assertGreaterEqual(rightmost, self.dm.width - 2)

    def test_update_display_in_simulation(self):
        with self.assertLogs("display.update", level="INFO") as logs:
            self.dm.update_display([("A", 3)], [])
        self.assertIn("Ma: A=3m | Bk: none", logs.output[-1])


class TestSplitByDirection(unittest.TestCase):
    def test_split_and_limit(self):
        now = 1_800_000_000.0
        arrivals = [Arrival("A", "A44N", now + 60 * m) for m in (2, 4, 6)] + [Arrival("C", "A44S", now + 300)]
        north, south = split_by_direction(arrivals, now, limit=2)
        self.assertEqual(north, [("A", 2), ("A", 4)])
        self.assertEqual(south, [("C", 5)])


class TestConfigValidation(unittest.TestCase):
    def test_default_config_is_valid(self):
        SimConfig.validate()

    def test_rejects_stop_without_direction(self):
        class Bad(SimConfig):
            STOP_IDS = ["A44"]
        with self.assertRaises(ValueError) as ctx:
            Bad.validate()
        self.assertIn("A44", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
