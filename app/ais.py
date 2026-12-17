"""Vessel traffic: the ships, barges, tugs and boats, anywhere in the world, that members' own AIS receivers hear.

AIS is the radio beacon that every commercial vessel, and many pleasure boats, send a few times a minute: who it is (a nine-digit MMSI number and a name), where it is, how fast and which way, what it is and
where it is going. A member with an AIS-catcher or rtl_ais receiver near water sends the sentences it decodes to a private address on this site (`/ais/push/<key>`, normally through the small bridge
script `static/ais_bridge.py`); the site decodes them itself (`aisdecode.py`), keeps each vessel's newest position and details, a short trail, and shows them on a list, a map and a page for each vessel.

The data is what vessels broadcast openly; nothing else is added. Administrators can hide a vessel on request (the takedown list) and everything a member adds, switches off or deletes is in the audit log."""
import hashlib
import gzip
import io
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, jsonify, render_template, request
from flask_login import current_user, login_required

from . import geo, stationloc
from . import aisdecode, csrf, guard, vault, weather
from .action_response import action_response
from .admin import permission_required
from .audit import audit
from .clientip import client_ip
from .cache import cached
from .db import get_db
from .settings import cfg, cfg_int, map_area

bp = Blueprint("ais", __name__)

CATEGORIES = {"tow": ("Towboats and tugs", "#ffb454"), "cargo": ("Cargo ships", "#4fb3ff"), "tanker": ("Tankers", "#ff6b6b"), "passenger": ("Passenger vessels", "#c58bff"),
              "pleasure": ("Pleasure craft and sailing", "#3ee6a8"), "fishing": ("Fishing", "#8fe36e"), "service": ("Service, pilot, rescue and law enforcement", "#ffd24f"), "other": ("Other", "#9fb0c8"),
              "unknown": ("Type not stated", "#7b8794")}
CREDIT = "Positions and details are what vessels broadcast over AIS, received by members' own receivers"
_asm, _trail, _state = {}, {}, {"cleaned": 0.0}


def enabled():
    return cfg("ais_enabled") == "1"


def _need():
    if not enabled():
        abort(404)


def token_hash(token):
    return hashlib.sha256(("ais\0" + token).encode()).hexdigest()


def _area():
    try:
        s, w, n, e = (float(x) for x in cfg("ais_area").split(","))
        return s, w, n, e
    except ValueError:
        return -90.0, -180.0, 90.0, 180.0


def _hidden():
    return {r["mmsi"] for r in get_db().execute("SELECT mmsi FROM ais_hidden").fetchall()}


def counts():
    d = get_db()
    r = d.execute("SELECT COUNT(*) FILTER (WHERE last_seen > now() - make_interval(mins => %s) AND lat IS NOT NULL) AS now, COUNT(*) FILTER (WHERE last_seen > now() - interval '24 hours') AS day, COUNT(*) AS total "
                  "FROM ais_vessels WHERE mmsi NOT IN (SELECT mmsi FROM ais_hidden)", (cfg_int("ais_underway_minutes"),)).fetchone()
    s = d.execute("SELECT COUNT(*) AS n, COUNT(*) FILTER (WHERE enabled AND last_report > now() - interval '24 hours') AS active, COUNT(*) FILTER (WHERE enabled AND last_report IS NULL) AS silent FROM ais_stations").fetchone()
    return {"now": r["now"], "day": r["day"], "total": r["total"], "stations": s["n"], "active": s["active"], "silent": s["silent"]}


# ------------------------------------------------------------------ taking what a receiver sends

def _ship_json(s):
    """One vessel from AIS-catcher's JSON output, in the same fields the decoder gives."""
    try:
        m = int(s.get("mmsi"))
    except (TypeError, ValueError):
        return None
    out = {"mmsi": m, "type": 0}
    lat, lon = s.get("lat"), s.get("lon")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and lat != 91 and lon != 181 and -90 <= lat <= 90 and -180 <= lon <= 180:
        out.update(lat=float(lat), lon=float(lon))
        for k_in, k_out in (("speed", "speed"), ("course", "course"), ("heading", "heading"), ("status", "status")):
            v = s.get(k_in)
            if isinstance(v, (int, float)) and not (k_out == "heading" and v == 511) and not (k_out == "speed" and v >= 102.3) and not (k_out == "course" and v >= 360):
                out[k_out] = v
    for k_in, k_out in (("shipname", "name"), ("callsign", "callsign"), ("destination", "destination")):
        if isinstance(s.get(k_in), str) and s[k_in].strip():
            out[k_out] = " ".join(s[k_in].replace("@", " ").split())[:30]
    for k in ("imo", "to_bow", "to_stern", "to_port", "to_starboard"):
        if isinstance(s.get(k), int) and s[k] > 0:
            out[k] = s[k]
    if isinstance(s.get("shiptype"), int) and s["shiptype"] > 0:
        out["ship_type"] = s["shiptype"]
    if isinstance(s.get("draught"), (int, float)) and s["draught"] > 0:
        out["draught"] = float(s["draught"])
    return out


def _messages(body, ctype, asm, now):
    """The decoded messages in a posted body: NMEA lines (text), a JSON list of NMEA strings, {"msgs": [...]} or AIS-catcher's {"ships": [...]}."""
    msgs, lines = [], []
    text = body.decode("utf-8", "replace")
    data = None
    if text.lstrip()[:1] in "[{":
        try:
            data = json.loads(text)
        except ValueError:
            data = None
    if data is None:
        lines = text.splitlines()
    elif isinstance(data, list):
        lines = [x for x in data if isinstance(x, str)]
        msgs += [m for m in (_ship_json(x) for x in data if isinstance(x, dict)) if m]
    elif isinstance(data, dict):
        for key in ("msgs", "nmea", "sentences", "lines"):
            if isinstance(data.get(key), list):
                lines += [x for x in data[key] if isinstance(x, str)]
        if isinstance(data.get("msgs"), list):   # AIS-catcher's own -H feed: objects with an "nmea" list and the decoded fields
            for o in data["msgs"]:
                if not isinstance(o, dict):
                    continue
                nm = [x for x in (o.get("nmea") or []) if isinstance(x, str)] if isinstance(o.get("nmea"), list) else []
                if nm:
                    lines += nm
                else:
                    m = _ship_json(o)
                    if m:
                        msgs.append(m)
        if isinstance(data.get("ships"), list):
            msgs += [m for m in (_ship_json(x) for x in data["ships"] if isinstance(x, dict)) if m]
    for ln in lines[:cfg_int("ais_max_batch")]:
        m = asm.feed(ln, now)
        if m:
            msgs.append(m)
    return msgs, len(lines)


