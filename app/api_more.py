"""The v1 API for vessels (AIS), ports, ACARS, Remote ID drones, the aircraft messages-heard list, radiosonde receiving stations, airports and hospitals: what the website's pages show for them, as JSON
(see apikeys.py for keys, limits and the switches, and api_radio.py for the others). Each endpoint wraps the same function the page or the page's own data feed uses, so the site and the API never disagree.
Lists page with ?limit= and ?offset= where they can be long; a vessel an administrator hid is not here, as it is not on the site."""
from flask import Blueprint, abort, jsonify, request

from .apikeys import keyed
from .db import get_db
from .settings import cfg, cfg_int

bp = Blueprint("apimore", __name__)

# (endpoint key in apikeys.ENDPOINTS, address, what it takes, what it returns): printed on /api/docs
REFERENCE = [
    ("ais", "/api/v1/ais/vessels", "", "Every vessel heard lately: position, course, speed, name, call sign, IMO, type, destination and which station heard it last."),
    ("ais", "/api/v1/ais/vessels/<mmsi>", "hours", "One vessel with everything known about it and its trail (hours limits how far back, up to what the site keeps)."),
    ("ais", "/api/v1/ais/vessels/<mmsi>/trips", "from, to, points=1", "A vessel's travel history split into trips (start, end, positions, distance, top speed); points=1 adds every position."),
    ("ais", "/api/v1/ais/history", "hours, q", "Vessel History: every vessel heard in a period with its first and last time and how many positions."),
    ("ais", "/api/v1/ais/replay", "start, hours, mmsi", "The positions for Vessel Replay: [mmsi, seconds from the start, lat, lon, course] for a window of time."),
    ("ais", "/api/v1/ais/feeders", "", "The AIS receiving stations with their public position, status, and how far they have heard."),
    ("ais", "/api/v1/ais/ports", "q, country, limit, offset", "The Ports list (UN/LOCODE): name, country, location code, position and functions."),
    ("acars", "/api/v1/acars/messages", "the filters of the ACARS page", "The latest ACARS, VDL2 and HFDL messages."),
    ("acars", "/api/v1/acars/positions", "", "Where aircraft last reported themselves by ACARS, ADS-C or HFDL."),
    ("acars", "/api/v1/acars/stats", "", "The numbers at the top of the ACARS page."),
    ("acars", "/api/v1/acars/stations", "", "The public ACARS stations with their public position and status."),
    ("drones", "/api/v1/drones", "", "Every Remote ID drone heard lately."),
    ("drones", "/api/v1/drones/<id>", "", "One drone with its trail."),
    ("flights", "/api/v1/flights/<hex>/heard", "", "Who heard an aircraft just now: the public feeders that heard it, most recent first, and how many messages it has sent."),
    ("sondes", "/api/v1/sondes/stations", "", "The radiosonde receiving stations as their owners show them, with how far each has heard a balloon."),
    ("places", "/api/v1/airports", "south, west, north, east", "Airports inside a map view."),
    ("places", "/api/v1/hospitals", "south, west, north, east", "Hospitals inside a map view."),
]


def _page(rows, key, extra=None):
    try:
        limit = min(max(int(request.args.get("limit", 500)), 1), 5000)
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError:
        limit, offset = 500, 0
    out = {key: rows[offset:offset + limit], "total": len(rows), "limit": limit, "offset": offset}
    out.update(extra or {})
    return jsonify(out)


def _iso(v):
    return v.isoformat() if hasattr(v, "isoformat") else v


# ------------------------------------------------------------------ vessels and ports

@bp.route("/api/v1/ais/vessels")
@keyed("ais")
def ais_vessels():
    from . import ais
    return ais.api_vessels()


@bp.route("/api/v1/ais/vessels/<int:mmsi>")
@keyed("ais")
def ais_vessel(mmsi):
    from . import ais, aishistory
    aishistory._need()
    if aishistory._hidden(mmsi):
        abort(404)
    return ais.api_vessel(mmsi)


