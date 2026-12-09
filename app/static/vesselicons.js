/* Vessel icons for the maps (Vessels on the Vessel Traffic map and the Vessels layer of the aircraft map): a small top-down silhouette of the kind of vessel, bow up,
   turned the way it is headed. VesselIcons.svg(kind, color, pixels, degrees, selected), VesselIcons.heading(vessel), VesselIcons.size(kind, scale),
   VesselIcons.divIcon(vessel, color, scale, current, selected). Kinds are the vessel categories: tow, cargo, tanker, passenger, pleasure, fishing, service, other, unknown. */
(function () {
  var SHAPES = {
    tow: '<rect x="6" y="1" width="12" height="11" rx="1" fill-opacity=".45"/><path d="M8 13h8v9H8z"/><rect x="10" y="15" width="4" height="3" fill="#fff" fill-opacity=".85" stroke="none"/>',
    cargo: '<path d="M12 1l5 4v17H7V5z"/><path d="M9 8h6M9 12h6M9 16h6" stroke="#0b1220" stroke-width="1.3" fill="none"/>',
    tanker: '<path d="M12 1c3 0 4.5 2 4.5 4V22h-9V5c0-2 1.5-4 4.5-4z"/><path d="M12 6v11" stroke="#0b1220" stroke-width="1.5" fill="none"/>',
    passenger: '<path d="M12 1l5 5v15H7V6z"/><rect x="8.5" y="9" width="7" height="8" rx="1.5" fill="#fff" fill-opacity=".85" stroke="none"/>',
    pleasure: '<path d="M12 4l3 8-1 9h-4l-1-9z"/><path d="M12 6v10l5-3z" fill="#fff" fill-opacity=".9" stroke="none"/>',
    fishing: '<path d="M12 2l4 6-1 13H9L8 8z"/><path d="M12 9l7-3" stroke="#fff" stroke-width="1.3" fill="none"/>',
    service: '<path d="M12 3l4 6v11H8V9z"/><path d="M12 11v6M9 14h6" stroke="#fff" stroke-width="1.5" fill="none"/>',
    other: '<path d="M12 2l7 10-7 10-7-10z"/>',
    unknown: '<circle cx="12" cy="12" r="6"/>'
  };
  var BIG = {tow: 1, cargo: 1, tanker: 1, passenger: 1};
  function svg(kind, col, px, rot, sel) {
    return '<svg width="' + px + '" height="' + px + '" viewBox="0 0 24 24" style="display:block;transform:rotate(' + (rot || 0) + 'deg);' + (sel ? "filter:drop-shadow(0 0 3px #fff);" : "") + '" fill="' + col + '" stroke="' + (sel ? "#fff" : "#0b1220") +
      '" stroke-width="1.1" stroke-linejoin="round">' + (SHAPES[kind] || SHAPES.unknown) + "</svg>";
  }
  function heading(v) { return v.heading != null && v.heading < 360 ? v.heading : (v.speed > 0.5 && v.course != null && v.course < 360 ? v.course : null); }
  function size(kind, scale) { return Math.round((BIG[kind] ? 28 : 22) * (scale || 100) / 100); }
  function divIcon(v, col, scale, current, sel) {
    var px = size(v.category, scale);
    return L.divIcon({className: "", html: '<div style="opacity:' + (current ? 1 : 0.4) + '">' + svg(v.category, col, px, heading(v), sel) + "</div>", iconSize: [px, px], iconAnchor: [px / 2, px / 2]});
  }
  window.VesselIcons = {svg: svg, heading: heading, size: size, divIcon: divIcon, shapes: SHAPES};
})();
