"""The maps go round (app/static/worldwrap.js): markers, dots, lines and popups are drawn on whichever copy of the world is in view, the view stays between -180 and 180, and a map cannot zoom out so far
that a place shows twice. Uses the persistent test portal (:18431). Needs selenium and Chrome."""
import os, sys, time, requests
HOST = os.environ.get("TEST_HOST", "test-box.invalid"); B = os.environ.get("COUNTY_BASE", f"http://{HOST}:18431")
ok_all = True
def check(n, c, x=""):
    global ok_all
    print(("PASS " if c else "FAIL ") + n, "" if c else x); ok_all &= bool(c)
for page in ("/live", "/feeders/", "/sondes/map", "/weather/map", "/radio/satellites/map"):
    r = requests.get(B + page)
    if r.status_code == 404:
        print("   (not here:", page, ")"); continue
    check(f"{page} loads it right after Leaflet", r.status_code == 200 and "worldwrap.js" in r.text and r.text.index("/leaflet.js") < r.text.index("worldwrap.js"), r.status_code)
try:
    from selenium import webdriver
except ImportError:
    print("SKIP the browser part: selenium is not installed"); print("ALL PASS" if ok_all else "SOME FAILED"); sys.exit(0)
o = webdriver.ChromeOptions(); o.add_argument("--headless=new"); o.add_argument("--window-size=1400,900"); o.set_capability("goog:loggingPrefs", {"browser": "ALL"})
d = webdriver.Chrome(options=o); J = d.execute_script
# a map of our own on a page that has Leaflet: one of each kind of item, then look where each is drawn
MAKE = """
var el = document.createElement('div'); el.id = 'ww'; el.style.cssText = 'position:fixed;left:0;top:0;width:800px;height:500px;z-index:99999'; document.body.appendChild(el);
var m = window.ww = L.map(el, {zoomAnimation: false, fadeAnimation: false}).setView([20, arguments[0]], 4);
window.wwm = L.marker([20, 175]).addTo(m); window.wwc = L.circleMarker([22, 178]).addTo(m); window.wwl = L.polyline([[18, 170], [18, 179]]).addTo(m); window.wwp = L.popup({autoPan: false}).setLatLng([24, 176]).setContent('x').openOn(m);
"""
WHERE = """
var m = window.ww, box = m.getContainer().getBoundingClientRect();
function inside(r) { return r.right > box.left && r.left < box.right && r.bottom > box.top && r.top < box.bottom; }
return {marker: inside(wwm._icon.getBoundingClientRect()), dot: inside(wwc._path.getBoundingClientRect()), line: inside(wwl._path.getBoundingClientRect()), popup: inside(wwp.getElement().getBoundingClientRect()),
        lng: m.getCenter().lng, zoom: m.getZoom(), min: m.getMinZoom(), stored: wwm.getLatLng().lng, seen: m.getBounds().contains(wwm.getLatLng()), west: m.getBounds().getWest(), east: m.getBounds().getEast()};
"""
def all_in(w): return w["marker"] and w["dot"] and w["line"] and w["popup"]
try:
    d.get(B + "/feeders/"); time.sleep(3)
    J(MAKE, 175); time.sleep(1)
    w = J(WHERE); check("items near the date line are drawn", all_in(w), w)
    J("window.ww.setView([20, -178], 4, {animate: false})"); time.sleep(1)
    w = J(WHERE); check("looking from the other side of the date line, they are there on this copy too", all_in(w) and w["seen"], w)
    check("their own positions are not changed", w["stored"] == 175, w["stored"])
    check("a view across the date line asks for every longitude", w["west"] == -180 and w["east"] == 180, (w["west"], w["east"]))
    J("window.ww.panBy([-1500, 0], {animate: false}); window.ww.panBy([1500, 0], {animate: false})"); time.sleep(1)
    w = J(WHERE); check("panning away and back keeps them", all_in(w), w)
    J("window.ww.setView([20, 535], 4, {animate: false})"); time.sleep(1)
    w = J(WHERE); check("a view a whole turn round is brought back, with the items", abs(w["lng"] - 175) < 0.5 and all_in(w), w)
    J("window.ww.setZoom(0, {animate: false})"); time.sleep(1)
    w = J(WHERE); check("it cannot zoom out until a place shows twice (800 pixels wide: zoom 2)", w["zoom"] == 2 and w["min"] == 2, (w["zoom"], w["min"]))
    errs = [l["message"][:200] for l in d.get_log("browser") if l["level"] == "SEVERE" and "favicon" not in l["message"]]
    check("no script errors", not errs, errs[:3])
    d.get(B + "/live?lat=34.8&lon=267.7&zoom=8"); time.sleep(8)
    n = J("var b = document.getElementById('lvmap').getBoundingClientRect(); return Array.from(document.querySelectorAll('#lvmap .ac')).filter(function (e) { var r = e.getBoundingClientRect(); return r.right > b.left && r.left < b.right && r.bottom > b.top && r.top < b.bottom; }).length")
    check("the Live Map opened a turn round still shows the aircraft", n >= 1, n)
    # real mouse drags, several worlds' worth: the pass markers around Arkansas must be there each time the view comes round to them
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By
    d.get(B + "/radio/satellites/map?sat=25544"); time.sleep(6)
    el = d.find_element(By.ID, "lvmap")
    for i in range(6):
        d.find_element(By.CSS_SELECTOR, "#lvmap .leaflet-control-zoom-out").click(); time.sleep(.6)
    SEEN = """var b = document.getElementById('lvmap').getBoundingClientRect(), n = function (sel) { return Array.from(document.querySelectorAll(sel)).filter(function (e) { var r = e.getBoundingClientRect(); return r.width > 0 && r.right > b.left && r.left < b.right && r.bottom > b.top && r.top < b.bottom; }).length; };
              return [n('#lvmap .leaflet-marker-icon'), n('#lvmap path[stroke-dasharray]'), b.width]"""
    first = J(SEEN); seen = []
    for i in range(8):
        ActionChains(d, duration=200).move_to_element_with_offset(el, 300, 0).click_and_hold().move_by_offset(-300, 0).move_by_offset(-300, 0).pause(.4).release().perform(); time.sleep(1.2)
        seen.append(J(SEEN))
    check("zoomed out and dragged round the world several times, the items and orbit paths are still there", first[0] >= 1 and all(m >= 1 and p >= 1 for m, p, w in seen), (first, seen))
finally:
    d.quit()
print("ALL PASS" if ok_all else "SOME FAILED")
