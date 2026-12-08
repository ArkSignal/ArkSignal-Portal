"""Air quality on My Weather, from the US EPA AirNow program's public reporting area file (files.airnowtech.org, no key; AirNow's own advice for a site that shows many places).
The file is read at most twice an hour for the whole site: today's observations and forecasts for every reporting area. The AirNow Data Exchange Guidelines apply (DATA_SOURCES_TERMS.md): values are shown
as received, in the official AQI colors, marked preliminary, and credited to the reporting agency and EPA AirNow."""
import math
import urllib.request

from .cache import cached
from .settings import cfg, cfg_int

# the official Air Quality Index categories and colors: (highest value, name, background, text)
SCALE = [(50, "Good", "#00e400", "#000"), (100, "Moderate", "#ffff00", "#000"), (150, "Unhealthy for Sensitive Groups", "#ff7e00", "#000"),
         (200, "Unhealthy", "#ff0000", "#000"), (300, "Very Unhealthy", "#8f3f97", "#fff"), (10000, "Hazardous", "#7e0023", "#fff")]
NAMES = {"OZONE": "Ozone", "O3": "Ozone", "PM2.5": "Fine particles (PM2.5)", "PM10": "Particles (PM10)"}


def colors(aqi):
    return next((b, t) for hi, _n, b, t in SCALE if aqi <= hi)


def parse(text):
    """The file (one line per area, date and pollutant, fields split by |) -> {area key: {area, state, lat, lon, agency, now: [...], tomorrow: [...]}}.
    A line: issued|valid date|time|zone|day offset|Y yesterday, O observed, F forecast|primary|area|state|lat|lon|pollutant|AQI|category|action day|discussion|agency"""
    out = {}
    for line in text.splitlines():
        f = line.split("|")
        if len(f) < 17:
            continue
        kind, offset = f[5], f[4]
        if not (kind == "O" or (kind == "F" and offset == "1")):
            continue
        try:
            lat, lon = float(f[9]), float(f[10])
            aqi = int(f[12]) if f[12].strip() else None
        except ValueError:
            continue
        a = out.setdefault((f[7], f[8]), {"area": f[7], "state": f[8], "lat": lat, "lon": lon, "agency": f[16].strip(), "now": [], "tomorrow": []})
        row = {"pollutant": NAMES.get(f[11], f[11]), "aqi": aqi, "category": f[13], "time": f[2], "zone": f[3]}
        a["now" if kind == "O" else "tomorrow"].append(row)
    return out


def nearest(areas, lat, lon, within_mi):
    """The closest reporting area with an observation, summed up for the page: the headline is the worst pollutant. None when none is close enough."""
    best = None
    for a in areas.values():
        if not any(r["aqi"] is not None and r["aqi"] >= 0 for r in a["now"]):
            continue
        miles = math.hypot((a["lat"] - lat) * 69.0, (a["lon"] - lon) * 69.17 * math.cos(math.radians(lat)))
        if miles <= within_mi and (best is None or miles < best[0]):
            best = (miles, a)
    if best is None:
        return None
    miles, a = best
    items = [r for r in a["now"] if r["aqi"] is not None and r["aqi"] >= 0]
    worst = max(items, key=lambda r: r["aqi"])
    color, ink = colors(worst["aqi"])
    nxt = [r for r in a["tomorrow"] if r["category"]]
    t = max(nxt, key=lambda r: r["aqi"] if r["aqi"] is not None else -1) if nxt else None
    return {"aqi": worst["aqi"], "name": worst["category"], "color": color, "ink": ink, "area": a["area"], "state": a["state"], "agency": a["agency"], "miles": round(miles),
            "time": worst["time"], "zone": worst["zone"], "items": [(r["pollutant"], r["aqi"], r["category"]) for r in items],
            "tomorrow": None if t is None else {"aqi": t["aqi"], "name": t["category"]}}


def configured():
    return cfg("airnow_enabled") == "1" and cfg("airnow_file_url").startswith("http")


def for_place(lat, lon):
    """The newest air quality near the spot, or None (switched off, nothing monitored near, or AirNow did not answer)."""
    if not configured():
        return None
    url = cfg("airnow_file_url")

    def load():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": cfg("lookup_user_agent")})
            with urllib.request.urlopen(req, timeout=cfg_int("lookup_timeout_seconds") + 8) as r:
                return parse(r.read(8_000_000).decode("utf-8", "replace"))
        except Exception:
            return {}
    return nearest(cached(("airnow_file", url), load, 1800), lat, lon, cfg_int("airnow_distance_mi"))