def _store(d, station_id, msgs, now, seen=None):
    """Fold the messages of one batch into one position and one set of details per vessel, then write them."""
    south, west, north, east = _area()
    hidden = _hidden()
    by = {}
    for m in msgs:
        mmsi = m["mmsi"]
        if not 100000000 <= mmsi <= 799999999 or mmsi in hidden:
            continue
        v = by.setdefault(mmsi, {"n": 0})
        v["n"] += 1
        pos_keys = ("lat", "lon", "speed", "course", "heading", "status")
        if m.get("type") in (1, 2, 3, 18, 19) or "lat" in m:   # a position report: kept only when it has a place inside the area
            lat, lon = m.get("lat"), m.get("lon")
            if lat is None or lon is None or not (south <= lat <= north and west <= lon <= east):
                m = {k: val for k, val in m.items() if k not in pos_keys}
        for k, val in m.items():
            if k in ("type", "mmsi", "cls") or val in (None, ""):
                continue
            v[k] = val
    stored = 0
    for mmsi, v in by.items():
        n = v.pop("n")
        if "lat" in v and "lon" not in v:
            v.pop("lat")
        if "lon" in v and "lat" not in v:
            v.pop("lon")
        if "lat" in v:
            prev = d.execute("SELECT lat, lon, pos_at, station_id FROM ais_vessels WHERE mmsi=%s", (mmsi,)).fetchone()
            bad = guard.enabled() and prev is not None and prev["station_id"] == station_id and guard.jumped(prev["lat"], prev["lon"], prev["pos_at"], v["lat"], v["lon"], now, cfg_int("guard_ship_max_knots") * 1.852)
            if seen is not None:
                seen["positions"] += 1
                seen["bad"] += 1 if bad else 0
                if not bad:
                    seen.setdefault("pts", []).append((v["lat"], v["lon"]))
            if bad:
                for k in ("lat", "lon", "speed", "course", "heading", "status"):
                    v.pop(k, None)
        cols = [c for c in ("lat", "lon", "speed", "course", "heading", "status", "name", "callsign", "imo", "ship_type", "to_bow", "to_stern", "to_port", "to_starboard", "draught", "destination") if c in v]
        if not cols:
            continue
        d.execute("INSERT INTO ais_vessels (mmsi, first_seen, last_seen, station_id) VALUES (%s, now(), now(), %s) ON CONFLICT (mmsi) DO NOTHING", (mmsi, station_id))
        sets = ", ".join(f"{c}=%s" for c in cols)
        d.execute(f"UPDATE ais_vessels SET {sets}, last_seen=now(), station_id=%s, msgs=msgs+%s WHERE mmsi=%s", [v[c] for c in cols] + [station_id, n, mmsi])
        if "lat" in v and "lon" in v:
            d.execute("UPDATE ais_vessels SET pos_at=%s WHERE mmsi=%s", (now, mmsi))
            if now - _trail.get(mmsi, 0) >= _trail_gap(mmsi, v, now):
                d.execute("INSERT INTO ais_positions (mmsi, lat, lon, speed, course) VALUES (%s,%s,%s,%s,%s)", (mmsi, v["lat"], v["lon"], v.get("speed"), v.get("course")))
                _trail[mmsi] = now
                _still[mmsi] = (v["lat"], v["lon"])
        stored += 1
    return stored


_still = {}   # mmsi -> (lat, lon) of the last stored trail point


def _trail_gap(mmsi, v, now):
    """Seconds to wait before the next trail point: the usual spacing, or the long one for a vessel that is not underway (moored or at anchor, or barely moving, and still where its last stored point is),
    so a boat tied up all month does not fill the table with the same place."""
    gap = cfg_int("ais_trail_seconds")
    last = _still.get(mmsi)
    sp = v.get("speed")
    if last is None or sp is None:
        return gap
    try:
        if sp >= float(cfg("ais_still_knots")) or sp >= 102:
            return gap
        dy = (v["lat"] - last[0]) * 111320.0
        dx = (v["lon"] - last[1]) * 111320.0 * max(0.2, __import__("math").cos(__import__("math").radians(v["lat"])))
        if (dx * dx + dy * dy) ** 0.5 <= cfg_int("ais_still_meters"):
            return max(gap, cfg_int("ais_still_seconds"))
    except (TypeError, ValueError):
        pass
    return gap


