"""Location and automatic names for AIS, drone Remote ID and ACARS stations, the way ADS-B stations have them (stationauto.py).

Every station can be given a location and a privacy level (the same list as ADS-B: Exact down to Hidden). One that has none is placed by the site from what it hears (the middle of the vessels, drones or
aircraft it delivered lately), and one that has no name of its own is named from the nearest port (AIS) or airport (drones, ACARS). A location or name a person typed is never replaced.
The two switches are the ADS-B ones: Estimate Missing Station Locations and Name Stations From the Nearest Airport.
"""
import math

from . import privacy
from .db import get_db
from .settings import cfg, cfg_int

MOVE_KM = 1.0   # an estimate is saved again only when it moved this far

KINDS = {
    "ais": {"table": "ais_stations", "label": "AIS", "name": "AIS Station", "suffix": "AIS Station", "port": True},
    "rid": {"table": "rid_stations", "label": "Remote ID", "name": "Remote ID Station", "suffix": "Remote ID Station", "port": False},
    "acars": {"table": "acars_stations", "label": "ACARS", "name": "ACARS Station", "suffix": "ACARS Station", "port": False},
}


def parse(f):
    """(values, error) from a station form: lat, lon (both or neither) and the privacy level."""
    out = {"lat": None, "lon": None, "privacy": f.get("privacy") if f.get("privacy") in privacy.PRIVACY else "general"}
    a, b = (f.get("lat") or "").strip(), (f.get("lon") or "").strip()
    if a or b:
        try:
            la, lo = float(a), float(b)
        except ValueError:
            return None, "Latitude and longitude must be numbers (for example 34.7465 and -92.2896), or both left empty."
        if not (-90 <= la <= 90 and -180 <= lo <= 180):
            return None, "Latitude must be -90 to 90 and longitude -180 to 180."
        out["lat"], out["lon"] = round(la, 6), round(lo, 6)
    return out, None


def save(kind, rid, typed_name, loc, old=None):
    """After the station row is inserted or its details form checked: keep an automatic name automatic, keep an estimate when no location was typed, and then fill in what is missing."""
    k = KINDS[kind]
    d = get_db()
    typed_name = (typed_name or "").strip()[:60]
    placeholder = f"{k['name']} {rid}"
    if old is None:
        auto, name = (not typed_name), (typed_name or placeholder)
    elif not typed_name or (old["name_auto"] and typed_name == old["name"]):
        auto, name = True, (old["name"] if old["name_auto"] and old["name"] else placeholder)
    else:
        auto, name = False, typed_name
    lat, lon, src = loc["lat"], loc["lon"], None
    if lat is None and old is not None and old["loc_source"] == "estimated":
        lat, lon, src = old["lat"], old["lon"], "estimated"
    d.execute(f"UPDATE {k['table']} SET name=%s, name_auto=%s, lat=%s, lon=%s, privacy=%s, loc_source=%s WHERE id=%s", (name, auto, lat, lon, loc["privacy"], src, rid))
    if kind == "ais" and (old is None or (old["lat"], old["lon"]) != (lat, lon)):
        d.execute("UPDATE ais_stations SET reach_sectors=NULL, reach_km=NULL WHERE id=%s", (rid,))   # an outline measured from another place no longer fits
    d.commit()
    name_station(kind, rid)


def _mean(points):
    """(lat, lon) of weighted (lat, lon, weight) points, added up as points on the globe so it works across the date line."""
    x = y = z = total = 0.0
    for la, lo, w in points:
        a, b = math.radians(la), math.radians(lo)
        x += w * math.cos(a) * math.cos(b)
        y += w * math.cos(a) * math.sin(b)
        z += w * math.sin(a)
        total += w
    if not total:
        return None
    return round(math.degrees(math.atan2(z, math.hypot(x, y))), 3), round(math.degrees(math.atan2(y, x)), 3)


def _km(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(x)))


