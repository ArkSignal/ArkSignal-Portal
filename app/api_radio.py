"""The v1 API for APRS, satellites and mesh: every list, detail and number the website's pages show for them, as JSON (see apikeys.py for keys, limits and the switches).

Each endpoint is a thin wrapper of the same functions the pages call (aprs.py, satpass.py, satimages.py, mesh.py, communities.py), so the site and the API never disagree. Lists page with ?limit= and ?offset=
(default 500, at most 5000) and say how many there are in all; what a member must be signed in to see on the site (private feeds, claims, control of a node) is not here."""
import re

from flask import Blueprint, abort, jsonify, request

from . import aprs as ap
from . import mesh as ms
from .apikeys import keyed
from .settings import cfg, cfg_int

bp = Blueprint("apiradio", __name__)

# the reference the API page prints: (endpoint key in apikeys.ENDPOINTS, address, what it takes, what it returns)
REFERENCE = [
    ("aprs", "/api/v1/aprs/stations", "kind, q, hours, airports=0, limit, offset", "The APRS Stations list: every station with position, symbol, course, speed, comment, kind and when it was last heard."),
    ("aprs", "/api/v1/aprs/stations/<call>", "", "One station: its details, trail and weather (a slash in a call is written as a tilde)."),
    ("aprs", "/api/v1/aprs/weather", "airports=0, limit, offset", "APRS Weather: every station with recent readings."),
    ("aprs", "/api/v1/aprs/overview", "", "The numbers at the top of the APRS pages."),
    ("satellites", "/api/v1/satellites", "", "Every tracked satellite: radios and frequencies, uses, operator reports, how to work it, orbit data age."),
    ("satellites", "/api/v1/satellites/passes", "lat, lon or q, hours, min, sat", "Passes over a place with times, sky tracks, light notes, tuning steps and Doppler; satellites up now; fixed satellites."),
    ("satellites", "/api/v1/satellites/positions", "sat", "Where the satellites are now, as GeoJSON (points with cards, paths, footprints)."),
    ("satellites", "/api/v1/satellites/images", "sat, kind, rx, from, to, page, limit", "Satellite Images: pictures from members' receivers and the animation loops."),
    ("mesh", "/api/v1/mesh/overview", "", "The Mesh overview: tiles, roles, firmware, hardware, gateways, busiest and newest nodes, problems."),
    ("mesh", "/api/v1/mesh/nodes", "q, role, hours, network, placed=1, community, limit, offset", "The Mesh Nodes list with every field."),
    ("mesh", "/api/v1/mesh/nodes/<id>", "", "One node's page: the node, gateways that heard it, neighbors, owners and how it was last heard."),
    ("mesh", "/api/v1/mesh/nodes/<id>/history", "hours", "A node's reported readings over time."),
    ("mesh", "/api/v1/mesh/links", "", "Direct links between nodes with a position."),
    ("mesh", "/api/v1/mesh/coverage", "", "Measured coverage per gateway."),
    ("mesh", "/api/v1/mesh/health", "", "Mesh Health: what needs attention."),
    ("mesh", "/api/v1/mesh/weather", "hours", "Mesh Weather: nodes with sensor readings."),
    ("mesh", "/api/v1/mesh/planning", "", "Mesh Planning: where the next router would help."),
    ("mesh", "/api/v1/mesh/communities", "", "The published communities."),
    ("mesh", "/api/v1/mesh/communities/<slug>", "", "One community's public page: about, area, links, news, pins, nodes, channels (names only)."),
]

CALL_RE = re.compile(r"^[A-Za-z0-9]{1,2}[0-9][A-Za-z0-9]{1,4}(-[0-9]{1,2})?$")
ID_RE = re.compile(r"^(?:!?[0-9a-fA-F]{8}|mc-[0-9a-fA-F]{64})$")


def _page(rows, key, extra=None):
    """A list with its paging: {key: rows[offset:offset+limit], total, limit, offset, ...extra}."""
    try:
        limit = min(max(int(request.args.get("limit", 500)), 1), 5000)
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError:
        limit, offset = 500, 0
    out = {key: rows[offset:offset + limit], "total": len(rows), "limit": limit, "offset": offset}
    out.update(extra or {})
    return jsonify(out)


def _on(setting):
    if cfg(setting) != "1":
        abort(404)


def _hours(default, top):
    a = request.args.get("hours", "")
    return min(max(int(a), 1), top) if a.isdigit() else default


# ------------------------------------------------------------------ APRS

