#!/usr/bin/env python3
"""ArkSignal network feed listener. Receives the JSON that acars_router, acarsdec, dumpvdl2 and dumphfdl send over plain UDP or TCP and hands it, in small batches, to the portal
(POST /internal/intake/<mode>, carrying the stack's SERVICE_TOKEN), which finds the station by the feed ID in each message and keeps or refuses it. Standard library only.

This process does only the cheap, database-free protective work:
  - fails closed: with no answer yet from the portal's settings, or with the feature off, it reads nothing;
  - size limits (a datagram or line longer than the limit is dropped unread), a cap on open TCP connections per address and in total, an idle timeout;
  - a per-source-address message budget per minute;
  - a source address that sends only unknown feed IDs or broken data over TCP is blocked for a while (not over UDP: a UDP source address can be forged, so blocking by it would let anyone lock out a real feeder);
  - a bounded queue towards the portal: when the portal is slow, the newest messages are dropped, never memory grown.
Settings (limits, which modes are on) come from the portal every 30 seconds, so Admin > Settings > Network Feed changes them without a restart. Ports are fixed at start (environment below).
"""
import asyncio
import json
import os
import sys
import time
import urllib.request
from collections import defaultdict, deque

PORTAL = os.environ.get("PORTAL_URL", "http://adsb-portal:8430").rstrip("/")
TOKEN = os.environ.get("SERVICE_TOKEN", "")
PORTS = {  # (mode, proto): port
    ("acars", "udp"): int(os.environ.get("INTAKE_PORT_ACARS", "5550")),
    ("vdl2", "udp"): int(os.environ.get("INTAKE_PORT_VDL2_UDP", "5552")),
    ("vdl2", "tcp"): int(os.environ.get("INTAKE_PORT_VDL2_TCP", "5553")),
    ("hfdl", "tcp"): int(os.environ.get("INTAKE_PORT_HFDL", "5556")),
}
BATCH_SECONDS = float(os.environ.get("INTAKE_BATCH_SECONDS", "2"))
BATCH_MAX = 100
QUEUE_MAX = int(os.environ.get("INTAKE_QUEUE_MAX", "5000"))   # messages waiting for the portal, all sources together

