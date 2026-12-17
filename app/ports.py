"""Ports: the places UN/LOCODE marks as ports (sea, river and lake), for the Ports list and to name and place vessel stations.

Source: the UN/LOCODE code list (UNECE), as republished by the datahub.io "un-locode" dataset. Columns used: Country, Location, Name, NameWoDiacritics, Subdivision, Status,
Function (eight characters; the first is 1 for a port) and Coordinates ("4230N 00131E": degrees and minutes, no sign). A place without coordinates is left out.
"""
import csv
import io
import re
import urllib.request
from datetime import datetime, timezone

from .db import get_db
from .settings import cfg, set_setting, get_setting

_COORD = re.compile(r"^(\d{2})(\d{2})([NS]) (\d{3})(\d{2})([EW])$")


def parse_coordinates(text):
    """(lat, lon) from a UN/LOCODE coordinate such as '4230N 00131E', or None."""
    m = _COORD.match((text or "").strip())
    if not m:
        return None
    lat = int(m.group(1)) + int(m.group(2)) / 60
    lon = int(m.group(4)) + int(m.group(5)) / 60
    if m.group(3) == "S":
        lat = -lat
    if m.group(6) == "W":
        lon = -lon
    if lat > 90 or lon > 180:
        return None
    return round(lat, 4), round(lon, 4)


def _download(timeout=180):
    req = urllib.request.Request(cfg("ports_source_url"), headers={"User-Agent": "adsb-portal"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return list(csv.DictReader(io.StringIO(r.read().decode("utf-8-sig"))))


def import_ports(rows=None):
    """Replace the ports with the current list. `rows` (the code list as dictionaries) is for tests; normally the file is downloaded. Returns the count."""
    rows = rows if rows is not None else _download()
    out = []
    for r in rows:
        if (r.get("Function") or "")[:1] != "1" or not r.get("Location"):
            continue
        pos = parse_coordinates(r.get("Coordinates"))
        if pos is None:
            continue
        out.append((r["Country"].upper(), r["Location"].upper(), (r.get("NameWoDiacritics") or r.get("Name") or "").strip(), (r.get("Subdivision") or "").strip() or None, pos[0], pos[1]))
    if not out:
        raise ValueError("The downloaded list has no ports with a position.")
    d = get_db()
    d.execute("TRUNCATE ports RESTART IDENTITY")
    with d.cursor() as cur:
        cur.executemany("INSERT INTO ports (country, location, name, subdivision, lat, lon) VALUES (%s,%s,%s,%s,%s,%s)", out)
    d.commit()
    set_setting("ports_last_import", datetime.now(timezone.utc).isoformat())
    return len(out)


def count():
    return get_db().execute("SELECT COUNT(*) AS n FROM ports").fetchone()["n"]


def search(q="", country="", limit=100, offset=0):
    clauses, params = [], []
    if country:
        clauses.append("country = %s")
        params.append(country)
    if q:
        clauses.append("(name ILIKE %s OR location ILIKE %s OR country || location ILIKE %s)")
        params += [f"%{q}%"] * 3
    w = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    d = get_db()
    total = d.execute(f"SELECT COUNT(*) AS n FROM ports{w}", params).fetchone()["n"]
    home = cfg("home_country").strip().upper()
    rows = d.execute(f"SELECT * FROM ports{w} ORDER BY (country = %s) DESC, name, id LIMIT %s OFFSET %s", params + [home, limit, offset]).fetchall()
    return rows, total


def countries():
    return [r["country"] for r in get_db().execute("SELECT country FROM ports GROUP BY country ORDER BY country").fetchall()]


def nearest(lat, lon, limit=5):
    """Closest ports to a point, with the distance in statute miles (haversine), nearest first."""
    for pad in (3, 15, 180):
        rows = get_db().execute(
            "SELECT *, 3958.8 * 2 * asin(sqrt(least(1.0, power(sin(radians(lat - %(lat)s) / 2), 2) + "
            "cos(radians(%(lat)s)) * cos(radians(lat)) * power(sin(radians(lon - %(lon)s) / 2), 2)))) AS miles "
            "FROM ports WHERE lat BETWEEN %(lat)s - %(pad)s AND %(lat)s + %(pad)s ORDER BY miles LIMIT %(limit)s",
            {"lat": lat, "lon": lon, "limit": limit, "pad": pad}).fetchall()
        if pad == 180 or (len(rows) == limit and rows[-1]["miles"] <= pad * 69):
            return rows


def status():
    return {"count": count(), "last": get_setting("ports_last_import")}
