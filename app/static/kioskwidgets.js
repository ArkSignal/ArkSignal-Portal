/* The movable widgets of the Kiosk Display: the clock, weather and the rest. Each is dragged where the person wants it, stretched from its corner to any size, given a look and an amount of
   detail, or closed. While dragged it snaps to the screen's edges and center and to the other widgets, and a widget snapped against another stays joined to it (Alt places it freely);
   what the Weather now widget shows is chosen line by line. A widget can be several columns wide or rows tall,
   to span a row or column of others, and the widgets stay above a map's own color bar and credit line. The layout is kept in this browser and in the address (so a bookmark, or a link copied to a wall screen, keeps it). Positions are fractions of the free space and sizes
   grow with the screen, so a layout made at a desk looks the same on a television.
   KioskWidgets.start({clock, on, place, units, look, detail, refresh, weather}) -> {tick(), layout(), fill(box), apply(box), preview(box), reset()} */
var KioskWidgets = (function () {
  var ALL = [   // id, name, needs the weather service, where it starts (across, down: 0 to 1)
    ["clock", "Date and time", false, 0.5, 0], ["wx", "Weather now", true, 0, 1], ["fc", "Forecast", true, 0.5, 1], ["alerts", "Weather alerts", true, 0.5, 0.17],
    ["rain", "Rain", true, 0.28, 0.82], ["hum", "Humidity", true, 0.72, 0.82], ["wind", "Wind", true, 1, 0.55],
    ["air", "Air quality", true, 0, 0.62], ["sun", "Sun and moon", true, 1, 0.72], ["counts", "What the network hears", false, 1, 0.36]];
  var CORNERS = {tl: [0, 0], tc: [0.5, 0], tr: [1, 0], bl: [0, 1], bc: [0.5, 1], br: [1, 1]};
  var NAMED = {s: 70, m: 100, l: 160, xl: 250};   // the sizes of Settings (and of older links), in percent
  var SIZES = [[70, "Small"], [100, "Medium"], [160, "Large"], [250, "TV"], [350, "Across the room"]];
  var LOOKS = [["glass", "See-through"], ["solid", "Solid dark"], ["light", "Light"], ["contrast", "High contrast"], ["plain", "No box"]];
  var DETAILS = [["full", "Full"], ["big", "Big and simple"]];
  var PARTS = [["icon", "Weather picture"], ["words", "Conditions"], ["hilo", "High and low"], ["feels", "Feels like"], ["wind", "Wind"], ["hum", "Humidity"], ["rain", "Rain today"], ["place", "Place name"]];   // of Weather now; the temperature always shows
  var SIDES = ["above", "below", "left", "right"];
  var WIDE = 6, TALL = 4;   // the most columns and rows one widget can span
  var MIN = 40, MAX = 600, NEAR = 14, GAP = 8;   // how close counts as snapping, and the space left between joined widgets
  var o, state, data = null, counts = [], els = {}, floor = 0;

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); }
  function names() { return ALL.filter(function (w) { return !w[2] || o.weather; }); }
  function clamp(v) { return isFinite(v) ? Math.max(0, Math.min(1, v)) : 0; }
  function known(list, v, or) { return list.some(function (x) { return x[0] === v; }) ? v : or; }
  function parts(v) { return (Array.isArray(v) ? v : String(v || "").split("-")).filter(function (p) { return PARTS.some(function (x) { return x[0] === p; }); }); }
  function joined(g, id) {   // {to, side}: which widget this one is snapped against, and on which side of it
    if (!g || g.to === id || SIDES.indexOf(g.side) < 0 || !ALL.some(function (w) { return w[0] === g.to; })) return null;
    return {to: g.to, side: g.side};
  }
  function span(v, most) { var n = parseInt(v, 10); return isFinite(n) ? Math.max(1, Math.min(most, n)) : 1; }
  function sized(v, or) { var n = NAMED.hasOwnProperty(v) ? NAMED[v] : parseInt(v, 10); return isFinite(n) ? Math.max(MIN, Math.min(MAX, Math.round(n))) : or; }
  function defaults() {
    var items = {};
    names().forEach(function (w) {
      var at = w[0] === "clock" ? (CORNERS[o.clock.pos] || [w[3], w[4]]) : [w[3], w[4]];
      items[w[0]] = {on: w[0] === "clock" ? o.clock.show !== "off" : o.on.indexOf(w[0]) >= 0, x: at[0], y: at[1], z: w[0] === "clock" ? sized(o.clock.size, 100) : 100,
        look: known(LOOKS, o.look, "glass"), detail: known(DETAILS, o.detail, "full"), hide: [], stick: null, cs: 1, rs: 1};
    });
    return {place: "", units: o.units, snap: true, items: items};
  }
  function fromUrl() {
    var q = new URLSearchParams(location.search);
    if (!q.has("w")) return null;
    var s = defaults(); Object.keys(s.items).forEach(function (k) { s.items[k].on = false; });
    q.get("w").split(",").forEach(function (part) {
      var a = part.split(".");
      if (!s.items.hasOwnProperty(a[0])) return;
      var it = s.items[a[0]], num = function (v) { return parseFloat(String(v).replace("_", ".")) / 100; }, st = (a[7] || "").split("~");
      it.on = true; it.x = clamp(num(a[1])); it.y = clamp(num(a[2])); it.z = sized(a[3], it.z); it.look = known(LOOKS, a[4], it.look); it.detail = known(DETAILS, a[5], it.detail);
      it.hide = parts(a[6]); it.stick = st.length > 1 ? joined({to: st[0], side: st[1]}, a[0]) : null;
      var sp = (a[8] || "").split("x"); it.cs = span(sp[0], WIDE); it.rs = span(sp[1], TALL);
    });
    s.place = (q.get("wp") || "").slice(0, 120); if (q.get("wu") === "metric" || q.get("wu") === "imperial") s.units = q.get("wu");
    return s;
  }
  function stored() {
    try {
      var got = JSON.parse(localStorage.getItem("kiosk.widgets") || "null"); if (!got || !got.items) return null;
      var s = defaults(); s.place = String(got.place || "").slice(0, 120); s.units = got.units === "metric" ? "metric" : got.units === "imperial" ? "imperial" : s.units; s.snap = got.snap !== false;
      Object.keys(s.items).forEach(function (k) {
        var g = got.items[k], d = s.items[k];
        if (g) s.items[k] = {on: !!g.on, x: clamp(+g.x), y: clamp(+g.y), z: sized(g.z, d.z), look: known(LOOKS, g.look, d.look), detail: known(DETAILS, g.detail, d.detail), hide: parts(g.hide), stick: joined(g.stick, k), cs: span(g.cs, WIDE), rs: span(g.rs, TALL)};
      });
      return s;
    } catch (e) { return null; }
  }
  function params() {
    var dec = function (v) { return String(Math.round(v * 10000) / 100).replace(".", "_"); };   // "." separates the fields, so a decimal point is "_"
    var w = names().filter(function (n) { return state.items[n[0]].on; }).map(function (n) {
      var i = state.items[n[0]], a = [n[0], dec(i.x), dec(i.y), i.z, i.look, i.detail];
      var spans = i.cs > 1 || i.rs > 1;
      if (i.hide.length || i.stick || spans) a.push(i.hide.join("-"));
      if (i.stick || spans) a.push(i.stick ? i.stick.to + "~" + i.stick.side : "");
      if (spans) a.push(i.cs + "x" + i.rs);
      return a.join(".");
    }).join(",");
    return "w=" + encodeURIComponent(w) + (state.place ? "&wp=" + encodeURIComponent(state.place) : "") + (state.units !== o.units ? "&wu=" + state.units : "");
  }
  function save() {
    try { localStorage.setItem("kiosk.widgets", JSON.stringify(state)); } catch (e) {}
    var q = new URLSearchParams(location.search); ["w", "wp", "wu"].forEach(function (k) { q.delete(k); });
    var rest = q.toString();
    history.replaceState(null, "", "/kiosk?" + (rest ? rest + "&" : "") + params());
  }

  // ---- drawing
  function icon(name, size) { return name ? '<svg class="wxi cond-' + esc(name) + '" style="width:' + size + ";height:" + size + '"><use href="#wxi-' + esc(name) + '"/></svg>' : ""; }
  function small(html, cls) { return "<small" + (cls ? " class='" + cls + "'" : "") + ">" + html + "</small>"; }
  function body(id, big) {
    var d = data || {};
    if (id === "clock") {
      var now = new Date();
      var tm = now.toLocaleTimeString([], o.clock.seconds ? {hour: "numeric", minute: "2-digit", second: "2-digit"} : {hour: "numeric", minute: "2-digit"});
      var dt = now.toLocaleDateString([], {weekday: "long", month: "long", day: "numeric", year: "numeric"});
      return o.clock.show === "date" ? esc(dt) : (o.clock.show === "time" || big) ? esc(tm) : esc(tm) + small(esc(dt));
    }
    if (id === "counts") return !counts.length ? small("Counting...") : (big ? counts.slice(0, 3) : counts).map(function (c) { return "<div class='kw-count'><b>" + esc(c[0]) + "</b> " + esc(c[1]) + "</div>"; }).join("");
    if (!data) return small("Reading the weather...");
    if (d.error) return small(esc(d.error));
    var where = big ? "" : small(esc(d.place), "kw-place");
    function reading(name, value, lines) {   // one reading with its icon: the number alone when big and simple
      if (value == null) return small("No " + name.toLowerCase() + " reading near " + esc(d.place));
      return '<div class="kw-row">' + icon(name === "Rain" ? "rain" : name === "Wind" ? "wind" : "drop", "1.7em") + "<b>" + value + "</b></div>" + (big ? small(name) : small(lines.filter(Boolean).join(" &middot; ") || name) + where);
    }
    if (id === "rain") return reading("Rain", d.rain == null ? null : esc(d.rain), ["Rain today", d.rain_rate ? "falling at " + esc(d.rain_rate) : "", d.chance != null ? esc(d.chance) + "% chance" : ""]);
    if (id === "hum") return reading("Humidity", d.hum == null ? null : esc(d.hum), ["Humidity", d.dew ? "dew point " + esc(d.dew) : ""]);
    if (id === "wind") {
      var arrow = d.deg == null ? "" : '<svg viewBox="-10 -10 20 20" class="kw-arrow" role="img" aria-label="from ' + esc(d.from) + '"><g transform="rotate(' + ((+d.deg + 180) % 360) + ')"><path d="M0,-9 L6,7 L0,3.5 L-6,7 Z"/></g></svg>';
      return reading("Wind", d.speed == null ? null : esc(d.speed) + arrow, [d.from ? "Wind from the " + esc(d.from) : "Wind", d.gust ? "gusts " + esc(d.gust) : ""]);
    }
    if (id === "wx") {
      var show = function (p) { return state.items.wx.hide.indexOf(p) < 0; };
      var head = '<div class="kw-row">' + (show("icon") ? icon(d.icon, "1.7em") : "") + "<b>" + esc(d.temp) + "</b></div>";
      if (big) return head + (show("words") ? "<div>" + esc(d.words) + "</div>" : "") + (show("place") ? small(esc(d.place), "kw-place") : "");
      var first = [show("words") ? esc(d.words) : "", show("hilo") && d.high != null ? "High " + esc(d.high) + "&deg;" : "", show("hilo") && d.low != null ? "Low " + esc(d.low) + "&deg;" : ""].filter(Boolean).join(" &middot; ");
      var second = [show("feels") && d.feels ? "Feels " + esc(d.feels) : "", show("wind") && d.wind ? icon("wind", "1.2em") + " " + esc(d.wind) : "", show("hum") && d.hum ? icon("drop", "1.2em") + " " + esc(d.hum) : "", show("rain") && d.rain ? icon("rain", "1.2em") + " " + esc(d.rain) : ""].filter(Boolean).join(" &nbsp; ");
      return head + (first ? small(first) : "") + (second ? small(second) : "") + (show("place") ? where : "");
    }
    if (id === "fc") return !(d.days || []).length ? small("No forecast for this place.") : '<div class="kw-days">' + d.days.slice(0, big ? 3 : 5).map(function (x) {
      return "<div>" + (big ? "<span>" + esc(x.name) + "</span>" : small(esc(x.name))) + icon(x.icon, big ? "1.9em" : "1.5em") + "<b>" + (x.hi != null ? esc(x.hi) + "&deg;" : x.lo != null ? esc(x.lo) + "&deg;" : "") + "</b>" + (big ? "" : small(x.lo != null ? esc(x.lo) + "&deg;" : "&nbsp;")) + "</div>"; }).join("") + "</div>" + where;
    if (id === "alerts") return !(d.alerts || []).length ? (big ? "<div>No weather alerts</div>" : small("No weather alerts for " + esc(d.place))) : d.alerts.map(function (a) {
      var until = a.ends ? new Date(a.ends) : null;
      return '<div class="kw-alert">' + esc(a.event) + (!big && until && !isNaN(until) ? small("until " + esc(until.toLocaleString([], {weekday: "short", hour: "numeric", minute: "2-digit"}))) : "") + "</div>"; }).join("") + where;
    if (id === "air") {
      if (!d.air) return small("No air quality reading near " + esc(d.place));
      var reading = '<div class="kw-row"><b class="kw-aqi" style="background:' + esc(d.air.color) + ";color:" + esc(d.air.ink) + '">' + esc(d.air.aqi) + "</b><span>" + esc(d.air.name) + "</span></div>";
      // AirNow's guidelines: the credit and "preliminary" stay with the number at any detail
      return reading + (big ? small("Air quality &middot; preliminary, EPA AirNow", "kw-place") : small("Air quality, " + esc(d.air.area) + "<br>Preliminary: " + esc(d.air.agency ? d.air.agency + " and " : "") + "EPA AirNow", "kw-place"));
    }
    if (id === "sun") {
      if (!d.sun) return "";
      var times = '<div class="kw-row"><span>&#9728;&#65038; ' + esc(d.sun.rise) + "</span><span>&#9790; " + esc(d.sun.set) + "</span></div>";
      return big ? times : times + small(esc(d.sun.daylight) + " of daylight &middot; " + esc(d.sun.phase) + ", " + esc(d.sun.lit) + "% lit") + where;
    }
    return "";
  }
  function scale() { return Math.max(0.75, Math.min(3, Math.min(window.innerWidth / 1400, window.innerHeight / 850))); }   // a layout grows with the screen it is shown on
  function pageFloor() {   // how much of the bottom the shown page uses for its own color bar and map credit, which the widgets leave clear
    var f = document.getElementById("kf"), low = 0;
    try {
      var h = f.contentWindow.innerHeight;
      f.contentDocument.querySelectorAll("#lv-altbar, #lv-altbar-heat, .leaflet-control-attribution").forEach(function (e) { var r = e.getBoundingClientRect(); if (r.height && r.top > h * 0.75 && r.top < h) low = Math.max(low, h - r.top); });
    } catch (x) {}
    return Math.ceil(low);
  }
  function bottom() { return Math.max(floor, document.body.classList.contains("bar-on") ? 40 : 0); }   // kept clear: the kiosk's bar while it shows, and the page's own
  function room(el) {   // the space a widget can move in: a margin at the sides, room above for its buttons, and the bottom left clear
    return {w: Math.max(1, window.innerWidth - el.offsetWidth - 20), h: Math.max(1, window.innerHeight - bottom() - el.offsetHeight - 24)};
  }
  function target(id) {   // the shown widget this one is joined to, unless that would go round in a circle
    var st = state.items[id].stick, seen = {}, at = id;
    if (!st || !els[st.to] || !state.items[st.to].on) return null;
    while (state.items[at] && state.items[at].stick) { if (seen[at]) return null; seen[at] = 1; at = state.items[at].stick.to; }
    return st;
  }
  function place(id) {   // from the stored fractions to pixels, or against the widget it is joined to
    var el = els[id], it = state.items[id], st = target(id);
    if (!st) { var r = room(el); el.style.left = (10 + it.x * r.w) + "px"; el.style.top = (16 + it.y * r.h) + "px"; return; }
    var t = els[st.to], stacked = st.side === "above" || st.side === "below";
    el.style.left = (stacked ? t.offsetLeft : st.side === "left" ? t.offsetLeft - el.offsetWidth - GAP : t.offsetLeft + t.offsetWidth + GAP) + "px";   // stacked: left edges level; side by side: tops level
    el.style.top = (!stacked ? t.offsetTop : st.side === "above" ? t.offsetTop - el.offsetHeight - GAP : t.offsetTop + t.offsetHeight + GAP) + "px";
  }
  function shownList() { return Object.keys(els).filter(function (k) { return state.items[k].on; }); }
  function evenUp(sides, many, min, size) {   // widgets joined to each other all take the width (or height) of the largest, whichever of them that is
    var head = {}, groups = {}, shown = shownList();
    function top(id) { while (head[id]) id = head[id]; return id; }
    function link(a, b) { if (state.items[a][many] === state.items[b][many] && top(a) !== top(b)) head[top(a)] = top(b); }   // one spanning several is sized from what it spans instead
    shown.forEach(function (k) { var st = target(k); if (st && sides.indexOf(st.side) >= 0) link(k, st.to); });
    // a block of widgets: those hanging on the same side of one row (or column) form the next row, so they match each other too
    shown.forEach(function (a) { shown.forEach(function (b) { var s = target(a), t = target(b); if (a !== b && s && t && s.side === t.side && sides.indexOf(s.side) < 0 && s.to !== t.to && top(s.to) === top(t.to)) link(a, b); }); });
    shown.forEach(function (k) { (groups[top(k)] = groups[top(k)] || []).push(els[k]); });
    Object.keys(groups).forEach(function (g) {
      if (groups[g].length < 2) return;
      var most = Math.max.apply(null, groups[g].map(function (el) { return el[size]; }));
      groups[g].forEach(function (el) { el.style[min] = most + "px"; });
    });
  }
  function stretch(id, across) {   // a widget several columns wide (or rows tall): from the first of the row it sits against to the end of the last one it spans
    var it = state.items[id], el = els[id], n = across ? it.cs : it.rs;
    if (n < 2) return;
    var sides = across ? ["above", "below"] : ["left", "right"], at = across ? "offsetLeft" : "offsetTop", line = across ? "offsetTop" : "offsetLeft", size = across ? "offsetWidth" : "offsetHeight", min = across ? "minWidth" : "minHeight";
    var st = target(id), first = st && sides.indexOf(st.side) >= 0 ? st.to : shownList().filter(function (k) { var s = target(k); return s && s.to === id && sides.indexOf(s.side) >= 0; })[0];
    if (!first) { el.style[min] = (el[size] * n + GAP * (n - 1)) + "px"; return; }   // on its own: that many times its size
    var last = els[first], count = 1;
    while (count < n) {
      var next = shownList().filter(function (k) { return k !== id && Math.abs(els[k][line] - last[line]) < 3 && Math.abs(els[k][at] - (last[at] + last[size] + GAP)) < 4; })[0];
      if (!next) break;
      last = els[next]; count++;
    }
    var want = last[at] + last[size] - els[first][at] + (n - count) * (last[size] + GAP);
    if (el[size] > want) last.style[min] = (last[size] + el[size] - want) + "px";   // its own contents need more: the last one under it grows to meet it
    else el.style[min] = want + "px";
  }
  function keepOn() {   // a set of joined widgets is moved as one if any of it would leave the screen or cover the bottom
    var sets = {};
    shownList().forEach(function (k) { var at = k; while (target(at)) at = target(at).to; (sets[at] = sets[at] || []).push(els[k]); });
    Object.keys(sets).forEach(function (s) {
      var all = sets[s], far = function (f) { return Math.max.apply(null, all.map(f)); };
      var left = -far(function (e) { return -e.offsetLeft; }), up = -far(function (e) { return -e.offsetTop; });
      var overX = far(function (e) { return e.offsetLeft + e.offsetWidth; }) - window.innerWidth, overY = far(function (e) { return e.offsetTop + e.offsetHeight; }) - (window.innerHeight - bottom());
      var dx = left < 0 ? -left : overX > 0 ? -Math.min(overX, left) : 0, dy = up < 0 ? -up : overY > 0 ? -Math.min(overY, up) : 0;
      if (dx || dy) all.forEach(function (e) { e.style.left = (e.offsetLeft + dx) + "px"; e.style.top = (e.offsetTop + dy) + "px"; });
    });
  }
  function arrange() {   // sized, put in place (each after the one it hangs from), the spanning ones stretched over what they now sit against, and put in place again
    floor = pageFloor();
    Object.keys(els).forEach(function (k) { els[k].style.minWidth = els[k].style.minHeight = ""; });
    evenUp(["above", "below"], "cs", "minWidth", "offsetWidth");
    evenUp(["left", "right"], "rs", "minHeight", "offsetHeight");
    function all() {
      var done = {};
      function one(id) { if (done[id] || !state.items[id].on) return; done[id] = 1; var st = target(id); if (st) one(st.to); place(id); }
      Object.keys(els).forEach(one);
    }
    all();
    shownList().forEach(function (k) { stretch(k, true); stretch(k, false); });
    all();
    keepOn();
    shownList().forEach(function (k) { els[k].classList.toggle("near-top", els[k].offsetTop < 50); });   // no room above for its column and row controls
  }
  function style(id) {
    var el = els[id], it = state.items[id];
    el.style.fontSize = ((id === "clock" ? 26 : 20) * it.z / 100 * scale()).toFixed(1) + "px";
    el.className = "kw look-" + it.look + " d-" + it.detail + (id === "clock" ? " p-" + o.clock.pos : "");
    el.setAttribute("data-z", it.z);
  }
  function fillIn(id) {
    var el = els[id], it = state.items[id];
    el.style.display = it.on ? "" : "none";
    if (!it.on) return;
    style(id);
    el.querySelectorAll(".kw-step").forEach(function (s) { setStep(s, it[s.getAttribute("data-k")]); });
    var html = body(id, it.detail === "big"), box = el.firstChild;
    if (el.getAttribute("data-h") !== html) { box.innerHTML = html; el.setAttribute("data-h", html); }
  }
  function draw(id) { fillIn(id); arrange(); }
  function drawAll() { Object.keys(els).forEach(fillIn); arrange(); }

  // ---- snapping
  function followers(id) {   // the widgets that move with this one, and itself
    var all = {}; all[id] = 1;
    for (var again = true; again;) { again = false; Object.keys(state.items).forEach(function (k) { var st = state.items[k].stick; if (!all[k] && st && all[st.to]) { all[k] = 1; again = true; } }); }
    return all;
  }
  function snapped(el, left, top, skip) {   // the nearest edge, center line or widget within reach, across and down; with the guide line to show
    var w = el.offsetWidth, h = el.offsetHeight, bar = bottom();
    var xs = [[10, 10], [(window.innerWidth - w) / 2, window.innerWidth / 2], [window.innerWidth - w - 10, window.innerWidth - 10]];
    var ys = [[16, 16], [(window.innerHeight - bar - h) / 2, (window.innerHeight - bar) / 2], [window.innerHeight - bar - h - 8, window.innerHeight - bar - 8]];
    Object.keys(els).forEach(function (k) {
      if (skip[k] || !state.items[k].on) return;
      var t = els[k], l = t.offsetLeft, r = l + t.offsetWidth, u = t.offsetTop, d = u + t.offsetHeight;
      var near = top < d + h && top + h > u - h, beside = left < r + w && left + w > l - w;
      if (near) xs.push([r + GAP, r + GAP], [l - w - GAP, l - GAP]);
      if (beside) ys.push([d + GAP, d + GAP], [u - h - GAP, u - GAP]);
      xs.push([l, l], [r - w, r], [l + (t.offsetWidth - w) / 2, l + t.offsetWidth / 2]);
      ys.push([u, u], [d - h, d], [u + (t.offsetHeight - h) / 2, u + t.offsetHeight / 2]);
    });
    function best(v, list) { var got = null; list.forEach(function (c) { var away = Math.abs(c[0] - v); if (away <= NEAR && (!got || away < got[2])) got = [c[0], c[1], away]; }); return got; }
    var x = best(left, xs), y = best(top, ys);
    return {left: x ? x[0] : left, top: y ? y[0] : top, gx: x ? x[1] : null, gy: y ? y[1] : null};
  }
  function guides(x, y) {
    [["kg-v", "left", x], ["kg-h", "top", y]].forEach(function (g) {
      var el = document.getElementById(g[0]);
      if (!el) { el = document.createElement("div"); el.id = g[0]; el.className = "kw-guide"; document.body.appendChild(el); }
      el.style.display = g[2] == null ? "none" : "block"; if (g[2] != null) el.style[g[1]] = g[2] + "px";
    });
  }
  function joinFor(id, skip) {   // after a drop: the widget it now sits flush against, taking the one it is best lined up with, on a side nothing else is already joined to
    var el = els[id], l = el.offsetLeft, u = el.offsetTop, w = el.offsetWidth, h = el.offsetHeight, got = null, best = Infinity;
    shownList().forEach(function (k) {
      if (skip[k]) return;
      var t = els[k], tl = t.offsetLeft, tu = t.offsetTop, tw = t.offsetWidth, th = t.offsetHeight;
      var overX = l < tl + tw && l + w > tl, overY = u < tu + th && u + h > tu, side = null;
      if (overX && Math.abs(u - (tu + th + GAP)) < 3) side = "below";
      else if (overX && Math.abs(u + h + GAP - tu) < 3) side = "above";
      else if (overY && Math.abs(l - (tl + tw + GAP)) < 3) side = "right";
      else if (overY && Math.abs(l + w + GAP - tl) < 3) side = "left";
      if (!side || shownList().some(function (x) { var s = state.items[x].stick; return x !== id && s && s.to === k && s.side === side; })) return;
      var off = side === "above" || side === "below" ? Math.abs(l - tl) : Math.abs(u - tu);
      if (off < best) { best = off; got = {to: k, side: side}; }
    });
    return got;
  }

  // ---- the data
  function refresh() {
    var want = names().filter(function (n) { return state.items[n[0]].on; }).map(function (n) { return n[0]; });
    if (state.items.counts && state.items.counts.on) fetch("/home/pills").then(function (r) { if (!r.ok) throw 0; return r.text(); }).then(function (t) {
      var d = new DOMParser().parseFromString(t, "text/html");
      counts = Array.prototype.map.call(d.querySelectorAll(".pill"), function (p) { return [p.querySelector("b").textContent, p.querySelector("span").textContent]; });
      drawAll();
    }).catch(function () {});
    if (want.some(function (id) { return id !== "clock" && id !== "counts"; })) fetch("/weather/widgets.json?units=" + state.units + "&q=" + encodeURIComponent(state.place)).then(function (r) { return r.json(); }).then(function (d) { data = d; drawAll(); })
      .catch(function () { if (!data) { data = {error: "The weather could not be read."}; drawAll(); } });
  }

  // ---- columns wide and rows tall: minus, the number, plus (on the widget and in Setup)
  var SPANS = {cs: [WIDE, "Wide", "&#8596;", "column"], rs: [TALL, "Tall", "&#8597;", "row"]};
  function stepper(k, label, name) {
    var s = SPANS[k], btn = function (d, sign, word) { return '<button type="button" data-d="' + d + '" title="' + word + " " + s[3] + '" aria-label="' + word + " " + s[3] + ": " + esc(name) + '">' + sign + "</button>"; };
    return '<span class="kw-step" data-k="' + k + '"><i title="' + s[1] + '">' + label + "</i>" + btn(-1, "&minus;", "One less") + "<b></b>" + btn(1, "+", "One more") + "</span>";
  }
  function setStep(el, v) {
    v = span(v, SPANS[el.getAttribute("data-k")][0]); el.setAttribute("data-v", v); el.querySelector("b").textContent = v;
    el.querySelector('[data-d="-1"]').disabled = v === 1; el.querySelector('[data-d="1"]').disabled = v === SPANS[el.getAttribute("data-k")][0];
  }
  function stepped(button) { var el = button.parentNode; return Number(el.getAttribute("data-v")) + Number(button.getAttribute("data-d")); }

  // ---- building, dragging and stretching
  function next(list, v) { var i = list.map(function (x) { return x[0]; }).indexOf(v); return list[(i + 1) % list.length][0]; }
  function make(w) {
    var id = w[0], el = document.createElement("div"), inner = document.createElement("div"), tools = document.createElement("div"), grip = document.createElement("div");
    el.id = id === "clock" ? "kbig" : "kw-" + id;
    el.setAttribute("data-w", id); el.setAttribute("aria-label", w[1]);
    tools.className = "kw-tools";
    tools.innerHTML = (id === "wx" ? [["parts", "&#9881;", "Choose what it shows"]] : []).concat([["smaller", "&minus;", "Smaller"], ["bigger", "+", "Bigger"], ["look", "&#9680;", "Change the look"], ["detail", "&#9776;", "More or less detail"], ["off", "&times;", "Close"]]).map(function (b) {
      return '<button type="button" data-a="' + b[0] + '" title="' + b[2] + '" aria-label="' + b[2] + ": " + esc(w[1]) + '">' + b[1] + "</button>"; }).join("");
    var spans = document.createElement("div"); spans.className = "kw-span"; spans.innerHTML = stepper("cs", SPANS.cs[2], w[1]) + stepper("rs", SPANS.rs[2], w[1]);
    spans.addEventListener("click", function (e) {
      var b = e.target.closest("button"); if (!b) return;
      state.items[id][b.parentNode.getAttribute("data-k")] = span(stepped(b), SPANS[b.parentNode.getAttribute("data-k")][0]); save(); draw(id);
    });
    grip.className = "kw-grip"; grip.title = "Drag to resize"; grip.setAttribute("aria-label", "Drag to resize " + w[1]);
    el.appendChild(inner); el.appendChild(tools); el.appendChild(spans); el.appendChild(grip); document.body.appendChild(el); els[id] = el;
    tools.addEventListener("click", function (e) {
      var a = e.target.getAttribute("data-a"), it = state.items[id]; if (!a) return;
      if (a === "parts") { document.getElementById("ksetup").click(); var box = document.getElementById("kwparts"); if (box) { box.closest("details").open = true; box.scrollIntoView({block: "center"}); } return; }
      if (a === "off") { it.on = false; it.stick = null; }
      else if (a === "look") it.look = next(LOOKS, it.look);
      else if (a === "detail") it.detail = next(DETAILS, it.detail);
      else it.z = sized(it.z * (a === "bigger" ? 1.25 : 0.8), it.z);
      save(); draw(id);
    });
    var from = null;
    el.addEventListener("pointerdown", function (e) {
      if (e.target.closest("button") || e.button > 0) return;
      var it = state.items[id];
      from = {x: e.clientX, y: e.clientY, left: el.offsetLeft, top: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight, z: it.z, size: e.target === grip, moved: false, with: followers(id)};
      try { el.setPointerCapture(e.pointerId); } catch (x) {}
      document.body.classList.add("kdrag"); e.preventDefault();
    });
    function keep(left, top) { var it = state.items[id], r = room(el); it.x = clamp((left - 10) / r.w); it.y = clamp((top - 16) / r.h); }
    el.addEventListener("pointermove", function (e) {
      if (!from) return;
      var it = state.items[id], dx = e.clientX - from.x, dy = e.clientY - from.y;
      if (!from.moved && Math.abs(dx) + Math.abs(dy) < 3) return;
      from.moved = true;
      if (from.size) {   // stretched from the corner: the top left stays where it is
        var z = sized(from.z * Math.max((from.w + dx) / from.w, (from.h + dy) / from.h), from.z), was = it.z;
        it.z = z; el.style.minWidth = el.style.minHeight = ""; style(id);
        if (z > was && (from.left + el.offsetWidth > window.innerWidth || from.top + el.offsetHeight > window.innerHeight)) { it.z = was; style(id); }
        if (!it.stick) keep(from.left, from.top);
        arrange();
      } else {   // moved: it lets go of what it was joined to, and takes along what is joined to it
        it.stick = null; el.style.minWidth = el.style.minHeight = "";
        var at = {left: from.left + dx, top: from.top + dy, gx: null, gy: null};
        if (state.snap && !e.altKey) at = snapped(el, at.left, at.top, from.with);
        keep(at.left, at.top); guides(at.gx, at.gy); arrange();
        from.free = e.altKey;
      }
    });
    function drop() {
      if (!from) return;
      var f = from; from = null; document.body.classList.remove("kdrag"); guides(null, null);
      if (!f.moved) return;
      if (!f.size && state.snap && !f.free) { state.items[id].stick = joinFor(id, f.with); arrange(); }
      save();
    }
    el.addEventListener("pointerup", drop); el.addEventListener("pointercancel", drop);
  }

  // ---- the Setup panel
  function options(list, v) { return list.map(function (x) { return '<option value="' + esc(x[0]) + '"' + (String(x[0]) === String(v) ? " selected" : "") + ">" + esc(x[1]) + "</option>"; }).join(""); }
  function sizes(v) { return options(SIZES.some(function (x) { return x[0] === v; }) ? SIZES : SIZES.concat([[v, "Custom " + v + "%"]]), v); }
  function fill(box) {
    box.innerHTML = '<div class="kwrow kwhead"><span>Widget</span><span>Size</span><span>Look</span><span>Detail</span><span>Wide</span><span>Tall</span></div><div class="kwrow kwall"><span>All widgets</span><select id="kwallz" aria-label="Size of all widgets"><option value="">Size...</option>' + options(SIZES) + '</select><select id="kwalllook" aria-label="Look of all widgets"><option value="">Look...</option>' + options(LOOKS) + '</select><select id="kwalldetail" aria-label="Detail of all widgets"><option value="">Detail...</option>' + options(DETAILS) + "</select></div>" +
      names().map(function (w) {
        var it = state.items[w[0]];
        return '<div class="kwrow" data-row="' + w[0] + '"><label><input type="checkbox" data-widget="' + w[0] + '"' + (it.on ? " checked" : "") + "> " + esc(w[1]) + '</label><select data-k="z" aria-label="Size of ' + esc(w[1]) + '">' + sizes(it.z) +
          '</select><select data-k="look" aria-label="Look of ' + esc(w[1]) + '">' + options(LOOKS, it.look) + '</select><select data-k="detail" aria-label="Detail of ' + esc(w[1]) + '">' + options(DETAILS, it.detail) +
          '</select>' + stepper("cs", SPANS.cs[1], w[1]) + stepper("rs", SPANS.rs[1], w[1]) + "</div>" +
          (w[0] !== "wx" ? "" : '<div id="kwparts"><span class="ksmall">Weather now shows:</span>' + PARTS.map(function (p) { return '<label><input type="checkbox" data-part="' + p[0] + '"' + (it.hide.indexOf(p[0]) < 0 ? " checked" : "") + "> " + p[1] + "</label>"; }).join("") + "</div>");
      }).join("") +
      (o.weather ? '<label>Weather for <input type="text" id="kwplace" maxlength="120" value="' + esc(state.place) + '" placeholder="' + esc(o.place) + '" aria-label="Place for the weather widgets"></label>' +
        '<label>Units <select id="kwunits" aria-label="Units for the weather widgets"><option value="imperial">&deg;F, mph</option><option value="metric">&deg;C, km/h</option></select></label>' : "") +
      '<label><input type="checkbox" id="kwsnap"' + (state.snap ? " checked" : "") + '> Snap widgets to the screen edges and to each other</label>' +
      '<div class="ksmall">On the screen, while the bottom bar shows: drag a widget to move it, drag its corner to stretch it, or point at it for size, look, detail and close. A widget snapped against another stays joined to it, and the two share one width or height; drag it away to part them. To stretch one over several, set how many columns wide or rows tall it is (here, or with the &#8596; and &#8597; controls on the widget) and snap it above, below or beside them. Hold Alt to place one freely.</div><button type="button" id="kwreset">Put Widgets Back</button>';
    box.querySelectorAll(".kw-step").forEach(function (s) { setStep(s, state.items[s.closest("[data-row]").getAttribute("data-row")][s.getAttribute("data-k")]); });
    box.onclick = function (e) { var b = e.target.closest(".kw-step button"); if (b) setStep(b.parentNode, stepped(b)); };   // taken up by Save and Show, like the rest of Setup
    var u = box.querySelector("#kwunits"); if (u) u.value = state.units;
    [["kwallz", "z"], ["kwalllook", "look"], ["kwalldetail", "detail"]].forEach(function (a) {
      box.querySelector("#" + a[0]).addEventListener("change", function () { var v = this.value; if (v) box.querySelectorAll('[data-k="' + a[1] + '"]').forEach(function (s) { s.value = v; }); });
    });
    box.querySelector("#kwreset").addEventListener("click", function () { var d = defaults(); Object.keys(d.items).forEach(function (k) { var on = state.items[k].on; state.items[k] = d.items[k]; state.items[k].on = on; }); save(); drawAll(); fill(box); });
  }
  function read(box) {
    box.querySelectorAll("[data-row]").forEach(function (row) {
      var it = state.items[row.getAttribute("data-row")];
      var on = row.querySelector("[data-widget]").checked; if (!on) it.stick = null; it.on = on;
      it.z = sized(row.querySelector('[data-k="z"]').value, it.z); it.look = row.querySelector('[data-k="look"]').value; it.detail = row.querySelector('[data-k="detail"]').value;
      it.cs = span(row.querySelector('[data-k="cs"]').getAttribute("data-v"), WIDE); it.rs = span(row.querySelector('[data-k="rs"]').getAttribute("data-v"), TALL);
    });
    var ticks = box.querySelectorAll("[data-part]");
    if (ticks.length) state.items.wx.hide = Array.prototype.filter.call(ticks, function (c) { return !c.checked; }).map(function (c) { return c.getAttribute("data-part"); });
    var snap = box.querySelector("#kwsnap"); if (snap) state.snap = snap.checked;
    var p = box.querySelector("#kwplace"), u = box.querySelector("#kwunits");
    if (p && (p.value.trim() !== state.place || u.value !== state.units)) { state.place = p.value.trim(); state.units = u.value; data = null; }
  }

  return {
    start: function (opts) {
      o = opts; state = fromUrl() || stored() || defaults();
      names().forEach(make); drawAll(); refresh();
      setInterval(refresh, Math.max(1, o.refresh) * 60000);
      window.addEventListener("resize", drawAll);
      setInterval(function () { if (!document.body.classList.contains("kdrag") && pageFloor() !== floor) arrange(); }, 700);   // each page's bottom differs, and a map draws its bar after it loads
      return {
        fill: fill,
        apply: function (box) { read(box); save(); drawAll(); refresh(); },
        preview: function (box) { var was = JSON.stringify(state), had = data; read(box); var p = params(); state = JSON.parse(was); data = had; return p; },   // the link for what is ticked, nothing changed on screen
        reset: function () { try { localStorage.removeItem("kiosk.widgets"); } catch (e) {} state = defaults(); data = null; drawAll(); refresh(); },
        tick: function () { if (state.items.clock && state.items.clock.on) draw("clock"); return !!(state.items.clock && state.items.clock.on); },
        layout: drawAll
      };
    }
  };
})();
