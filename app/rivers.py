"""River and lake gauges for the maps: the National Water Prediction Service's gauges (observed stage and flow with the flood category) in and around Arkansas, as GeoJSON points for the River Gauges layer.

Source: api.water.noaa.gov/nwps/v1/gauges (NOAA/NWS, a US Government work in the public domain; a User-Agent that identifies the site, see DATA_SOURCES_TERMS.md). The answer is kept a few minutes in memory only."""
import json
import re
import threading
import time
import urllib.parse
import urllib.request

from .settings import cfg, cfg_int

# NWPS flood category -> the step the layer colors by
CATEGORIES = {"no_flooding": "OK", "action": "ACT", "minor": "MIN", "moderate": "MOD", "major": "MAJ"}
LABELS = {"OK": "no flooding", "ACT": "action stage", "MIN": "minor flooding", "MOD": "moderate flooding", "MAJ": "major flooding"}
SIZES = {"OK": 8, "ACT": 10, "MIN": 11, "MOD": 12, "MAJ": 13}   # big enough to find and tap on a phone


def _box():
    """(south, west, north, east) from the setting; the default covers Arkansas and its neighbors' rivers."""
    try:
        s, w, n, e = (float(x) for x in re.split(r"[,\s]+", cfg("rivers_area").strip()))
        if -90 <= s < n <= 90 and -180 <= w < e <= 180:
            return s, w, n, e
    except ValueError:
        pass
    return 32.5, -95.0, 38.5, -88.0


def _num(v, unit):
    return f"{v:g} {unit}" if isinstance(v, (int, float)) else ""


def _tiles(s, w, n, e, step=6.0):
    """The box cut into tiles of at most `step` degrees: the service answers a wide box with a time-out, a small one in seconds."""
    out = []
    y = s
    while y < n:
        x = w
        while x < e:
            out.append((y, x, min(y + step, n), min(x + step, e)))
            x += step
        y += step
    return out


def _fetch(job):
    (s, w, n, e), ua = job
    q = urllib.parse.urlencode({"bbox.xmin": w, "bbox.ymin": s, "bbox.xmax": e, "bbox.ymax": n, "srid": "EPSG_4326"})
    req = urllib.request.Request("https://api.water.noaa.gov/nwps/v1/gauges?" + q, headers={"User-Agent": ua, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8", "replace")).get("gauges") or []
    except Exception:
        return None


def _build(box, ua):
    """Runs in a background thread, so everything it needs from the settings is passed in."""
    from concurrent.futures import ThreadPoolExecutor
    tiles = [(t, ua) for t in _tiles(*box)]
    with ThreadPoolExecutor(max_workers=3) as ex:   # a few at a time: kind to the public service
        got = list(ex.map(_fetch, tiles))
    if all(g is None for g in got):
        return None
    seen, gauges = set(), []
    for g in got:
        for gz in g or []:
            k = gz.get("lid") or id(gz)
            if k not in seen:
                seen.add(k)
                gauges.append(gz)
    data = {"gauges": gauges}
    feats = []
    for gz in data.get("gauges") or []:
        ob = ((gz.get("status") or {}).get("observed")) or {}
        cat = CATEGORIES.get(ob.get("floodCategory"))
        if cat is None or gz.get("latitude") is None or gz.get("longitude") is None or not isinstance(ob.get("primary"), (int, float)) or ob["primary"] < -900:
            continue
        lid = re.sub(r"[^A-Za-z0-9]", "", gz.get("lid") or "")
        flow = _num(ob.get("secondary"), ob.get("secondaryUnit") or "") if isinstance(ob.get("secondary"), (int, float)) and ob["secondary"] > -900 else ""
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(gz["longitude"], 4), round(gz["latitude"], 4)]}, "properties": {
            "event": gz.get("name") or lid, "KIND": cat, "icon": "gauge", "size": SIZES[cat], "stage": ob["primary"], "unit": ob.get("primaryUnit") or "",
            "headline": f"Stage {_num(ob['primary'], ob.get('primaryUnit') or '')}" + (f", flow {flow}" if flow else "") + f" ({LABELS[cat]})", "state": (gz.get("state") or {}).get("abbreviation") or "",
            "time": ob.get("validTime") or "", "link": ("https://water.noaa.gov/gauges/" + lid) if lid else ""}})
    return {"type": "FeatureCollection", "features": feats}


_state = {"data": None, "at": 0.0, "busy": False}


def _refresh(box, ua):
    try:
        d = _build(box, ua)
        if d is not None:
            _state["data"] = d
        _state["at"] = time.time()
    finally:
        _state["busy"] = False


def geojson():
    """The gauges as a GeoJSON FeatureCollection (empty when the layer is off or the service cannot be reached).
    A whole-country build takes minutes, so it runs in the background: the answer is the last finished one, and "loading" until the first is done."""
    if cfg("rivers_enabled") != "1":
        return {"type": "FeatureCollection", "features": []}
    ttl = max(60, cfg_int("rivers_cache_seconds"))
    if not _state["busy"] and (_state["data"] is None or time.time() - _state["at"] > ttl):
        _state["busy"] = True
        threading.Thread(target=_refresh, args=(_box(), cfg("lookup_user_agent")), daemon=True).start()
    return _state["data"] or {"type": "FeatureCollection", "features": [], "loading": True}
