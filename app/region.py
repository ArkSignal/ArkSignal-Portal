"""The region the home page is about. By default it is the site's own area (Arkansas, the outline in arkansas.py). A signed-in member who has a feeder or a claimed station sees the area around it, and so
does a visitor whose position is known without asking: the visitor-location headers a proxy such as Cloudflare adds ("Add visitor location headers"), or the place a browser shared earlier with
Show My Location (kept in the ark_region cookie). The position is used for this one request and never stored. A place inside the site's own area changes nothing: the page stays on the state."""
import math

from flask import g, has_request_context, request

from .settings import cfg, cfg_int, user_home


def _miles(a, b, c, d):
    p = math.pi / 180
    h = math.sin((c - a) * p / 2) ** 2 + math.cos(a * p) * math.cos(c * p) * math.sin((d - b) * p / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def _pair(a, b):
    try:
        lat, lon = float(a), float(b)
    except (TypeError, ValueError):
        return None
    return (lat, lon) if abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon) else None


def _center():
    h = user_home()
    if h:
        return h, "mine"
    if cfg("visitor_region_enabled") != "1":
        return None, ""
    h = _pair(request.headers.get("CF-IPLatitude"), request.headers.get("CF-IPLongitude"))
    if h:
        return h, "visitor"
    c = (request.cookies.get("ark_region") or "").split(",")
    h = _pair(*c) if len(c) == 2 else None
    return (h, "browser") if h else (None, "")


_pts = {"at": 0.0, "rows": []}


def _stations():
    """[(lat, lon)] of the stations that are working or were lately: where the network has data. Kept five minutes."""
    import time
    if time.time() - _pts["at"] > 300:
        from .db import get_db
        try:
            _pts["rows"] = [(float(r["lat"]), float(r["lon"])) for r in get_db().execute(
                "SELECT lat, lon FROM feeders WHERE NOT banned AND lat IS NOT NULL AND lon IS NOT NULL AND (online OR last_seen > now() - interval '30 days')").fetchall()]
        except Exception:
            _pts["rows"] = []
            try:
                get_db().rollback()
            except Exception:
                pass
        _pts["at"] = time.time()
    return _pts["rows"]


def _snap(h):
    """(center, moved): the place itself when the network has stations within the radius of it, else the closest station (an empty area is no use to anyone)."""
    pts = _stations()
    if not pts:
        return h, False
    miles = cfg_int("home_region_radius_miles")
    best = min(pts, key=lambda p: _miles(h[0], h[1], p[0], p[1]))
    return (h, False) if _miles(h[0], h[1], best[0], best[1]) <= miles else (best, True)


def current():
    """{lat, lon, miles, source} when the home page should follow this person, else None (the site's own area)."""
    if not has_request_context():
        return None
    if not hasattr(g, "_region"):
        g._region = None
        try:
            from . import arkansas
            h, src = _center()
            g._region_moved = False
            if h:
                h, g._region_moved = _snap(h)
            if h and not arkansas.contains(round(h[0], 2), round(h[1], 2), cfg_int("home_limit_buffer_miles")):
                g._region = {"lat": round(h[0], 2), "lon": round(h[1], 2), "miles": cfg_int("home_region_radius_miles"), "source": src, "moved": g._region_moved}
        except Exception:
            g._region = None
    return g._region


def key():
    r = current()
    return "site" if not r else "%s,%s,%s" % (r["lat"], r["lon"], r["miles"])


def inside(lat, lon):
    r = current()
    return lat is None or lon is None or _miles(r["lat"], r["lon"], lat, lon) <= r["miles"]


def box():
    """[south, west, north, east] of the region's circle, or None for the site's own area."""
    r = current()
    if not r:
        return None
    dlat = r["miles"] / 69.0
    dlon = dlat / max(0.2, math.cos(math.radians(r["lat"])))
    return [round(max(-90, r["lat"] - dlat), 3), round(max(-180, r["lon"] - dlon), 3), round(min(90, r["lat"] + dlat), 3), round(min(180, r["lon"] + dlon), 3)]


def words():
    """How the page names the area: ('in Arkansas', 'over Arkansas'), ('near you', 'over your area') or, when the visitor's own area is empty, ('in the closest area', 'over the closest area')."""
    r = current()
    if not r:
        return ("in Arkansas", "over Arkansas") if not getattr(g, "_region_moved", False) else ("in Arkansas", "over Arkansas")
    return ("in the closest area with data", "over the closest area with data") if r.get("moved") else ("near you", "over your area")


def note():
    """A line for the top of the page when the visitor's own area has no stations and the page shows the closest area that has some."""
    current()
    if not getattr(g, "_region_moved", False) or not has_request_context():
        return ""
    return "The network has no stations near you yet, so this is the closest area that has some."
