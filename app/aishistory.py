"""Vessel history: the trips of a vessel, a list of the vessels heard in a period, downloads of a track (CSV, GeoJSON, KML, GPX) and the Replay of past traffic.
It reads the same trail table the vessel pages draw (ais_positions), kept for `ais_keep_hours`."""
import csv
import io
import json
import math
from datetime import datetime, timezone
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from flask import Blueprint, Response, abort, jsonify, redirect, render_template, request
from flask_login import current_user, login_required

from . import aisdecode
from .db import get_db
from .settings import cfg, cfg_int

bp = Blueprint("aishistory", __name__)
FORMATS = {"csv": "text/csv", "geojson": "application/geo+json", "kml": "application/vnd.google-earth.kml+xml", "gpx": "application/gpx+xml"}
CREDIT = "ArkSignal, the positions were broadcast by the vessel over AIS and heard by this network's receivers"


def _need():
    from .ais import _need as n
    n()


def _km(a, b):
    r = math.pi / 180
    h = math.sin((b[0] - a[0]) * r / 2) ** 2 + math.cos(a[0] * r) * math.cos(b[0] * r) * math.sin((b[1] - a[1]) * r / 2) ** 2
    return 12742.0 * math.asin(math.sqrt(h))


def _hidden(mmsi):
    return get_db().execute("SELECT 1 FROM ais_hidden WHERE mmsi=%s", (mmsi,)).fetchone() is not None


def positions(mmsi, start=None, end=None):
    """[(datetime, lat, lon, speed, course)] oldest first, for the time kept."""
    q, p = "SELECT ts, lat, lon, speed, course FROM ais_positions WHERE mmsi=%s", [mmsi]
    if start:
        q += " AND ts >= %s"; p.append(start)
    if end:
        q += " AND ts <= %s"; p.append(end)
    return [(r["ts"], r["lat"], r["lon"], r["speed"], r["course"]) for r in get_db().execute(q + " ORDER BY ts", p).fetchall()]


def trips(pts):
    """A vessel's positions split into trips wherever it was not heard for `ais_trip_gap_hours`. Newest first, each {start, end, n, km, max_kt, first, last, pts}."""
    gap = cfg_int("ais_trip_gap_hours") * 3600
    out, cur = [], []
    for p in pts:
        if cur and (p[0] - cur[-1][0]).total_seconds() > gap:
            out.append(cur); cur = []
        cur.append(p)
    if cur:
        out.append(cur)
    res = []
    for t in out:
        km = sum(_km((a[1], a[2]), (b[1], b[2])) for a, b in zip(t, t[1:]))
        sp = [x[3] for x in t if x[3] is not None and x[3] < 102]
        res.append({"start": t[0][0], "end": t[-1][0], "n": len(t), "km": km, "max_kt": max(sp) if sp else None, "first": (t[0][1], t[0][2]), "last": (t[-1][1], t[-1][2]), "pts": t})
    return res[::-1]


# ------------------------------------------------------------------ downloads

def _left():
    from .flightexport import _left as left
    return left()


@bp.route("/ais/<int:mmsi>/track.<fmt>")
@login_required
def track(mmsi, fmt):
    _need()
    from .flightexport import _log
    if fmt not in FORMATS or cfg("export_enabled") != "1":
        abort(404)
    if _hidden(mmsi):
        abort(404)
    if _left() <= 0:
        return Response(f"You have used your {cfg_int('export_per_day')} downloads for the last 24 hours. Try again later.", status=429, mimetype="text/plain")
    try:
        start = datetime.fromtimestamp(float(request.args["from"]), timezone.utc) if request.args.get("from") else None
        end = datetime.fromtimestamp(float(request.args["to"]), timezone.utc) if request.args.get("to") else None
    except (ValueError, OverflowError, OSError):
        abort(400)
    pts = positions(mmsi, start, end)
    if not pts:
        abort(404)
    v = get_db().execute("SELECT name FROM ais_vessels WHERE mmsi=%s", (mmsi,)).fetchone()
    name = (v["name"] if v and v["name"] else str(mmsi))
    iso = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if fmt == "csv":
        buf = io.StringIO(); w = csv.writer(buf)
        w.writerow(["time_utc", "latitude", "longitude", "speed_kt", "course_deg"])
        for p in pts:
            w.writerow([iso(p[0]), p[1], p[2], "" if p[3] is None else p[3], "" if p[4] is None else p[4]])
        buf.write("# " + CREDIT + "\n")
        body = buf.getvalue()
    elif fmt == "geojson":
        body = json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"mmsi": mmsi, "name": name, "start_utc": iso(pts[0][0]), "end_utc": iso(pts[-1][0]), "credit": CREDIT},
                                                                    "geometry": {"type": "LineString", "coordinates": [[p[2], p[1]] for p in pts]}}]})
    elif fmt == "kml":
        coords = " ".join(f"{p[2]},{p[1]},0" for p in pts)
        body = ('<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>' + escape(name) + "</name><description>" + escape(CREDIT) + "</description>"
                f"<Placemark><name>{escape(name)}</name><LineString><tessellate>1</tessellate><coordinates>{coords}</coordinates></LineString></Placemark></Document></kml>\n")
    else:
        seg = "".join(f'<trkpt lat="{p[1]}" lon="{p[2]}"><time>{iso(p[0])}</time></trkpt>' for p in pts)
        body = ('<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="ArkSignal" xmlns="http://www.topografix.com/GPX/1/1"><metadata><desc>' + escape(CREDIT) + f"</desc></metadata><trk><name>{escape(name)}</name><trkseg>{seg}</trkseg></trk></gpx>\n")
    _log("ais-track", len(pts), f"{fmt}, {mmsi}")
    return Response(body, mimetype=FORMATS[fmt], headers={"Content-Disposition": f'attachment; filename="vessel-{mmsi}-{iso(pts[0][0])[:10]}.{fmt}"', "X-Export-Rows": str(len(pts)), "Cache-Control": "no-store"})


