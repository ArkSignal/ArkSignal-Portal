"""The network feed (deploy/intake): acars_router, acarsdec, dumpvdl2 and dumphfdl send their JSON to this site over plain UDP or TCP, the way they already feed airframes.io, with no bridge program.

A small listener container (deploy/intake/intake.py) owns the sockets and does only the cheap protective work (size limits, connection limits, rate limits per source address, blocking a guessing address).
It then passes each batch here, over the stack's internal network and with the stack's SERVICE_TOKEN, and this module does everything that needs the database: the station is found by the feed ID the
message carries, switched-off stations and unknown IDs are refused and counted, the station's own limits and the abuse checks apply (guard.gate), the feed ID is replaced by the station's public ID before the
message is kept, and the messages go to the ACARS service exactly as an https upload would.

The UDP and TCP feed is NOT encrypted, so the feed ID can be read by anyone on the path. What that allows is false messages as that station until the member makes a new ID (My ACARS Stations)."""
import hmac
import os

from flask import Blueprint, abort, jsonify, request

from . import acars, csrf, guard
from .db import get_db
from .settings import cfg, cfg_int

bp = Blueprint("intake", __name__)

MODES = ("acars", "vdl2", "hfdl")


def enabled():
    return cfg("intake_enabled") == "1" and cfg("acars_enabled") == "1"


def mode_on(mode):
    return enabled() and cfg("intake_%s_on" % mode) == "1"


def public_info(request_host=""):
    """What members are told: the host name, the ports, which feeds are on."""
    host = cfg("feed_host") or cfg("main_address") or request_host
    return {"on": enabled(), "host": host, "acars": mode_on("acars"), "vdl2": mode_on("vdl2"), "hfdl": mode_on("hfdl"),
            "p_acars": cfg_int("intake_port_acars"), "p_vdl2_udp": cfg_int("intake_port_vdl2_udp"), "p_vdl2_tcp": cfg_int("intake_port_vdl2_tcp"), "p_hfdl": cfg_int("intake_port_hfdl")}


def _guard():
    """Only the intake container may call: it must carry the stack's token (with no token set the feature refuses, rather than open), and a request that came through the public proxy is never accepted."""
    want = os.environ.get("SERVICE_TOKEN", "")
    if not want:
        abort(503)
    if request.headers.get("X-Forwarded-For") or request.headers.get("X-Real-IP") or request.headers.get("Forwarded"):
        abort(404)
    if not hmac.compare_digest(request.headers.get("X-Service-Token", ""), want):
        abort(404)


def settings_for_listener():
    return {
        "enabled": enabled(),
        "modes": {m: mode_on(m) for m in MODES},
        "max_datagram": cfg_int("intake_max_datagram"),
        "per_ip_per_minute": cfg_int("intake_per_ip_per_minute"),
        "conn_per_ip": cfg_int("intake_conn_per_ip"),
        "conn_total": cfg_int("intake_conn_total"),
        "idle_seconds": cfg_int("intake_idle_seconds"),
        "bad_per_minute": cfg_int("intake_bad_per_minute"),
        "block_minutes": cfg_int("intake_block_minutes"),
    }


@bp.route("/internal/intake/config")
@csrf.exempt
def config():
    _guard()
    return jsonify(settings_for_listener())


@bp.route("/internal/intake/<mode>", methods=["POST"])
@csrf.exempt
def push(mode):
    """A batch from one source address: {"src": "...", "proto": "udp|tcp", "items": [json objects]}. The answer counts what was kept and what was refused, so the listener can block an address that only guesses."""
    _guard()
    if mode not in MODES:
        abort(404)
    if (request.content_length or 0) > 4_000_000:
        return jsonify(ok=False, error="too_large"), 413
    if not mode_on(mode):
        return jsonify(ok=False, error="switched_off", accepted=0, unknown=0, held=0), 200
    body = request.get_json(silent=True) or {}
    proto = "tcp" if body.get("proto") == "tcp" else "udp"
    items = [m for m in (body.get("items") or []) if isinstance(m, dict)][: max(1, cfg_int("acars_max_per_post")) * 5]
    by = {}
    unknown = 0
    for m in items:
        fid = acars.feed_id_of(m)
        if not fid:
            unknown += 1
            continue
        by.setdefault(fid, []).append(m)
    accepted = held = 0
    for fid, msgs in by.items():
        row = acars.by_feed_id(fid)
        if row is None or row["disabled"] or not row["feed_enabled"]:
            unknown += len(msgs)
            continue
        if guard.gate("acars", row["station_id"], len(msgs)):
            held += len(msgs)
            continue
        msgs = [acars.scrub_feed_id(m, row["station_id"]) for m in msgs][: max(1, cfg_int("acars_max_per_post"))]
        ok, d = acars.forward(row["station_id"], msgs)
        if not ok:
            return jsonify(ok=False, error="service_down", accepted=accepted, unknown=unknown, held=held), 503
        n = (d.get("new", 0) + d.get("duplicates", 0)) if isinstance(d, dict) else len(msgs)
        acars.note_report(row["station_id"], n)
        db = get_db()
        db.execute("UPDATE acars_stations SET feed_last=now(), feed_via=%s WHERE id=%s", (mode + " " + proto, row["id"]))
        db.commit()
        accepted += len(msgs)
    return jsonify(ok=True, accepted=accepted, unknown=unknown, held=held)
