"""Feeder protection, now that feeders anywhere in the world may send: rate limits on every upload address, checks for data that cannot be true, and an automatic pause (then ban)
for a station that keeps sending it.

A station is (kind, id): kind is one of KINDS, id is the station's row id, or the feeder's UUID for ADS-B. Everything is kept in the database so every web worker sees the same state.
A "strike" is one finding of implausible data; at most one per `guard_strike_gap_seconds` is counted, so one bad upload cannot ban anyone. Enough strikes inside the window pause the
station; enough pauses ban it (when automatic bans are on). An administrator can release, pause or ban any station on Admin > Feeder Protection, and every change is audited.

ADS-B data does not pass through this site (stations connect straight to the hub), so an ADS-B station that is paused or banned here is taken off the public pages; stopping its
connection at the hub is not done by this module.
"""
import math
import time
from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, jsonify, render_template, request
from flask_login import current_user

from .action_response import action_response
from .admin import permission_required
from .audit import audit
from .db import get_db
from .settings import cfg, cfg_int

bp = Blueprint("guard", __name__)

KINDS = {"adsb": "ADS-B", "ais": "Vessel Traffic (AIS)", "drones": "Drone Remote ID", "sondes": "Radiosondes", "acars": "ACARS", "weather": "Weather", "satimages": "Satellite Pictures"}


def enabled():
    return cfg("guard_enabled") == "1"


def _row(d, kind, station):
    return d.execute("SELECT * FROM guard_stations WHERE kind=%s AND station=%s", (kind, str(station))).fetchone()


def _ensure(d, kind, station):
    d.execute("INSERT INTO guard_stations (kind, station) VALUES (%s,%s) ON CONFLICT (kind, station) DO NOTHING", (kind, str(station)))


def blocked(kind, station):
    """'banned', 'paused' or ''."""
    r = _row(get_db(), kind, station)
    if r is None:
        return ""
    if r["banned"]:
        return "banned"
    if r["paused_until"] and r["paused_until"] > datetime.now(timezone.utc):
        return "paused"
    return ""


