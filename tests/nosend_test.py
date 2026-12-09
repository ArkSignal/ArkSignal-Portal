"""Made-up test stations must never reach the public networks (Meshtastic, APRS-IS and CWOP, SondeHub).
Checks the block itself on this PC, that every sending path uses it, and that the test box's containers carry it (read-only). Run it first: a failure means do not run the other suites."""
import ast
import importlib.util
import ipaddress
import os
import socket
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ok_all = True


def check(name, cond, extra=""):
    global ok_all
    ok_all = ok_all and bool(cond)
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra)


def read(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


# ---- the rule itself, with name lookups replaced so nothing is asked of the network
ADDR = {"mqtt.meshtastic.org": "34.1.2.3", "rotate.aprs2.net": "44.1.2.3", "api.v2.sondehub.org": "52.1.2.3", "mesh-mqtt": "127.0.0.2", "127.0.0.1": "127.0.0.1"}


def fake_lookup(host, *a, **k):
    if host not in ADDR:
        raise OSError("unknown")
    return [(2, 1, 6, "", (ADDR[host], 0))]


real_lookup = socket.getaddrinfo
socket.getaddrinfo = fake_lookup
spec = importlib.util.spec_from_file_location("outbound", os.path.join(ROOT, "app", "outbound.py"))
outbound = importlib.util.module_from_spec(spec)
spec.loader.exec_module(outbound)
fn = next(n for n in ast.parse(read("deploy", "mesh", "meshd.py")).body if isinstance(n, ast.FunctionDef) and n.name == "may_send_to")
ns = {"os": os, "socket": socket, "ipaddress": ipaddress}
exec(compile(ast.Module(body=[fn], type_ignores=[]), "meshd", "exec"), ns)

PUBLIC = ("mqtt.meshtastic.org", "rotate.aprs2.net", "api.v2.sondehub.org", "no-such-name", "")
os.environ["NO_PUBLIC_SEND"] = "1"
for label, allowed in (("the portal", outbound.allowed), ("the mesh service", ns["may_send_to"])):
    check(f"{label} on a test box refuses every public network and any name it cannot look up", not any(allowed(h) for h in PUBLIC))
    check(f"{label} on a test box may still use the stand-ins on its own network", allowed("mesh-mqtt") and allowed("127.0.0.1"))
os.environ.pop("NO_PUBLIC_SEND")
if not os.path.exists(outbound.MARKER):
    check("a real site is not held back", outbound.allowed("rotate.aprs2.net") and ns["may_send_to"]("mqtt.meshtastic.org"))
socket.getaddrinfo = real_lookup

# ---- every place that sends goes through it
for path, needle in (("app/aprspush.py", "outbound.allowed(host)"), ("app/bridge.py", "outbound.allowed(host)"), ("app/sonde_reports.py", "outbound.allowed("),
                     ("deploy/mesh/meshd.py", "if not may_send_to(sig[0]):"), ("deploy/mesh/meshd.py", 'if not may_send_to(c["host"]):')):
    check(f"{path} asks before sending ({needle})", needle in read(*path.split("/")))
check("test deploys mark the image and the mesh service, and the mark is never committed",
      "app/no_public_send" in read("tests", "deploy_test.sh") and "app/no_public_send" in read("tests", "deploy_wip.sh") and "NO_PUBLIC_SEND=1" in read("tests", "deploy_mesh.sh") and "app/no_public_send" in read(".gitignore"))


# ---- the containers on the test box really have it
def box(cmd):
    return subprocess.run(["ssh", "-q", "nastemp", "echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker " + cmd], capture_output=True, text=True, timeout=60)


for name in ("adsb-portal", "adsb-portal-persist"):
    check(f"{name} carries the mark", box(f"exec {name} test -f /app/app/no_public_send").returncode == 0)
check("the mesh service is told not to send", "NO_PUBLIC_SEND=1" in box("inspect -f '{{range .Config.Env}}{{println .}}{{end}}' mesh").stdout)

print("ALL PASS" if ok_all else "SOME FAILED")
sys.exit(0 if ok_all else 1)