def _heard_points(kind, row):
    """[(lat, lon, weight)] of what a station delivered in the last day."""
    d = get_db()
    if kind == "ais":
        rs = d.execute("SELECT lat, lon FROM ais_vessels WHERE station_id=%s AND lat IS NOT NULL AND lon IS NOT NULL AND last_seen > now() - interval '1 day'", (row["id"],)).fetchall()
        return [(r["lat"], r["lon"], 1.0) for r in rs]
    if kind == "rid":
        rs = d.execute("SELECT lat, lon FROM rid_drones WHERE station_id=%s AND lat IS NOT NULL AND lon IS NOT NULL AND last_seen > now() - interval '1 day'", (row["id"],)).fetchall()
        return [(r["lat"], r["lon"], 1.0) for r in rs]
    from . import acars, stationauto
    ok, data = acars.call("/messages?" + "station=" + row["station_id"] + "&position=1&hours=24&limit=300")
    if not ok or not isinstance(data, dict):
        return []
    return [(m["lat"], m["lon"], stationauto.weight(m.get("alt_ft") or 0)) for m in data.get("messages", []) if m.get("lat") is not None and m.get("lon") is not None]


def estimate(kind):
    """Give each station of this kind that has no location of its own (or an estimated one) the middle of what it heard. Returns how many were set."""
    k = KINDS[kind]
    d = get_db()
    n = 0
    for r in d.execute(f"SELECT * FROM {k['table']} WHERE lat IS NULL OR loc_source = 'estimated'").fetchall():
        pts = _heard_points(kind, r)
        if len(pts) < cfg_int("other_station_min_positions"):
            continue
        pos = _mean(pts)
        if pos is None or (r["lat"] is not None and _km(r["lat"], r["lon"], pos[0], pos[1]) < MOVE_KM):
            continue
        n += d.execute(f"UPDATE {k['table']} SET lat=%s, lon=%s, loc_source='estimated' WHERE id=%s AND (lat IS NULL OR loc_source = 'estimated')", (pos[0], pos[1], r["id"])).rowcount
        if kind == "ais":
            d.execute("UPDATE ais_stations SET reach_sectors=NULL, reach_km=NULL WHERE id=%s", (r["id"],))
    d.commit()
    return n


def base_name(kind, lat, lon):
    """The automatic name for a station at this place, or None: 'Pine Bluff AIS Station' (nearest port) or 'KLIT Remote ID Station' (nearest airport)."""
    k = KINDS[kind]
    reach = cfg_int("station_auto_airport_miles")
    if k["port"]:
        from . import ports
        near = ports.nearest(lat, lon, 1) if ports.count() else []
        if near and near[0]["miles"] <= reach:
            return f"{near[0]['name']} {k['suffix']}"
    from . import airports as ap, stations as st
    for a in ap.nearest(lat, lon, 25, ap.STATION_TYPES):
        if st.AIRPORT_IDENT_RE.match(a["ident"] or ""):
            return f"{a['ident']} {k['suffix']}" if a["miles"] <= reach else None
    return None


def name_station(kind, rid):
    """Name a station that has no name of its own from where it is. A hidden location gets no name from a place (it would give the area away). True when the name changed."""
    if cfg("station_auto_name") != "1":
        return False
    k = KINDS[kind]
    d = get_db()
    r = d.execute(f"SELECT * FROM {k['table']} WHERE id=%s", (rid,)).fetchone()
    if r is None or not r["name_auto"] or r["lat"] is None or r["privacy"] == "hidden":
        return False
    base = base_name(kind, r["lat"], r["lon"])
    if base is None or r["name"] == base or (r["name"] or "").startswith(base + " "):
        return False
    name, n = base, 1
    while d.execute(f"SELECT 1 FROM {k['table']} WHERE name=%s AND id<>%s", (name, rid)).fetchone():
        n += 1
        name = f"{base} {n}"
    d.execute(f"UPDATE {k['table']} SET name=%s WHERE id=%s AND name_auto", (name, rid))
    d.commit()
    return True


def run(kinds=None):
    """One pass (one web worker, about once a minute): estimate what is missing, then name what is unnamed. `kinds` limits it to some of the services."""
    for kind, k in KINDS.items():
        if kinds and kind not in kinds:
            continue
        if cfg("station_auto_location") == "1":
            estimate(kind)
        if cfg("station_auto_name") == "1":
            for r in get_db().execute(f"SELECT id FROM {k['table']} WHERE name_auto AND lat IS NOT NULL").fetchall():
                name_station(kind, r["id"])


def shown(row):
    """The position to show for a station: (lat, lon) rounded by its privacy level, or None when it has none or is hidden."""
    return privacy.position(row["lat"], row["lon"], row["privacy"])
