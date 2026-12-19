"""Read-only regional precipitation estimates. No vehicle commands."""
import json
import math
import threading
import time
from urllib.request import Request, urlopen
from collections import deque


def forecast(lat, lon):
    url = ("https://api.open-meteo.com/v1/forecast?"
           f"latitude={lat}&longitude={lon}&hourly=precipitation,precipitation_probability"
           "&forecast_days=3&timezone=Asia%2FHo_Chi_Minh&timeformat=unixtime")
    req = Request(url, headers={"User-Agent": "D-Smart-Park/1.1", "Accept":"application/json"})
    with urlopen(req, timeout=10) as response:
        return json.loads(response.read(100000))


def rain_window(data, now):
    # Open-Meteo timestamps mark the END of each one-hour accumulation.
    h = data["hourly"]
    if data["hourly_units"]["precipitation"] != "mm":
        raise ValueError("units")
    start = int(now // 3600) * 3600
    index = h["time"].index(start + 3600)
    points = []
    prob = h.get("precipitation_probability") or []
    for offset in range(24):
        i = index + offset
        end = start + (offset + 1) * 3600
        rain = h["precipitation"][i]
        if (h["time"][i] != end or type(rain) not in (int, float)
                or not math.isfinite(rain) or rain < 0):
            raise ValueError("incomplete")
        chance = prob[i] if i < len(prob) else None
        points.append(dict(end=end, mm=rain, chance=chance if type(chance) in (int,float)
                           and 0 <= chance <= 100 else None))
    return points


class WeatherCache:
    def __init__(self):
        self.cache = {}
        self.calls = deque()
        self.lock = threading.Lock()

    def get(self, lat, lon):
        key = round(lat, 2), round(lon, 2)
        now = int(time.time())
        with self.lock:
            cached = self.cache.get(key)
            if cached and 0 <= now - cached["fetched"] < 900 and cached["hours"][0]["end"] > now:
                return cached
            while self.calls and self.calls[0] <= now - 3600:
                self.calls.popleft()
            if len(self.calls) >= 360 or sum(t > now - 60 for t in self.calls) >= 40:
                raise OverflowError("rate")
            self.calls.append(now)
        data = forecast(*key)
        fetched = int(time.time())
        result = dict(hours=rain_window(data, fetched), fetched=fetched, lat=key[0], lon=key[1])
        with self.lock:
            if len(self.cache) >= 256:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = result
        return result
