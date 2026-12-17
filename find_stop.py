"""
Look up station stop IDs by name.

Usage: python find_stop.py clinton
"""
import csv
import sys
from pathlib import Path

import nyct_gtfs

STOPS_FILE = Path(nyct_gtfs.__file__).parent / "gtfs_static" / "stops.txt"


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__.strip())
    query = " ".join(sys.argv[1:]).lower()
    with open(STOPS_FILE, newline="") as f:
        # Match parent stations (location_type 1); their platforms are <id>N and <id>S
        matches = [
            row for row in csv.DictReader(f)
            if row["location_type"] == "1" and query in row["stop_name"].lower()
        ]
    if not matches:
        sys.exit(f"No stations matching '{query}'")
    for row in matches:
        stop_id = row["stop_id"]
        print(f"{row['stop_name']:<40} STOP_IDS={stop_id}N,{stop_id}S")


if __name__ == "__main__":
    main()
