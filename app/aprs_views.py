"""APRS pages: the overview list, the map, a station's page, the weather list, and the administrators' page (service status, applying settings, the takedown list).
The logic is in aprs.py; the data comes from the APRS service container."""
import re

from flask import Blueprint, abort, jsonify, redirect, render_template, request
from flask_login import current_user

from . import geo
from . import aprs as ap
from . import aprs_weather as aw
from . import tracks
from . import weather as wx
from .action_response import action_response
from .admin import permission_required
from .audit import audit
from .cache import cached
from .db import get_db
from .settings import cfg, cfg_int
from .weather_views import station_charts

bp = Blueprint("aprs", __name__)

CALL_RE = re.compile(r"^[A-Za-z0-9]{1,2}[0-9][A-Za-z0-9]{1,4}(-[0-9]{1,2})?$")


def _on():
    if cfg("aprs_enabled") != "1":
        abort(404)


@bp.route("/aprs/")
def overview():
    _on()
    a = request.args
    kind = a.get("kind", "") if a.get("kind", "") in ap.KIND_LABELS else ""
    q = re.sub(r"[^A-Za-z0-9*-]", "", a.get("q", ""))[:12].upper()
    hours = min(max(int(a["hours"]), 1), 168) if a.get("hours", "").isdigit() else cfg_int("aprs_window_hours")
    rows = ap.stations_cached(kind, q, hours)
    from . import wxsources
    rows = [dict(r, airport=wxsources.is_airport_call(r.get("call"))) for r in rows]
    if a.get("airports") == "0":   # the airports' own weather, relayed over APRS, left out
        rows = [r for r in rows if not r["airport"]]
    st = ap.stats()
    rows, place = geo.apply(rows, lambda r: (r.get("lat"), r.get("lon")))
    shown = rows[:400]
    points = [{"id": r["call"], "title": r["call"], "sub": (ap.KIND_LABELS.get(r.get("kind"), r.get("kind") or "") + (" - " + r["comment"] if r.get("comment") else ""))[:120], "lat": r["lat"], "lon": r["lon"], "online": True,
               "radius_m": 0, "links": [["Station page", "/aprs/" + r["call"]]]} for r in shown if r.get("lat") is not None and r.get("lon") is not None]
    return render_template("aprs.html", place=place, points=points, rows=shown, total=len(rows), st=st, args=a, kinds=ap.KIND_LABELS, hours=hours, kind=kind, q=q, credit=ap.CREDIT)


@bp.route("/aprs/weather")
def weather():
    _on()
    from . import wxsources
    rows = [dict(w, airport=wxsources.is_airport_call(w.get("call"))) for w in ap.weather()]
    hide = request.args.get("airports") == "0"
    if hide:
        rows = [w for w in rows if not w["airport"]]
    rows, place = geo.apply(rows, lambda r: (r.get("lat"), r.get("lon")))
    return render_template("aprs_weather.html", place=place, rows=rows, credit=ap.CREDIT, hide_airports=hide)


@bp.route("/aprs/map")
def aprs_map():
    _on()
    from . import maplayers
    return render_template("aprs_map.html", layers=maplayers.for_map(), label_scale=cfg("live_label_scale"), label_bg=cfg("live_label_bg"), map_lat=cfg("map_lat"), map_lon=cfg("map_lon"), map_zoom=cfg("map_zoom"),
                           wx_refresh=cfg_int("weather_refresh_minutes"), kinds=ap.KIND_LABELS, credit=ap.CREDIT, hours=cfg_int("aprs_window_hours"))


@bp.route("/api/aprs/stations.json")
def api_stations():
    _on()
    rows = ap.stations_cached("", "", cfg_int("aprs_window_hours"))
    keep = ("call", "symbol", "symbol_table", "lat", "lon", "course", "speed_kmh", "comment", "kind", "last_heard")
    from . import wxsources
    out = [dict({k: r.get(k) for k in keep}, airport=wxsources.is_airport_call(r.get("call"))) for r in rows]   # airport: the airport's own weather relayed over APRS
    if request.args.get("airports") == "0":
        out = [r for r in out if not r["airport"]]
    return jsonify({"stations": out, "credit": ap.CREDIT})


@bp.route("/api/aprs/weather.json")
def api_weather():
    _on()
    from . import wxsources
    rows = [dict(w, airport=wxsources.is_airport_call(w.get("call"))) for w in ap.weather()]
    if request.args.get("airports") == "0":
        rows = [w for w in rows if not w["airport"]]
    return jsonify({"weather": rows, "credit": ap.CREDIT})


@bp.route("/api/aprs/<path:call>.json")
def api_station(call):
    _on()
    call = call.replace("~", "/")
    if not CALL_RE.match(call) and not re.match(r"^[A-Za-z0-9 _.\-/]{1,20}$", call):
        abort(404)
    d = ap.station(call)
    if d is None:
        abort(404)
    return jsonify(d)