@bp.route("/api/v1/aprs/stations")
@keyed("aprs")
def aprs_stations():
    """The APRS Stations list: ?kind=, ?q= (call sign), ?hours= (default the site's window), ?airports=0 leaves out airports' own weather relayed over APRS. Every field the service keeps."""
    _on("aprs_enabled")
    from . import wxsources
    kind = request.args.get("kind", "")
    kind = kind if kind in ap.KIND_LABELS else ""
    q = re.sub(r"[^A-Za-z0-9*-]", "", request.args.get("q", ""))[:12].upper()
    hours = _hours(cfg_int("aprs_window_hours"), 168)
    rows = [dict(r, airport=wxsources.is_airport_call(r.get("call"))) for r in ap.stations_cached(kind, q, hours)]
    if request.args.get("airports") == "0":
        rows = [r for r in rows if not r["airport"]]
    return _page(rows, "stations", {"hours": hours, "kinds": ap.KIND_LABELS, "credit": ap.CREDIT})


@bp.route("/api/v1/aprs/stations/<path:call>")
@keyed("aprs")
def aprs_station(call):
    """One station's page: the station, its trail and its weather. A slash in a call (147.090/R) is written as a tilde."""
    _on("aprs_enabled")
    call = call.replace("~", "/").upper()
    if not CALL_RE.match(call) and not re.match(r"^[A-Za-z0-9 _.\-/]{1,20}$", call):
        abort(404)
    d = ap.station(call)
    if d is None:
        abort(404)
    return jsonify(dict(d, kinds=ap.KIND_LABELS, credit=ap.CREDIT))


@bp.route("/api/v1/aprs/weather")
@keyed("aprs")
def aprs_weather():
    """APRS Weather: every station that sent weather lately, with its readings. ?airports=0 leaves out airports."""
    _on("aprs_enabled")
    from . import wxsources
    rows = [dict(w, airport=wxsources.is_airport_call(w.get("call"))) for w in ap.weather()]
    if request.args.get("airports") == "0":
        rows = [w for w in rows if not w["airport"]]
    return _page(rows, "weather", {"credit": ap.CREDIT})


@bp.route("/api/v1/aprs/overview")
@keyed("aprs")
def aprs_overview():
    """The numbers at the top of the APRS pages."""
    _on("aprs_enabled")
    st = ap.stats()
    d = (st.get("data") or {}) if st.get("ok") else {}
    return jsonify({"ok": bool(st.get("ok")), "note": st.get("note", ""), "heard_last_hour": d.get("heard_hour"), "heard_in_window": d.get("heard_window"), "window_hours": (d.get("config") or {}).get("window_hours"),
                    "weather_now": d.get("weather_now"), "by_kind": d.get("kinds"), "kinds": ap.KIND_LABELS, "credit": ap.CREDIT})


# ------------------------------------------------------------------ satellites

@bp.route("/api/v1/satellites")
@keyed("satellites")
def sat_list():
    """Every tracked satellite: what it is, its radios and frequencies, what it is used for, whether operators heard it lately, how to work it and how old its orbit data is."""
    _on("satpass_enabled")
    from . import satpass
    return jsonify(satpass.api_catalog())


@bp.route("/api/v1/satellites/passes")
@keyed("satellites")
def sat_passes():
    """Satellite Passes: ?lat= and ?lon= (or ?q= a place name; the site's map center when neither), ?hours=, ?min= (lowest peak elevation), ?sat= (norad numbers, repeat or comma). Each pass has its times, sky track, light note, tuning steps and Doppler shift."""
    _on("satpass_enabled")
    from . import satpass
    return jsonify(satpass.api_passes())


@bp.route("/api/v1/satellites/positions")
@keyed("satellites")
def sat_positions():
    """Where the satellites are right now (GeoJSON, as the Satellite Map draws them): a point with its card for each, the path of the next minutes and, when the site draws them, the footprint. ?sat= narrows."""
    _on("satpass_enabled")
    from . import satpass
    data = satpass.map_geojson() if cfg("satmap_enabled") == "1" else {"type": "FeatureCollection", "features": []}
    want = {x for v in request.args.getlist("sat") for x in v.replace(" ", "").split(",") if x.isdigit()}
    if want:
        data = {"type": "FeatureCollection", "features": [f for f in data["features"] if str(f["properties"].get("norad")) in want]}
    return jsonify(data)


@bp.route("/api/v1/satellites/images")
@keyed("satellites")
def sat_images():
    """Satellite Images: the pictures members' receivers sent and the animation loops. ?sat=, ?kind=, ?rx=, ?from=, ?to= (YYYY-MM-DD), ?page=, ?limit=."""
    from . import satimages
    return jsonify(satimages.api_gallery())


# ------------------------------------------------------------------ mesh

def _clean_node(n):
    n = dict(n)
    n.pop("community", None)   # which private feed a node was heard on is not public
    n.pop("public_direct", None)
    return n


