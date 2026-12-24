import contextlib
import csv
import io
import os
import tempfile
import unittest
import urllib.error
from datetime import datetime
from pathlib import Path
from unittest import mock

from helpers import CLEAR, FOG, MIST, NO_DATA, RIME, OfflineTest, fixed_clock, fog_check, forecast

EVENING = "2026-12-24T20:00"  # the next sunrise in the made-up forecast is 25 December, 8:32


class EveningRun(OfflineTest):
    """Runs the whole script. The titles and messages are tuned for the watch: only change them on purpose."""

    def run_script(self, weather, testing=False, observations=None):
        """`weather` is {spot name: one hour of weather}. Returns the notifications sent, as (title, message)."""
        self.sent = []
        places = {name: (51 + i / 10, 7.0) for i, name in enumerate(weather)}
        forecasts = [forecast(*places[name], hour) for name, hour in weather.items()] + [forecast(50.86, 7.14, CLEAR)]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.history = Path(folder.name) / "history.csv"
        if observations is not None:
            self.history.write_text(",".join(fog_check.HISTORY_FIELDS) + "\n2026-12-24,08:32,clear,0,0,,\n")
        self.patch(fog_check, "datetime", fixed_clock(EVENING))
        self.patch(fog_check, "HISTORY_PATH", self.history)
        self.patch(fog_check, "SPOTS", [(name, *places[name]) for name in weather])
        self.patch(fog_check, "MINUTES_BEFORE_SUNRISE", 90)
        self.patch(fog_check, "MINUTES_AFTER_SUNRISE", 90)
        self.patch(fog_check, "fetch_forecasts", lambda points: forecasts)
        self.patch(fog_check, "fetch_observations", observations or mock.Mock(return_value=[]))
        self.patch(fog_check, "send", lambda topic, title, message: self.sent.append((title, message)))
        output = io.StringIO()
        env = {"NTFY_TOPIC": "test", "ALWAYS_NOTIFY": str(testing).lower()}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(output):
            fog_check.main()
        self.output = output.getvalue()
        return self.sent

    def test_fog_at_one_spot(self):
        self.assertEqual(self.run_script({"Poller Wiesen": FOG, "Rheinpark": CLEAR}),
                         [("Fog: Poller Wiesen", "Poller Wiesen: Fog 8-10h, sun\nSunrise 8:32")])

    def test_rime(self):
        self.assertEqual(self.run_script({"Poller Wiesen": RIME}),
                         [("Fog + rime: Poller Wiesen", "Poller Wiesen: Fog 8-10h, sun, rime\nSunrise 8:32")])

    def test_only_mist(self):
        self.assertEqual(self.run_script({"Poller Wiesen": MIST, "Rheinpark": MIST}),
                         [("Mist: 2 spots", "Poller Wiesen: Mist 8-10h, sun\nRheinpark: Mist 8-10h, sun\nSunrise 8:32")])

    def test_order_is_fog_then_mist_and_sunny_first(self):
        weather = {"Melaten": MIST, "Rheinpark": {**FOG, "cloud_cover_high": 100},
                   "Niehler Hafen": {**FOG, "cloud_cover_mid": 60}, "MediaPark": CLEAR,
                   "Altdeponie": lambda hour: FOG if hour == 9 else CLEAR}
        self.assertEqual(self.run_script(weather), [("Fog: 3 spots", "\n".join([
            "Altdeponie: Fog 9h, sun",
            "Niehler Hafen: Fog 8-10h, some sun",
            "Rheinpark: Fog 8-10h, grey",
            "Melaten: Mist 8-10h, sun",
            "Sunrise 8:32"]))])

    def test_no_fog_sends_nothing(self):
        self.assertEqual(self.run_script({"Poller Wiesen": CLEAR}), [])
        self.assertIn("Nothing to send.", self.output)

    def test_testing_box_lists_every_spot(self):
        self.assertEqual(self.run_script({"Poller Wiesen": CLEAR, "Rheinpark": CLEAR}, testing=True),
                         [("No fog", "Poller Wiesen: clear\nRheinpark: clear\nSunrise 8:32")])

    def test_empty_forecast_is_a_failure_not_a_clear_morning(self):
        with self.assertRaisesRegex(SystemExit, "empty"):
            self.run_script({"Poller Wiesen": NO_DATA, "Rheinpark": NO_DATA})
        self.assertEqual(self.sent, [])

    def test_one_spot_without_data_does_not_stop_the_alert(self):
        self.assertEqual(self.run_script({"Poller Wiesen": NO_DATA, "Rheinpark": FOG}),
                         [("Fog: Rheinpark", "Rheinpark: Fog 8-10h, sun\nSunrise 8:32")])

    def test_history_gets_the_new_morning(self):
        self.run_script({"Poller Wiesen": FOG, "Rheinpark": MIST})
        with self.history.open(encoding="utf-8") as f:
            self.assertEqual(list(csv.DictReader(f)), [{
                "date": "2026-12-25", "sunrise": "08:32", "forecast": "clear", "spots_fog": "1", "spots_mist": "1",
                "observed": "", "min_visibility_m": ""}])

    def test_missing_observation_does_not_stop_the_alert_or_lose_the_new_row(self):
        sent = self.run_script({"Poller Wiesen": FOG}, observations=mock.Mock(side_effect=OSError("Bright Sky is down")))
        self.assertEqual(len(sent), 1)
        self.assertIn("Observation not available: Bright Sky is down", self.output)
        self.assertEqual(self.history.read_text(encoding="utf-8").splitlines()[1:],
                         ["2026-12-24,08:32,clear,0,0,,", "2026-12-25,08:32,clear,1,0,,"])

    def test_broken_history_step_does_not_stop_the_alert(self):
        self.patch(fog_check, "update_history", mock.Mock(side_effect=OSError("disk full")))
        self.assertEqual(len(self.run_script({"Poller Wiesen": FOG})), 1)
        self.assertIn("History not updated: disk full", self.output)


