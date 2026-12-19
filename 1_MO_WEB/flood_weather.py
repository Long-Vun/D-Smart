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
    with urlopen(req, timeout=5) as response:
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
            self.next_try = now + 300
            raw = forecast(",".join(str(x[1]) for x in HANOI), ",".join(str(x[2]) for x in HANOI))
            self.rows = hanoi_window(raw, int(time.time()))
            self.next_try = 0
            return self.rows
        finally:
            self.lock.release()


# Only the fixed, public city catalogue is sent to MET. The API time is
# the start of next_1_hours, unlike the Open-Meteo accumulation end.
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime


def met_hours(raw, now):
    props = raw["properties"]
    if props["meta"]["units"]["precipitation_amount"] != "mm":
        raise ValueError("units")
    def epoch(value):
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    updated = epoch(props["meta"]["updated_at"])
    if not -300 <= now - updated <= 43200:
        raise ValueError("old forecast")
    series = {epoch(x["time"]): x["data"] for x in props["timeseries"]}
    start = now // 3600 * 3600
    hours = []
    for t in range(start, start + 86400, 3600):
        amount = series[t]["next_1_hours"]["details"]["precipitation_amount"]
        if type(amount) not in (int, float) or not math.isfinite(amount) or amount < 0:
            raise ValueError("invalid precipitation")
        hours.append(dict(end=t+3600, mm=amount, chance=None))
    return hours, updated


class MetBackup:
    def __init__(self):
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="weather")
        self.pending = set()
        self.cache = {}
        self.retry = {}
        self.stop_until = 0
        self.slot = 0

    def _load(self, point):
        name, lat, lon = point
        try:
            with self.lock:
                self.slot = max(self.slot, time.monotonic()) + 0.22
                slot = self.slot
            time.sleep(max(0, slot-time.monotonic()))
            with self.lock:
                if self.stop_until > time.time():
                    return
            req = Request(f"https://api.met.no/weatherapi/locationforecast/2.0/compact?lat={lat}&lon={lon}",
                          headers={"User-Agent":"D-Smart/1.3 https://d-smart-1.onrender.com/"})
            with urlopen(req, timeout=6) as response:
                raw = json.loads(response.read(500000))
            now = int(time.time())
            met_hours(raw, now)
            with self.lock:
                self.cache[name] = (raw, now)
                self.retry[name] = now + 10800
        except Exception as error:
            with self.lock:
                self.retry[name] = time.time()+900
                if getattr(error, "code", 0) in (403,429):
                    self.stop_until = time.time()+1800
        finally:
            with self.lock:
                self.pending.discard(name)

    def get(self, first=""):
        rows = []
        now = int(time.time())
        with self.lock:
            for point in sorted(HANOI, key=lambda x: x[0] != first):
                name, lat, lon = point
                row = dict(name=name, lat=lat, lon=lon, hours=None)
                if name in self.cache:
                    raw, received = self.cache[name]
                    try:
                        hours, updated = met_hours(raw, now)
                        row.update(hours=hours, fetched=now, received=received,
                                   updated=updated, source="MET Norway")
                    except (ValueError, KeyError, TypeError):
                        pass
                if (name not in self.pending and now >= self.stop_until
                        and self.retry.get(name,0) <= now):
                    self.pending.add(name)
                    self.pool.submit(self._load, point)
                rows.append(row)
            return dict(rows=rows, pending=len(self.pending))