def gate(kind, station, items=1):
    """Called by an upload address once the station is known. Returns None to go on, or the (response, status) to answer with. Counts the upload."""
    if not enabled():
        return None
    state = blocked(kind, station)
    if state == "banned":
        return jsonify(error="banned"), 403
    if state == "paused":
        return jsonify(error="paused"), 429
    d = get_db()
    minute = int(time.time() // 60)
    _ensure(d, kind, station)
    r = d.execute("UPDATE guard_stations SET reqs = CASE WHEN minute=%s THEN reqs+1 ELSE 1 END, items = CASE WHEN minute=%s THEN items+%s ELSE %s END, minute=%s "
                  "WHERE kind=%s AND station=%s RETURNING reqs, items", (minute, minute, items, items, minute, kind, str(station))).fetchone()
    d.commit()
    if r["reqs"] > cfg_int("guard_requests_per_minute") or r["items"] > cfg_int("guard_items_per_minute"):
        return jsonify(error="slow_down"), 429
    return None


def strike(kind, station, reason, now=None):
    """Count one finding of implausible data. Returns what happened: '', 'strike', 'paused' or 'banned'."""
    if not enabled():
        return ""
    now = now or time.time()
    d = get_db()
    _ensure(d, kind, station)
    r = d.execute("SELECT * FROM guard_stations WHERE kind=%s AND station=%s FOR UPDATE", (kind, str(station))).fetchone()
    if r["banned"] or (r["paused_until"] and r["paused_until"].timestamp() > now) or now - r["strike_at"] < cfg_int("guard_strike_gap_seconds"):
        d.commit()
        return ""
    fresh = now - r["strike_start"] > cfg_int("guard_strike_window_hours") * 3600
    strikes, start = (1, now) if fresh else (r["strikes"] + 1, r["strike_start"])
    what, pauses, until, banned = "strike", r["pauses"], r["paused_until"], False
    if strikes >= cfg_int("guard_strikes_to_pause"):
        pauses, strikes = pauses + 1, 0
        if cfg("guard_auto_ban") == "1" and pauses >= cfg_int("guard_pauses_to_ban"):
            what, banned = "banned", True
        else:
            what, until = "paused", datetime.fromtimestamp(now, timezone.utc) + timedelta(hours=cfg_int("guard_pause_hours"))
    d.execute("UPDATE guard_stations SET strikes=%s, strike_start=%s, strike_at=%s, pauses=%s, paused_until=%s, banned=%s, reason=%s WHERE kind=%s AND station=%s",
              (strikes, start, now, pauses, until, banned, reason[:300], kind, str(station)))
    d.commit()
    if what != "strike":
        _hide_feeder(d, kind, station, True)
        audit("guard.auto_ban" if banned else "guard.auto_pause", target=f"{kind}:{station}", detail=reason[:300], actor_name="system")
    return what


def check_batch(kind, station, total, bad, reason):
    """One upload or one look at a station: a strike when enough of it is impossible."""
    if bad >= cfg_int("guard_bad_min") and total and 100.0 * bad / total >= cfg_int("guard_bad_percent"):
        return strike(kind, station, f"{reason} ({bad} of {total})")
    return ""


def _hide_feeder(d, kind, station, hide):
    """An ADS-B station that is paused or banned leaves the public pages. Only a flag this module set is taken off again, so a ban made on the Feeders page stays."""
    if kind != "adsb":
        return
    if hide:
        if d.execute("UPDATE feeders SET banned=TRUE WHERE uuid=%s AND NOT banned RETURNING uuid", (station,)).fetchone():
            d.execute("UPDATE guard_stations SET hid_feeder=TRUE WHERE kind='adsb' AND station=%s", (station,))
    elif d.execute("UPDATE guard_stations SET hid_feeder=FALSE WHERE kind='adsb' AND station=%s AND hid_feeder RETURNING station", (station,)).fetchone():
        d.execute("UPDATE feeders SET banned=FALSE WHERE uuid=%s", (station,))
    d.commit()


def set_state(kind, station, action, who="", hours=None):
    """An administrator's release, pause or ban."""
    d = get_db()
    _ensure(d, kind, station)
    if action == "release":
        d.execute("UPDATE guard_stations SET banned=FALSE, paused_until=NULL, strikes=0, pauses=0, reason='' WHERE kind=%s AND station=%s", (kind, str(station)))
    elif action == "pause":
        until = datetime.now(timezone.utc) + timedelta(hours=hours or cfg_int("guard_pause_hours"))
        d.execute("UPDATE guard_stations SET paused_until=%s, banned=FALSE, reason=%s WHERE kind=%s AND station=%s", (until, f"Paused by {who}", kind, str(station)))
    elif action == "ban":
        d.execute("UPDATE guard_stations SET banned=TRUE, paused_until=NULL, reason=%s WHERE kind=%s AND station=%s", (f"Banned by {who}", kind, str(station)))
    d.commit()
    _hide_feeder(d, kind, station, action != "release")


def expire():
    """Give back the ADS-B stations whose pause has run out."""
    d = get_db()
    for r in d.execute("SELECT station FROM guard_stations WHERE kind='adsb' AND hid_feeder AND NOT banned AND (paused_until IS NULL OR paused_until <= now())").fetchall():
        _hide_feeder(d, "adsb", r["station"], False)


# ------------------------------------------------------------------ ADS-B: what the hub heard from each station

def _km(a, b, c, e):
    p1, p2 = math.radians(a), math.radians(c)
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(e - b) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(x)))


def jumped(prev_lat, prev_lon, prev_at, lat, lon, now, max_kmh):
    """True when something would have had to move faster than `max_kmh` to be at (lat, lon) now. Short distances never count (position noise)."""
    if prev_lat is None or prev_lon is None or not prev_at:
        return False
    km = _km(prev_lat, prev_lon, lat, lon)
    return km > 5 and km / (max(now - prev_at, 10) / 3600.0) > max_kmh


