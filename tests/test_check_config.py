import json
import unittest

from check_config import CONFIG_PATH, find_problems

GOOD = CONFIG_PATH.read_text(encoding="utf-8")


def problems_after(change):
    config = json.loads(GOOD)
    change(config)
    return [message for _, message in find_problems(json.dumps(config))]


class CheckConfig(unittest.TestCase):
    def test_missing_comma_names_the_line(self):
        [(line, message)] = find_problems('{\n  "a": 1\n  "b": 2\n}')
        self.assertEqual(line, 3)
        self.assertIn("line 3", message)

    def test_missing_coordinate(self):
        [message] = problems_after(lambda c: c["spots"][1].pop("lat"))
        self.assertIn(f'Spot 2 ("{json.loads(GOOD)["spots"][1]["name"]}"): "lat" is missing', message)

    def test_coordinate_in_quotes(self):
        [message] = problems_after(lambda c: c["spots"][0].update(lon="6.97"))
        self.assertIn("without quotes", message)

    def test_swapped_coordinates(self):
        messages = problems_after(lambda c: c["spots"][0].update(lat=6.97, lon=50.91))
        self.assertEqual(len(messages), 2)
        self.assertIn("swapped", messages[0])

    def test_same_name_twice(self):
        [message] = problems_after(lambda c: c["spots"].append(dict(c["spots"][0])))
        self.assertIn("twice", message)

    def test_missing_threshold(self):
        self.assertEqual(problems_after(lambda c: c["fog"].pop("wind_kmh")), ['"fog.wind_kmh" is missing or not a number.'])

    def test_no_spots(self):
        self.assertEqual(problems_after(lambda c: c.update(spots=[])), ["The list of spots is missing or empty."])


if __name__ == "__main__":
    unittest.main()
