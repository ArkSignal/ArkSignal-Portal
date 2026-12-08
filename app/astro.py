"""Sun and moon for a place, worked out here (no outside service): rise and set, the three twilights, length of day, the moon's rise, set and phase, and the dates of the next four phases.
The formulas are the low-precision ones of the Astronomical Almanac, good to a few minutes, which is what a weather page shows."""
import math
from datetime import datetime, timedelta, timezone

RAD = math.pi / 180
J2000 = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)


def _days(t):
    return (t - J2000).total_seconds() / 86400.0


def _equatorial(lon, lat, eps):
    """(right ascension, declination) in radians from ecliptic longitude and latitude."""
    ra = math.atan2(math.sin(lon) * math.cos(eps) - math.tan(lat) * math.sin(eps), math.cos(lon))
    dec = math.asin(math.sin(lat) * math.cos(eps) + math.cos(lat) * math.sin(eps) * math.sin(lon))
    return ra, dec


def _sun_lon(d):
    g = (357.529 + 0.98560028 * d) * RAD
    return (280.459 + 0.98564736 * d + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) * RAD


def _moon_lonlat(d):
    T = d / 36525.0

    def s(a, b):
        return math.sin((a + b * T) * RAD)
    lon = (218.32 + 481267.881 * T + 6.29 * s(135.0, 477198.87) - 1.27 * s(259.3, -413335.36) + 0.66 * s(235.7, 890534.22)
           + 0.21 * s(269.9, 954397.74) - 0.19 * s(357.5, 35999.05) - 0.11 * s(186.5, 966404.03))
    lat = 5.13 * s(93.3, 483202.02) + 0.28 * s(228.2, 960400.89) - 0.28 * s(318.3, 6003.15) - 0.17 * s(217.6, -407332.21)
    return lon * RAD, lat * RAD


def altitude(body, t, lat, lon):
    """Height of the sun or the moon above the horizon in degrees, as seen from the center of the earth."""
    d = _days(t)
    eps = (23.439 - 0.0000004 * d) * RAD
    ra, dec = _equatorial(_sun_lon(d), 0.0, eps) if body == "sun" else _equatorial(*_moon_lonlat(d), eps)
    lst = (280.46061837 + 360.98564736629 * d + lon) * RAD
    return math.asin(math.sin(lat * RAD) * math.sin(dec) + math.cos(lat * RAD) * math.cos(dec) * math.cos(lst - ra)) / RAD


def crossings(body, start, lat, lon, h0):
    """(first rise, first set) through the height h0 in the 24 hours from `start`; None for one that does not happen."""
    rise = sett = None
    step = timedelta(minutes=10)
    t, a = start, altitude(body, start, lat, lon) - h0
    for _ in range(144):
        nt = t + step
        b = altitude(body, nt, lat, lon) - h0
        if (a < 0) != (b < 0):
            at = t + step * (a / (a - b))
            if a < 0 and rise is None:
                rise = at
            elif a >= 0 and sett is None:
                sett = at
        t, a = nt, b
    return rise, sett


def elongation(t):
    """How far the moon has run ahead of the sun, 0 to 360 degrees: 0 new, 90 first quarter, 180 full, 270 last quarter."""
    d = _days(t)
    return ((_moon_lonlat(d)[0] - _sun_lon(d)) / RAD) % 360


def illumination(t):
    return (1 - math.cos(elongation(t) * RAD)) / 2


def phase_name(t):
    e = elongation(t)
    for hi, name in ((6, "New Moon"), (84, "Waxing Crescent"), (96, "First Quarter"), (174, "Waxing Gibbous"), (186, "Full Moon"), (264, "Waning Gibbous"), (276, "Last Quarter"), (354, "Waning Crescent")):
        if e < hi:
            return name
    return "New Moon"


def next_phases(start, count=4):
    """[(when, name, quarter 0 to 3)]: the next new, first quarter, full and last quarter moons."""
    out, t, step = [], start, timedelta(hours=6)
    prev = elongation(t)
    for _ in range(200):
        nt = t + step
        cur = elongation(nt)
        if int(prev // 90) != int(cur // 90):
            q = int(cur // 90) % 4
            done = (cur - q * 90) % 360
            gone = (cur - prev) % 360
            out.append((nt - step * (done / gone), ("New Moon", "First Quarter", "Full Moon", "Last Quarter")[q], q))
            if len(out) == count:
                break
        t, prev = nt, cur
    return out


def day(lat, lon, now, tz):
    """Everything the Astronomy card shows for the local date of `now` at a place whose clock is `tz`."""
    start = now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = [(label, crossings("sun", start, lat, lon, h0)) for label, h0 in (("Sunrise and Sunset", -0.833), ("Civil Twilight", -6), ("Nautical Twilight", -12), ("Astronomical Twilight", -18))]

    def length(pair):
        return (pair[1] - pair[0]).total_seconds() if pair[0] and pair[1] and pair[1] > pair[0] else None
    today, tomorrow = length(rows[0][1]), length(crossings("sun", start + timedelta(days=1), lat, lon, -0.833))

    def clock(t):
        return t.astimezone(tz).strftime("%I:%M %p").lstrip("0") if t else "-"

    def hm(sec):
        return f"{int(sec // 3600)}h {int(round(sec % 3600 / 60))}m" if sec else "-"
    change = None
    if today and tomorrow:
        s = int(round(tomorrow - today))
        m, x = divmod(abs(s), 60)
        change = f"Tomorrow will be {f'{m} min {x} sec' if m else f'{x} seconds'} {'longer' if s > 0 else 'shorter'}" if s else "Tomorrow will be the same length"
    rise, sett = crossings("moon", start, lat, lon, 0.125)
    def minute(t):
        return None if t is None else max(0, min(1440, round((t - start).total_seconds() / 60)))
    return {"mins": [(minute(a), minute(b)) for _label, (a, b) in rows], "now_min": minute(now), "sun": [(label, clock(a), clock(b)) for label, (a, b) in rows], "daylight": hm(today), "visible": hm(length(rows[1][1])), "change": change,
            "moonrise": clock(rise), "moonset": clock(sett), "phase": phase_name(now), "lit": int(round(illumination(now) * 100)), "elong": elongation(now),
            "next": [{"date": f"{w.astimezone(tz).strftime('%b')} {w.astimezone(tz).day}", "name": name, "elong": q * 90} for w, name, q in next_phases(now)]}