class Notification(OfflineTest):
    def test_only_a_title_and_plain_text(self):
        """No tags, priority or emoji: they show up as garbage on the watch."""
        urlopen = self.patch(fog_check.urllib.request, "urlopen", mock.MagicMock())
        fog_check.send("test", "Fog: Königsforst", "Königsforst: Fog 7h")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.headers, {"Title": "Fog: Königsforst".encode("utf-8")})  # bytes, or "ö" arrives broken
        self.assertEqual(request.data, "Königsforst: Fog 7h".encode("utf-8"))


class Classify(OfflineTest):
    def label(self, **changes):
        hour = {"code": 3, "vis": 40000, "temp": 5.0, "dew": 0.0, "wind": 0.0, "low": 100}
        return fog_check.classify({**hour, **changes})

    def test_fog_code(self):
        self.assertEqual([self.label(code=c) for c in (45, 48, 3, None)], ["Fog", "Fog", None, None])

    def test_visibility_limits(self):
        fog, mist = fog_check.FOG_VISIBILITY_M, fog_check.MIST_VISIBILITY_M
        self.assertEqual([self.label(vis=v) for v in (fog - 1, fog, mist - 1, mist)], ["Fog", "Mist", "Mist", None])

    def test_fog_without_visibility(self):
        """Since DWD dropped visibility, humid + calm + low cloud has to be enough."""
        self.assertEqual(self.label(vis=None, dew=5.0), "Fog")
        self.assertEqual(self.label(vis=None, dew=5.0, low=0), "Mist")
        self.assertIsNone(self.label(vis=None, dew=5.0, wind=30.0))

    def test_nothing_known(self):
        self.assertIsNone(self.label(code=None, vis=None, temp=None, dew=None, wind=None, low=None))


class SunriseWindow(OfflineTest):
    def window(self, now, first_day, sunrise):
        self.patch(fog_check, "MINUTES_BEFORE_SUNRISE", 90)
        self.patch(fog_check, "MINUTES_AFTER_SUNRISE", 90)
        found, hours = fog_check.hours_around_sunrise(
            forecast(51, 7, CLEAR, first_day, sunrise), datetime.fromisoformat(now))
        return found.isoformat(timespec="minutes"), [h["time"].hour for h in hours]

    def test_evening(self):
        self.assertEqual(self.window("2026-12-24T20:00", "2026-12-24", "08:32"), ("2026-12-25T08:32", [8, 9, 10]))

    def test_late_run_after_midnight(self):
        self.assertEqual(self.window("2026-12-25T00:30", "2026-12-25", "08:32"), ("2026-12-25T08:32", [8, 9, 10]))

    def test_evening_before_the_clocks_change(self):
        self.assertEqual(self.window("2027-03-27T20:00", "2027-03-27", "07:15"), ("2027-03-28T07:15", [6, 7, 8]))
        self.assertEqual(self.window("2027-10-30T20:00", "2027-10-30", "07:20"), ("2027-10-31T07:20", [6, 7, 8]))


