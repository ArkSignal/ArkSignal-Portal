"""The 3D Map (/live/3d) in headless Chrome with software WebGL: it opens tilted, draws the live aircraft above their place on the
ground (its camera arithmetic agrees with the map library's), tilts and turns, selects an aircraft and shows its card, is reached
from the live map's Maps panel, takes its tilt and height from Admin settings, and fits a phone. Skipped without WebGL."""
import os, re, sys, time
import requests
try:
    from selenium import webdriver
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By
except ImportError:
    print("SKIP live3d_test: selenium not installed"); sys.exit(0)
B = os.environ.get("MOBILE_BASE", f"http://{os.environ.get('TEST_HOST', 'test-box.invalid')}:18430")
bad = []
def check(n, c, x=""):
    print(("PASS " if c else "FAIL ") + n, "" if c else x)
    if not c: bad.append(n)

page = requests.get(B + "/live/3d", timeout=20)
check("the page answers", page.status_code == 200, str(page.status_code))
check("the starting tilt and height stretch come from the settings", re.search(r'"exag": 3(\.0)?\b', page.text) and '"pitch": 55' in page.text)
check("the menu lists it", 'href="/live/3d"' in page.text)
check("it is credited on About", "MapLibre" in requests.get(B + "/about", timeout=20).text)


def browser(w, h):
    o = webdriver.ChromeOptions()
    for a in ("--headless=new", f"--window-size={w},{h}", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"):
        o.add_argument(a)
    return webdriver.Chrome(options=o)


def state(d):
    return d.execute_script("return window.l3Debug && window.l3Debug()")


def wait(d, test, secs=40):
    st = None
    for _ in range(secs):
        st = state(d)
        if st and test(st):
            return st
        time.sleep(1)
    return st


d = browser(1300, 850)
try:
    d.get(B + "/live/3d")
    if not d.execute_script("return !!document.createElement('canvas').getContext('webgl2')||!!document.createElement('canvas').getContext('webgl')"):
        print("SKIP: no WebGL in this browser"); sys.exit(1 if bad else 0)
    st = wait(d, lambda s: s["ready"] and s["drawn"] > 0)
    check("the map loads and aircraft are drawn", st and st["ready"] and st["drawn"] > 0, str(st)[:300])
    check("the whole map, with its bottom bar, fits in the window", d.execute_script("return document.getElementById('l3bar').getBoundingClientRect().bottom <= window.innerHeight"))
    check("it opens tilted", st and abs(st["pitch"] - 55) < 1, str(st and st["pitch"]))
    check("our camera agrees with the map library's on the ground", st and st["error"] < 2, str(st and st["error"]))
    high = [p for p in (st["points"] if st else []) if not p["gnd"] and (p["alt"] or 0) > 2000 and p["ground"] is not None]
    check("a flying aircraft is drawn above its place on the ground", not high or all(p["y"] < p["ground"] for p in high), str(high[:3]))
    d.find_element(By.ID, "l3right").click(); time.sleep(1.2)
    d.find_element(By.ID, "l3up").click(); time.sleep(1.2)
    st = state(d)
    check("the buttons turn and tilt the map", st["bearing"] > 20 and st["pitch"] > 60, str((st["bearing"], st["pitch"])))
    check("the camera still agrees after turning and tilting", st["error"] < 2, str(st["error"]))
    d.find_element(By.ID, "l3north").click(); time.sleep(1.2)
    check("north up again", abs(state(d)["bearing"]) < 1, str(state(d)["bearing"]))
    st = state(d)
    mid = [p for p in st["points"] if 320 < p["x"] < 1150 and 80 < p["y"] < 560]
    if mid:
        box = d.find_element(By.ID, "l3map")
        for p in mid[:4]:
            ActionChains(d).move_to_element_with_offset(box, int(p["x"] - box.size["width"] / 2), int(p["y"] - box.size["height"] / 2)).click().perform()
            time.sleep(1.5)
            if state(d)["selected"]:
                break
        st = state(d)
        check("clicking an aircraft opens its card", st["selected"] and d.find_element(By.ID, "l3card").is_displayed(), st["selected"])
        if st["selected"]:
            check("the card links to Sky View and Flight Progress", d.find_element(By.ID, "l3sky").get_attribute("href").endswith("/skyview/" + st["selected"])
                  and d.find_element(By.ID, "l3prog").get_attribute("href").endswith("/flight/" + st["selected"]))
            d.find_element(By.ID, "l3follow").click(); time.sleep(0.5)
            check("Follow switches on", state(d)["follow"])
            d.find_element(By.ID, "l3x").click(); time.sleep(0.5)
            check("closing the card lets the aircraft go", not state(d)["selected"])
    else:
        print("SKIP: no aircraft in a clickable spot")
    d.find_element(By.CSS_SELECTOR, "#l3bar [data-img=sat]").click(); time.sleep(1)
    check("the aerial picture can be chosen", state(d)["image"] == "sat")
    d.find_element(By.CSS_SELECTOR, "#l3bar [data-img=map]").click()
    errors = [e["message"] for e in d.get_log("browser") if e["level"] == "SEVERE" and "/api/trace/" not in e["message"] and "tile" not in e["message"].lower()]
    check("no browser errors", not errors, str(errors[:3]))

    d.get(B + "/live"); time.sleep(5)
    d.find_element(By.ID, "lv-mapsbtn").click(); time.sleep(0.8)
    link = d.find_element(By.ID, "lv-3dlink")
    check("the live map's Maps panel offers it", link.is_displayed() and link.text.strip() == "View in 3D", link.text)
    link.click(); time.sleep(2)
    check("it opens at the same spot", "/live/3d" in d.current_url and "#" in d.current_url, d.current_url)
finally:
    d.quit()

d = browser(500, 900)
try:
    d.execute_cdp_cmd("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 800, "deviceScaleFactor": 1, "mobile": True})
    d.get(B + "/live/3d")
    wait(d, lambda s: s["ready"])
    check("it fits a phone without sideways scrolling", d.execute_script("return document.documentElement.scrollWidth <= window.innerWidth"))
    inside = d.execute_script("var o=document.getElementById('l3').getBoundingClientRect();return ['l3ctl','l3bar','l3count'].map(function(i){var r=document.getElementById(i).getBoundingClientRect();return r.left>=o.left&&r.right<=o.right&&r.bottom<=o.bottom})")
    check("the controls stay inside the map on a phone", all(inside), str(inside))
finally:
    d.quit()
print("ALL PASS" if not bad else "FAIL: %s" % bad)
sys.exit(1 if bad else 0)
