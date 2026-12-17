import logging

from PIL import Image, ImageDraw, ImageFont

from config import Config

logger = logging.getLogger(__name__)

# rgbmatrix is only available on a Pi; fall back to simulation elsewhere
try:
    from rgbmatrix import RGBMatrix, RGBMatrixOptions
    HAS_MATRIX = True
except ImportError:
    HAS_MATRIX = False


# Route colors and text colors from the MTA's GTFS static routes.txt
ROUTE_COLORS = {
    "A": "#0062CF", "C": "#0062CF", "E": "#0062CF",                          # 8 Av (blue)
    "B": "#EB6800", "D": "#EB6800", "F": "#EB6800", "M": "#EB6800",          # 6 Av (orange)
    "G": "#799534",                                                            # Crosstown (lime)
    "J": "#8E5C33", "Z": "#8E5C33",                                            # Nassau (brown)
    "L": "#7C858C",                                                            # 14 St-Canarsie (gray)
    "N": "#F6BC26", "Q": "#F6BC26", "R": "#F6BC26", "W": "#F6BC26",          # Broadway (yellow)
    "S": "#7C858C",                                                            # Shuttles (gray)
    "1": "#D82233", "2": "#D82233", "3": "#D82233",                          # 7 Av (red)
    "4": "#009952", "5": "#009952", "6": "#009952",                          # Lexington Av (green)
    "7": "#9A38A1",                                                            # Flushing (purple)
    "SI": "#08179C",                                                           # Staten Island Railway
}
DARK_TEXT_ROUTES = {"N", "Q", "R", "W"}
SHUTTLE_ROUTES = {"GS", "FS", "H", "S"}  # 42 St, Franklin Av, and Rockaway Park shuttles
DEFAULT_COLOR = "#7C858C"

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)


def hex_to_rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def route_style(route_id):
    """
    Return (letter, fill_rgb, text_rgb, is_express) for a GTFS route ID.

    Express variants (6X, 7X, FX) use their base route's color and a diamond bullet;
    all shuttles are shown as a gray "S", as on MTA signage.
    """
    is_express = len(route_id) > 1 and route_id.endswith("X")
    base = route_id[:-1] if is_express else route_id
    if base in SHUTTLE_ROUTES:
        base = "S"
    fill = hex_to_rgb(ROUTE_COLORS.get(base, DEFAULT_COLOR))
    text = BLACK if base in DARK_TEXT_ROUTES else WHITE
    return base[0], fill, text, is_express


def route_color_rgb(route_id):
    """Return the MTA color for a route as an RGB tuple."""
    return route_style(route_id)[1]


