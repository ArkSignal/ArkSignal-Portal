// The maps go round and round, but every item has one longitude, so it was drawn on one copy of the world only. This draws each marker, shape, popup and label on the copy nearest the middle of the view,
// keeps the view's own longitude between -180 and 180, and does not let a map zoom out so far that the same place shows twice. Loaded right after Leaflet, before any map is made.
(function () {
  if (!window.L || L.worldWrap) return;
  L.worldWrap = true;

  function turns(center, lng) { return Math.round((center - lng) / 360) * 360; }   // whole turns that bring lng within half a turn of the middle

  // markers, dots, circles, popups and tooltips hold one position: draw with it moved to the nearest copy, and leave the stored position as it was
  function nearest(proto, name, zooming) {
    var draw = proto[name];
    if (!draw) return;
    proto[name] = function (e) {
      var map = this._map, at = this._latlng;
      if (!map || !at || !map._loaded) return draw.apply(this, arguments);
      var add = turns(zooming && e && e.center ? e.center.lng : map.getCenter().lng, at.lng);
      if (!add) return draw.apply(this, arguments);
      this._latlng = L.latLng(at.lat, at.lng + add, at.alt);
      try { return draw.apply(this, arguments); } finally { this._latlng = at; }
    };
  }
  nearest(L.Marker.prototype, "update");
  nearest(L.Marker.prototype, "_animateZoom", true);
  nearest(L.CircleMarker.prototype, "_project");
  nearest(L.Circle.prototype, "_project");
  nearest(L.DivOverlay.prototype, "_updatePosition");
  nearest(L.Popup.prototype, "_animateZoom", true);
  nearest(L.Tooltip.prototype, "_updatePosition");

  // lines and areas: each ring moves as a whole, so a line is never torn in two
  var rings = L.Polyline.prototype._projectLatlngs;
  L.Polyline.prototype._projectLatlngs = function (latlngs, result, bounds) {
    var map = this._map;
    if (this.options.fixedCopy || !map || !map._loaded || !latlngs.length || !(latlngs[0] instanceof L.LatLng)) return rings.apply(this, arguments);
    var west = 1e9, east = -1e9, i, ring = [];
    for (i = 0; i < latlngs.length; i++) { west = Math.min(west, latlngs[i].lng); east = Math.max(east, latlngs[i].lng); }
    var add = turns(map.getCenter().lng, (west + east) / 2);
    for (i = 0; i < latlngs.length; i++) {
      ring[i] = map.latLngToLayerPoint(add ? L.latLng(latlngs[i].lat, latlngs[i].lng + add) : latlngs[i]);
      bounds.extend(ring[i]);
    }
    result.push(ring);
  };

  // pages that place things on screen themselves (the heat map, label spacing) ask for a point on the screen: the copy in view
  var onScreen = L.Map.prototype.latLngToContainerPoint;
  L.Map.prototype.latLngToContainerPoint = function (latlng) {
    var p = L.latLng(latlng);
    if (this._loaded) { var add = turns(this.getCenter().lng, p.lng); if (add) p = L.latLng(p.lat, p.lng + add); }
    return onScreen.call(this, p);
  };

  // "is it in view?" is true on any copy, and a view that crosses the date line asks the server for every longitude
  var has = L.LatLngBounds.prototype.contains;
  L.LatLngBounds.prototype.contains = function (o) {
    if (has.call(this, o)) return true;
    var p = o instanceof L.LatLngBounds ? null : L.latLng(o);
    return !!p && (has.call(this, L.latLng(p.lat, p.lng + 360)) || has.call(this, L.latLng(p.lat, p.lng - 360)));
  };
  var west = L.LatLngBounds.prototype.getWest, east = L.LatLngBounds.prototype.getEast;
  function crosses(b) { return west.call(b) < -180 || east.call(b) > 180; }
  L.LatLngBounds.prototype.getWest = function () { return crosses(this) ? -180 : west.call(this); };
  L.LatLngBounds.prototype.getEast = function () { return crosses(this) ? 180 : east.call(this); };

  // after a move, only what now belongs on another copy is drawn again
  function copyKey(layer, center) {
    if (layer._latlng) return String(turns(center, layer._latlng.lng));
    if (layer instanceof L.Polyline && !layer.options.fixedCopy && layer._bounds && layer._bounds.isValid()) return turns(center, west.call(layer._bounds)) + "," + turns(center, east.call(layer._bounds));
    return null;
  }
  function settle(map) {
    var c = map.getCenter();
    if (c.lng < -180 || c.lng > 180) { map.setView(map.wrapLatLng(c), map.getZoom(), {animate: false, reset: true}); return; }
    var id, layer, key;
    for (id in map._layers) {
      layer = map._layers[id];
      if (!layer._map) continue;   // added before the first view: not drawn yet, so nothing to move
      key = copyKey(layer, c.lng);
      if (key === null) continue;
      if (layer._wwKey === key) continue;
      layer._wwKey = key;
      if (layer instanceof L.Marker) layer.update();
      else if (layer._project && layer._renderer) { layer._project(); layer._update(); }
      else if (layer._updatePosition) layer._updatePosition();
    }
  }
  function floor(map) {   // the farthest out: one world exactly fills the width of the map
    var width = map.getContainer().clientWidth;
    if (!width) return;
    if (map.options.worldFloor === false) return;   // a map that may zoom out past one world (the satellite map)
    var snap = map.options.zoomSnap || 1, z = Math.max(0, Math.ceil(Math.log(width / 256) / Math.LN2 / snap - 1e-9) * snap);
    if (map._wwFloor === undefined) map._wwFloor = map.options.minZoom || 0;
    z = Math.max(z, map._wwFloor);
    if (map.options.minZoom !== z) map.setMinZoom(z);
  }
  L.Map.addInitHook(function () {
    var map = this;
    map.on("moveend", function () { if (map._loaded) settle(map); });
    map.on("resize", function () { floor(map); });
    map.whenReady(function () { floor(map); });
  });
})();
