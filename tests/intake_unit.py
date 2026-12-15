"""The network feed listener (deploy/intake/intake.py) on its own, against a fake portal on this computer: it fails closed, refuses to start without the stack's secret, forwards UDP and TCP JSON to the portal
with the secret, drops oversized and broken data, keeps to the per-address limits, blocks a TCP source that sends only unknown IDs (and does not block a UDP source, which can be forged), and follows the
settings the portal gives. No test box needed."""
import json, os, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer

here = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(here, "..", "deploy", "intake", "intake.py")
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)

state = {"cfg": {"enabled": True, "modes": {"acars": True, "vdl2": True, "hfdl": True}, "max_datagram": 2000, "per_ip_per_minute": 50, "conn_per_ip": 2, "conn_total": 10, "idle_seconds": 5, "bad_per_minute": 5, "block_minutes": 1},
         "got": [], "tokens": set(), "unknown": False, "cfg_down": False}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        state["tokens"].add(self.headers.get("X-Service-Token"))
        if state["cfg_down"]:
            self.send_response(503); self.end_headers(); return
        b = json.dumps(state["cfg"]).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        state["tokens"].add(self.headers.get("X-Service-Token"))
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        state["got"].append((self.path.rsplit("/", 1)[1], body))
        n = len(body["items"])
        b = json.dumps({"ok": True, "accepted": 0 if state["unknown"] else n, "unknown": n if state["unknown"] else 0, "held": 0}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_address[1]
base = 26550
ENV = dict(os.environ, SERVICE_TOKEN="tok123", PORTAL_URL=f"http://127.0.0.1:{PORT}", INTAKE_PORT_ACARS=str(base), INTAKE_PORT_VDL2_UDP=str(base + 2), INTAKE_PORT_VDL2_TCP=str(base + 3), INTAKE_PORT_HFDL=str(base + 6), INTAKE_BATCH_SECONDS="0.3")

r = subprocess.run([sys.executable, "-I", SCRIPT], env={k: v for k, v in ENV.items() if k != "SERVICE_TOKEN"}, capture_output=True, text=True, timeout=20)
check("it refuses to start without the stack's shared secret", r.returncode != 0 and "SERVICE_TOKEN" in (r.stderr + r.stdout), r.stderr)

def start(env=ENV):
    p = subprocess.Popen([sys.executable, "-I", SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(1.5); return p
def udp(port, data):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.sendto(data if isinstance(data, bytes) else data.encode(), ("127.0.0.1", port)); s.close()
def items(mode=None):
    return [i for m, b in state["got"] if mode in (None, m) for i in b["items"]]
def wait(): time.sleep(1.0)

# fail closed: the portal's settings cannot be read yet
state["cfg_down"] = True
p = start()
udp(base, '{"station_id":"ARK-aaaaaaaaaaaaaaaaaaaa","text":"x"}'); wait()
check("with no answer from the portal's settings it reads nothing", not state["got"])
state["cfg_down"] = False
p.terminate(); p.wait(timeout=10)

p = start()
time.sleep(1)   # settings are read at start
udp(base, '{"station_id":"ARK-aaaaaaaaaaaaaaaaaaaa","text":"hello"}'); wait()
check("a UDP datagram of JSON is passed to the portal, with the shared secret", items("acars") == [{"station_id": "ARK-aaaaaaaaaaaaaaaaaaaa", "text": "hello"}] and state["tokens"] == {"tok123"}, (state["got"], state["tokens"]))
check("the batch says where it came from and by which road", state["got"][-1][1]["src"] == "127.0.0.1" and state["got"][-1][1]["proto"] == "udp")
n0 = len(items()); udp(base, "x" * 5000); udp(base, "not json"); udp(base, "[1,2,3]"); udp(base, '"text"'); wait()
check("an oversized datagram, broken JSON and JSON that is not an object are dropped", len(items()) == n0)
udp(base + 2, '{"vdl2":{"station":"ARK-bbbbbbbbbbbbbbbbbbbb"}}\n{"vdl2":{"station":"ARK-bbbbbbbbbbbbbbbbbbbb","n":2}}'); wait()
check("a datagram of several lines is several messages, on the VDL2 road", len(items("vdl2")) == 2)

def tcp(port, lines, hold=0.0):
    s = socket.create_connection(("127.0.0.1", port), timeout=5); s.sendall(("\n".join(lines) + "\n").encode()); time.sleep(hold); return s
s = tcp(base + 6, ['{"hfdl":{"station":"ARK-cccccccccccccccccccc"}}']); wait(); s.close()
check("a TCP line is passed on, on the HFDL road", len(items("hfdl")) == 1 and state["got"][-1][1]["proto"] == "tcp")

state["cfg"]["modes"]["hfdl"] = False; time.sleep(32)
n0 = len(items("hfdl"))
s = tcp(base + 6, ['{"hfdl":{"station":"ARK-cccccccccccccccccccc"}}']); wait()
try: s.close()
except OSError: pass
check("switching a mode off in the portal's settings stops it within half a minute, with no restart", len(items("hfdl")) == n0)
state["cfg"]["modes"]["hfdl"] = True; state["cfg"]["enabled"] = False; time.sleep(32)
n0 = len(items()); udp(base, '{"station_id":"ARK-aaaaaaaaaaaaaaaaaaaa","text":"off"}'); wait()
check("switching the whole feature off stops everything", len(items()) == n0)
state["cfg"]["enabled"] = True; time.sleep(32)

# limits: two connections per address, then refused
a = tcp(base + 3, [], 0.2); b = tcp(base + 3, [], 0.2); c = socket.create_connection(("127.0.0.1", base + 3), timeout=5); time.sleep(0.5)
c.settimeout(2)
try: closed = c.recv(1) == b""
except (socket.timeout, OSError): closed = False
check("a third open connection from the same address is closed at once", closed)
a.close(); b.close(); c.close(); time.sleep(0.5)

# a UDP source sending only unknown IDs is not blocked (the address can be forged)
state["unknown"] = True
for i in range(12): udp(base, '{"station_id":"ARK-zzzzzzzzzzzzzzzzzzzz","i":%d}' % i); time.sleep(0.05)
wait(); state["unknown"] = False
n0 = len(items()); udp(base, '{"station_id":"ARK-aaaaaaaaaaaaaaaaaaaa","text":"still ok"}'); wait()
check("a UDP source that sent unknown IDs is not blocked", len(items()) == n0 + 1)

# a TCP source sending only unknown IDs is blocked
state["unknown"] = True
s = tcp(base + 3, ['{"vdl2":{"station":"ARK-zzzzzzzzzzzzzzzzzzzz"}}'] * 8); wait(); s.close(); state["unknown"] = False; time.sleep(0.5)
n0 = len(items())
s2 = socket.create_connection(("127.0.0.1", base + 3), timeout=5)
try: s2.sendall(b'{"vdl2":{"station":"ARK-aaaaaaaaaaaaaaaaaaaa"}}\n')
except OSError: pass
wait(); s2.close()
check("a TCP source that only sends unknown IDs is blocked for a while", len(items()) == n0)

# the per-address budget
time.sleep(1)
p.terminate(); p.wait(timeout=10)
state["got"].clear(); state["cfg"]["per_ip_per_minute"] = 5
p = start(); time.sleep(1)
for i in range(15): udp(base, '{"station_id":"ARK-aaaaaaaaaaaaaaaaaaaa","i":%d}' % i); time.sleep(0.02)
wait()
check("a source over its per-minute budget is cut off", 0 < len(items()) <= 6, len(items()))
p.terminate(); p.wait(timeout=10)
print("ALL PASS" if ok_all else "SOME FAILED")
sys.exit(0 if ok_all else 1)
