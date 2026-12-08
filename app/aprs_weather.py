"""A weather station heard on APRS, shown the way the site's own weather stations are: the same current conditions, charts, daily summary and records,
worked out from what the APRS service kept (metric) and turned into the weather pages' stored units."""
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import weather as wx
from .settings import cfg

MPH, INHG, INCH = 2.236936, 0.0295300, 1 / 25.4


def _f(c):
    return None if c is None else c * 9 / 5 + 32


def _dew_f(c, hum):
    if c is None or not hum:
        return None
    g = math.log(min(100, hum) / 100) + 17.62 * c / (243.12 + c)
    return _f(243.12 * g / (17.62 - g))


def _times(v, k):
    return None if v is None else v * k


def point(r):
    """One stored APRS observation as a chart point."""
    return {"t": datetime.fromisoformat(r["ts"].replace("Z", "+00:00")), "temp": _f(r.get("temp_c")), "dew": _dew_f(r.get("temp_c"), r.get("humidity")), "hum": r.get("humidity"),
            "press": _times(r.get("pressure_hpa"), INHG), "wind": _times(r.get("wind_ms"), MPH), "gust": _times(r.get("gust_ms"), MPH), "rain": _times(r.get("rain_mid_mm"), INCH), "solar": r.get("luminosity"), "uv": None}


def latest(r):
    """The newest observation under the names the weather pages use; what was not sent reads as None."""
    t = r.get("temp_c")
    return wx.Reading({k: v for k, v in {"temp_f": _f(t), "dew_f": _dew_f(t, r.get("humidity")), "hum": r.get("humidity"), "press_in": _times(r.get("pressure_hpa"), INHG), "wind_mph": _times(r.get("wind_ms"), MPH),
                                         "gust_mph": _times(r.get("gust_ms"), MPH), "wind_dir": r.get("wind_dir"), "rain_rate_in": _times(r.get("rain_1h_mm"), INCH), "rain_day_in": _times(r.get("rain_mid_mm"), INCH),
                                         "solar": r.get("luminosity")}.items() if v is not None})


def periods(days):
    return {k: v for k, v in wx.PERIODS.items() if k == "24h" or v[1].days <= days}


def series(points, period):
    """The points of one period, averaged into the same time slots as the site's own stations (the top value for gusts, rain and sun)."""
    _label, window, bucket = wx.PERIODS[period]
    start = datetime.now(timezone.utc) - window
    slots = {}
    for p in points:
        if p["t"] >= start:
            slots.setdefault(int(p["t"].timestamp() // bucket), []).append(p)
    out = []
    for n in sorted(slots):
        row = {"t": datetime.fromtimestamp(n * bucket, timezone.utc)}
        for k in ("temp", "dew", "hum", "press", "wind", "gust", "rain", "solar", "uv"):
            vals = [p[k] for p in slots[n] if p[k] is not None]
            row[k] = (max(vals) if k in ("gust", "rain", "solar", "uv") else sum(vals) / len(vals)) if vals else None
        out.append(row)
    return out


def daily(points):
    """One row per local day, newest first: high and low temperature, top gust, rain, average humidity."""
    tz = ZoneInfo(cfg("timezone"))
    days = {}
    for p in points:
        days.setdefault(p["t"].astimezone(tz).date(), []).append(p)
    out = []
    for day in sorted(days, reverse=True):
        col = lambda k: [p[k] for p in days[day] if p[k] is not None]
        hum = col("hum")
        out.append({"day": day, "low": min(col("temp"), default=None), "high": max(col("temp"), default=None), "gust": max(col("gust"), default=None), "rain": max(col("rain"), default=None), "hum": sum(hum) / len(hum) if hum else None})
    return out


def records(points):
    out = {}
    for key, col, pick in (("high", "temp", max), ("low", "temp", min), ("gust", "gust", max), ("rain", "rain", max)):
        have = [p for p in points if p[col] is not None]
        best = pick(have, key=lambda p: p[col]) if have else None
        out[key] = {"t": best["t"], "v": best[col]} if best else None
    return out


def pressure_trend(points):
    """Rising, falling or steady: pressure now against about three hours ago."""
    have = [p for p in points if p["press"] is not None]
    if not have:
        return ""
    last = have[-1]
    then = [p for p in have if 3 * 3600 <= (last["t"] - p["t"]).total_seconds() < 6 * 3600]
    if not then:
        return ""
    diff = last["press"] - then[-1]["press"]
    return "rising" if diff > 0.03 else ("falling" if diff < -0.03 else "steady")