@bp.route("/aprs/<path:call>")
def station(call):
    _on()
    if "/" in call:   # an old address with a slash in it: send it to the one-segment address (147.090/R is 147.090~R)
        return redirect("/aprs/" + call.replace("/", "~"), code=301)
    call = call.replace("~", "/")
    if not re.match(r"^[A-Za-z0-9 _.\-/]{1,20}$", call):
        abort(404)
    days = max(1, cfg_int("aprs_history_days"))
    choices, hours = tracks.pick(days, current_user.is_authenticated, request.args.get("track"))
    d = ap.station(call.upper(), hours=hours, wx_hours=days * 24)
    if d is None:
        abort(404)
    s, cur = d["station"], d["weather"]
    ctx = dict(cfg_callsign=cfg("callsign_lookup_enabled") == "1", s=s, trail=d["trail"], kinds=ap.KIND_LABELS, credit=ap.CREDIT, track_choices=choices, track_hours=hours, track_points=len(d["trail"]),
               track_base="Last %s hours" % cfg_int("aprs_trail_hours"), moves=s["kind"] in ("mobile", "balloon", "aircraft") or bool(d["trail"]) or (s.get("speed_kmh") or 0) > 3 or bool(s.get("moved")))
    if not cur:
        return render_template("aprs_station.html", wx=None, **ctx)
    units = wx.units_for(request.args.get("units") if request.args.get("units") in ("imperial", "metric") else None)
    offered = aw.periods(days)
    period = request.args.get("period", "24h")
    if period not in offered:
        period = "24h"
    points = [aw.point(r) for r in d.get("weather_history") or []]
    la = aw.latest(cur)
    pts = aw.series(points, period)
    return render_template("aprs_station.html", wx=cur, la=la, show=lambda k: wx.show(k, la.get(k), units), conv=wx.show, units=units, period=period, periods=offered,
                           charts=station_charts(pts, la, period, units), day=pts if period == "24h" else aw.series(points, "24h"), days=aw.daily(points), rec=aw.records(points),
                           rec_note="From the last %d days this site kept." % days, cond=wx.condition(la, s["lat"], s["lon"]), compass=wx.compass(la.get("wind_dir")), trend=aw.pressure_trend(points), **ctx)


# ------------------------------------------------------------------ administrators

@bp.route("/admin/aprs")
@permission_required("manage_map_data")
def admin():
    return render_template("admin_aprs.html", active="aprs", st=ap.stats(), hidden=ap.hidden(), url=cfg("aprs_url"), filter=ap._filter(), enabled=ap.enabled())


@bp.route("/admin/aprs/network")
@permission_required("manage_map_data")
def admin_network():
    from . import mesh as ms
    return render_template("admin_aprs_network.html", active="aprsis", n=ap.network_status(), ago=ms.ago_text)


@bp.route("/admin/aprs/status.json")
@permission_required("manage_map_data")
def admin_status():
    st = ap.stats()
    return jsonify({"enabled": ap.enabled(), "ok": st["ok"], "note": st["note"], "stats": st["data"]})


@bp.route("/admin/aprs/apply", methods=["POST"])
@permission_required("manage_map_data")
def admin_apply():
    ok, msg = ap.push_config()
    audit("aprs.apply", detail=msg[:150])
    return action_response(ok, msg, redirect_endpoint="aprs.admin")


@bp.route("/admin/aprs/hide", methods=["POST"])
@permission_required("manage_map_data")
def admin_hide():
    """Take a call sign off every APRS page (a takedown: the owner asked, or it should never have been shown). Kept here and sent to the service."""
    call = re.sub(r"\s", "", request.form.get("call", "")).upper()
    if not CALL_RE.match(call):
        return action_response(False, "Enter a call sign, for example W5ABC or W5ABC-9. A call sign without a dash hides every SSID of it.", redirect_endpoint="aprs.admin")
    reason = request.form.get("reason", "").strip()[:200]
    get_db().execute("INSERT INTO aprs_hidden (call, reason, added_by) VALUES (%s,%s,%s) ON CONFLICT (call) DO UPDATE SET reason=EXCLUDED.reason", (call, reason, current_user.id))
    get_db().commit()
    ok, d = ap.call("/hide", "POST", {"call": call, "reason": reason})
    from .cache import _store
    _store.clear()
    audit("aprs.hide", target=call, detail=reason)
    return action_response(True, f"{call} is hidden from every APRS page." + ("" if ok else " The service did not answer; it will be told when you press Apply."), redirect_endpoint="aprs.admin")


@bp.route("/admin/aprs/unhide", methods=["POST"])
@permission_required("manage_map_data")
def admin_unhide():
    call = request.form.get("call", "").strip().upper()
    get_db().execute("DELETE FROM aprs_hidden WHERE call=%s", (call,))
    get_db().commit()
    ap.call("/unhide", "POST", {"call": call})
    audit("aprs.unhide", target=call)
    return action_response(True, f"{call} may be shown again once it is heard.", redirect_endpoint="aprs.admin")
