/* The small map on an overview page: dots from one of the site's own data addresses, each opening its page. The full maps are separate pages. */
window.ArkMini = function (o) {
  var map = L.map(o.el, {scrollWheelZoom: false}).setView([o.lat, o.lon], o.zoom || 7);
  L.tileLayer(o.tile, {maxZoom: 19, attribution: o.attr}).addTo(map);
  if (window.ResizeObserver) new ResizeObserver(function () { map.invalidateSize(); }).observe(document.getElementById(o.el));
  var note = document.getElementById(o.note);
  fetch(o.url, {credentials: "same-origin"}).then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (data) {
    var pts = o.points(data);
    pts.forEach(function (p) {
      var m = L.circleMarker([p.lat, p.lon], {radius: p.radius || 5, weight: 1, color: "#071018", fillColor: p.color, fillOpacity: .9}).addTo(map);
      var box = document.createElement("div"), a = document.createElement("a");
      a.href = p.href; a.textContent = p.title; box.appendChild(a);
      if (p.sub) { var s = document.createElement("div"); s.textContent = p.sub; box.appendChild(s); }
      m.bindPopup(box); m.bindTooltip(String(p.title));
    });
    if (note) note.textContent = pts.length ? pts.length + " " + (pts.length === 1 ? o.one : o.many) : o.none;
  }).catch(function () { if (note) note.textContent = "The map data could not be loaded."; });
  return map;
};