# ------------------------------------------------------------------ the list of vessels heard in a period

def history_rows(hours, q=""):
    qs = "%" + q.lower() + "%"
    return get_db().execute(
        "SELECT p.mmsi, v.name, v.callsign, v.imo, v.ship_type, MIN(p.ts) AS first, MAX(p.ts) AS last, COUNT(*) AS n FROM ais_positions p JOIN ais_vessels v ON v.mmsi = p.mmsi "
        "WHERE p.ts > now() - make_interval(hours => %s) AND p.mmsi NOT IN (SELECT mmsi FROM ais_hidden) AND (%s = '%%%%' OR lower(v.name) LIKE %s OR v.mmsi::text LIKE %s OR lower(v.callsign) LIKE %s) "
        "GROUP BY p.mmsi, v.name, v.callsign, v.imo, v.ship_type ORDER BY MAX(p.ts) DESC LIMIT 500", (hours, qs, qs, qs, qs)).fetchall()


def _hours_arg():
    keep = cfg_int("ais_keep_hours")
    h = request.args.get("hours", "")
    return min(int(h), keep) if h.isdigit() and int(h) > 0 else min(24, keep)


@bp.route("/ais/history")
def history_page():
    _need()
    from .ais import CATEGORIES
    hours, q = _hours_arg(), " ".join(request.args.get("q", "").split())[:60]
    rows = history_rows(hours, q)
    choices = [h for h in (1, 6, 24, 72, 168, 336, 720) if h <= cfg_int("ais_keep_hours")] or [cfg_int("ais_keep_hours")]
    vs = [{"mmsi": r["mmsi"], "name": r["name"] or "", "callsign": r["callsign"] or "", "type_name": aisdecode.ship_type_name(r["ship_type"]), "cat": aisdecode.category(r["ship_type"]), "first": r["first"], "last": r["last"], "n": r["n"]} for r in rows]
    return render_template("ais_history.html", rows=vs, hours=hours, q=q, choices=choices, cats=CATEGORIES, keep=cfg_int("ais_keep_hours"), export=cfg("export_enabled") == "1", signed_in=current_user.is_authenticated)


@bp.route("/ais/history/export.csv")
@login_required
def history_export():
    _need()
    from .flightexport import _log
    if cfg("export_enabled") != "1":
        abort(404)
    if _left() <= 0:
        return Response("You have used your downloads for the last 24 hours. Try again later.", status=429, mimetype="text/plain")
    rows = history_rows(_hours_arg(), " ".join(request.args.get("q", "").split())[:60])
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(["mmsi", "name", "call_sign", "imo", "kind", "first_heard_utc", "last_heard_utc", "positions"])
    for r in rows:
        w.writerow([r["mmsi"], r["name"] or "", r["callsign"] or "", r["imo"] or "", aisdecode.ship_type_name(r["ship_type"]), r["first"].strftime("%Y-%m-%dT%H:%M:%SZ"), r["last"].strftime("%Y-%m-%dT%H:%M:%SZ"), r["n"]])
    buf.write("# " + CREDIT + "\n")
    _log("ais-history", len(rows), f"csv, {_hours_arg()} h")
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": 'attachment; filename="vessel-history.csv"', "Cache-Control": "no-store"})


# ------------------------------------------------------------------ the Replay

