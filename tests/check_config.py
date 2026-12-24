#!/usr/bin/env python3
"""Checks config.json and explains in plain words what's wrong with it."""

import json
import sys
from pathlib import Path

CONFIG_PATH = Path(__file__).parent.parent / "config.json"

NUMBERS = ["minutes_before_sunrise", "minutes_after_sunrise",
           "fog.visibility_m", "fog.spread_c", "fog.wind_kmh", "fog.low_cloud_percent",
           "mist.visibility_m", "mist.spread_c", "mist.wind_kmh",
           "sky.sun_max_percent", "sky.grey_min_percent", "rime_max_temp_c",
           "observation.lat", "observation.lon"]
TEXTS = ["timezone", "observation.name", "history_url"]
GERMANY = {"lat": (47, 55.5), "lon": (5.5, 15.5)}


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_text(value):
    return isinstance(value, str) and value.strip() != ""


def lookup(config, path):
    for key in path.split("."):
        config = config.get(key) if isinstance(config, dict) else None
    return config


def find_problems(text):
    """Returns a list of (line number or None, message)."""
    try:
        config = json.loads(text)
    except json.JSONDecodeError as e:
        return [(e.lineno, f"config.json can't be read. The mistake is in line {e.lineno} or just above it, "
                           "usually a missing or extra comma, quote or bracket.")]

    problems = []
    for path in NUMBERS:
        if not is_number(lookup(config, path)):
            problems.append((None, f'"{path}" is missing or not a number.'))
    for path in TEXTS:
        if not is_text(lookup(config, path)):
            problems.append((None, f'"{path}" is missing or empty.'))

    spots = lookup(config, "spots")
    if not isinstance(spots, list) or not spots:
        return problems + [(None, "The list of spots is missing or empty.")]
    seen = set()
    for number, spot in enumerate(spots, 1):
        name = lookup(spot, "name")
        label = f'Spot {number} ("{name}")' if is_text(name) else f"Spot {number}"
        if not is_text(name):
            problems.append((None, f"{label} has no name."))
        elif name in seen:
            problems.append((None, f"{label} is in the list twice."))
        seen.add(name)
        for key, (low, high) in GERMANY.items():
            value = lookup(spot, key)
            if not is_number(value):
                problems.append((None, f'{label}: "{key}" is missing or not a number. It should look like 50.918, without quotes.'))
            elif not low <= value <= high:
                problems.append((None, f'{label}: "{key}" is {value}, which is outside Germany. Are lat and lon swapped?'))
    return problems


if __name__ == "__main__":
    found = find_problems(CONFIG_PATH.read_text(encoding="utf-8"))
    for line, message in found:
        # This format makes GitHub show the message on the run's page and next to the file
        print(f"::error file=config.json{f',line={line}' if line else ''}::{message}")
    if found:
        sys.exit(1)
    print("config.json is fine.")