@bp.route("/api/v1/ais/vessels/<int:mmsi>/trips")
@keyed("ais")
def ais_trips(mmsi):
    from datetime import datetime, timezone
    from . import aishistory as ah
    ah._need()
    if ah._hidden(mmsi):
        abort(404)

    def when(name):
        v = request.args.get(name, "")
        try:
            return datetime.fromtimestamp(float(v), timezone.utc) if v else None
        except (ValueError, OverflowError, OSError):
            return None
    pts = ah.positions(mmsi, when("from"), when("to"))
    out = []
    for t in ah.trips(pts):
        row = {"start": _iso(t["start"]), "end": _iso(t["end"]), "positions": t["n"], "km": round(t["km"], 1), "max_kt": t["max_kt"], "first": t["first"], "last": t["last"]}
        if request.args.get("points") == "1":
            row["points"] = [[_iso(p[0]), p[1], p[2], p[3], p[4]] for p in t["pts"]]
        out.append(row)
    return jsonify({"mmsi": mmsi, "trips": out, "gap_hours": cfg_int("ais_trip_gap_hours")})


@bp.route("/api/v1/ais/history")
@keyed("ais")
def ais_history():
    from . import aishistory as ah
    ah._need()
    q = request.args.get("q", "").strip()[:40]
    rows = [{"mmsi": r["mmsi"], "name": r["name"], "callsign": r["callsign"], "imo": r["imo"], "ship_type": r["ship_type"], "first": _iso(r["first"]), "last": _iso(r["last"]), "positions": r["n"]}
            for r in ah.history_rows(ah._hours_arg(), q)]
    return _page(rows, "vessels")


@bp.route("/api/v1/ais/replay")
@keyed("ais")
def ais_replay():
    from . import aishistory as ah
    return ah.replay_data()


@bp.route("/api/v1/ais/feeders")
@keyed("ais")
def ais_feeders():
    from . import ais
    return ais.api_stations()


@bp.route("/api/v1/ais/ports")
@keyed("ais")
def ais_ports():
    from . import ports as pt
    from . import ais
    ais._need()
    try:
        limit = min(max(int(request.args.get("limit", 100)), 1), 1000)
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError:
        limit, offset = 100, 0
    rows, total = pt.search(request.args.get("q", "").strip()[:60], request.args.get("country", "").strip().upper()[:2], limit, offset)
    return jsonify({"ports": [{k: _iso(v) for k, v in dict(r).items()} for r in rows], "total": total, "limit": limit, "offset": offset, "credit": "UN/LOCODE (UNECE), republished by datahub.io"})


# ------------------------------------------------------------------ ACARS and Remote ID

@bp.route("/api/v1/acars/messages")
@keyed("acars")
def acars_messages():
    from . import acars_views
    return acars_views.api_messages()


@bp.route("/api/v1/acars/positions")
@keyed("acars")
def acars_positions():
    from . import acars_views
    return acars_views.api_positions()


@bp.route("/api/v1/acars/stats")
@keyed("acars")
def acars_stats():
    from . import acars_views
    return acars_views.api_stats()


@bp.route("/api/v1/acars/stations")
@keyed("acars")
def acars_stations():
    from . import acars, privacy
    if not acars.enabled():
        abort(404)
    rows = []
    for r in acars.public_stations():
        p = acars.shown_position(r)
        rows.append({"id": r["station_id"], "name": r["name"], "lat": p[0] if p else None, "lon": p[1] if p else None, "radius_m": privacy.radius_m(r["privacy"]) if p else None,
                     "online": bool(acars.is_online(r)), "messages": r.get("messages")})
    return _page(rows, "stations")


@bp.route("/api/v1/drones")
@keyed("drones")
def drones_list():
    from . import drones
    return drones.api_drones()


@bp.route("/api/v1/drones/<did>")
@keyed("drones")
def drones_one(did):
    from . import drones
    return drones.api_drone(did)


# ------------------------------------------------------------------ flights, balloons and places

@bp.route("/api/v1/flights/<hexid>/heard")
@keyed("flights")
def flight_heard(hexid):
    from . import live
    return live.aircraft_heard(hexid)


@bp.route("/api/v1/sondes/stations")
@keyed("sondes")
def sonde_stations():
    from . import sondes_views
    return sondes_views.api_stations()


@bp.route("/api/v1/airports")
@keyed("places")
def airports():
    from . import live
    return live.api_airports()


@bp.route("/api/v1/hospitals")
@keyed("places")
def hospitals():
    from . import hospitals as hp
    return hp.api_hospitals()
