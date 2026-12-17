"""
Home Assistant integration over MQTT.

The clock registers itself through MQTT discovery as a "Subway Clock" device with:
  - switch.subway_clock_display          turn the panel on/off (fetching continues while off)
  - number.subway_clock_brightness       0-100
  - sensor.subway_clock_{north,south}_next    minutes to the next train (+ the row as attributes)
  - sensor.subway_clock_{north,south}_status  ok / no_trains / no_service / no_data / offline
  - binary_sensor.subway_clock_delays          any route serving the station is delayed
  - binary_sensor.subway_clock_<route>_delays  one per route seen at the station

Topics (under MQTT_BASE_TOPIC, default "subwayclock"):
  availability                       online / offline (retained; offline is the last will)
  display/set, display/state         ON / OFF
  brightness/set, brightness/state   0-100
  north/state, south/state           JSON row
  delays/state                       JSON delays by route

Commands arrive on the MQTT network thread; they are queued and applied by the main loop.
"""
import json
import logging
import queue
import re
import threading

import paho.mqtt.client as mqtt

from board import STATUSES
from train_times import base_route

logger = logging.getLogger(__name__)

DEVICE = {
    "identifiers": ["subwayclock"],
    "name": "Subway Clock",
    "manufacturer": "nycsubwayclock",
    "model": "LED matrix arrival sign",
}
ROW_KEYS = {"N": "north", "S": "south"}


def row_payload(row):
    first = row.trains[0] if row.trains else None
    return {
        "label": row.label,
        "status": row.status,
        "next_minutes": first.minutes if first else None,
        "next_route": first.route_id if first else None,
        "trains": [{"route": t.route_id, "minutes": t.minutes, "delayed": t.delayed} for t in row.trains],
    }


def delays_payload(alerts, routes):
    """Delay state for every route seen at the station (express variants folded into their line)."""
    by_route = {}
    for route in sorted({base_route(r) for r in routes}):
        directions = alerts.delays.get(route, {})
        by_route[route] = {
            "delayed": bool(directions),
            "directions": sorted("both" if d is None else d for d in directions),
            "alerts": alerts.delay_headlines(route),
        }
    return {
        "delayed_routes": [r for r, info in by_route.items() if info["delayed"]],
        "routes": by_route,
    }


def _slug(route):
    return re.sub(r"[^a-z0-9]", "_", route.lower())


