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


# Approximate reference points, not administrative boundaries or gauges.
HANOI = (
    ("Hoàn Kiếm",21.03,105.85), ("Ba Đình",21.04,105.82),
    ("Tây Hồ",21.07,105.82), ("Cầu Giấy",21.03,105.79),
    ("Đống Đa",21.01,105.83), ("Hai Bà Trưng",21.00,105.86),
    ("Thanh Xuân",20.99,105.81), ("Hoàng Mai",20.97,105.86),
    ("Long Biên",21.04,105.91), ("Hà Đông",20.97,105.78),
    ("Bắc Từ Liêm",21.07,105.76), ("Nam Từ Liêm",21.01,105.76),
    ("Triều Khúc",20.98,105.80), ("Văn Điển",20.95,105.85),
    ("Trâu Quỳ",21.02,105.94), ("Đông Anh",21.14,105.85),
    ("Sóc Sơn",21.26,105.85), ("Mê Linh",21.18,105.72),
    ("Đan Phượng",21.09,105.67), ("Hoài Đức",21.07,105.70),
    ("Phúc Thọ",21.11,105.54), ("Sơn Tây",21.14,105.50),
    ("Tây Đằng",21.20,105.42), ("Thạch Thất",21.05,105.58),
    ("Quốc Oai",20.99,105.64), ("Chúc Sơn",20.92,105.71),
    ("Kim Bài",20.86,105.77), ("Thường Tín",20.87,105.86),
    ("Phú Xuyên",20.74,105.91), ("Vân Đình",20.73,105.77),
    ("Đại Nghĩa",20.68,105.75),
)


def hanoi_window(data, now):
    if not isinstance(data, list) or len(data) != len(HANOI):
        raise ValueError("location count")
    results = []
    for idx, (name,lat,lon) in enumerate(HANOI):
        item = data[idx]
        try:
            if item.get("location_id", idx) != idx:
                raise ValueError("order")
            hours = rain_window(item, now)
        except (KeyError, IndexError, AttributeError, TypeError, ValueError):
            hours = None
        results.append(dict(name=name,lat=lat,lon=lon,hours=hours,fetched=now))
    if not any(row["hours"] for row in results):
        raise ValueError("no forecasts")
    return results


class HanoiCache:
    def __init__(self):
        self.lock = threading.Lock()
        self.rows = None
        self.next_try = 0

    def get(self):
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("busy")
        try:
            now = int(time.time())
            if self.rows:
                age = now - self.rows[0]["fetched"]
                if 0 <= age < 900 and now//3600 == self.rows[0]["fetched"]//3600:
                    return self.rows
            if now < self.next_try:
                raise RuntimeError("cooldown")
            self.next_try = now + 30
            raw = forecast(",".join(str(x[1]) for x in HANOI), ",".join(str(x[2]) for x in HANOI))
            self.rows = hanoi_window(raw, int(time.time()))
            self.next_try = 0
            return self.rows
        finally:
            self.lock.release()
