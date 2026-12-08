/* The weather map on My Weather: a pin on the place, the stations around it (the shared station component, static/wxmap.js), radar or satellite over it with a time slider and Play, and the station choices.
   MyWeather.map({lat, lon, label, units, live, metric, arrows, radar, satellite, tile, attr}) */
(function () {
  "use strict";
  function get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function put(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  window.MyWeather = {map: function (C) {
    var $ = function (id) { return document.getElementById(id); };
    var map = L.map("pl-map").setView([C.lat, C.lon], 10);
    L.tileLayer(C.tile, {maxZoom: 19, attribution: C.attr}).addTo(map);
    map.createPane("plover"); map.getPane("plover").style.zIndex = 250;   // above the map, under the stations

    // ---- the stations
    var SRC = {members: true, aprs: true, airport: true};
    try { var sv = JSON.parse(get("plw.src") || "null"); if (sv) SRC = sv; } catch (e) {}
    var wx = ArkWx.create(map, {units: C.units, viewport: true, defaults: {metric: C.metric, arrows: C.arrows},
      sources: function () { var l = Object.keys(SRC).filter(function (k) { return SRC[k]; }); return (l.length ? l : ["members"]).join(","); }});
    wx.group.addTo(map);
    $("pl-wxopts").innerHTML = wx.controlsHtml(false); wx.bind($("pl-wxopts"));
    $("pl-src").querySelectorAll("input").forEach(function (cb) {
      cb.checked = !!SRC[cb.getAttribute("data-src")];
      cb.addEventListener("change", function () { SRC[cb.getAttribute("data-src")] = cb.checked; put("plw.src", JSON.stringify(SRC)); wx.load(); });
    });
    $("pl-optsbtn").addEventListener("click", function () { var o = $("pl-opts"); o.hidden = !o.hidden; this.setAttribute("aria-expanded", String(!o.hidden)); });
    var pin = '<svg width="28" height="38" viewBox="0 0 24 33" style="filter:drop-shadow(0 1px 3px rgba(0,0,0,.8))"><path d="M12 32S2 20 2 12a10 10 0 0 1 20 0c0 8-10 20-10 20z" fill="#ff4d6d" stroke="#fff" stroke-width="2"/><circle cx="12" cy="12" r="3.6" fill="#fff"/></svg>';
    L.marker([C.lat, C.lon], {zIndexOffset: 1000, keyboard: false, title: C.label, icon: L.divIcon({className: "pl-pin", iconSize: [28, 38], iconAnchor: [14, 37], html: pin})}).addTo(map).bindPopup(ArkWx.esc(C.label));
    wx.load();
    setInterval(function () { if (!document.hidden) wx.load(); }, C.live * 1000);

    // ---- radar or satellite
    var over = L.layerGroup().addTo(map), frames = [], tiles = [], at = 0, timer = null, mode = "";
    var play = $("pl-play"), range = $("pl-time"), when = $("pl-when");
    function stop() { clearInterval(timer); timer = null; play.textContent = "Play"; }
    function show(i) {
      at = i; range.value = i;
      if (!tiles[i]) tiles[i] = L.tileLayer(frames[i].url, {opacity: 0, attribution: C.radar.attribution, maxNativeZoom: 7, maxZoom: 19, pane: "plover"}).addTo(over);
      tiles.forEach(function (t, k) { if (t) t.setOpacity(k === i ? C.radar.opacity : 0); });
      when.textContent = new Date(frames[i].time * 1000).toLocaleTimeString([], {hour: "numeric", minute: "2-digit"}) + (frames[i].future ? " (forecast)" : "");
    }
    function radar() {
      fetch(C.radar.url, {cache: "no-store"}).then(function (r) { return r.json(); }).then(function (d) {
        if (mode !== "radar") return;
        var r = d.radar || {};
        frames = (r.past || []).map(function (f) { return {time: f.time, url: d.host + f.path + "/256/{z}/{x}/{y}/6/1_1.png", future: false}; })
          .concat((r.nowcast || []).map(function (f) { return {time: f.time, url: d.host + f.path + "/256/{z}/{x}/{y}/6/1_1.png", future: true}; }));
        if (!frames.length) return;
        over.clearLayers(); tiles = [];
        range.max = frames.length - 1; range.disabled = false; play.disabled = false;
        show(frames.reduce(function (a, f, k) { return f.future ? a : k; }, frames.length - 1));
      }).catch(function () {});
    }
    function set(m) {
      stop(); mode = m; over.clearLayers(); frames = []; tiles = []; when.textContent = ""; range.max = 0; range.disabled = true; play.disabled = true;
      $("pl-over").querySelectorAll("button").forEach(function (b) { b.classList.toggle("active", b.getAttribute("data-o") === m); });
      if (m === "radar") radar();
      else if (m === "sat") {
        var s = C.satellite;
        (s.kind === "wms" ? L.tileLayer.wms(s.url, {layers: s.options, format: "image/png", transparent: true, opacity: s.opacity, attribution: s.attribution, pane: "plover"})
          : L.tileLayer(s.url, {opacity: s.opacity, attribution: s.attribution, maxNativeZoom: s.max_zoom, maxZoom: 19, pane: "plover"})).addTo(over);
        when.textContent = "Newest";
      }
    }
    $("pl-over").addEventListener("click", function (e) { var b = e.target.closest("button[data-o]"); if (!b) return; put("plw.over", b.getAttribute("data-o")); set(b.getAttribute("data-o")); });
    range.addEventListener("input", function () { stop(); if (frames.length) show(+range.value); });
    play.addEventListener("click", function () {
      if (timer) { stop(); return; }
      if (!frames.length) return;
      play.textContent = "Pause";
      timer = setInterval(function () { show((at + 1) % frames.length); }, 700);
    });
    var want = get("plw.over") || "radar";
    set(want === "off" || (want === "sat" && C.satellite) || (want === "radar" && C.radar) ? want : (C.radar ? "radar" : "off"));
    setInterval(function () { if (mode === "radar" && !timer && !document.hidden) radar(); }, 300000);
    var sec = $("sec-map"); sec.addEventListener("toggle", function () { if (sec.open) map.invalidateSize(); });
  }};
})();