cfg = {"enabled": False, "modes": {}, "max_datagram": 16384, "per_ip_per_minute": 1200, "conn_per_ip": 4, "conn_total": 200, "idle_seconds": 120, "bad_per_minute": 20, "block_minutes": 30}
cfg_ok = False
stats = defaultdict(int)
blocked = {}                      # ip -> until
budget = defaultdict(lambda: [0, 0])   # ip -> [minute, count]
bad = defaultdict(lambda: [0, 0])      # ip -> [minute, count] (unknown IDs and broken data)
conns = defaultdict(int)
queue = defaultdict(list)         # (mode, proto, ip) -> [items]
queued = 0
sema = None


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def call(path, body=None):
    req = urllib.request.Request(PORTAL + path, data=(json.dumps(body).encode() if body is not None else None), headers={"X-Service-Token": TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


async def refresh_config():
    global cfg_ok
    while True:
        try:
            new = await asyncio.get_running_loop().run_in_executor(None, call, "/internal/intake/config")
            cfg.update({k: v for k, v in new.items() if k in cfg})
            cfg_ok = True
        except Exception as e:   # keep the last settings; before the first answer the feature stays closed
            stats["config_errors"] += 1
            if stats["config_errors"] % 10 == 1:
                log("settings not read:", e)
        await asyncio.sleep(30)


def is_blocked(ip):
    t = blocked.get(ip)
    if t and t > time.time():
        return True
    blocked.pop(ip, None)
    return False


def over_budget(ip):
    m = int(time.time() // 60)
    b = budget[ip]
    if b[0] != m:
        b[0], b[1] = m, 0
    b[1] += 1
    return b[1] > cfg["per_ip_per_minute"]


def note_bad(ip, n=1, block=True):
    m = int(time.time() // 60)
    b = bad[ip]
    if b[0] != m:
        b[0], b[1] = m, 0
    b[1] += n
    if block and b[1] >= cfg["bad_per_minute"]:
        blocked[ip] = time.time() + cfg["block_minutes"] * 60
        stats["blocked_sources"] += 1
        log("blocked", ip, "for", cfg["block_minutes"], "minutes (unknown or broken data)")


def accept_line(mode, proto, ip, raw):
    """One datagram or line: drop what is oversized, over budget or not a JSON object, queue the rest."""
    global queued
    if not cfg_ok or not cfg["enabled"] or not cfg["modes"].get(mode):
        stats["refused_off"] += 1
        return
    if len(raw) > cfg["max_datagram"]:
        stats["too_big"] += 1
        note_bad(ip, block=(proto == "tcp"))
        return
    if over_budget(ip):
        stats["over_budget"] += 1
        return
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            stats["broken"] += 1
            note_bad(ip, block=(proto == "tcp"))
            continue
        if not isinstance(obj, dict):
            stats["broken"] += 1
            note_bad(ip, block=(proto == "tcp"))
            continue
        if queued >= QUEUE_MAX:
            stats["queue_full"] += 1
            continue
        queue[(mode, proto, ip)].append(obj)
        queued += 1
        stats["queued"] += 1


class UDP(asyncio.DatagramProtocol):
    def __init__(self, mode):
        self.mode = mode

    def datagram_received(self, data, addr):
        ip = addr[0]
        if is_blocked(ip):
            return
        accept_line(self.mode, "udp", ip, data.decode("utf-8", "replace"))


async def tcp_client(mode, reader, writer):
    ip = (writer.get_extra_info("peername") or ("?",))[0]
    if not cfg_ok or not cfg["enabled"] or not cfg["modes"].get(mode) or is_blocked(ip) or conns[ip] >= cfg["conn_per_ip"] or sum(conns.values()) >= cfg["conn_total"]:
        stats["tcp_refused"] += 1
        writer.close()
        return
    conns[ip] += 1
    try:
        while True:
            try:
                line = await asyncio.wait_for(reader.readline(), cfg["idle_seconds"])
            except (asyncio.TimeoutError, ValueError, asyncio.LimitOverrunError):   # silent too long, or a line longer than the limit
                stats["tcp_closed_idle_or_long"] += 1
                note_bad(ip, 5)
                break
            if not line:
                break
            if is_blocked(ip) or not cfg["enabled"]:
                break
            accept_line(mode, "tcp", ip, line.decode("utf-8", "replace"))
    except (ConnectionError, OSError):
        pass
    finally:
        conns[ip] -= 1
        if conns[ip] <= 0:
            conns.pop(ip, None)
        try:
            writer.close()
        except OSError:
            pass


def post_batch(mode, proto, ip, items):
    r = call("/internal/intake/" + mode, {"src": ip, "proto": proto, "items": items})
    return r


async def flusher():
    global queued
    loop = asyncio.get_running_loop()
    while True:
        await asyncio.sleep(BATCH_SECONDS)
        work = list(queue.items())
        queue.clear()
        queued = 0
        for (mode, proto, ip), items in work:
            for i in range(0, len(items), BATCH_MAX):
                chunk = items[i:i + BATCH_MAX]
                try:
                    async with sema:
                        r = await loop.run_in_executor(None, post_batch, mode, proto, ip, chunk)
                except Exception as e:
                    stats["portal_errors"] += 1
                    if stats["portal_errors"] % 20 == 1:
                        log("portal did not take a batch:", e)
                    continue
                stats["accepted"] += r.get("accepted", 0)
                stats["held"] += r.get("held", 0)
                u = r.get("unknown", 0)
                stats["unknown"] += u
                if u:
                    note_bad(ip, u, block=(proto == "tcp"))


async def housekeeping():
    while True:
        await asyncio.sleep(60)
        now = time.time()
        for ip in [k for k, t in blocked.items() if t < now]:
            blocked.pop(ip, None)
        m = int(now // 60)
        for tbl in (budget, bad):
            for ip in [k for k, v in tbl.items() if v[0] < m - 1]:
                tbl.pop(ip, None)
        log("stats", dict(stats), "open", sum(conns.values()), "blocked", len(blocked))


async def main():
    global sema
    if not TOKEN:
        sys.exit("SERVICE_TOKEN is not set: the network feed listener will not start without the stack's shared secret.")
    sema = asyncio.Semaphore(4)
    loop = asyncio.get_running_loop()
    for (mode, proto), port in PORTS.items():
        if port <= 0:
            continue
        if proto == "udp":
            await loop.create_datagram_endpoint(lambda m=mode: UDP(m), local_addr=("0.0.0.0", port))
        else:
            await asyncio.start_server(lambda r, w, m=mode: tcp_client(m, r, w), "0.0.0.0", port, limit=262144)
        log("listening", proto.upper(), port, mode)
    await asyncio.gather(refresh_config(), flusher(), housekeeping())


if __name__ == "__main__":
    asyncio.run(main())