@bp.route("/ais/replay")
def replay_page():
    """The Replay is a mode of the Vessel Traffic Map, like the aircraft Replay is of the Live Map: this address opens the map in it (old links and the trip Replay links keep working)."""
    _need()
    q = request.args
    p = {"replay": str(int(float(q.get("start") or 0)) or 1), "replaySpeed": "60"}
    if q.get("mmsi", "").isdigit():
        p["mmsi"] = q["mmsi"]
    return redirect("/ais/map?" + urlencode(p))


@bp.route("/api/ais/heat.json")
def heat_data():
    """The positions of one UTC day (or part of it) added up on a grid, for the heat map: the same answer as /api/history/heat.json, cells = [[lat, lon, count], ...] at cell centers."""
    _need()
    from .histchunks import cell_degrees

    def num(name):
        v = request.args.get(name, "")
        try:
            return float(v) if v != "" else None
        except ValueError:
            abort(400)
    try:
        day = datetime.fromisoformat(request.args.get("day", "")).replace(tzinfo=timezone.utc)
    except ValueError:
        abort(400)
    z = max(2, min(14, int(num("z") or 8)))
    lo, hi = day.timestamp(), day.timestamp() + 86400
    since, until = num("since"), num("until")
    if since is not None:
        lo = max(lo, since)
    if until is not None:
        hi = min(hi, until)
    cell = cell_degrees(z)
    s, w, n, e = (num(k) for k in ("south", "west", "north", "east"))
    box, par = "", []
    if None not in (s, w, n, e):
        box, par = " AND p.lat BETWEEN %s AND %s AND p.lon BETWEEN %s AND %s", [s - cell, n + cell, w - cell, e + cell]
    rows = get_db().execute("SELECT floor((p.lat+90)/%s)::int AS r, floor((p.lon+180)/%s)::int AS c, count(*) AS n FROM ais_positions p WHERE p.ts >= to_timestamp(%s) AND p.ts < to_timestamp(%s) "
                            "AND p.mmsi NOT IN (SELECT mmsi FROM ais_hidden)" + box + " GROUP BY 1, 2", [cell, cell, lo, hi] + par).fetchall()
    out = [[round((r["r"] + .5) * cell - 90, 5), round((r["c"] + .5) * cell - 180, 5), r["n"]] for r in rows]
    limit = max(1000, cfg_int("heat_max_cells"))
    truncated = len(out) > limit
    if truncated:
        out.sort(key=lambda c: -c[2])
        out = out[:limit]
    resp = jsonify({"day": day.date().isoformat(), "z": z, "cell": cell, "found": 1 if rows else 0, "asked": 1, "truncated": truncated, "cells": out})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/api/ais/replay.json")
def replay_data():
    """Positions of every vessel in a window, compact: vessels {mmsi: [name, category]}, pts [[mmsi, seconds from the start, lat, lon, course]] in time order."""
    _need()
    from .ais import CATEGORIES
    now = datetime.now(timezone.utc).timestamp()
    keep = cfg_int("ais_keep_hours") * 3600
    try:
        start = float(request.args.get("start", now - 3600))
        hours = float(request.args.get("hours", 1))
    except ValueError:
        abort(400)
    hours = max(0.1, min(hours, cfg_int("ais_replay_max_hours")))
    start = max(start, now - keep)
    end = min(start + hours * 3600, now)
    mmsi = request.args.get("mmsi", "")
    extra, par = ("", [])
    if mmsi.isdigit():
        extra, par = " AND p.mmsi=%s", [int(mmsi)]
    cap = cfg_int("ais_replay_max_points")
    rows = get_db().execute("SELECT p.mmsi, EXTRACT(EPOCH FROM p.ts)::float8 AS t, p.lat, p.lon, p.course FROM ais_positions p WHERE p.ts >= to_timestamp(%s) AND p.ts < to_timestamp(%s) "
                            "AND p.mmsi NOT IN (SELECT mmsi FROM ais_hidden)" + extra + " ORDER BY p.ts LIMIT %s", [start, end] + par + [cap + 1]).fetchall()
    cut = len(rows) > cap
    rows = rows[:cap]
    ids = sorted({r["mmsi"] for r in rows})
    info = {}
    if ids:
        for v in get_db().execute("SELECT mmsi, name, ship_type FROM ais_vessels WHERE mmsi = ANY(%s)", (ids,)).fetchall():
            info[v["mmsi"]] = [v["name"] or "", aisdecode.category(v["ship_type"])]
    return jsonify({"start": start, "end": end, "now": now, "oldest": now - keep, "cut": cut, "colors": {k: c[1] for k, c in CATEGORIES.items()}, "vessels": {str(k): info.get(k, ["", "unknown"]) for k in ids},
                    "pts": [[r["mmsi"], round(r["t"] - start, 1), round(r["lat"], 5), round(r["lon"], 5), None if r["course"] is None else round(r["course"])] for r in rows]})
