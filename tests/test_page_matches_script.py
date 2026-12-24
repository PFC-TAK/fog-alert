"""The fog logic exists twice, in fog_check.py and in index.html. Both must always say the same."""

import contextlib
import io
import json
import os
import random
import subprocess
import unittest
import urllib.error
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from helpers import CLEAR, NO_DATA, OfflineTest, fixed_clock, fog_check, forecast

SPOTS = [("A", 50.92, 6.98), ("B", 50.94, 6.98), ("C", 50.94, 6.98), ("D", 51.02, 6.92), ("E", 51.06, 6.86), ("F", 50.86, 7.14)]
AIRPORT = (fog_check.OBS["name"], fog_check.OBS["lat"], fog_check.OBS["lon"])
CASES = 500
MORNINGS = [("2026-12-24", "08:32"), ("2027-03-27", "07:15"), ("2027-06-20", "05:18"), ("2027-10-30", "07:20")]


def random_hour(rng):
    """Values right at the thresholds and just beside them, and sometimes missing."""
    c = fog_check
    spread = rng.choice([0, c.FOG_SPREAD_C, c.FOG_SPREAD_C + 0.1, c.MIST_SPREAD_C, c.MIST_SPREAD_C + 0.1, 4, 4])
    temp = rng.choice([None, c.RIME_MAX_TEMP_C, c.RIME_MAX_TEMP_C + 0.1, 6, 6])
    cloud = [None, 0, c.SUN_MAX_PERCENT, c.SUN_MAX_PERCENT + 1, c.GREY_MIN_PERCENT - 1, c.GREY_MIN_PERCENT, 100]
    return {
        "weather_code": rng.choice([None] + [3] * 30 + [45, 48]),
        "temperature_2m": temp,
        "dew_point_2m": None if temp is None else round(temp - spread, 1),
        "wind_speed_10m": rng.choice([None, c.FOG_WIND_KMH, c.FOG_WIND_KMH + 0.1, c.MIST_WIND_KMH, c.MIST_WIND_KMH + 0.1, 20, 20, 20]),
        "cloud_cover_low": rng.choice([None, 0, c.FOG_LOW_CLOUD_PERCENT - 1, c.FOG_LOW_CLOUD_PERCENT, 100]),
        "cloud_cover_mid": rng.choice(cloud), "cloud_cover_high": rng.choice(cloud),
        "visibility": rng.choice([None] * 5 + [20000] * 20 + [c.FOG_VISIBILITY_M - 1, c.FOG_VISIBILITY_M,
                                                             c.MIST_VISIBILITY_M - 1, c.MIST_VISIBILITY_M]),
    }


def random_forecast(rng, lat, lon, day, sunrise):
    # Sometimes one kind of data is missing completely, like visibility since DWD dropped it
    missing = dict.fromkeys(rng.choice([[], [], ["visibility"], ["cloud_cover_mid", "cloud_cover_high"]]))
    return forecast(lat, lon, lambda hour: {**random_hour(rng), **missing}, day, sunrise)


def random_case(rng):
    day, sunrise = rng.choice(MORNINGS)
    by_grid = {(lat, lon): random_forecast(rng, lat, lon, day, sunrise) for _, lat, lon in SPOTS}
    return {"spots": [{"name": n, "lat": lat, "lon": lon} for n, lat, lon in SPOTS],
            "forecasts": [by_grid[lat, lon] for _, lat, lon in SPOTS], "now": f"{day}T20:00"}


def history_after(run):
    """The history rows after an evening run at `run`."""
    if not run:
        return []
    row = fog_check.analyze(["Airport"], forecast(50.86, 7.14, CLEAR, run[:10]), datetime.fromisoformat(run))
    return [{"date": "2026-11-05"}, {"date": row["sunrise"].date().isoformat()}]


