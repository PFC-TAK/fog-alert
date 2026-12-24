"""Made-up weather for the tests."""

import sys
import unittest
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
import fog_check  # noqa: E402

# One hour of weather. Extreme enough that small threshold changes in config.json don't matter.
CLEAR = {"weather_code": 1, "temperature_2m": 8.0, "dew_point_2m": 1.0, "wind_speed_10m": 20.0,
         "cloud_cover_low": 0, "cloud_cover_mid": 0, "cloud_cover_high": 0, "visibility": 40000.0}
FOG = {**CLEAR, "weather_code": 45, "dew_point_2m": 8.0, "wind_speed_10m": 1.0, "cloud_cover_low": 100, "visibility": 100.0}
RIME = {**FOG, "temperature_2m": -3.0, "dew_point_2m": -3.0}
MIST = {**CLEAR, "visibility": fog_check.MIST_VISIBILITY_M - 1}
NO_DATA = dict.fromkeys(CLEAR)


def forecast(lat, lon, hour, first_day="2026-12-24", sunrise="08:32"):
    """Three days in Open-Meteo's format. `hour` is one hour of weather, or a function hour_of_day -> weather."""
    start = datetime.fromisoformat(first_day)
    days = [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(3)]
    times = [start + timedelta(hours=i) for i in range(72)]
    weather = [hour(t.hour) if callable(hour) else hour for t in times]
    return {
        "latitude": lat, "longitude": lon,
        "daily": {"time": days, "sunrise": [f"{d}T{sunrise}" for d in days]},
        "hourly": {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in times],
                   **{name: [w[name] for w in weather] for name in CLEAR}},
    }


def fixed_clock(now):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(now).replace(tzinfo=tz)
    return Clock


class OfflineTest(unittest.TestCase):
    """Base class: any test that tries to reach the internet fails, and waiting takes no time."""

    def setUp(self):
        self.patch(urllib.request, "urlopen", mock.Mock(side_effect=AssertionError("Tests must not use the internet")))
        self.sleep = self.patch(fog_check.time, "sleep", mock.Mock())

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        self.addCleanup(patcher.stop)
        return patcher.start()