@bp.route("/api/v1/mesh/overview")
@keyed("mesh")
def mesh_overview():
    """The Mesh overview: the tiles, roles, firmware and hardware counts, gateways, busiest and newest nodes, the problems to look at and the links, all worked out from what was heard."""
    _on("mesh_enabled")
    o = ms.overview()
    st = ms.stats()
    d = (st.get("data") or {}) if st.get("ok") else {}
    keep = ("heard_hour", "heard_day", "nodes", "meshtastic", "meshcore", "placed", "routers")
    return jsonify({"overview": o, "stats": {k: d.get(k) for k in keep}, "role_colors": ms.ROLE_COLORS, "credit": ms.CREDIT})


@bp.route("/api/v1/mesh/nodes")
@keyed("mesh")
def mesh_nodes():
    """The Mesh Nodes list (every field the service keeps): ?q= (name or id), ?role= (number), ?hours= (default 168, up to 2160), ?network=meshtastic|meshcore, ?placed=1 (only nodes with a position),
    ?community= (one published community's nodes)."""
    _on("mesh_enabled")
    a = request.args
    slug = a.get("community", "")
    if slug:
        from . import communities as cm
        c = cm.get(slug) if cfg("mesh_communities_enabled") == "1" else None
        if c is None or not c["published"]:
            abort(404)
        rows = [_clean_node(n) for n in cm.community_nodes(c)]
        if a.get("placed") == "1":
            rows = [n for n in rows if n.get("lat") is not None]
        return _page(rows, "nodes", {"community": slug, "area": cm.polygon_of(c), "credit": ms.CREDIT})
    q = re.sub(r"[^A-Za-z0-9!_ .-]", "", a.get("q", ""))[:30].strip()
    role = a.get("role", "") if a.get("role", "").isdigit() else ""
    net = a.get("network", "") if a.get("network", "") in ("meshtastic", "meshcore") else ""
    hours = _hours(168, 2160)
    rows = [_clean_node(n) for n in ms.nodes_cached(q, role, hours, a.get("placed") == "1", net)]
    return _page(rows, "nodes", {"hours": hours, "roles": {"0": "Client", "1": "Client (muted)", "2": "Router", "3": "Router and client", "4": "Repeater", "5": "Tracker", "6": "Sensor", "7": "TAK", "9": "Lost and found", "12": "Client (base)"}, "credit": ms.CREDIT})


@bp.route("/api/v1/mesh/nodes/<nid>")
@keyed("mesh")
def mesh_node(nid):
    """One node's page: the node, the gateways that heard it, the nodes it was a gateway for, the direct neighbors it reported (when the site shows links), who the owners say it is and how it was last heard."""
    _on("mesh_enabled")
    if not ID_RE.match(nid):
        abort(404)
    key = nid if nid.startswith("mc-") else "!" + nid.lstrip("!")
    d = ms.node(key)
    if d is None:
        abort(404)
    names = {"!" + h["gateway"].lstrip("!"): h.get("name") or "" for h in d.get("heard_by", [])}
    d["node"]["via"], d["node"]["via_long"] = ms.via_text(d["node"], names, True)
    hid = {h["node_key"] for h in ms.hidden()}
    d["neighbors"] = [x for x in d.get("neighbors", []) if x["id"] not in hid] if cfg("mesh_links_show") == "1" else []
    d["node"] = _clean_node(d["node"])
    d["owners"] = ms.owners_of_node(nid)
    d["credit"] = ms.CREDIT
    return jsonify(d)


@bp.route("/api/v1/mesh/nodes/<nid>/history")
@keyed("mesh")
def mesh_history(nid):
    """The readings a Meshtastic node reported (battery, voltage, channel and air use, temperature, humidity, pressure, wind, rain, light, air quality) averaged into time slots, oldest first. ?hours= (default 24, up to a year)."""
    _on("mesh_enabled")
    if not ID_RE.match(nid) or nid.startswith("mc-"):
        abort(404)
    hours = max(1, min(request.args.get("hours", 24, type=int), 24 * 365))
    rows = ms.history("!" + nid.lstrip("!"), hours)
    if rows is None:
        abort(404)
    return jsonify({"hours": hours, "keep_days": cfg_int("mesh_history_keep_days"), "rows": rows, "credit": ms.CREDIT})


@bp.route("/api/v1/mesh/links")
@keyed("mesh")
def mesh_links():
    """The direct links nodes reported (Neighbor Info) where both ends have a position, as the Mesh Map's Direct Links layer draws them."""
    _on("mesh_enabled")
    return jsonify({"links": ms.placed_links(), "shown": cfg("mesh_links_show") == "1", "days": cfg_int("mesh_links_show_days"), "credit": ms.CREDIT})


