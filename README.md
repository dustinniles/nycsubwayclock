# NYC Subway Clock

Display real-time NYC subway arrival times on an LED matrix using a Raspberry Pi. Works with **all NYC subway lines** - just configure your station and go!

![NYC Subway Clock](https://img.shields.io/badge/platform-Raspberry%20Pi-red.svg)
![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)

## Features

- Real-time subway arrival data from all MTA GTFS-RT feeds
- **Station-based configuration** — show every train stopping at your station, including rerouted trains (e.g., F trains running on C line tracks during service changes)
- Supports **all NYC subway routes** with the MTA's official route colors, including express diamonds (6, 7, F express) and shuttles
- Direction-based display showing both directions simultaneously
- **Delay badges**: a ⚠️ next to any train whose line has an active MTA delay alert (per direction when the MTA says which)
- **Clear empty states**: "No trains" (all is well, there just aren't any), "No svc" (a suspension covers your station), "No data" (the MTA feed for your line is failing), or "Offline" (every feed is failing, so it's probably your network)
- **Walk time**: set how long it takes to reach the platform, and countdowns turn green when it's time to leave, red when you'll have to run, and dim when you can't make it
- **Home Assistant** integration over MQTT: arrivals, statuses, and per-line delay sensors, plus display on/off and brightness controls
- Countdowns are computed every refresh from predicted arrival times, so they stay accurate between feed updates
- Lightweight enough for a Raspberry Pi: feeds are fetched concurrently with timeouts and cached
- Easy configuration via `.env` file — no code editing required
- Per-feed stale cache keeps the display running through brief network or MTA outages
- Graceful shutdown on SIGTERM (systemd-friendly) with display cleanup
- Logging with rotation for 24/7 operation
- Simulation mode (with optional PNG preview) for development without LED hardware

## Supported Routes

All NYC subway lines are supported, using the colors from the MTA's GTFS `routes.txt`:

| Color | Routes |
|-------|--------|
| Blue | A, C, E |
| Orange | B, D, F, M |
| Red | 1, 2, 3 |
| Green | 4, 5, 6 |
| Purple | 7 |
| Yellow (black letter) | N, Q, R, W |
| Lime | G |
| Brown | J, Z |
| Gray | L, S (all shuttles) |
| Dark blue | SIR |

Express services (6, 7, F express) are drawn as diamonds, as on MTA signage.

## Display Format

The display shows upcoming trains separated by direction:
- **Line 1**: Northbound trains (e.g., "Ma" + colored C bullet + "3m")
- **Line 2**: Southbound trains (e.g., "Bk" + colored F bullet + "2m")

Each route bullet is drawn as a filled circle in the route's official MTA color with its letter inside. When trains from multiple lines are running (e.g., C and F during a service change), each shows its own colored bullet automatically. As many trains as fit beside the direction label are shown, up to `MAX_TRAINS_PER_DIRECTION`.

Direction labels are customizable using 2-letter borough codes (Ma=Manhattan, Bk=Brooklyn, Qn=Queens, Bx=Bronx). Use lowercase for the second letter. You can also use Nb=Northbound/Sb=Southbound or Up=Uptown/Dt=Downtown if you want.

## Hardware Requirements

- Raspberry Pi (tested on Pi 4B)
- RGB LED Matrix (this project uses 2 chained 32x64 matrices = 128x32 display)
- Adafruit RGB Matrix HAT or Bonnet
- 5V Power Supply for the LED matrices

## Project Structure

```
nycsubwayclock/
├── main.py                 # Main application entry point
├── config.py               # Configuration management with validation
├── .env.example            # Configuration template (copy to .env)
├── board.py                # What each row shows (trains, delays, status), shared by display and HA
├── home_assistant.py       # MQTT bridge to Home Assistant (discovery, sensors, controls)
├── find_stop.py            # Look up stop IDs by station name
├── nycsubwayclock.service  # systemd unit for running 24/7
├── train_times/            # Subway data fetching module
│   ├── fetch.py            # Concurrent GTFS-RT feed fetching with per-feed caching
│   └── alerts.py           # MTA service alerts (delays, suspensions)
├── display/                # LED matrix display module
│   └── update.py           # Display rendering (DisplayManager class)
├── tests/                  # Unit tests (python -m unittest discover -s tests -t .)
├── MTA.ttf                 # Custom MTA font
└── rpi-rgb-led-matrix/     # RGB LED matrix library (submodule)
```

## Quick Start

### 1. Clone the Repository

```bash
git clone --recursive https://github.com/dustinniles/nycsubwayclock.git
cd nycsubwayclock
```

**Note**: The `--recursive` flag pulls the rpi-rgb-led-matrix submodule, which provides the LED driver.

### 2. Install Dependencies

```bash
# Install Python dependencies
pip install -r requirements.txt

# Install RGB matrix library (follow their instructions)
cd rpi-rgb-led-matrix
make build-python PYTHON=$(which python3)
sudo make install-python PYTHON=$(which python3)
cd ..
```

### 3. Configure Your Display

Copy the example configuration and customize it:

```bash
cp .env.example .env
```

Edit `.env` to set your station. You only need to change the stop IDs and direction labels:

```bash
# Your station's stop IDs (look them up with: python find_stop.py <station name>)
STOP_IDS=A44N,A44S

# Direction labels for your station
DIRECTION_NORTH_LABEL=Ma
DIRECTION_SOUTH_LABEL=Bk
```

That's it — no route configuration needed. The clock queries all MTA feeds and shows every train stopping at your station automatically.

### Finding Your Stop IDs

Search by station name:

```bash
python find_stop.py clinton
```
```
Clinton-Washington Avs                   STOP_IDS=A44N,A44S
Clinton-Washington Avs                   STOP_IDS=G35N,G35S
```

Each platform has an ID ending in `N` (northbound) or `S` (southbound). Large complexes have a separate ID per line group, so list all of them to see every train. Some examples:

- `A44N,A44S` = Clinton-Washington Avs (A/C)
- `A42N,A42S` = Hoyt-Schermerhorn Sts (A/C/G)
- `127N,127S` = Times Sq-42 St (1/2/3)
- `635N,635S,R20N,R20S` = 14 St-Union Sq (4/5/6 and N/Q/R/W)
- `R30N,R30S` = DeKalb Av (B/D/N/Q/R)

### 4. Run the Application

```bash
python main.py
```

Logs will be written to `logs/subway_clock.log`.

**For 24/7 operation:** See [RUNNING_CONTINUOUSLY.md](RUNNING_CONTINUOUSLY.md) for setting up auto-start on boot, monitoring, and maintenance recommendations.

### Development Without Hardware

You can develop and test without an LED matrix by enabling simulation mode:

```bash
SIMULATE_DISPLAY=true
```

This logs the display output instead of rendering to hardware. Add `SIMULATE_IMAGE_PATH=/tmp/frame.png` to also write each frame as an upscaled PNG.

## How It Works

The clock queries all 8 MTA GTFS-RT feeds and filters results to trains stopping at your configured stop IDs. This means:

- **Normal days**: Only trains that regularly serve your station appear
- **Service changes**: Rerouted trains automatically appear with the correct colored bullet (e.g., F trains running on C line tracks show an orange F bullet)
- **No manual reconfiguration**: You never need to update the clock when service changes occur

The feeds are fetched concurrently and cached for `CACHE_TTL_SECONDS` (15 by default). Each feed is cached separately: if one fails, its last good data keeps being shown (for up to `STALE_CACHE_MAX_SECONDS`) while the others stay current. Arrival times are stored as timestamps, so countdowns tick down correctly between fetches.

## Configuration Options

All configuration is done through the `.env` file. See `.env.example` for full documentation.

| Setting | Description | Default |
|---------|-------------|---------|
| `STOP_IDS` | Comma-separated platform stop IDs (each ending in N or S) | A44N,A44S |
| `MAX_TRAINS_PER_DIRECTION` | Maximum trains to show per direction (fewer if they don't fit) | 3 |
| `MAX_MINUTES_AWAY` | Maximum minutes out to show (1-120) | 30 |
| `WALK_MINUTES` | Minutes to walk to the platform; colors countdowns by whether you can make it (0 = off) | 0 |
| `DIRECTION_NORTH_LABEL` | Label for northbound direction (2 letters) | Ma |
| `DIRECTION_SOUTH_LABEL` | Label for southbound direction (2 letters) | Bk |
| `DISPLAY_REFRESH_CYCLE` | Seconds between display refreshes | 5 |
| `CACHE_TTL_SECONDS` | How long to cache MTA feed data | 15 |
| `STALE_CACHE_MAX_SECONDS` | Max age of a feed's last good data to keep showing during outages | 300 |
| `HTTP_TIMEOUT_SECONDS` | Timeout for each MTA feed request | 10 |
| `ALERTS_REFRESH_SECONDS` | How often to check MTA service alerts | 60 |
| `MQTT_HOST` / `MQTT_PORT` | MQTT broker for Home Assistant (empty = disabled) | (unset) / 1883 |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | MQTT credentials | (unset) |
| `MATRIX_ROWS` | LED matrix rows | 32 |
| `MATRIX_COLS` | LED matrix columns | 64 |
| `MATRIX_CHAIN_LENGTH` | Number of chained panels | 2 |
| `MATRIX_GPIO_SLOWDOWN` | GPIO slowdown (4 for Pi 4, 3 for Pi 3) | 4 |
| `MATRIX_BRIGHTNESS` | Display brightness (0-100) | 70 |
| `MATRIX_PWM_BITS` / `MATRIX_PWM_LSB_NANOSECONDS` | PWM tuning (flicker vs. CPU) | 7 / 130 |
| `MATRIX_LIMIT_REFRESH_HZ` | Cap the panel refresh rate (0 = no cap) | 0 |
| `MATRIX_DROP_PRIVILEGES` | Let the LED driver switch from root to `daemon` after startup (breaks log rotation under `/root`) | false |
| `SIMULATE_DISPLAY` | Run without hardware (true/false) | false |
| `SIMULATE_IMAGE_PATH` | In simulation, also save each frame as a PNG here | (unset) |
| `FONT_PATH` | Path to font file (relative paths are from the project directory) | MTA.ttf |
| `FONT_SIZE` | Font size in pixels | 16 |
| `LOG_LEVEL` | Logging level (DEBUG, INFO, WARNING, ERROR) | INFO |

## Home Assistant

Set `MQTT_HOST` (and credentials) in `.env` to connect to your MQTT broker, such as Home Assistant's Mosquitto add-on. The clock registers a **Subway Clock** device through MQTT discovery:

| Entity | What it is |
|--------|-----------|
| `switch.subway_clock_display` | Turn the panel off and on. The clock keeps fetching while off, so the sensors stay current. The last command is remembered across restarts. |
| `number.subway_clock_brightness` | Panel brightness, 0-100 |
| `sensor.subway_clock_north_next` / `_south_next` | Minutes to the next train; the attributes list every train shown, with routes and delay flags |
| `sensor.subway_clock_north_status` / `_south_status` | `ok`, `no_trains`, `no_service`, `no_data`, or `offline` (same as the sign) |
| `binary_sensor.subway_clock_delays` | On when any line serving your station has a delay alert; the attributes include the alert text |
| `binary_sensor.subway_clock_<route>_delays` | One per line seen at your station (e.g. `binary_sensor.subway_clock_c_delays`) |

All entities go unavailable if the clock stops. Presence-based rules (e.g. turning the panel off when nobody's home) belong in Home Assistant automations that toggle the display switch.

## Customization Examples

### Different Stations

```bash
# Times Square (1/2/3)
STOP_IDS=127N,127S
DIRECTION_NORTH_LABEL=Up
DIRECTION_SOUTH_LABEL=Dt

# Union Square (4/5/6 and N/Q/R/W)
STOP_IDS=635N,635S,R20N,R20S
DIRECTION_NORTH_LABEL=Up
DIRECTION_SOUTH_LABEL=Dt

# Nassau Av (G train)
STOP_IDS=G28N,G28S
DIRECTION_NORTH_LABEL=Qn
DIRECTION_SOUTH_LABEL=Bk
```

### Single Matrix Panel

If you're using just one 64x32 matrix:

```bash
MATRIX_CHAIN_LENGTH=1
```

### Different Raspberry Pi Model

```bash
# Pi 3 or older
MATRIX_GPIO_SLOWDOWN=3

# Pi 4
MATRIX_GPIO_SLOWDOWN=4
```

## Troubleshooting

### "No trains"
- Verify your stop IDs with `python find_stop.py <station name>`
- Check logs at `logs/subway_clock.log` for feed errors
- Configuration is validated at startup — check for error messages

### Display flickering
- Try adjusting `MATRIX_GPIO_SLOWDOWN` (increase the value)
- Increase `MATRIX_PWM_LSB_NANOSECONDS` (e.g., 130)
- Ensure adequate power supply to LED matrices

### Import errors
- Make sure you cloned with `--recursive` flag
- Reinstall dependencies: `pip install -r requirements.txt`
- Rebuild the rgbmatrix library: `make build-python PYTHON=$(which python3) && sudo make install-python PYTHON=$(which python3)` in the `rpi-rgb-led-matrix/` directory

### Permission errors on Raspberry Pi
- Run with sudo if needed: `sudo python main.py`
- Check file permissions

### Developing without hardware
- Set `SIMULATE_DISPLAY=true` in `.env` to log display output instead

## Credits & Acknowledgments

This project builds on the excellent work of others:

- **[nyct-gtfs](https://github.com/Andrew-Dickinson/nyct-gtfs)** by Andrew Dickinson - NYC Transit GTFS feed library
- **[rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix)** by Henner Zeller - RGB LED matrix driver
- **[MTA Countdown Clock Font](https://trmm.net/MTA_Countdown_Clock/)** by Trammell Hudson - Custom MTA font

Originally built with GitHub Copilot as a Christmas gift for my girlfriend. Refactored with Claude to make it more maintainable and accessible for others.

## Contributing

Feel free to open issues or submit pull requests! This project started as a learning experience, and improvements are always welcome.

## License

See [LICENSE](LICENSE) file for details.

---

**Built for New Yorkers, by a New Yorker.** Every apartment should have one of these!
