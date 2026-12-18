import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "1_MO_WEB"))
import flood_weather as weather


def example():
    return {"hourly_units":{"precipitation":"mm"}, "hourly":{
        "time":[3600*i for i in range(48)], "precipitation":list(range(48))}}


class RainTest(unittest.TestCase):
    def test_hour_end_and_midnight(self):
        items = weather.rain_window(example(), 23*3600+3599)
        self.assertEqual(len(items),24)
        self.assertEqual([x["mm"] for x in items[:3]], [24,25,26])
        self.assertIsNone(items[0]["chance"])

    def test_missing_hours_do_not_become_zero(self):
        for v in (None,-1,float("nan")):
            data = example()
            data["hourly"]["precipitation"][1] = v
            with self.assertRaises(ValueError):
                weather.rain_window(data, 0)
        with self.assertRaises(ValueError):
            weather.rain_window(example(), 80*3600)

    @patch.object(weather, "forecast", return_value=example())
    def test_cache_does_not_cross_hour(self, api):
        cache = weather.WeatherCache()
        with patch.object(weather.time,"time",return_value=3599):
            for _ in range(2):
                self.assertEqual(cache.get(21.031,105.851)["hours"][0]["mm"],1)
            api.assert_called_once_with(21.03,105.85)
        with patch.object(weather.time,"time",return_value=3600):
            self.assertEqual(cache.get(21.031,105.851)["hours"][0]["mm"],2)
            self.assertEqual(api.call_count,2)