def _sector_km(la, lo, plat, plon):
    """(sector 0 to 35 of ten degrees, kilometers) from a receiver to a point."""
    import math
    p1, p2, dl = math.radians(la), math.radians(plat), math.radians(plon - lo)
    km = 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)))
    brg = (math.degrees(math.atan2(math.sin(dl) * math.cos(p2), math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) + 360) % 360
    return int(brg // 10) % 36, km


def _note_reach(d, st, pts):
    """Keep, for a receiver that has a location, the farthest vessel it heard in each of 36 ten degree directions (the outline on the Coverage Map). The larger distance wins."""
    if not pts or st["lat"] is None:
        return
    cap = cfg_int("ais_reach_max_km")
    try:
        have = json.loads(st["reach_sectors"]) if st["reach_sectors"] else [0.0] * 36
    except ValueError:
        have = [0.0] * 36
    if not (isinstance(have, list) and len(have) == 36):
        have = [0.0] * 36
    new = list(have)
    for plat, plon in pts:
        sec, km = _sector_km(st["lat"], st["lon"], plat, plon)
        if 1 < km <= cap and km > new[sec]:
            new[sec] = round(km, 1)
    if new != have:
        d.execute("UPDATE ais_stations SET reach_sectors=%s, reach_km=%s WHERE id=%s", (json.dumps(new), max(new), st["id"]))


def _clean(d, now):
    if now - _state["cleaned"] < 600:
        return
    _state["cleaned"] = now
    d.execute("DELETE FROM ais_positions WHERE ts < now() - make_interval(hours => %s)", (cfg_int("ais_keep_hours"),))
    d.execute("DELETE FROM ais_positions WHERE id IN (SELECT id FROM (SELECT id, row_number() OVER (PARTITION BY mmsi, floor(extract(epoch FROM ts) / %s), round(lat::numeric, 3), round(lon::numeric, 3) ORDER BY ts) AS rn "
              "FROM ais_positions WHERE ts BETWEEN now() - interval '3 hours' AND now() - interval '1 hour' AND speed IS NOT NULL AND speed < %s) x WHERE rn > 1)",   # trim what an earlier, busier setting stored for vessels that were not underway
              (cfg_int("ais_still_seconds"), float(cfg("ais_still_knots"))))
    d.execute("DELETE FROM ais_vessels WHERE last_seen < now() - make_interval(days => %s)", (cfg_int("ais_vessel_days"),))
    d.execute("DELETE FROM ais_station_hours WHERE hour < now() - make_interval(days => %s)", (cfg_int("ais_stats_days"),))
    d.commit()
    try:   # stations with no location or name of their own are placed and named from what they hear (also done once a minute by the web worker that watches the ADS-B stations)
        stationloc.run(("ais",))
    except Exception:
        d.rollback()
    for k in [k for k, t in _trail.items() if now - t > 3600]:
        del _trail[k]


@bp.route("/ais/push/<token>", methods=["POST"])
@csrf.exempt
def push(token):
    """A batch from a receiver: NMEA sentences, one per line, or JSON (see `_messages`). The answer says how many sentences came in and how many vessels were updated."""
    if not enabled():
        return jsonify(error="switched_off"), 404
    d = get_db()
    st = d.execute("SELECT * FROM ais_stations WHERE token_hash=%s", (token_hash(token),)).fetchone()
    if st is None or not st["enabled"]:
        if weather.too_many_bad_tokens(client_ip(), note=True):   # a run of unknown addresses from one place is guessing
            return jsonify(error="slow_down"), 429
        return jsonify(error="unknown_address"), 404
    if request.content_length and request.content_length > 2 * 1024 * 1024:
        return jsonify(error="too_large"), 413
    body = request.get_data()
    if (request.headers.get("Content-Encoding") or "").lower() == "gzip" or body[:2] == b"\x1f\x8b":   # AIS-catcher's "gzip on"
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as gz:
                body = gz.read(8 * 1024 * 1024 + 1)
        except (OSError, EOFError):
            return jsonify(error="bad_gzip"), 400
        if len(body) > 8 * 1024 * 1024:
            return jsonify(error="too_large"), 413
    held = guard.gate("ais", st["id"], body.count(b"\n") + 1)
    if held:
        return held
    now = time.time()
    asm = aisdecode.Assembler()   # waiting first halves live in the database, since the next upload may land on the other worker
    for r in d.execute("SELECT chan, seq, num, payload, fill, total, at FROM ais_parts WHERE station_id=%s", (st["id"],)).fetchall():
        slot = asm.parts.setdefault((r["chan"], r["seq"]), {"at": r["at"], "n": r["total"], "p": {}, "fill": 0})
        slot["p"][r["num"]] = r["payload"]
        slot["fill"] = max(slot["fill"], r["fill"])
    msgs, lines = _messages(body, request.content_type or "", asm, now)
    d.execute("DELETE FROM ais_parts WHERE station_id=%s", (st["id"],))
    for (chan, seq), slot in asm.parts.items():
        if now - slot["at"] > asm.keep:
            continue
        for num, payload in slot["p"].items():
            d.execute("INSERT INTO ais_parts (station_id, chan, seq, num, payload, fill, total, at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                      (st["id"], chan, seq, num, payload, slot["fill"], slot["n"], slot["at"]))
    seen = {"positions": 0, "bad": 0}
    n = _store(d, st["id"], msgs, now, seen)
    _note_reach(d, st, seen.get("pts", []))
    d.execute("UPDATE ais_stations SET last_report=now(), msgs=msgs+%s WHERE id=%s", (len(msgs), st["id"]))
    d.execute("INSERT INTO ais_station_hours (station_id, hour, msgs, positions) VALUES (%s, date_trunc('hour', now()), %s, %s) ON CONFLICT (station_id, hour) DO UPDATE SET msgs = ais_station_hours.msgs + EXCLUDED.msgs, positions = ais_station_hours.positions + EXCLUDED.positions",
              (st["id"], len(msgs), seen["positions"]))
    _clean(d, now)
    d.commit()
    guard.check_batch("ais", st["id"], seen["positions"], seen["bad"], "ships jumping farther than a ship can move")
    return jsonify(ok=True, sentences=lines, messages=len(msgs), vessels=n)


# ------------------------------------------------------------------ what the pages read

def _vessel_row(r):
    length = (r["to_bow"] or 0) + (r["to_stern"] or 0)
    beam = (r["to_port"] or 0) + (r["to_starboard"] or 0)
    cat = aisdecode.category(r["ship_type"])
    return {"mmsi": r["mmsi"], "name": r["name"] or "", "callsign": r["callsign"] or "", "imo": r["imo"], "ship_type": r["ship_type"], "type_name": aisdecode.ship_type_name(r["ship_type"]), "category": cat,
            "status": r["status"], "status_name": aisdecode.STATUS.get(r["status"], "") if r["status"] is not None else "", "lat": r["lat"], "lon": r["lon"], "speed": r["speed"], "course": r["course"],
            "heading": r["heading"], "length": length or None, "beam": beam or None, "draught": r["draught"], "destination": r["destination"] or "", "first_seen": r["first_seen"].isoformat(), "last_seen": r["last_seen"].isoformat(),
            "msgs": r["msgs"], "station": r.get("station_name") or ""}


SELECT = ("SELECT v.*, CASE WHEN s.public THEN s.name ELSE '' END AS station_name FROM ais_vessels v LEFT JOIN ais_stations s ON s.id = v.station_id "
          "WHERE v.mmsi NOT IN (SELECT mmsi FROM ais_hidden) ")


def vessels(hours=None, q="", cat=""):
    hours = hours or cfg_int("ais_list_hours")
    rows = get_db().execute(SELECT + "AND v.last_seen > now() - make_interval(hours => %s) ORDER BY v.last_seen DESC", (hours,)).fetchall()
    out = []
    hide_pl = cfg("ais_hide_pleasure") == "1"
    for r in rows:
        x = _vessel_row(r)
        if hide_pl and x["category"] == "pleasure":
            continue
        if cat and x["category"] != cat:
            continue
        if q and q.lower() not in (x["name"] + " " + str(x["mmsi"]) + " " + x["callsign"] + " " + x["destination"]).lower():
            continue
        out.append(x)
    return out


def _cached_vessels():
    """The recent vessels, kept 15 seconds (the cache holds every vessel; the takedown list and the pleasure craft setting are applied on every read, so a change shows at once)."""
    raw = cached(("ais_vessels_raw",), lambda: [_vessel_row(r) for r in get_db().execute(SELECT + "AND v.last_seen > now() - make_interval(hours => %s) ORDER BY v.last_seen DESC", (cfg_int("ais_list_hours"),)).fetchall()], 15)
    hid = _hidden()
    hide_pl = cfg("ais_hide_pleasure") == "1"
    return [v for v in raw if v["mmsi"] not in hid and not (hide_pl and v["category"] == "pleasure")]


def flag_of(mmsi):
    """A rough origin of an MMSI from its first three digits (the maritime identification digits); only the ones this region sees are named."""
    return {"366": "United States", "367": "United States", "368": "United States", "369": "United States", "316": "Canada", "338": "United States"}.get(str(mmsi)[:3], "")


@bp.route("/api/ais/vessels.json")
def api_vessels():
    _need()
    hrs = cfg_int("ais_list_hours")
    return jsonify({"vessels": _cached_vessels(), "hours": hrs, "credit": CREDIT, "now_minutes": cfg_int("ais_underway_minutes")})


@bp.route("/api/ais/<int:mmsi>.json")
def api_vessel(mmsi):
    _need()
    r = get_db().execute(SELECT + "AND v.mmsi=%s", (mmsi,)).fetchone()
    if r is None:
        abort(404)
    hrs = request.args.get("hours", "")
    hrs = min(int(hrs), cfg_int("ais_keep_hours")) if hrs.isdigit() and int(hrs) > 0 else None
    trail = get_db().execute("SELECT ts, lat, lon, speed, course FROM ais_positions WHERE mmsi=%s" + (" AND ts > now() - make_interval(hours => %s)" if hrs else "") + " ORDER BY ts DESC LIMIT 5000", (mmsi, hrs) if hrs else (mmsi,)).fetchall()
    return jsonify({"vessel": _vessel_row(r), "trail": [[t["lat"], t["lon"], t["ts"].isoformat(), t["speed"]] for t in reversed(trail)], "credit": CREDIT})


@bp.route("/api/ais.geojson")
def api_geojson():
    """The Marine Traffic layer for every map: a dot for each vessel heard lately, colored by kind, with its card."""
    from flask import Response
    if not enabled():
        return Response('{"type":"FeatureCollection","features":[]}', mimetype="application/geo+json")
    feats = []
    now = datetime.now(timezone.utc)
    for v in _cached_vessels():
        if v["lat"] is None:
            continue
        age = (now - datetime.fromisoformat(v["last_seen"])).total_seconds() / 60
        if age > cfg_int("ais_underway_minutes") * 6:
            continue
        nm = v["name"] or ("MMSI " + str(v["mmsi"]))
        rows = [["Kind", v["type_name"]], ["MMSI", str(v["mmsi"])]]
        if v["callsign"]:
            rows.append(["Call sign", v["callsign"]])
        if v["speed"] is not None:
            rows.append(["Speed", f"{v['speed']:.1f} knots ({v['speed'] * 1.15078:.1f} mph)"])
        if v["course"] is not None:
            rows.append(["Course", f"{v['course']:.0f}°"])
        if v["length"]:
            rows.append(["Size", f"{v['length']} by {v['beam'] or '?'} meters"])
        if v["destination"]:
            rows.append(["Going to", v["destination"]])
        if v["status_name"]:
            rows.append(["Status", v["status_name"]])
        rows.append(["Heard", v["last_seen"], "t"])
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(v["lon"], 5), round(v["lat"], 5)]}, "properties": {
            "KIND": v["category"], "size": 7, "event": nm, "headline": v["type_name"] + (f", {v['speed']:.0f} knots" if v["speed"] else ", stopped" if v["speed"] == 0 else ""), "rows": rows,
            "link": f"/ais/{v['mmsi']}", "linkText": "Vessel Page"}})
    resp = Response(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")), mimetype="application/geo+json")
    resp.headers["Cache-Control"] = "public, max-age=15"
    return resp


# ------------------------------------------------------------------ the public pages

def _icount(vs):
    out = {k: 0 for k in CATEGORIES}
    for v in vs:
        out[v["category"]] += 1
    return out


@bp.route("/ais/")
def overview():
    _need()
    q = " ".join(request.args.get("q", "").split())[:60]
    cat = request.args.get("cat", "")
    hours = request.args.get("hours", "")
    hrs = int(hours) if hours.isdigit() and 1 <= int(hours) <= 720 else cfg_int("ais_list_hours")
    rows, place = geo.apply(vessels(hrs, q, cat if cat in CATEGORIES else ""), lambda r: (r.get("lat"), r.get("lon")))
    c = counts()
    return render_template("ais.html", map_lat=cfg("map_lat"), map_lon=cfg("map_lon"), place=place, rows=rows[:500], total=len(rows), c=c, q=q, cat=cat, hours=hrs, cats=CATEGORIES, by_cat=_icount(vessels(hrs)), credit=CREDIT, underway=cfg_int("ais_underway_minutes"))


@bp.route("/ais/map")
def ais_map():
    _need()
    from . import maplayers
    from .public import HEAT_DURATIONS, HEAT_ENDS
    past = {"replaySpeed": 60, "replayStart": cfg_int("replay_start_minutes"), "heatDuration": cfg("heat_default_duration"), "heatMaxDays": max(1, min(cfg_int("heat_max_days"), cfg_int("ais_keep_hours") // 24))}
    return render_template("ais_map.html", heat_durations=HEAT_DURATIONS, heat_ends=HEAT_ENDS, past=past, layers=maplayers.for_map(), label_scale=cfg("live_label_scale"), label_bg=cfg("live_label_bg"), map_lat=cfg("map_lat"), map_lon=cfg("map_lon"), map_zoom=cfg("map_zoom"),
                           wx_refresh=cfg_int("weather_refresh_minutes"), credit=CREDIT, cats=CATEGORIES, underway=cfg_int("ais_underway_minutes"), persist=cfg_int("ais_persist_minutes"))


@bp.route("/ais/<int:mmsi>")
def vessel_page(mmsi):
    _need()
    r = get_db().execute(SELECT + "AND v.mmsi=%s", (mmsi,)).fetchone()
    if r is None:
        abort(404)
    from . import aisphoto, aishistory
    hrs = request.args.get("hours", "")
    keep = cfg_int("ais_keep_hours")
    period = min(int(hrs), keep) if hrs.isdigit() and int(hrs) > 0 else min(24, keep)
    allpts = aishistory.positions(mmsi)
    tr = aishistory.trips(allpts)[:20]
    for t in tr:
        t["from_ts"], t["to_ts"] = int(t["start"].timestamp()), int(t["end"].timestamp()) + 1
        del t["pts"]
    ph = None
    try:
        ph = aisphoto.photo(r["imo"])
    except Exception:
        ph = None
    return render_template("ais_vessel.html", v=_vessel_row(r), flag=flag_of(mmsi), credit=CREDIT, photo=ph, trips=tr, period=period, periods=[h for h in (6, 24, 72, 168, 336, 720) if h <= keep] or [keep], export=cfg("export_enabled") == "1", signed_in=current_user.is_authenticated,
                           total_pos=len(allpts), cats=CATEGORIES, underway=cfg_int("ais_underway_minutes"), keep=cfg_int("ais_keep_hours"), map_lat=cfg("map_lat"), map_lon=cfg("map_lon"))


@bp.route("/feed/ais")
def feed_page():
    _need()
    base = "https://" + (cfg("feed_host") or cfg("main_address") or request.host)
    return render_template("feed_ais.html", fsub="ais", base=base, bridge=base + "/static/ais_bridge.py", keep=cfg_int("ais_keep_hours"), area=cfg("ais_area"), per_user=cfg_int("ais_per_user"))


# ------------------------------------------------------------------ the public Feeders pages

def _online_minutes():
    return cfg_int("ais_feeder_online_minutes")


def _station_row(r, now):
    """One receiver as the Feeders page shows it: online now, messages in the last 24 hours, and uptime (the share of the last 24 hours, or of the hours since it was set up, in which it sent something)."""
    online = bool(r["enabled"] and r["last_report"] and (now - r["last_report"]).total_seconds() <= _online_minutes() * 60)
    age_h = max(1, min(24, int((now - r["created_at"]).total_seconds() // 3600) + 1))
    return {"id": r["id"], "name": r["name"], "place": r["place"], "online": online, "last_report": r["last_report"], "msgs_total": r["msgs"], "msgs_day": int(r["msgs_day"] or 0),
            "uptime": min(100.0, 100.0 * int(r["hours_up"] or 0) / age_h), "vessels_now": int(r["vessels_now"] or 0), "vessels_day": int(r["vessels_day"] or 0), "since": r["created_at"]}


_STATION_SQL = (
    "SELECT s.id, s.name, s.place, s.enabled, s.last_report, s.msgs, s.created_at, "
    "(SELECT COALESCE(SUM(h.msgs), 0) FROM ais_station_hours h WHERE h.station_id = s.id AND h.hour > now() - interval '24 hours') AS msgs_day, "
    "(SELECT COUNT(*) FROM ais_station_hours h WHERE h.station_id = s.id AND h.msgs > 0 AND h.hour > date_trunc('hour', now()) - interval '23 hours') AS hours_up, "
    "(SELECT COUNT(*) FROM ais_vessels v WHERE v.station_id = s.id AND v.last_seen > now() - interval '24 hours' AND v.mmsi NOT IN (SELECT mmsi FROM ais_hidden)) AS vessels_day, "
    "(SELECT COUNT(*) FROM ais_vessels v WHERE v.station_id = s.id AND v.lat IS NOT NULL AND v.last_seen > now() - make_interval(mins => %s) AND v.mmsi NOT IN (SELECT mmsi FROM ais_hidden)) AS vessels_now "
    "FROM ais_stations s ")


def public_stations(only_public=True):
    """The receivers for the Feeders page, busiest first. Receivers a member keeps private are left out of the list (they still count in the totals)."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    rows = get_db().execute(_STATION_SQL + "WHERE s.enabled " + ("AND s.public " if only_public else "") + "ORDER BY s.msgs DESC, s.id", (cfg_int("ais_underway_minutes"),)).fetchall()
    out = [_station_row(r, now) for r in rows]
    out.sort(key=lambda x: (-x["msgs_day"], -x["msgs_total"], x["id"]))
    for i, x in enumerate(out, 1):
        x["rank"] = i
    return out


def station_totals():
    rows = public_stations(only_public=False)
    return {"online": sum(1 for x in rows if x["online"]), "total": len(rows), "msgs_day": sum(x["msgs_day"] for x in rows), "vessels_day": counts()["day"]}


def _hourly(station_id, hours):
    """[(hour, messages)] for the last `hours` hours, oldest first, with the hours nothing came in as zero."""
    from datetime import datetime, timezone
    got = {r["hour"].replace(minute=0, second=0, microsecond=0): r["msgs"] for r in get_db().execute(
        "SELECT hour, msgs FROM ais_station_hours WHERE station_id=%s AND hour > date_trunc('hour', now()) - make_interval(hours => %s)", (station_id, hours)).fetchall()}
    top = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return [(top - timedelta(hours=i), got.get(top - timedelta(hours=i), 0)) for i in range(hours - 1, -1, -1)]


def _bars(series, width=720, height=150):
    """A small bar chart (messages per hour) as an SVG string."""
    from markupsafe import Markup
    peak = max([v for _h, v in series] + [1])
    n = len(series)
    bw = width / max(n, 1)
    parts = [f'<svg viewBox="0 0 {width} {height + 18}" role="img" aria-label="Messages per hour" style="width:100%;height:auto">']
    for i, (h, v) in enumerate(series):
        bh = (height - 4) * v / peak
        parts.append(f'<rect x="{i * bw + 1:.1f}" y="{height - bh:.1f}" width="{max(bw - 2, 1):.1f}" height="{max(bh, 0.5 if v else 0):.1f}" fill="#4fb3ff"><title>{h:%b %d %H:00} UTC: {v} messages</title></rect>')
    parts.append(f'<text x="0" y="{height + 14}" fill="#8a9bb3" font-size="11">{series[0][0]:%b %d}</text><text x="{width}" y="{height + 14}" fill="#8a9bb3" font-size="11" text-anchor="end">now</text></svg>')
    return Markup("".join(parts))


@bp.route("/ais/feeders/")
def feeders_page():
    _need()
    rows = public_stations()
    return render_template("ais_feeders.html", rows=rows, totals=station_totals(), points=station_points(rows), map_lat=cfg("map_lat"), map_lon=cfg("map_lon"), map_zoom=cfg("map_zoom"), credit=CREDIT, online_min=_online_minutes(), underway=cfg_int("ais_underway_minutes"))


@bp.route("/api/ais/stations.json")
def api_stations():
    """The receivers for the Coverage Map: each at its privacy-rounded location with the outline of how far it has heard vessels in every direction. Hidden ones and ones with no location are left out."""
    _need()
    from . import privacy
    shown = {x["id"]: x for x in public_stations()}
    out = []
    for r in get_db().execute("SELECT id, name, lat, lon, privacy, reach_sectors, reach_km FROM ais_stations WHERE id = ANY(%s)", (list(shown),)).fetchall():
        pos = privacy.position(r["lat"], r["lon"], r["privacy"]) if r["lat"] is not None else None
        if not pos:
            continue
        try:
            sec = json.loads(r["reach_sectors"]) if r["reach_sectors"] else None
        except ValueError:
            sec = None
        if not (isinstance(sec, list) and len(sec) == 36 and any(sec)):
            sec = None
        x = shown[r["id"]]
        out.append({"id": r["id"], "name": r["name"], "lat": pos[0], "lon": pos[1], "radius_m": privacy.radius_m(r["privacy"]), "online": x["online"], "vessels": x["vessels_now"],
                    "reach_km": r["reach_km"], "sectors": sec, "href": f"/ais/feeders/{r['id']}"})
    resp = jsonify({"stations": out})
    resp.headers["Cache-Control"] = "public, max-age=60"
    return resp


@bp.route("/ports/")
def ports_page():
    _need()
    from . import ports as pt
    q = request.args.get("q", "").strip()[:60]
    country = request.args.get("country", "").strip().upper()[:2]
    page = max(1, request.args.get("page", 1, type=int) or 1)
    per = cfg_int("page_size")
    rows, total = pt.search(q, country, per, (page - 1) * per)
    args = {k: v for k, v in request.args.items() if k != "page" and v}
    return render_template("ports.html", rows=rows, q=q, country=country, countries=pt.countries(), pager={"page": page, "pages": max(1, -(-total // per)), "total": total, "args": args})


def station_points(rows):
    """Map points for the shown receivers: each at its stored location (typed by the owner or estimated by the site from the vessels it hears), rounded to its privacy level and drawn as a circle of that size; hidden ones and ones with no location are left off."""
    ids = [x["id"] for x in rows]
    if not ids:
        return []
    from . import privacy
    by = {r["id"]: r for r in get_db().execute("SELECT id, lat, lon, privacy FROM ais_stations WHERE id = ANY(%s)", (ids,)).fetchall()}
    pts = []
    for x in rows:
        r = by.get(x["id"])
        pos = privacy.position(r["lat"], r["lon"], r["privacy"]) if r else None
        if pos:
            pts.append({"id": x["id"], "title": x["name"], "sub": x["place"] or "", "lat": pos[0], "lon": pos[1], "radius_m": privacy.radius_m(r["privacy"]), "online": x["online"], "links": [["View feeder", f"/ais/feeders/{x['id']}"]]})
    return pts


@bp.route("/ais/feeders/<int:sid>")
def feeder_page(sid):
    _need()
    rows = {x["id"]: x for x in public_stations()}
    f = rows.get(sid)
    if f is None:
        abort(404)
    hours = cfg_int("ais_stats_days") * 24
    series = _hourly(sid, min(hours, 168))
    recent = get_db().execute("SELECT v.mmsi, v.name, v.ship_type, v.last_seen FROM ais_vessels v WHERE v.station_id=%s AND v.mmsi NOT IN (SELECT mmsi FROM ais_hidden) ORDER BY v.last_seen DESC LIMIT 25", (sid,)).fetchall()
    vs = [{"mmsi": r["mmsi"], "name": r["name"] or "", "type_name": aisdecode.ship_type_name(r["ship_type"]), "last_seen": r["last_seen"]} for r in recent]
    from . import privacy, rangestats
    r = get_db().execute("SELECT lat, lon, privacy, loc_source, reach_sectors, reach_km, created_at, notes FROM ais_stations WHERE id=%s", (sid,)).fetchone()
    loc = privacy.position(r["lat"], r["lon"], r["privacy"]) if r["lat"] is not None else None
    try:
        sec = json.loads(r["reach_sectors"]) if r["reach_sectors"] else None
    except ValueError:
        sec = None
    sec = sec if isinstance(sec, list) and len(sec) == 36 and any(sec) else None
    polar = rangestats.polar_svg([v / 1.852 for v in sec]) if sec else None   # the chart takes nautical miles and draws the rings in the viewer's own units
    cur = series[-1][1] if series else 0
    return render_template("ais_feeder.html", f=f, chart=_bars(series), vessels=vs, credit=CREDIT, online_min=_online_minutes(), days=min(hours, 168) // 24, loc=loc, approx=r["privacy"] != "exact",
                           radius_m=privacy.radius_m(r["privacy"]), estimated=r["loc_source"] == "estimated", sectors=sec, polar=polar, reach_km=r["reach_km"], since=r["created_at"], notes=r["notes"] if r["notes"] else "", per_hour=cur,
                           map_lat=cfg("map_lat"), map_lon=cfg("map_lon"))


# ------------------------------------------------------------------ the owner's pages

def _clean_form(f):
    name = " ".join((f.get("name") or "").split())[:60]
    if name and len(name) < 3:
        return None, "Give the station a name of at least three letters, or leave it empty to name it automatically."
    loc, err = stationloc.parse(f)
    if err:
        return None, err
    return {"loc": loc, "name": name, "place": " ".join((f.get("place") or "").split())[:120], "public": f.get("public") == "1", "notes": (f.get("notes") or "").strip()[:500]}, None


def upload_url(r):
    return request.host_url.rstrip("/") + "/ais/push/" + vault.unseal(r["token_sealed"])


def _create(owner, v):
    d = get_db()
    t = secrets.token_urlsafe(24)
    rid = d.execute("INSERT INTO ais_stations (owner_id, name, place, public, notes, token_hash, token_sealed) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                    (owner, v["name"] or "AIS Station", v["place"], v["public"], v["notes"], token_hash(t), vault.seal(t))).fetchone()["id"]
    d.commit()
    stationloc.save("ais", rid, v["name"], v["loc"])
    return rid


def _my_ctx():
    rows = get_db().execute("SELECT * FROM ais_stations WHERE owner_id=%s ORDER BY lower(name)", (current_user.id,)).fetchall()
    return {"stations": rows, "limit": cfg_int("ais_per_user"), "url_of": upload_url, "admin_view": False}


def _my_resp(ok, message):
    return action_response(ok, message, redirect_endpoint="ais.my_page", fragment_template="partials/_my_ais.html", fragment_context=_my_ctx())


@bp.route("/my/ais")
@login_required
def my_page():
    _need()
    return render_template("my_ais.html", **_my_ctx())


@bp.route("/my/ais/add", methods=["POST"])
@login_required
def my_add():
    _need()
    if get_db().execute("SELECT COUNT(*) AS n FROM ais_stations WHERE owner_id=%s", (current_user.id,)).fetchone()["n"] >= cfg_int("ais_per_user"):
        return _my_resp(False, f"You can have {cfg_int('ais_per_user')} AIS stations. Remove one to add another.")
    v, err = _clean_form(request.form)
    if err:
        return _my_resp(False, err)
    rid = _create(current_user.id, v)
    audit("ais.add", target=v["name"], detail=f"#{rid}")
    return _my_resp(True, f"{v['name'] or 'The station'} is added. Its upload address is below: give it to the bridge or to your AIS receiver's software.")


def _own(rid):
    r = get_db().execute("SELECT * FROM ais_stations WHERE id=%s AND owner_id=%s", (rid, current_user.id)).fetchone()
    if r is None:
        abort(404)
    return r


@bp.route("/my/ais/<int:rid>/save", methods=["POST"])
@login_required
def my_save(rid):
    _need()
    old = _own(rid)
    v, err = _clean_form(request.form)
    if err:
        return _my_resp(False, err)
    d = get_db()
    d.execute("UPDATE ais_stations SET place=%s, public=%s, notes=%s WHERE id=%s", (v["place"], v["public"], v["notes"], rid))
    d.commit()
    stationloc.save("ais", rid, v["name"], v["loc"], old)
    audit("ais.update", target=v["name"], detail=f"#{rid}")
    return _my_resp(True, "Saved.")


def _newaddress(rid):
    t = secrets.token_urlsafe(24)
    d = get_db()
    d.execute("UPDATE ais_stations SET token_hash=%s, token_sealed=%s WHERE id=%s", (token_hash(t), vault.seal(t), rid))
    d.commit()


@bp.route("/my/ais/<int:rid>/newaddress", methods=["POST"])
@login_required
def my_newaddress(rid):
    _need()
    r = _own(rid)
    _newaddress(rid)
    audit("ais.newaddress", target=r["name"], detail=f"#{rid}")
    return _my_resp(True, "A new upload address is made. The old one no longer works: put the new one in your bridge.")


@bp.route("/my/ais/<int:rid>/delete", methods=["POST"])
@login_required
def my_delete(rid):
    _need()
    r = _own(rid)
    d = get_db()
    d.execute("DELETE FROM ais_stations WHERE id=%s", (rid,))
    d.commit()
    audit("ais.delete", target=r["name"], detail=f"#{rid}")
    return _my_resp(True, f"{r['name']} is removed. The vessels it heard stay on the map until they are not heard for a while.")


# ------------------------------------------------------------------ Admin

def _admin_ctx():
    d = get_db()
    rows = d.execute("SELECT s.*, u.username AS owner_name, u.display_name AS owner_display FROM ais_stations s LEFT JOIN users u ON u.id = s.owner_id ORDER BY lower(s.name)").fetchall()
    hid = d.execute("SELECT h.*, v.name FROM ais_hidden h LEFT JOIN ais_vessels v ON v.mmsi = h.mmsi ORDER BY h.hidden_at DESC").fetchall()
    return {"stations": rows, "hidden": hid, "url_of": upload_url, "admin_view": True, "c": counts(), "active": "ais"}


def _admin_resp(ok, message):
    return action_response(ok, message, redirect_endpoint="ais.admin_page", fragment_template="partials/_admin_ais.html", fragment_context=_admin_ctx())


@bp.route("/admin/ais")
@permission_required("manage_feeders")
def admin_page():
    return render_template("admin_ais.html", **_admin_ctx())


def _st(rid):
    r = get_db().execute("SELECT * FROM ais_stations WHERE id=%s", (rid,)).fetchone()
    if r is None:
        abort(404)
    return r


@bp.route("/admin/ais/add", methods=["POST"])
@permission_required("manage_feeders")
def admin_add():
    d = get_db()
    who = (request.form.get("username") or "").strip()
    owner = None
    if who:
        u = d.execute("SELECT id FROM users WHERE lower(username)=lower(%s) OR lower(email)=lower(%s)", (who, who)).fetchone()
        if u is None:
            return _admin_resp(False, "No member has that user name or email address.")
        owner = u["id"]
    v, err = _clean_form(request.form)
    if err:
        return _admin_resp(False, err)
    rid = _create(owner, v)
    audit("ais.admin_add", target=v["name"], detail=f"#{rid}" + (f" for {who}" if who else ""))
    return _admin_resp(True, f"{v['name'] or 'The station'} is added. Its upload address is in the list below.")


@bp.route("/admin/ais/<int:rid>/save", methods=["POST"])
@permission_required("manage_feeders")
def admin_save(rid):
    old = _st(rid)
    v, err = _clean_form(request.form)
    if err:
        return _admin_resp(False, err)
    d = get_db()
    d.execute("UPDATE ais_stations SET place=%s, public=%s, notes=%s WHERE id=%s", (v["place"], v["public"], v["notes"], rid))
    d.commit()
    stationloc.save("ais", rid, v["name"], v["loc"], old)
    audit("ais.admin_update", target=v["name"], detail=f"#{rid}")
    return _admin_resp(True, "Saved.")


@bp.route("/admin/ais/<int:rid>/enabled", methods=["POST"])
@permission_required("manage_feeders")
def admin_enabled(rid):
    r = _st(rid)
    on = request.form.get("on") == "1"
    d = get_db()
    d.execute("UPDATE ais_stations SET enabled=%s WHERE id=%s", (on, rid))
    d.commit()
    audit("ais.admin_switch", target=r["name"], detail=f"#{rid}: {'on' if on else 'off'}")
    return _admin_resp(True, f"{r['name']} is switched {'on' if on else 'off'}.")


@bp.route("/admin/ais/<int:rid>/newaddress", methods=["POST"])
@permission_required("manage_feeders")
def admin_newaddress(rid):
    r = _st(rid)
    _newaddress(rid)
    audit("ais.admin_newaddress", target=r["name"], detail=f"#{rid}")
    return _admin_resp(True, "A new upload address is made; the old one no longer works.")


@bp.route("/admin/ais/<int:rid>/delete", methods=["POST"])
@permission_required("manage_feeders")
def admin_delete(rid):
    r = _st(rid)
    d = get_db()
    d.execute("DELETE FROM ais_stations WHERE id=%s", (rid,))
    d.commit()
    audit("ais.admin_delete", target=r["name"], detail=f"#{rid}")
    return _admin_resp(True, f"{r['name']} is deleted.")


@bp.route("/admin/ais/hide", methods=["POST"])
@permission_required("manage_feeders")
def admin_hide():
    """The takedown list: a vessel whose owner asked not to be shown. It is removed from every page and its broadcasts are no longer stored."""
    raw = re.sub(r"\D", "", request.form.get("mmsi") or "")
    if not re.fullmatch(r"[1-7]\d{8}", raw):
        return _admin_resp(False, "An MMSI is nine digits.")
    reason = " ".join((request.form.get("reason") or "").split())[:200]
    d = get_db()
    d.execute("INSERT INTO ais_hidden (mmsi, reason, hidden_by) VALUES (%s,%s,%s) ON CONFLICT (mmsi) DO UPDATE SET reason=EXCLUDED.reason, hidden_by=EXCLUDED.hidden_by, hidden_at=now()", (int(raw), reason, current_user.username))
    d.execute("DELETE FROM ais_positions WHERE mmsi=%s", (int(raw),))
    d.commit()
    audit("ais.hide", target=raw, detail=reason)
    return _admin_resp(True, f"MMSI {raw} is hidden and will not be stored.")


@bp.route("/admin/ais/unhide/<int:mmsi>", methods=["POST"])
@permission_required("manage_feeders")
def admin_unhide(mmsi):
    d = get_db()
    d.execute("DELETE FROM ais_hidden WHERE mmsi=%s", (mmsi,))
    d.commit()
    audit("ais.unhide", target=str(mmsi))
    return _admin_resp(True, f"MMSI {mmsi} shows again when it is heard.")
