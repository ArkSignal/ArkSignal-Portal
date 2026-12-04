"""The portal still starts when its start-up database work deadlocks with a web worker that is already writing: the database stops one of the two, and start-up tries again."""
import json, subprocess

ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
DK = "echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker"
def ssh(cmd):
    return subprocess.run(["ssh", "-q", "nastemp", f"{DK} {cmd}"], capture_output=True, text=True, timeout=200).stdout

subprocess.run(["scp", "-q", "startdeadlock_tick.py", "nastemp:adsb-portal/startdeadlock_tick.py"], check=True)
ssh("cp ~/adsb-portal/startdeadlock_tick.py adsb-portal:/tmp/startdeadlock_tick.py")
out = ssh("exec -w /app -e PYTHONPATH=/app adsb-portal python /tmp/startdeadlock_tick.py 2>&1")
line = [l for l in out.splitlines() if l.startswith('{"started"')]
r = json.loads(line[-1]) if line else {"error": out[-400:]}
check("start-up met the other session's lock (the collision was set up)", r.get("waited") and r.get("other") == "went through", r)
check("the portal started all the same", r.get("started"), r)
print("ALL PASS" if ok_all else "SOME FAILED")
raise SystemExit(0 if ok_all else 1)