class Retries(OfflineTest):
    def answers(self, *answers):
        """What the internet does on each attempt: an error, or the text it answers with."""
        def answer(text):
            response = mock.MagicMock()
            response.__enter__.return_value = io.StringIO(text)
            return response
        return self.patch(fog_check.urllib.request, "urlopen", mock.Mock(
            side_effect=[a if isinstance(a, Exception) else answer(a) for a in answers]))

    def quietly(self, action, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return action(*args)

    def test_forecast_after_two_hiccups(self):
        # The timeout is what happened on 17 November 2026
        self.answers(urllib.error.URLError(TimeoutError("timed out")), "<html>not a forecast", '[{"latitude": 51}]')
        self.assertEqual(self.quietly(fog_check.fetch_forecasts, [("A", 51, 7)]), [{"latitude": 51}])
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [5, 20])

    def test_gives_up_after_three_attempts(self):
        # "Too many requests" is what happened on 23 November 2026
        refused = urllib.error.HTTPError("url", 429, "Too Many Requests", None, None)
        urlopen = self.answers(refused, refused, refused)
        with self.assertRaises(urllib.error.HTTPError):
            self.quietly(fog_check.fetch_forecasts, [("A", 51, 7)])
        self.assertEqual(urlopen.call_count, 3)

    def test_notification_is_sent_again_if_ntfy_does_not_answer(self):
        urlopen = self.answers(ConnectionResetError("reset"), "{}")
        self.quietly(fog_check.send, "test", "Fog: 2 spots", "Rheinpark: Fog 7h")
        self.assertEqual(urlopen.call_count, 2)


class TrackRecord(OfflineTest):
    def update(self, rows, now, observed):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "history.csv"
        path.write_text(",".join(fog_check.HISTORY_FIELDS) + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
        self.lookup = self.patch(fog_check, "fetch_observations", mock.Mock(return_value=observed))
        fog_check.update_history(path, datetime.fromisoformat(now), {
            "date": "2026-12-25", "sunrise": "08:32", "forecast": "Fog", "spots_fog": "3", "spots_mist": "0"})
        return path.read_text(encoding="utf-8").splitlines()[1:]

    def test_fills_in_past_mornings_only(self):
        rows = self.update(["2026-12-20,08:30,clear,0,0,,", "2026-12-23,08:32,Mist,0,1,clear,19000", "2026-12-24,08:32,clear,0,0,,"],
                           EVENING, [{"condition": "fog", "visibility": 150}, {"condition": "dry", "visibility": 9000}])
        self.assertEqual(rows, [
            "2026-12-20,08:30,clear,0,0,,",             # more than three days ago: left alone
            "2026-12-23,08:32,Mist,0,1,clear,19000",    # already filled in: left alone
            "2026-12-24,08:32,clear,0,0,Fog,150",
            "2026-12-25,08:32,Fog,3,0,,"])              # hasn't happened yet
        self.lookup.assert_called_once_with("2026-12-24", "08:32")

    def test_no_observation_yet(self):
        self.assertEqual(self.update(["2026-12-24,08:32,clear,0,0,,"], EVENING, [])[0], "2026-12-24,08:32,clear,0,0,,")

    def test_forecasts_from_bright_sky_are_not_observations(self):
        answer = mock.MagicMock()
        answer.__enter__.return_value = io.StringIO(
            '{"sources": [{"id": 1, "observation_type": "current"}, {"id": 2, "observation_type": "forecast"}],'
            ' "weather": [{"source_id": 1, "visibility": 900}, {"source_id": 2, "visibility": 100}]}')
        self.patch(fog_check.urllib.request, "urlopen", mock.Mock(return_value=answer))
        self.assertEqual(fog_check.fetch_observations("2026-12-24", "08:32"), [{"source_id": 1, "visibility": 900}])


if __name__ == "__main__":
    unittest.main()
