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

    def test_hanoi_partial_and_ranking_inputs(self):
        data = [example() for _ in weather.HANOI]
        data[1]["hourly"]["precipitation"][2] = None
        data[2]["location_id"] = 9
        rows = weather.hanoi_window(data, 0)
        self.assertEqual(len(rows),31)
        self.assertIsNone(rows[1]["hours"])
        self.assertIsNone(rows[2]["hours"])
        self.assertEqual(sum(h["mm"] for h in rows[0]["hours"][:3]),6)
        with self.assertRaises(ValueError):
            weather.hanoi_window(data[:-1],0)
        with self.assertRaises(ValueError):
            weather.hanoi_window([None]*len(data),0)

    @patch.object(weather,'forecast')
    def test_hanoi_shared_cache(self, api):
        api.return_value = [example() for _ in weather.HANOI]
        cache = weather.HanoiCache()
        with patch.object(weather.time,'time',return_value=3599):
            self.assertEqual(cache.get(),cache.get())
            self.assertEqual(api.call_count,1)
        with patch.object(weather.time,'time',return_value=3600):
            cache.get()
            self.assertEqual(api.call_count,2)

class BackupTest(unittest.TestCase):
    def test_met_start_and_expiry(self):
        from datetime import datetime, timezone
        def stamp(t):
            return datetime.fromtimestamp(t,timezone.utc).isoformat()
        raw={"properties":{"meta":{"units":{"precipitation_amount":"mm"},"updated_at":stamp(0)},
            "timeseries":[{"time":stamp(i*3600),"data":{"next_1_hours":{"details":{"precipitation_amount":i}}}} for i in range(48)]}}
        hours,_=weather.met_hours(raw,3599)
        self.assertEqual([p['mm'] for p in hours[:3]],[0,1,2])
        self.assertEqual(weather.met_hours(raw,3600)[0][0]['mm'],1)
        with self.assertRaises(ValueError):
            weather.met_hours(raw,43201)
        raw['properties']['timeseries'][4]['data']['next_1_hours']['details']['precipitation_amount']=None
        with self.assertRaises(ValueError):
            weather.met_hours(raw,0)