class DisplayManager:
    """Renders two rows of arrivals (one per direction) to the LED matrix, or to a log/PNG in simulation."""

    def __init__(self, config=None):
        self.config = config or Config

        self.font = ImageFont.truetype(self.config.FONT_PATH, self.config.FONT_SIZE)
        # Smaller font for route letters, sized to fit inside the bullet
        self.bullet_font = ImageFont.truetype(self.config.FONT_PATH, int(self.config.FONT_SIZE * 0.7))

        self.width = self.config.MATRIX_COLS * self.config.MATRIX_CHAIN_LENGTH
        self.height = self.config.MATRIX_ROWS

        # Layout derived from the font size
        self.line_height = self.config.FONT_SIZE
        self.circle_size = int(self.config.FONT_SIZE * 0.625)
        self.circle_offset = max(1, self.config.FONT_SIZE // 16)
        self.bullet_width = self.circle_size + self.circle_offset + 1
        self.space_width = self._text_width(" ")

        self.image = Image.new("RGB", (self.width, self.height))
        self.draw = ImageDraw.Draw(self.image)

        self.matrix = None
        self.offscreen_canvas = None
        if HAS_MATRIX and not self.config.SIMULATE_DISPLAY:
            options = RGBMatrixOptions()
            options.rows = self.config.MATRIX_ROWS
            options.cols = self.config.MATRIX_COLS
            options.chain_length = self.config.MATRIX_CHAIN_LENGTH
            options.parallel = 1
            options.hardware_mapping = self.config.MATRIX_HARDWARE_MAPPING
            options.gpio_slowdown = self.config.MATRIX_GPIO_SLOWDOWN
            options.show_refresh_rate = self.config.MATRIX_SHOW_REFRESH_RATE
            options.pwm_lsb_nanoseconds = self.config.MATRIX_PWM_LSB_NANOSECONDS
            options.pwm_bits = self.config.MATRIX_PWM_BITS
            options.brightness = self.config.MATRIX_BRIGHTNESS
            options.limit_refresh_rate_hz = self.config.MATRIX_LIMIT_REFRESH_HZ
            options.disable_hardware_pulsing = self.config.MATRIX_DISABLE_HARDWARE_PULSING

            self.matrix = RGBMatrix(options=options)
            self.offscreen_canvas = self.matrix.CreateFrameCanvas()
        else:
            reason = "SIMULATE_DISPLAY=true" if self.config.SIMULATE_DISPLAY else "rgbmatrix not available"
            logger.info(f"Running in simulation mode ({reason})")

        logger.info(f"DisplayManager initialized: {self.width}x{self.height}")

    def _text_width(self, text):
        return int(self.font.getlength(text))

    def _draw_bullet(self, x, y, route_id):
        """Draw a route bullet: a circle (or diamond for express) in the route color with its letter centered."""
        letter, fill, text_color, is_express = route_style(route_id)

        left = x + self.circle_offset
        top = y + self.circle_offset
        right = left + self.circle_size
        bottom = top + self.circle_size
        if is_express:
            # A diamond needs a little more room than a circle to fit the same letter
            cx, cy = (left + right) / 2, (top + bottom) / 2
            r = self.circle_size / 2 + 1
            self.draw.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)
        else:
            self.draw.ellipse((left, top, right, bottom), fill=fill)

        center_x = left + self.circle_size // 2
        center_y = top + self.circle_size // 2
        bbox = self.draw.textbbox((0, 0), letter, font=self.bullet_font)
        self.draw.text(
            (center_x - (bbox[0] + bbox[2]) // 2, center_y - (bbox[1] + bbox[3]) // 2),
            letter,
            font=self.bullet_font,
            fill=text_color,
        )

    def _draw_row(self, trains, y, label):
        """Draw the direction label at the left and as many (bullet + time) entries as fit, right-justified."""
        self.draw.text((0, y), label, font=self.font, fill=WHITE)
        label_width = self._text_width(label)

        if not trains:
            self.draw.text((label_width + 3 * self.space_width, y), "No trains", font=self.font, fill=WHITE)
            return

        # Keep at least one space between the label and the first train
        available = self.width - label_width - self.space_width
        segments = []
        total = 0
        for route_id, minutes in trains:
            time_str = f" {minutes}m"
            width = (self.space_width if segments else 0) + self.bullet_width + self._text_width(time_str)
            if total + width > available:
                break
            segments.append((route_id, time_str))
            total += width

        x = self.width - total
        for i, (route_id, time_str) in enumerate(segments):
            if i:
                x += self.space_width
            self._draw_bullet(x, y, route_id)
            x += self.bullet_width
            self.draw.text((x, y), time_str, font=self.font, fill=WHITE)
            x += self._text_width(time_str)

    def render(self, northbound, southbound):
        """Draw both rows into the frame buffer. Each row is a list of (route_id, minutes) tuples."""
        self.draw.rectangle((0, 0, self.width, self.height), fill=BLACK)
        self._draw_row(northbound, 0, self.config.DIRECTION_NORTH_LABEL)
        self._draw_row(southbound, self.line_height, self.config.DIRECTION_SOUTH_LABEL)
        return self.image

    def update_display(self, northbound, southbound):
        """Render and push a frame to the matrix (or log it, in simulation mode)."""
        self.render(northbound, southbound)
        if self.matrix is not None:
            self.offscreen_canvas.SetImage(self.image)
            self.offscreen_canvas = self.matrix.SwapOnVSync(self.offscreen_canvas)
            return

        def describe(trains):
            return ", ".join(f"{r}={m}m" for r, m in trains) or "none"

        logger.info(
            f"[SIM] {self.config.DIRECTION_NORTH_LABEL}: {describe(northbound)} | "
            f"{self.config.DIRECTION_SOUTH_LABEL}: {describe(southbound)}"
        )
        if self.config.SIMULATE_IMAGE_PATH:
            self.image.resize((self.width * 8, self.height * 8), Image.NEAREST).save(self.config.SIMULATE_IMAGE_PATH)

    def cleanup(self):
        """Blank the display and release hardware resources."""
        self.draw.rectangle((0, 0, self.width, self.height), fill=BLACK)
        if self.matrix is not None:
            self.offscreen_canvas.SetImage(self.image)
            self.matrix.SwapOnVSync(self.offscreen_canvas)
            self.matrix.Clear()
        logger.info("Display cleaned up")
