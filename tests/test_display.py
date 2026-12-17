import unittest
from unittest.mock import MagicMock, patch

from board import STATUS_NO_SERVICE, STATUS_OFFLINE, STATUS_OK, Row, TrainView
from config import Config
from display import ROUTE_COLORS, DisplayManager, route_style
from display.update import GO_COLOR, HURRY_COLOR, WARNING_COLOR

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
    WALK_MINUTES = 0


def row(trains, direction="N", status=STATUS_OK):
    label = "Ma" if direction == "N" else "Bk"
    return Row(direction, label, status, tuple(TrainView(*t) for t in trains))


EMPTY_S = Row("S", "Bk", "no_trains")


def colors_in(image, box):
    x0, y0, x1, y1 = box
    return {image.getpixel((x, y)) for x in range(x0, x1) for y in range(y0, y1)}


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
        many = [("A", 12, True), ("C", 15, True), ("A", 18), ("C", 22), ("A", 25)]
        image = self.dm.render(row(many), EMPTY_S)
        label_end = self.dm._text_width("Ma")
        gap = range(label_end, label_end + self.dm.space_width)
        for x in gap:
            for y in range(SimConfig.FONT_SIZE):
                self.assertEqual(image.getpixel((x, y)), BLACK, f"pixel ({x},{y}) drawn in label gap")

    def test_trains_are_right_justified(self):
        image = self.dm.render(row([("A", 5)]), EMPTY_S)
        rightmost = max(x for x in range(self.dm.width) for y in range(16) if image.getpixel((x, y)) != BLACK)
        self.assertGreaterEqual(rightmost, self.dm.width - 2)

    def test_update_display_in_simulation(self):
        with self.assertLogs("display.update", level="INFO") as logs:
            self.dm.update_display(row([("A", 3, True)]), Row("S", "Bk", STATUS_NO_SERVICE))
        self.assertIn("Ma: A=3m! | Bk: No svc", logs.output[-1])

    def test_delay_badge_drawn_only_for_delayed_trains(self):
        self.assertIn(WARNING_COLOR, colors_in(self.dm.render(row([("C", 6, True)]), EMPTY_S), (0, 0, 128, 16)))
        self.assertNotIn(WARNING_COLOR, colors_in(self.dm.render(row([("C", 6)]), EMPTY_S), (0, 0, 128, 16)))

    def test_status_messages(self):
        offline = self.dm.render(row([]), Row("S", "Bk", STATUS_OFFLINE)).copy()
        no_trains = self.dm.render(row([]), EMPTY_S).copy()
        self.assertNotEqual(offline.tobytes(), no_trains.tobytes())

    def test_power_off_blanks_panel(self):
        self.dm.set_power(False)
        self.dm.update_display(row([("A", 3)]), EMPTY_S)
        self.assertEqual(colors_in(self.dm.image, (0, 0, 128, 32)), {BLACK})


class TestMatrixOptions(unittest.TestCase):
    """The rgbmatrix driver only exists on a Pi, so fake it and check what it's given."""

    def make(self, **overrides):
        config = type("HwConfig", (SimConfig,), {"SIMULATE_DISPLAY": False, **overrides})
        options = MagicMock()
        with patch("display.update.HAS_MATRIX", True), \
                patch("display.update.RGBMatrixOptions", return_value=options, create=True), \
                patch("display.update.RGBMatrix", create=True) as matrix:
            dm = DisplayManager(config)
        matrix.assert_called_once_with(options=options)
        return dm, options

    def test_options_reach_the_driver(self):
        _, options = self.make(MATRIX_LIMIT_REFRESH_HZ=120, MATRIX_BRIGHTNESS=55, MATRIX_PWM_BITS=7)
        self.assertEqual(options.limit_refresh_rate_hz, 120)
        self.assertEqual(options.brightness, 55)
        self.assertEqual(options.pwm_bits, 7)
        self.assertEqual(options.cols, 64)
        self.assertEqual(options.chain_length, 2)

    def test_keeps_root_by_default(self):
        _, options = self.make()
        self.assertEqual(options.drop_privileges, 0)
        _, options = self.make(MATRIX_DROP_PRIVILEGES=True)
        self.assertEqual(options.drop_privileges, 1)

    def test_brightness_change_applies_to_matrix(self):
        dm, _ = self.make()
        dm.set_brightness(30)
        self.assertEqual(dm.matrix.brightness, 30)


class TestWalkTime(unittest.TestCase):
    def setUp(self):
        class Walk(SimConfig):
            WALK_MINUTES = 3
        self.dm = DisplayManager(Walk)

    def test_colors(self):
        self.assertEqual(self.dm._time_style(5), (WHITE, False))
        self.assertEqual(self.dm._time_style(3), (GO_COLOR, False))
        self.assertEqual(self.dm._time_style(2), (HURRY_COLOR, False))
        self.assertTrue(self.dm._time_style(1)[1])

    def test_disabled_by_default(self):
        self.assertEqual(DisplayManager(SimConfig)._time_style(1), (WHITE, False))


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