class HomeAssistantBridge:
    def __init__(self, config, labels):
        """labels: {"N": north label, "S": south label}, used to name the row sensors."""
        self.config = config
        self.labels = labels
        self.base = config.MQTT_BASE_TOPIC
        self.commands = queue.Queue()  # ("display", bool) / ("brightness", int)
        self.on_command = None  # optional callable, run on the network thread after queueing a command

        self._published = {}  # topic -> last payload, to skip unchanged updates
        self._routes = set()
        self._connected = False
        self._stopping = False
        self._connect_failed = False
        self._lock = threading.Lock()  # guards _published/_routes between the main and network threads

        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="subwayclock")
        if config.MQTT_USERNAME:
            self.client.username_pw_set(config.MQTT_USERNAME, config.MQTT_PASSWORD or None)
        self.client.will_set(self._topic("availability"), "offline", retain=True)
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_connect_fail = self._on_connect_fail
        self.client.on_message = self._on_message

    def _topic(self, suffix):
        return f"{self.base}/{suffix}"

    def start(self):
        logger.info(f"Connecting to MQTT broker {self.config.MQTT_HOST}:{self.config.MQTT_PORT}")
        self.client.connect_async(self.config.MQTT_HOST, self.config.MQTT_PORT)
        self.client.loop_start()

    def stop(self):
        self._stopping = True
        if self._connected:
            self.client.publish(self._topic("availability"), "offline", retain=True).wait_for_publish(2)
        self.client.disconnect()
        self.client.loop_stop()

    # --- MQTT callbacks (network thread) ---

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            logger.warning(f"MQTT connection refused: {reason_code}")
            return
        logger.info("Connected to MQTT broker")
        self._connect_failed = False
        with self._lock:
            self._connected = True
            for component, unique_id, payload in self._discovery_configs():
                self._publish_discovery(component, unique_id, payload)
            # Re-send current state after (re)connecting
            for topic, payload in self._published.items():
                client.publish(topic, payload, retain=True)
        client.publish(self._topic("availability"), "online", retain=True)
        client.subscribe([(self._topic("display/set"), 1), (self._topic("brightness/set"), 1)])

    def _on_connect_fail(self, client, userdata):
        if not self._connect_failed:
            logger.warning(f"Can't reach MQTT broker {self.config.MQTT_HOST}:{self.config.MQTT_PORT}; will keep retrying")
        self._connect_failed = True

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        if self._connected and not self._stopping:
            logger.warning(f"Disconnected from MQTT broker ({reason_code}); will keep retrying")
        self._connected = False

    def _on_message(self, client, userdata, message):
        payload = message.payload.decode(errors="replace").strip()
        if message.topic == self._topic("display/set"):
            if payload.upper() in ("ON", "OFF"):
                self.commands.put(("display", payload.upper() == "ON"))
        elif message.topic == self._topic("brightness/set"):
            try:
                self.commands.put(("brightness", int(float(payload))))
            except ValueError:
                logger.warning(f"Ignoring invalid brightness {payload!r}")
                return
        if self.on_command:
            self.on_command()

    # --- Discovery ---

    def _entity(self, component, unique_id, name, default_entity_id, **extra):
        payload = {
            "name": name,
            "unique_id": unique_id,
            "default_entity_id": f"{component}.{default_entity_id}",
            "device": DEVICE,
            "availability_topic": self._topic("availability"),
            **extra,
        }
        return component, unique_id, payload

    def _discovery_configs(self):
        yield self._entity(
            "switch", "subwayclock_display", "Display", "subway_clock_display",
            command_topic=self._topic("display/set"), state_topic=self._topic("display/state"),
            retain=True, icon="mdi:subway-variant",
        )
        yield self._entity(
            "number", "subwayclock_brightness", "Brightness", "subway_clock_brightness",
            command_topic=self._topic("brightness/set"), state_topic=self._topic("brightness/state"),
            retain=True, min=0, max=100, step=1, mode="slider", unit_of_measurement="%",
            icon="mdi:brightness-6",
        )
        for direction, key in ROW_KEYS.items():
            label = self.labels[direction]
            state_topic = self._topic(f"{key}/state")
            yield self._entity(
                "sensor", f"subwayclock_{key}_next", f"{label} next train", f"subway_clock_{key}_next",
                state_topic=state_topic, value_template="{{ value_json.next_minutes }}",
                json_attributes_topic=state_topic, device_class="duration", unit_of_measurement="min",
                icon="mdi:train",
            )
            yield self._entity(
                "sensor", f"subwayclock_{key}_status", f"{label} status", f"subway_clock_{key}_status",
                state_topic=state_topic, value_template="{{ value_json.status }}",
                device_class="enum", options=list(STATUSES), icon="mdi:list-status",
            )
        delays_topic = self._topic("delays/state")
        yield self._entity(
            "binary_sensor", "subwayclock_delays", "Delays", "subway_clock_delays",
            state_topic=delays_topic, value_template="{{ 'ON' if value_json.delayed_routes else 'OFF' }}",
            json_attributes_topic=delays_topic, device_class="problem",
        )
        for route in sorted(self._routes):
            yield self._route_entity(route)

    def _route_entity(self, route):
        slug = _slug(route)
        return self._entity(
            "binary_sensor", f"subwayclock_{slug}_delays", f"{route} delays", f"subway_clock_{slug}_delays",
            state_topic=self._topic("delays/state"),
            value_template=f"{{{{ 'ON' if '{route}' in value_json.delayed_routes else 'OFF' }}}}",
            json_attributes_topic=self._topic("delays/state"),
            json_attributes_template=(
                f"{{{{ {{'alerts': value_json.routes['{route}'].alerts if '{route}' in value_json.routes "
                f"else []}} | tojson }}}}"
            ),
            device_class="problem",
        )

    def _publish_discovery(self, component, unique_id, payload):
        topic = f"{self.config.MQTT_DISCOVERY_PREFIX}/{component}/{unique_id}/config"
        self.client.publish(topic, json.dumps(payload), retain=True)

    # --- State (main thread) ---

    def _publish(self, topic, payload):
        if self._published.get(topic) == payload:
            return
        self._published[topic] = payload
        if self._connected:
            self.client.publish(topic, payload, retain=True)

    def publish_state(self, rows, alerts, routes_seen, display_on, brightness):
        """Publish the sign's current state; unchanged values are not re-sent."""
        with self._lock:
            new_routes = {base_route(r) for r in routes_seen} - self._routes
            if new_routes:
                self._routes |= new_routes
                if self._connected:
                    for route in sorted(new_routes):
                        self._publish_discovery(*self._route_entity(route))
            for row in rows:
                self._publish(self._topic(f"{ROW_KEYS[row.direction]}/state"), json.dumps(row_payload(row)))
            self._publish(self._topic("delays/state"), json.dumps(delays_payload(alerts, self._routes)))
            self._publish(self._topic("display/state"), "ON" if display_on else "OFF")
            self._publish(self._topic("brightness/state"), str(brightness))
