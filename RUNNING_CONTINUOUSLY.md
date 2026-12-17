# Running the NYC Subway Clock Continuously

This covers running the subway clock 24/7 on a Raspberry Pi.

## Built-in Resilience

- **Network and MTA outages**: Each of the 8 MTA feeds is fetched with a timeout (`HTTP_TIMEOUT_SECONDS`) and cached separately. If a feed fails, its last good data keeps being shown for up to `STALE_CACHE_MAX_SECONDS` (5 minutes by default), with countdowns still ticking down; it's retried on the next refresh. After that the affected trains disappear and, if nothing is left, the display shows "No trains". One warning is logged per outage and an info message when the feed recovers.
- **Unexpected errors**: The main loop logs the error and carries on with the next refresh.
- **Log rotation**: Log files rotate at 10MB, keeping 5 old files (`LOG_MAX_BYTES`, `LOG_BACKUP_COUNT`).
- **Graceful shutdown**: SIGTERM (from systemd) and Ctrl+C blank the display and exit within a second.

## Auto-Start on Boot (systemd)

The repository includes `nycsubwayclock.service`. It assumes the project lives at `/root/nycsubwayclock` with a virtualenv in `venv/`; edit `WorkingDirectory` and `ExecStart` if yours differs.

```bash
sudo cp nycsubwayclock.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now nycsubwayclock.service
```

The service waits for the network, restarts the clock 10 seconds after any exit, and allows 10 seconds for a clean shutdown.

### Service Management

```bash
sudo systemctl status nycsubwayclock     # Is it running?
sudo systemctl restart nycsubwayclock    # Restart (e.g. after changing .env or pulling updates)
sudo systemctl stop nycsubwayclock       # Stop
sudo systemctl disable nycsubwayclock    # Don't start on boot
sudo journalctl -u nycsubwayclock -f     # Follow logs
```

## Things to Watch For

### Network Connectivity
The clock needs internet access to fetch train data. Ethernet is more reliable than WiFi if it's an option.

### Power Supply
LED matrices draw significant power. An insufficient supply causes flickering, Pi crashes and reboots, and SD card corruption. Use a proper 5V supply rated for your panels (typically 4A or more for two panels). `vcgencmd get_throttled` returning anything other than `0x0` means the Pi has seen undervoltage.

### SD Card Health
Continuous log writes wear SD cards. Use a good card (A1/A2 rated), and consider `LOG_LEVEL=WARNING` — under systemd the same output also goes to the journal.

### MTA Feed Changes
If the display consistently shows "No trains" for a station you know has service, check the logs for feed errors and update dependencies:

```bash
venv/bin/pip install --upgrade -r requirements.txt
sudo systemctl restart nycsubwayclock
```

### Temperature
```bash
vcgencmd measure_temp
```
Keep it under 80°C. Add heatsinks or a fan if needed.

## Troubleshooting

### The clock stops after a while
- Check the logs: `sudo journalctl -u nycsubwayclock -n 100`
- Check for undervoltage: `vcgencmd get_throttled`
- Check for SD card errors: `dmesg | grep mmc`

### Display freezes but the service is running
- Usually a power or panel connection issue
- Restart: `sudo systemctl restart nycsubwayclock`

### High CPU usage
- Make sure only one instance is running: `pgrep -af main.py`
- Lower `MATRIX_PWM_BITS`, or cap the refresh rate with `MATRIX_LIMIT_REFRESH_HZ`
