"""Every map: a toolbar along the bottom (Search, Maps, Filters, Layers, Tools, Settings, Weather, Legend), each opening its own short panel instead of one long Layers and Filters list (static/mapdock.js)."""
import os, sys, time
try:
    from selenium import webdriver
except ImportError:
    print("SKIP mapdock_test: selenium not installed"); sys.exit(0)
B = os.environ.get("MOBILE_BASE", f"http://{os.environ.get('TEST_HOST', 'test-box.invalid')}:18430")
MAPS = ("/live", "/weather/map", "/sondes/map", "/counties/", "/trauma/", "/coverage", "/aprs/map", "/mesh/map", "/ais/map", "/drones/map", "/repeaters/map", "/radio/satellites/map")
bad = []
def check(n, c, x=""):
    print(("PASS " if c else "FAIL ") + n, "" if c else x)
    if not c: bad.append(n)

STATE = """var vis=function(e){return !!e && e.getClientRects().length>0};
var tabs=Array.from(document.querySelectorAll('#lv-dock button')).filter(vis);
var secs=Array.from(document.querySelectorAll('#lv-toolsbody details.fsec')).filter(vis).map(function(d){return d.dataset.k});
var r=document.getElementById('lv-dock').getBoundingClientRect(), m=document.getElementById('lv').getBoundingClientRect();
return {tabs: tabs.map(function(b){return b.id}), on: Array.from(document.querySelectorAll('#lv-dock button.on')).map(function(b){return b.id}), secs: secs,
 open: document.getElementById('lv-toolsbody').style.display!=='none', title: (document.querySelector('#lv-dockhead b')||{}).textContent,
 inside: r.left>=m.left-1 && r.right<=m.right+1 && r.bottom<=m.bottom+1, rows: new Set(tabs.map(function(b){return Math.round(b.getBoundingClientRect().top)})).size,
 overflow: document.documentElement.scrollWidth - innerWidth}"""

def run(width, height, label):
    o = webdriver.ChromeOptions(); o.add_argument("--headless=new"); o.add_argument(f"--window-size={width},{height}")
    d = webdriver.Chrome(options=o)
    J = d.execute_script
    def tap(i): J("document.getElementById(arguments[0]).click()", i); time.sleep(.5); return J(STATE)
    try:
        if width <= 700:
            d.execute_cdp_cmd("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": True})
        for path in MAPS:
            d.get(B + path); time.sleep(2)
            J("try{localStorage.clear()}catch(e){}"); d.get(B + path); time.sleep(4)
            if not J("return !!document.getElementById('lv')"):
                title = J("return document.title") or ""
                if title.startswith("404"):
                    print(f"SKIP {label} {path}: this service is switched off"); continue
                check(f"{label} {path}: the map page loads", False, title); continue
            s = J(STATE)
            check(f"{label} {path}: the toolbar is one row inside the map and nothing overflows sideways", s["inside"] and s["rows"] == 1 and s["overflow"] <= 0 and "lv-tab-filters" in s["tabs"] and "lv-legbtn" in s["tabs"], s)
            if s["open"] and "lv-tab-filters" in s["on"]:
                s = tap("lv-tab-filters")
            s = tap("lv-tab-filters")
            check(f"{label} {path}: Filters opens a panel of filters only", s["open"] and s["on"] == ["lv-tab-filters"] and s["title"] == "Filters" and s["secs"] and not set(s["secs"]) & {"layers", "display", "drive", "past", "stations"}, s)
            s = tap("lv-tab-map")
            check(f"{label} {path}: Settings replaces it with the map settings alone", s["open"] and s["on"] == ["lv-tab-map"] and s["secs"] == ["display"] and s["title"] == "Map Settings", s)
            if "lv-tab-layers" in s["tabs"]:
                s = tap("lv-tab-layers")
                check(f"{label} {path}: Layers holds the layers", "layers" in s["secs"] and set(s["secs"]) <= {"layers", "stations"}, s)
            s = tap("lv-legbtn")
            check(f"{label} {path}: Legend closes the panel and shows as the active button", not s["open"] and s["on"] == ["lv-legbtn"], s)
            s = tap("lv-legbtn")
            s = tap("lv-tab-filters"); s = tap("lv-tab-filters")
            check(f"{label} {path}: pressing the active button again closes it", not s["open"] and s["on"] == [], s)
            PANEL = "var vis=function(i){var e=document.getElementById(i); return !!e && e.getClientRects().length>0}; return {panel: vis('lv-tools'), search: vis('q'), maps: vis('lv-maps'), type: !!document.getElementById('lv-maptype'), on: Array.from(document.querySelectorAll('#lv-dock button.on')).map(function(b){return b.id})}"
            tap("lv-searchbtn"); p = J(PANEL)
            check(f"{label} {path}: Search slides in the search box alone", p["search"] and not p["maps"] and p["on"] == ["lv-searchbtn"], p)
            if p["type"]:
                tap("lv-mapsbtn"); p = J(PANEL)
                check(f"{label} {path}: Maps replaces it with the kinds of map", p["maps"] and not p["search"] and p["on"] == ["lv-mapsbtn"], p)
                tap("lv-mapsbtn")
            else:
                tap("lv-searchbtn")
            p = J(PANEL)
            check(f"{label} {path}: closed again, no search or map list is left on the map", not p["search"] and not p["maps"] and p["on"] == [], p)
    finally:
        d.quit()

run(1400, 900, "desktop")
run(390, 780, "phone")
print("SOME FAILED" if bad else "ALL PASS")
sys.exit(1 if bad else 0)