class PageMatchesScript(OfflineTest):
    @classmethod
    def setUpClass(cls):
        rng = random.Random(2026)
        cls.cases = [random_case(rng) for _ in range(CASES)]
        # Then mornings where all but one value is missing: which ones count as "no data"?
        cls.almost_empty = [{**cls.cases[0], "now": "2026-12-24T20:00", "forecasts": [forecast(50.9, 7, hour)] * len(SPOTS)}
                            for hour in [NO_DATA] + [{**NO_DATA, name: CLEAR[name]} for name in CLEAR]]
        cls.last_checks = [
            # evening run, page opened, what the page should say
            ("2026-12-24T20:00", "2026-12-25T05:00", {"evening": "2026-12-24", "missed": False}),
            ("2026-12-24T20:00", "2026-12-25T23:59", {"evening": "2026-12-24", "missed": False}),
            ("2026-12-24T20:00", "2026-12-26T00:00", {"evening": "2026-12-24", "missed": True}),
            ("2026-12-25T00:30", "2026-12-25T05:00", {"evening": "2026-12-24", "missed": False}),  # late, after midnight
            ("2026-12-31T20:00", "2027-01-01T05:00", {"evening": "2026-12-31", "missed": False}),
            (None, "2026-12-25T05:00", None),  # empty history: can't tell, so no false alarm
        ]
        # Sunrise 8:32: just before and after it, and just before and after the end of the checked window
        sunrise = datetime(2026, 12, 25, 8, 32)
        window_end = sunrise + timedelta(minutes=fog_check.MINUTES_AFTER_SUNRISE)
        minute = timedelta(minutes=1)
        cls.page_opened = [sunrise - minute, sunrise + minute, window_end, window_end + minute]
        points = [{"name": n, "lat": lat, "lon": lon} for n, lat, lon in SPOTS]
        result = subprocess.run(["node", str(Path(__file__).parent / "page_logic.js")], capture_output=True, text=True, timeout=60,
                                input=json.dumps({"config": fog_check.CONFIG, "cases": cls.cases + cls.almost_empty, "request_spots": points,
                                                  "last_checks": [{"rows": history_after(run), "now": now} for run, now, _ in cls.last_checks],
                                                  "mornings": [{"daily": forecast(51, 7, CLEAR, "2026-12-25")["daily"],
                                                                "now": t.isoformat(timespec="minutes")} for t in cls.page_opened]}))
        if result.returncode:
            raise RuntimeError("The script in index.html didn't run:\n" + result.stderr)
        cls.page = json.loads(result.stdout)

    def script_says(self, case):
        """The lines of the notification, and how many spots have fog and mist."""
        history, sent = [], []
        self.patch(fog_check, "datetime", fixed_clock(case["now"]))
        self.patch(fog_check, "SPOTS", SPOTS)
        self.patch(fog_check, "fetch_forecasts", lambda points: case["forecasts"] + case["forecasts"][:1])
        self.patch(fog_check, "send", lambda topic, title, message: sent.append(message))
        self.patch(fog_check, "update_history", lambda path, now, row: history.append(row))
        with mock.patch.dict(os.environ, {"NTFY_TOPIC": "test", "ALWAYS_NOTIFY": "true"}), contextlib.redirect_stdout(io.StringIO()):
            fog_check.main()
        return sent[0].split("\n"), int(history[0]["spots_fog"]), int(history[0]["spots_mist"])

    def page_says(self, result):
        """The same, from what the page worked out."""
        lines = [fog_check.describe({**row, "hits": [{"time": datetime.fromisoformat(t)} for t in row["hits"]]})
                 for row in result["rows"]]
        sunrise = datetime.fromisoformat(result["sunrise"])
        return lines + [f"Sunrise {fog_check.hm(sunrise)}"], result["fog"], result["mist"]

    def test_same_result_on_every_morning(self):
        for number, (case, result) in enumerate(zip(self.cases, self.page["cases"])):
            self.assertFalse(result["empty"])
            self.assertEqual(self.script_says(case), self.page_says(result), f"Script and page disagree on random morning {number}")

    def test_the_random_mornings_cover_everything(self):
        rows = [row for result in self.page["cases"][:CASES] for row in result["rows"]]
        self.assertEqual({row["label"] for row in rows}, {"Fog", "Mist", None})
        self.assertEqual({row["sky"] for row in rows}, {"sun", "some sun", "grey", None})
        self.assertEqual({row["rime"] for row in rows}, {True, False})

    def test_same_idea_of_an_empty_forecast(self):
        def script_calls_it_empty(case):
            return fog_check.no_data([fog_check.analyze(["A"], f, datetime.fromisoformat(case["now"])) for f in case["forecasts"]])
        page = [result["empty"] for result in self.page["cases"][CASES:]]
        self.assertEqual([script_calls_it_empty(case) for case in self.almost_empty], page)
        self.assertEqual(set(page), {True, False})

    def test_page_keeps_this_morning_until_its_window_is_over(self):
        today, tomorrow = ["2026-12-25", "2026-12-26"], ["2026-12-26", "2026-12-27"]
        self.assertEqual(self.page["mornings"], [today, today, today, tomorrow])

    def test_page_notices_a_missing_evening_run(self):
        self.assertEqual(self.page["lastChecks"], [expected for _, _, expected in self.last_checks])

    def test_same_forecast_request_and_same_retry_without_visibility(self):
        answer = mock.MagicMock()
        answer.__enter__.return_value = io.StringIO("[]")
        refused = urllib.error.HTTPError("url", 400, "Bad Request", None, None)
        urlopen = self.patch(fog_check.urllib.request, "urlopen", mock.Mock(side_effect=[refused, answer]))
        fog_check.fetch_forecasts(SPOTS)

        def parameters(url):
            return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        script = [parameters(call.args[0]) for call in urlopen.call_args_list]
        self.assertEqual(script, [parameters(url) for url in self.page["requests"]])
        self.assertIn("visibility", script[0]["hourly"][0])
        self.assertNotIn("visibility", script[1]["hourly"][0])


if __name__ == "__main__":
    unittest.main()
