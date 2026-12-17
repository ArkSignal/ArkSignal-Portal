/* The map of every feeder page: shows all the stations that have a place, zoomed to fit them all, and lets a click on a station in the list find it on the map.
   FeederMap.init(elementId, points, {tile, attr, area, kind}) where a point is {id, title, sub, lat, lon, online, radius_m, links: [[text, href]]}. */
(function () {
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]; }); }
  function init(id, points, o) {
    o = o || {};
    var map = L.map(id, {worldCopyJump: true, preferCanvas: (points || []).length > 300});
    L.tileLayer(o.tile, {maxZoom: 19, attribution: o.attr || ""}).addTo(map);
    var marks = {}, all = [];
    (points || []).forEach(function (p) {
      var color = p.online ? "#3ee6a8" : "#8a9bb3", m;
      if (p.radius_m && (points || []).length <= 300) L.circle([p.lat, p.lon], {radius: p.radius_m, color: color, weight: 1, fillOpacity: 0.2, interactive: false}).addTo(map);
      if (o.kind && window.SondeIcons && SondeIcons.marker) m = L.marker([p.lat, p.lon], {icon: L.divIcon({className: "", html: SondeIcons.marker(o.kind, color, "", {size: 30, dim: !p.online}), iconSize: [0, 0]}), riseOnHover: true});
      else m = L.circleMarker([p.lat, p.lon], {radius: (points || []).length > 300 ? 5 : 8, color: color, weight: 2, fillColor: color, fillOpacity: p.online ? 0.8 : 0.3});
      var links = (p.links || []).map(function (l) { return '<a href="' + esc(l[1]) + '">' + esc(l[0]) + "</a>"; }).join(" &middot; ");
      m.addTo(map).bindPopup("<b>" + esc(p.title) + "</b>" + (p.sub ? "<br>" + esc(p.sub) : "") + (links ? "<br>" + links : ""));
      marks[p.id] = m; all.push([p.lat, p.lon]);
    });
    if (all.length) map.fitBounds(all, {padding: [40, 40], maxZoom: o.maxZoom || 9});   // every station in view, as far out as it takes
    else if (o.area) map.fitBounds([[o.area[0], o.area[1]], [o.area[2], o.area[3]]], {padding: [10, 10]});
    else map.setView([0, 0], 2);
    // a click on a station in the list shows it on the map
    document.querySelectorAll("[data-fid]").forEach(function (row) {
      row.style.cursor = "pointer";
      row.addEventListener("click", function (e) {
        if (e.target.closest("a, button, input, select")) return;
        var m = marks[row.getAttribute("data-fid")];
        if (!m) return;
        map.setView(m.getLatLng(), Math.max(map.getZoom(), 9));
        m.openPopup();
      });
    });
    return {map: map, marks: marks};
  }
  window.FeederMap = {init: init};
})();
