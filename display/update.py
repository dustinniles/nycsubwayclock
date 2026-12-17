import logging

from PIL import Image, ImageDraw, ImageFont

from board import STATUS_NO_DATA, STATUS_NO_SERVICE, STATUS_NO_TRAINS, STATUS_OFFLINE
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
GO_COLOR = (40, 220, 80)      # walk time: leave now
HURRY_COLOR = (255, 40, 40)   # one minute less: run, you might miss it
DIM_FACTOR = 0.3              # trains you can't make

STATUS_TEXT = {
    STATUS_NO_TRAINS: "No trains",
    STATUS_NO_SERVICE: "No svc",
    STATUS_NO_DATA: "No data",
    STATUS_OFFLINE: "Offline",
}

# Delay badge: a warning sign drawn pixel by pixel (Y = yellow, K = black)
WARNING_COLOR = (255, 200, 0)
WARNING_ICON = (
    "...Y...",
    "..YKY..",
    ".YYKYY.",
    ".YYYYY.",
    "YYYKYYY",
    "YYYYYYY",
)
BADGE_EXTRA_WIDTH = 3  # extra room given to a delayed train so the badge clears the time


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


def dim(color, factor=DIM_FACTOR):
    return tuple(int(c * factor) for c in color)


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

        self.power = True
        self.brightness = self.config.MATRIX_BRIGHTNESS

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
            options.drop_privileges = 1 if self.config.MATRIX_DROP_PRIVILEGES else 0

            self.matrix = RGBMatrix(options=options)
            self.offscreen_canvas = self.matrix.CreateFrameCanvas()
        else:
            reason = "SIMULATE_DISPLAY=true" if self.config.SIMULATE_DISPLAY else "rgbmatrix not available"
            logger.info(f"Running in simulation mode ({reason})")

        logger.info(f"DisplayManager initialized: {self.width}x{self.height}")

    def _text_width(self, text):
        return int(self.font.getlength(text))

    def _draw_bullet(self, x, y, route_id, dimmed=False):
        """Draw a route bullet: a circle (or diamond for express) in the route color with its letter centered."""
        letter, fill, text_color, is_express = route_style(route_id)
        if dimmed:
            fill, text_color = dim(fill), dim(text_color)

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

    def _draw_warning(self, x, y):
        """Draw the delay badge with its top-left corner at (x, y), with a black outline to separate it."""
        icon_pixels = {
            (x + dx, y + dy): ch
            for dy, line in enumerate(WARNING_ICON)
            for dx, ch in enumerate(line)
            if ch != "."
        }
        for (px, py) in icon_pixels:
            for nx, ny in ((px - 1, py), (px + 1, py), (px, py - 1), (px, py + 1)):
                if (nx, ny) not in icon_pixels and 0 <= nx < self.width and 0 <= ny < self.height:
                    self.image.putpixel((nx, ny), BLACK)
        for (px, py), ch in icon_pixels.items():
            if 0 <= px < self.width and 0 <= py < self.height:
                self.image.putpixel((px, py), WARNING_COLOR if ch == "Y" else BLACK)

    def _time_style(self, minutes):
        """
        Return (countdown color, dimmed) based on whether you can still make the train.

        With WALK_MINUTES set: the walk time itself is "leave now" (green), one minute less is
        "run" (red), and anything sooner is dimmed. Without it, every countdown is white.
        """
        walk = self.config.WALK_MINUTES
        if not walk or minutes > walk:
            return WHITE, False
        if minutes == walk:
            return GO_COLOR, False
        if minutes == walk - 1:
            return HURRY_COLOR, False
        return dim(WHITE), True

    def _segment_width(self, train, first):
        width = self.bullet_width + self._text_width(f" {train.minutes}m")
        if train.delayed:
            width += BADGE_EXTRA_WIDTH
        return width if first else width + self.space_width

    def _draw_row(self, row, y):
        """Draw the direction label at the left and as many trains as fit, right-justified."""
        self.draw.text((0, y), row.label, font=self.font, fill=WHITE)
        label_width = self._text_width(row.label)

        if not row.trains:
            message = STATUS_TEXT.get(row.status, STATUS_TEXT[STATUS_NO_TRAINS])
            self.draw.text((label_width + 3 * self.space_width, y), message, font=self.font, fill=WHITE)
            return

        # Keep at least one space between the label and the first train
        available = self.width - label_width - self.space_width
        visible = []
        total = 0
        for train in row.trains:
            width = self._segment_width(train, first=not visible)
            if total + width > available:
                break
            visible.append(train)
            total += width

        x = self.width - total
        for i, train in enumerate(visible):
            if i:
                x += self.space_width
            color, dimmed = self._time_style(train.minutes)
            self._draw_bullet(x, y, train.route_id, dimmed=dimmed)
            if train.delayed:
                self._draw_warning(x + self.circle_offset + self.circle_size - 1, y)
                x += BADGE_EXTRA_WIDTH
            x += self.bullet_width
            time_str = f" {train.minutes}m"
            self.draw.text((x, y), time_str, font=self.font, fill=color)
            x += self._text_width(time_str)

    def render(self, north, south):
        """Draw both rows (board.Row objects) into the frame buffer."""
        self.draw.rectangle((0, 0, self.width, self.height), fill=BLACK)
        self._draw_row(north, 0)
        self._draw_row(south, self.line_height)
        return self.image

    def set_power(self, on):
        self.power = on
        logger.info(f"Display {'on' if on else 'off'}")

    def set_brightness(self, brightness):
        self.brightness = max(0, min(100, int(brightness)))
        if self.matrix is not None:
            self.matrix.brightness = self.brightness
        logger.info(f"Brightness set to {self.brightness}")

    def _push(self):
        if self.matrix is not None:
            self.offscreen_canvas.SetImage(self.image)
            self.offscreen_canvas = self.matrix.SwapOnVSync(self.offscreen_canvas)

    def update_display(self, north, south):
        """Render and push a frame to the matrix (or log it, in simulation mode)."""
        if self.power:
            self.render(north, south)
        else:
            self.draw.rectangle((0, 0, self.width, self.height), fill=BLACK)
        self._push()
        if self.matrix is not None:
            return

        def describe(row):
            if not row.trains:
                return STATUS_TEXT.get(row.status, row.status)
            return ", ".join(f"{t.route_id}={t.minutes}m{'!' if t.delayed else ''}" for t in row.trains)

        state = f"{north.label}: {describe(north)} | {south.label}: {describe(south)}"
        logger.info(f"[SIM] {state}" if self.power else f"[SIM] (off) {state}")
        if self.config.SIMULATE_IMAGE_PATH:
            self.image.resize((self.width * 8, self.height * 8), Image.NEAREST).save(self.config.SIMULATE_IMAGE_PATH)

    def cleanup(self):
        """Blank the display and release hardware resources."""
        self.draw.rectangle((0, 0, self.width, self.height), fill=BLACK)
        self._push()
        if self.matrix is not None:
            self.matrix.Clear()
        logger.info("Display cleaned up")