@bp.route("/api/v1/mesh/coverage")
@keyed("mesh")
def mesh_coverage():
    """Measured coverage per gateway or observer: how far it heard nodes in each ten-degree direction (from what was heard, not a prediction)."""
    _on("mesh_enabled")
    hid = {h["node_key"] for h in ms.hidden()}
    rows = [g for g in ms.coverage() if ("mc:" + g["id"][3:] if g["network"] == "meshcore" else "!" + g["id"]) not in hid]
    return jsonify({"gateways": rows, "credit": ms.CREDIT, "note": "Measured from what was heard, not a prediction of coverage."})


@bp.route("/api/v1/mesh/health")
@keyed("mesh")
def mesh_health():
    """Mesh Health: what needs attention from the nodes heard lately (quiet routers, low batteries, busy channels, old firmware)."""
    _on("mesh_enabled")
    return jsonify({"health": ms.health(), "credit": ms.CREDIT})


@bp.route("/api/v1/mesh/weather")
@keyed("mesh")
def mesh_weather():
    """Mesh Weather: every node that reported sensor readings lately (newest first). ?hours= (default 24)."""
    _on("mesh_enabled")
    rows = ms.weather(_hours(24, 168))
    return _page(rows, "nodes", {"credit": ms.CREDIT})


@bp.route("/api/v1/mesh/planning")
@keyed("mesh")
def mesh_planning():
    """Mesh Planning: where the next router would help most, the poorly served places and the numbers behind the guess."""
    _on("mesh_enabled")
    p = ms.plan()
    if p is not None:
        hid = {h["node_key"] for h in ms.hidden()}
        for s in p.get("suggestions", []):
            s["nodes"] = [n for n in s["nodes"] if n["id"] not in hid]
    return jsonify({"plan": p, "credit": ms.CREDIT})


@bp.route("/api/v1/mesh/communities")
@keyed("mesh")
def mesh_communities():
    """The published mesh communities: name, about, website and how many nodes and followers each has."""
    _on("mesh_enabled")
    if cfg("mesh_communities_enabled") != "1":
        abort(404)
    from . import communities as cm
    from .db import get_db
    rows = get_db().execute("SELECT c.slug, c.name, c.about, c.website, (SELECT COUNT(*) FROM community_follows f WHERE f.community_id = c.id) AS followers FROM communities c WHERE c.published AND NOT c.system ORDER BY lower(c.name)").fetchall()
    allnodes = ms.nodes_cached("", "", None, False, everything=True)
    out = []
    for r in rows:
        c = cm.get(r["slug"])
        out.append(dict(r, nodes=len(cm.community_nodes(c, allnodes))))
    return _page(out, "communities", {"credit": ms.CREDIT})


@bp.route("/api/v1/mesh/communities/<slug>")
@keyed("mesh")
def mesh_community(slug):
    """One published community's public page: about, area, links, news and events, map pins, its nodes with the numbers the page shows, and its public channels (the names and addresses; keys stay on the site)."""
    _on("mesh_enabled")
    if cfg("mesh_communities_enabled") != "1":
        abort(404)
    from . import communities as cm
    from .db import get_db
    c = cm.get(slug)
    if c is None or not c["published"] or c["system"]:
        abort(404)
    d = get_db()
    nodes = [_clean_node(n) for n in cm.community_nodes(c)]
    posts = d.execute("SELECT p.id, p.title, p.body, p.kind, p.event_at, p.pinned, p.created_at, u.display_name, u.username FROM community_posts p LEFT JOIN users u ON u.id = p.author_id WHERE p.community_id=%s "
                      "ORDER BY p.pinned DESC, COALESCE(p.event_at, p.created_at) DESC LIMIT 40", (c["id"],)).fetchall()
    links = d.execute("SELECT label, url FROM community_links WHERE community_id=%s ORDER BY position, id", (c["id"],)).fetchall()
    pins = d.execute("SELECT id, name, lat, lon, role, status, notes FROM community_pins WHERE community_id=%s ORDER BY lower(name)", (c["id"],)).fetchall()
    chans = [{"name": ch["name"], "address": ch["addr"], "key_bits": ch["key_bits"]} for ch in cm.channels_for(c, 0)]
    return jsonify({"community": {"slug": c["slug"], "name": c["name"], "about": c["about"], "website": c["website"], "area": cm.polygon_of(c),
                                  "followers": d.execute("SELECT COUNT(*) AS n FROM community_follows WHERE community_id=%s", (c["id"],)).fetchone()["n"]},
                    "stats": cm.stats_of(nodes), "nodes": nodes, "pins": [dict(p) for p in pins], "links": [dict(x) for x in links], "channels": chans,
                    "news": [{"id": p["id"], "title": p["title"], "body": p["body"], "kind": p["kind"], "event_at": p["event_at"].isoformat() if p["event_at"] else None, "pinned": p["pinned"], "posted": p["created_at"].isoformat(),
                              "author": p["display_name"] or p["username"] or ""} for p in posts], "credit": ms.CREDIT})
