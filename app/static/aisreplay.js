/* The Replay of past vessel traffic: the same player as static/replay.js (the aircraft Replay), so static/pasttraffic.js drives both with the same bar. It plays the positions the portal kept
   (/api/ais/replay.json, an hour at a time) back as the list of vessels the Vessel Traffic Map uses. A vessel is shown with the last position it sent and is dropped after 15 minutes of silence.
   var R = ArkVesselReplay.create({onFrame: fn({now, vessels}), onState: fn(state), mmsi: fn -> "" or an MMSI})   state = {playing, speed, loading, error, ts (ms), missing}
   R.open(Date) R.seek(Date) R.play() R.pause() R.toggle() R.speed(n) R.step(seconds) R.close() R.active() R.time() */
(function () {
  "use strict";
  var QUIET = 15 * 60, TICK = 250, SPAN = 3600;
  function create(o) {
    var on = false, ts = 0, win = null, ptr = 0, st = {}, timer = null, seq = 0, S = {playing: false, speed: 60, loading: false, error: "", ts: 0, missing: false};
    function say() { S.ts = ts; if (o.onState) o.onState(S); }
    function covers(ms) { return win && ms / 1000 >= win.start - 1 && ms / 1000 < win.end - 1; }
    function load(ms) {   // the hour around a moment: a quarter hour before it (so vessels already under way are there) and the rest after
      var me = ++seq, start = ms / 1000 - QUIET, m = o.mmsi ? o.mmsi() : "";
      S.loading = true; say();
      return fetch("/api/ais/replay.json?start=" + Math.floor(start) + "&hours=" + (SPAN / 3600) + (m ? "&mmsi=" + encodeURIComponent(m) : ""), {credentials: "same-origin", cache: "no-store"})
        .then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (d) {
          if (me !== seq) return null;
          S.loading = false; win = d; ptr = 0; st = {}; return d;
        }).catch(function () { if (me === seq) { S.loading = false; S.error = "The history could not be loaded."; } return null; });
    }
    function apply(upto) {   // bring the state up to a moment (seconds), from the start of the window
      var t = upto - win.start;
      while (ptr < win.pts.length && win.pts[ptr][1] <= t) { var p = win.pts[ptr++]; st[p[0]] = {t: win.start + p[1], lat: p[2], lon: p[3], course: p[4]}; }
    }
    function frame() {
      var now = ts / 1000, list = [];
      Object.keys(st).forEach(function (k) {
        var s = st[k], info = win.vessels[k] || ["", "unknown"];
        if (now - s.t > QUIET) return;
        list.push({mmsi: +k, name: info[0], category: info[1], lat: s.lat, lon: s.lon, course: s.course, speed: s.course == null ? 0 : 1, last_seen: new Date(s.t * 1000).toISOString()});
      });
      return {now: now, vessels: list, replay: true};
    }
    function show() { if (o.onFrame) o.onFrame(frame()); say(); }
    function seek(date) {
      if (!on) return Promise.resolve();
      clearTimeout(timer);
      ts = date instanceof Date ? date.getTime() : date; S.error = ""; S.missing = false;
      var go = covers(ts) && win.start <= ts / 1000 - QUIET + 1 ? Promise.resolve(win) : load(ts);
      return go.then(function (d) {
        if (!on) return;
        if (!d) { say(); return; }
        if (!d.pts.length && !Object.keys(d.vessels).length) { S.missing = true; S.error = "No vessel positions were kept for this moment."; }
        st = {}; ptr = 0; apply(ts / 1000); show();
        if (S.playing) schedule();
      });
    }
    function schedule() { clearTimeout(timer); timer = setTimeout(tick, TICK); }
    function tick() {
      if (!on || !S.playing) return;
      ts += TICK * S.speed;
      if (ts > Date.now() - 20000) { ts = Date.now() - 20000; S.playing = false; }
      if (!covers(ts)) { load(ts).then(function (d) { if (!on) return; if (!d) { S.playing = false; say(); return; } apply(ts / 1000); show(); if (S.playing) schedule(); }); return; }
      apply(ts / 1000); show();
      if (S.playing) schedule();
    }
    return {
      open: function (date) { on = true; S.error = ""; win = null; return seek(date); },
      seek: seek,
      play: function () { if (!on) return; S.playing = true; say(); schedule(); },
      pause: function () { S.playing = false; clearTimeout(timer); say(); },
      toggle: function () { if (S.playing) this.pause(); else this.play(); },
      speed: function (n) { S.speed = n; say(); },
      step: function (sec) { return seek(ts + sec * 1000); },
      close: function () { on = false; S.playing = false; clearTimeout(timer); seq++; win = null; st = {}; say(); },
      active: function () { return on; }, time: function () { return ts; }, state: function () { return S; }
    };
  }
  window.ArkVesselReplay = {create: create};
})();