def impossible_positions(points, home, max_nm):
    """How many of these aircraft positions are farther from the station than radio reaches. Without a known station position the middle of the points stands in for it."""
    if not points:
        return 0
    if home is None:
        lats = sorted(p[0] for p in points)
        lons = sorted(p[1] for p in points)
        home = (lats[len(lats) // 2], lons[len(lons) // 2])
    return sum(1 for p in points if _km(home[0], home[1], p[0], p[1]) / 1.852 > max_nm)


def check_adsb(heard, positions):
    """heard: {receiver key: set of aircraft addresses with a position}; positions: {address: (lat, lon)}. Only aircraft that one station alone hears are judged, since a position
    shared with other stations cannot be pinned on any of them. Also judges message rates, with a lower ceiling for a station nobody has claimed."""
    if not enabled():
        return
    expire()
    d = get_db()
    from .receivers import receiver_key
    rows = d.execute("SELECT f.uuid, f.owner_id, CASE WHEN f.loc_source IS NULL THEN f.lat END AS lat, CASE WHEN f.loc_source IS NULL THEN f.lon END AS lon, f.online, (SELECT msg_per_s FROM feeder_samples s WHERE s.feeder_uuid=f.uuid ORDER BY ts DESC LIMIT 1) AS rate "
                     "FROM feeders f WHERE f.online AND NOT f.banned").fetchall()
    shared = {}
    for acs in heard.values():
        for a in acs:
            shared[a] = shared.get(a, 0) + 1
    for r in rows:
        uuid = r["uuid"]
        pts = [positions[a] for a in heard.get(receiver_key(uuid), ()) if shared.get(a) == 1 and a in positions]
        if len(pts) >= cfg_int("guard_adsb_min_aircraft"):
            home = (r["lat"], r["lon"]) if r["lat"] is not None and r["lon"] is not None else None
            check_batch("adsb", uuid, len(pts), impossible_positions(pts, home, cfg_int("guard_adsb_max_nm")), "aircraft positions farther away than radio reaches")
        ceiling = cfg_int("guard_adsb_max_msgs" if r["owner_id"] else "guard_adsb_unclaimed_msgs")
        if r["rate"] and ceiling and r["rate"] > ceiling:
            strike("adsb", uuid, f"{r['rate']:.0f} messages a second, over the limit of {ceiling} for {'a claimed' if r['owner_id'] else 'an unclaimed'} station")


# ------------------------------------------------------------------ the admin page

_NAMES = {"ais": "ais_stations", "drones": "rid_stations", "sondes": "sonde_stations", "acars": "acars_stations", "weather": "wx_stations", "satimages": "sat_receivers"}


def _label(d, kind, station):
    if kind == "adsb":
        r = d.execute("SELECT f.station_id, f.name, u.username FROM feeders f LEFT JOIN users u ON u.id=f.owner_id WHERE f.uuid=%s", (station,)).fetchone()
        return ((r["station_id"] or r["name"] or station[:8]), r["username"] or "unclaimed") if r else (station[:8], "")
    table = _NAMES.get(kind)
    if not table or not station.isdigit():
        return station, ""
    r = d.execute(f"SELECT to_jsonb(t) AS j, u.username FROM {table} t LEFT JOIN users u ON u.id=t.owner_id WHERE t.id=%s", (int(station),)).fetchone()
    if r is None:
        return f"station {station}", ""
    j = r["j"]
    return (j.get("name") or j.get("station_id") or j.get("callsign") or f"station {station}"), r["username"] or ""


def listing():
    d = get_db()
    now = datetime.now(timezone.utc)
    out = []
    for r in d.execute("SELECT * FROM guard_stations WHERE banned OR paused_until > now() OR strikes > 0 OR pauses > 0 ORDER BY banned DESC, paused_until DESC NULLS LAST, strike_at DESC LIMIT 500").fetchall():
        name, owner = _label(d, r["kind"], r["station"])
        state = "banned" if r["banned"] else "paused" if r["paused_until"] and r["paused_until"] > now else "watched"
        out.append(dict(r, name=name, owner=owner, state=state, kind_label=KINDS.get(r["kind"], r["kind"])))
    return out


def held_count():
    return get_db().execute("SELECT COUNT(*) AS n FROM guard_stations WHERE banned OR paused_until > now()").fetchone()["n"]


def _ctx():
    return {"rows": listing(), "on": enabled(), "active": "guard"}


@bp.route("/admin/feeder-protection")
@permission_required("manage_feeders")
def page():
    return render_template("admin_guard.html", **_ctx())


@bp.route("/admin/feeder-protection/<kind>/<station>/<action>", methods=["POST"])
@permission_required("manage_feeders")
def act(kind, station, action):
    if kind not in KINDS or action not in ("release", "pause", "ban") or len(station) > 64:
        abort(404)
    set_state(kind, station, action, current_user.username)
    audit("guard." + action, target=f"{kind}:{station}")
    msg = {"release": "Released. The station may send again.", "pause": "Paused.", "ban": "Banned."}[action]
    return action_response(True, msg, redirect_endpoint="guard.page", fragment_template="partials/_admin_guard.html", fragment_context=_ctx())
