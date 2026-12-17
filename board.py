"""
What the sign shows: one Row per direction. Both the LED display and Home Assistant
are fed from these rows, so they always agree.
"""
from dataclasses import dataclass

from train_times import HEALTH_NO_DATA, HEALTH_OFFLINE

STATUS_OK = "ok"                  # trains are shown
STATUS_NO_TRAINS = "no_trains"    # data is fine; there just aren't any trains
STATUS_NO_SERVICE = "no_service"  # no trains, and a suspension/no-service alert covers the station
STATUS_NO_DATA = "no_data"        # the MTA feed for this station is failing (others work)
STATUS_OFFLINE = "offline"        # every feed is failing: likely our own network
STATUSES = (STATUS_OK, STATUS_NO_TRAINS, STATUS_NO_SERVICE, STATUS_NO_DATA, STATUS_OFFLINE)

DIRECTIONS = ("N", "S")


@dataclass(frozen=True)
class TrainView:
    route_id: str
    minutes: int
    delayed: bool = False


@dataclass(frozen=True)
class Row:
    direction: str  # "N" or "S"
    label: str
    status: str
    trains: tuple = ()


def build_row(direction, label, arrivals, now, limit, alerts, health):
    """Build one direction's row from sorted arrivals, the current alerts, and feed health."""
    trains = tuple(
        TrainView(a.route_id, a.minutes_away(now), alerts.is_delayed(a.route_id, direction))
        for a in arrivals
        if a.direction == direction
    )[:limit]

    if trains:
        status = STATUS_OK
    elif health == HEALTH_OFFLINE:
        status = STATUS_OFFLINE
    elif health == HEALTH_NO_DATA:
        status = STATUS_NO_DATA
    elif alerts.is_suspended(direction):
        status = STATUS_NO_SERVICE
    else:
        status = STATUS_NO_TRAINS
    return Row(direction, label, status, trains)
