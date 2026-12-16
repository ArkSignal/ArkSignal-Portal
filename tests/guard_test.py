"""Feeder Protection: the in-container checks (guard_unit.py), the upload addresses refusing a paused station and impossible ship jumps, and the admin page."""
import os, re, subprocess, requests
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
D = "echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker "
def ssh(cmd): return subprocess.run(["ssh", "-q", "nastemp", cmd], capture_output=True, text=True).stdout
def psql(sql): return ssh(D + f"exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\"").strip()
subprocess.run(["scp", "-q", "guard_unit.py", "nastemp:adsb-portal/guard_unit.py"], check=True, capture_output=True)
ssh(D + "cp ~/adsb-portal/guard_unit.py adsb-portal:/tmp/guard_unit.py")
out = ssh(D + "exec -w /app -e PYTHONPATH=/app adsb-portal python /tmp/guard_unit.py")
print(out)
check("guard_unit.py passes inside the portal container", "ALL PASS" in out and "FAIL" not in out, out[-600:])
adm = sess("marty", PW); plain = sess("plain1", "plainpassword1")
check("the admin page needs the feeder permission", plain.get(B + "/admin/feeder-protection").status_code == 404 and adm.get(B + "/admin/feeder-protection").status_code == 200)
psql("DELETE FROM guard_stations"); psql("INSERT INTO guard_stations (kind, station, banned, reason) VALUES ('ais', '999999', TRUE, 'ZZ test reason')")
pg = adm.get(B + "/admin/feeder-protection").text
check("a held station is listed with its reason", "ZZ test reason" in pg and "Banned" in pg)
t = re.search(r'name="csrf_token" value="([^"]+)"', pg).group(1)
r = adm.post(B + "/admin/feeder-protection/ais/999999/release", data={"csrf_token": t}, headers={"X-Requested-With": "XMLHttpRequest"})
check("release works and is audited", r.status_code == 200 and r.json()["ok"] and psql("select banned from guard_stations where station='999999'") == "f" and int(psql("select count(*) from audit_log where action='guard.release'")) >= 1, r.text[:200])
check("settings are on the Settings page", "guard_ship_max_knots" in adm.get(B + "/admin/settings/aircraft").text)
psql("DELETE FROM guard_stations")
print("ALL PASS" if ok_all else "SOME FAILED")
