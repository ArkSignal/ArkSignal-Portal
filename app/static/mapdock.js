/* The toolbar along the bottom of every map: Search, Maps, Filters, Layers, Tools, Settings, Weather and Legend, each sliding in its own short panel; with nothing open the map has the whole screen.
   The panel is still the map page's own #lv-toolsbody, opened and closed by its own #lv-filtbtn (kept, out of sight): this script only decides which group of its folding sections shows.
   A section belongs to a group by its data-k; anything not listed here is a filter, so a new map page needs nothing extra. */
(function () {
  var lv = document.getElementById("lv"), body = document.getElementById("lv-toolsbody"), toggle = document.getElementById("lv-filtbtn");
  if (!lv || !body || !toggle || lv.getAttribute("data-dk")) return;
  lv.setAttribute("data-dk", "1");
  var GROUP = {layers: "layers", stations: "layers", past: "tools", drive: "tools", chase: "tools", display: "map"};
  var TITLE = {filters: "Filters", layers: "Layers", tools: "Tools", map: "Map Settings"};
  function icon(d) { return '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="' + d + '"/></svg>'; }
  var ICON = {
    filters: "M4 6h16M7 12h10M10 18h4",
    layers: "M12 4l9 5-9 5-9-5zM4 13.5l8 4.5 8-4.5M4 17l8 4.5 8-4.5",
    tools: "M12 21a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM12 9v4l3 2M9 2h6",
    map: "M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4",
    weather: "M7 18h10a4 4 0 0 0 .6-7.96A6 6 0 0 0 6.1 11.2 3.4 3.4 0 0 0 7 18z",
    legend: "M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01",
    search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4",
    maps: "M9 4l-6 2v14l6-2 6 2 6-2V4l-6 2zM9 4v14M15 6v14"
  };
  var dock = document.createElement("div"); dock.id = "lv-dock"; dock.setAttribute("role", "toolbar"); dock.setAttribute("aria-label", "Map panels");
  var tabs = {};
  var tools = document.getElementById("lv-tools"), chips = document.getElementById("lv-chips"), q = document.getElementById("q"), types = document.getElementById("lv-maptype");
  var mode = "";                            // "search" or "maps" when one of those two panels is showing
  function modeButton(id, key, label) {
    var b = document.createElement("button"); b.type = "button"; b.id = id; b.innerHTML = icon(ICON[key]) + "<span>" + label + "</span>";
    b.addEventListener("click", function () { setMode(mode === key ? "" : key); });
    dock.appendChild(b); return b;
  }
  var searchBtn = q ? modeButton("lv-searchbtn", "search", "Search") : null, mapsBtn = null, mapsBox = null;
  if (types && tools) {                     // the kinds of map as a list of their own, in place of a drop-down
    mapsBtn = modeButton("lv-mapsbtn", "maps", "Maps");
    mapsBox = document.createElement("div"); mapsBox.id = "lv-maps";
    mapsBox.innerHTML = "<b>Maps</b>";
    Array.prototype.forEach.call(types.options, function (o) {
      var b = document.createElement("button"); b.type = "button"; b.textContent = o.textContent; b.setAttribute("data-v", o.value);
      if (o.selected) { b.className = "on"; b.setAttribute("aria-current", "page"); }
      b.addEventListener("click", function () { setMode(""); if (b.className !== "on") { types.value = o.value; types.dispatchEvent(new Event("change")); } });
      mapsBox.appendChild(b);
    });
    var three = document.getElementById("lv-3dlink");   // the aircraft map also opens tilted (the page itself fills in the spot and the chosen aircraft)
    if (three) {
      three.hidden = false; mapsBox.appendChild(three);
    }
    tools.appendChild(mapsBox);
  }
  if (searchBtn || mapsBtn) { var gap = document.createElement("i"); gap.setAttribute("aria-hidden", "true"); dock.appendChild(gap); }
  ["filters", "layers", "tools", "map"].forEach(function (g) {
    var b = document.createElement("button"); b.type = "button"; b.id = "lv-tab-" + g;
    b.innerHTML = icon(ICON[g]) + "<span>" + (g === "map" ? "Settings" : TITLE[g]) + "</span>" + (g === "filters" ? '<em id="lv-dockn"></em>' : "");
    b.addEventListener("click", function () { pick(g); });
    dock.appendChild(b); tabs[g] = b;
  });
  [["lv-wxbtn", "weather"], ["lv-legbtn", "legend"]].forEach(function (x) {
    var b = document.getElementById(x[0]); if (!b) return;
    b.className = ""; b.removeAttribute("style"); b.insertAdjacentHTML("afterbegin", icon(ICON[x[1]])); dock.appendChild(b);
  });
  toggle.hidden = true;
  lv.appendChild(dock);

  var head = document.createElement("div"); head.id = "lv-dockhead";
  head.innerHTML = '<b></b><button type="button" id="lv-dockclose" aria-label="Close this panel">&#10005;</button>';
  body.insertBefore(head, body.firstChild);
  head.lastChild.addEventListener("click", function () { if (isOpen()) toggle.click(); });

  function sections() { return Array.prototype.slice.call(body.querySelectorAll("details.fsec")); }
  function inGroup(g) { return sections().filter(function (d) { return d.getAttribute("data-grp") === g && d.style.display !== "none"; }); }
  function isOpen() { return body.style.display !== "none"; }
  function stored() { try { return localStorage.getItem("lv.tab"); } catch (e) { return null; } }
  var tab = TITLE[stored()] ? stored() : "filters";

  function slide() { if (!tools) return; tools.classList.remove("slide"); void tools.offsetWidth; tools.classList.add("slide"); }
  function setMode(m) {
    mode = m;
    if (m) {
      if (isOpen()) toggle.click();
      if (shown("lv-wx")) document.getElementById("lv-wxbtn").click();
      if (shown("lv-legend")) document.getElementById("lv-legbtn").click();
    }
    sync();
    if (m) { slide(); tools.scrollTop = 0; }
    if (m === "search" && q) q.focus();
  }

  function apply() {
    sections().forEach(function (d) { d.setAttribute("data-grp", GROUP[d.getAttribute("data-k")] || "filters"); });
    Object.keys(tabs).forEach(function (g) { tabs[g].hidden = !inGroup(g).length; });
    if (!inGroup(tab).length) tab = Object.keys(TITLE).filter(function (g) { return inGroup(g).length; })[0] || "filters";
    body.setAttribute("data-tab", tab);
    head.firstChild.textContent = TITLE[tab];
    var fs = document.querySelector("#fs-bar b"); if (fs) fs.textContent = TITLE[tab];
    var only = inGroup(tab);
    sections().forEach(function (d) { d.classList.toggle("solo", only.length === 1 && d === only[0]); });
    sync();
  }
  function pick(g) {
    var same = isOpen() && tab === g;
    tab = g; try { localStorage.setItem("lv.tab", g); } catch (e) {}
    apply();
    if (same) { toggle.click(); return; }
    mode = "";
    var only = inGroup(g); only.forEach(function (d) { if (only.length === 1 || d.getAttribute("data-k") === g) d.open = true; });   // the panel's own section shows at once, not a heading to click
    if (!isOpen()) toggle.click();
    sync(); slide();
    var panel = document.getElementById("lv-tools"); if (panel) panel.scrollTop = 0;
  }
  function shown(id) { var e = document.getElementById(id); return !!e && e.style.display === "block"; }
  function sync() {
    Object.keys(tabs).forEach(function (g) { var on = isOpen() && tab === g; tabs[g].classList.toggle("on", on); tabs[g].setAttribute("aria-expanded", on ? "true" : "false"); });
    var wx = document.getElementById("lv-wxbtn"); if (wx) { wx.classList.toggle("on", shown("lv-wx")); wx.setAttribute("aria-expanded", shown("lv-wx") ? "true" : "false"); }
    var lg = document.getElementById("lv-legbtn"); if (lg) lg.classList.toggle("on", shown("lv-legend"));
    if (mode && (isOpen() || shown("lv-wx") || shown("lv-legend"))) mode = "";
    lv.classList.toggle("panel-open", !!mode || shown("lv-wx") || shown("lv-legend"));
    if (!tools) return;
    tools.setAttribute("data-mode", mode);
    [[searchBtn, "search"], [mapsBtn, "maps"]].forEach(function (x) { if (x[0]) { x[0].classList.toggle("on", mode === x[1]); x[0].setAttribute("aria-expanded", mode === x[1] ? "true" : "false"); } });
    if (searchBtn) searchBtn.classList.toggle("used", !!q.value.trim());
    var chipped = !!chips && chips.children.length > 0, bare = !mode && !isOpen();
    tools.classList.toggle("idle", bare && !chipped);
    tools.classList.toggle("chipsonly", bare && chipped);
  }
  ["lv-toolsbody", "lv-wx", "lv-legend"].forEach(function (id) { var e = document.getElementById(id); if (e) new MutationObserver(sync).observe(e, {attributes: true, attributeFilter: ["style"]}); });

  // "/" opens the search box before the page's own key handler focuses it; Escape puts Search or Maps away
  document.addEventListener("keydown", function (e) {
    if (!document.body.contains(lv)) return;
    var typing = /^(INPUT|SELECT|TEXTAREA)$/.test((e.target || {}).tagName || "");
    if (e.key === "/" && !typing && q && !e.ctrlKey && !e.metaKey) { e.preventDefault(); setMode("search"); }
    else if (e.key === "Escape" && mode) setMode("");
  }, true);
  if (q) q.addEventListener("input", sync);
  var card = document.getElementById("lv-card");   // an item's details put Search and Maps away, like every other panel
  if (card) { var was = false; new MutationObserver(function () { var on = card.style.display !== "none" && card.style.display !== ""; if (on && !was && mode) setMode(""); was = on; }).observe(card, {attributes: true, attributeFilter: ["style"]}); }

  // how many filters are in force, on the Filters button
  function count() { var n = chips ? chips.querySelectorAll(".chip:not(.chipall)").length : 0; var e = document.getElementById("lv-dockn"); if (e) e.textContent = n ? String(n) : ""; }
  if (chips) new MutationObserver(function () { count(); sync(); }).observe(chips, {childList: true});

  // stay centered in the part of the map the list leaves free, and go away with the panels (Shift H, ?hideSidebar)
  var list = document.getElementById("lv-list"), left = document.getElementById("lv-left");
  function room() { var w = list && window.innerWidth > 900 && list.offsetWidth ? list.offsetWidth + 12 : 0; lv.style.setProperty("--listw", w + "px"); }
  if (window.ResizeObserver && list) new ResizeObserver(room).observe(list);
  window.addEventListener("resize", room);
  if (left) new MutationObserver(function () { dock.style.display = left.style.display === "none" ? "none" : ""; }).observe(left, {attributes: true, attributeFilter: ["style"]});

  apply(); count(); room();
  if (left && left.style.display === "none") dock.style.display = "none";
  setTimeout(apply, 0);                      // a page may hide sections after this script runs (the trauma map has no layers)
  window.addEventListener("load", apply);
})();
