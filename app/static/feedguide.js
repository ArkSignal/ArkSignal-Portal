/* A setup guide reads one topic at a time: the page's folding sections are listed down the side, the chosen one shows, Back and Next step through them, and Show Everything puts the
   whole page back. Links to a section (#sec-ports) open it. Without script the page is the plain run of sections. */
(function () {
  var page = document.getElementById("feedpage");
  if (!page) return;
  var secs = Array.prototype.filter.call(page.children, function (e) { return e.tagName === "DETAILS" && e.classList.contains("setsec"); });
  if (secs.length < 3) return;
  var cols = document.createElement("div"); cols.className = "feedcols";
  var rail = document.createElement("div"); rail.className = "feedrail"; rail.setAttribute("role", "navigation"); rail.setAttribute("aria-label", "On this page");
  var main = document.createElement("div"); main.className = "feedmain";
  page.insertBefore(cols, secs[0]);
  while (cols.nextSibling) main.appendChild(cols.nextSibling);
  cols.appendChild(rail); cols.appendChild(main);
  function button(text, cls) { var b = document.createElement("button"); b.type = "button"; b.textContent = text; if (cls) b.className = cls; return b; }
  var buttons = secs.map(function (s, i) {
    var name = s.querySelector("summary .role-name"), b = button(name ? name.textContent : "Section " + (i + 1));
    b.addEventListener("click", function () { show(i, true); });
    rail.appendChild(b); return b;
  });
  var every = button("Show Everything", "all"); every.addEventListener("click", function () { show(-1, true); }); rail.appendChild(every);
  var check = document.createElement("a"); check.className = "btn small"; check.href = "/feed/check"; check.textContent = "Am I Feeding?"; rail.appendChild(check);
  var pager = document.createElement("div"); pager.className = "feedpager";
  var back = button("", "btn small neutral"), next = button("", "btn small");
  pager.appendChild(back); pager.appendChild(next); main.appendChild(pager);
  var at = 0;
  back.addEventListener("click", function () { show(at - 1, true); });
  next.addEventListener("click", function () { show(at + 1, true); });
  function show(i, scroll) {
    at = i;
    secs.forEach(function (s, n) { s.style.display = i < 0 || n === i ? "" : "none"; if (n === i) s.open = true; });
    buttons.forEach(function (b, n) { b.classList.toggle("on", n === i); });
    every.classList.toggle("on", i < 0);
    main.classList.toggle("one", i >= 0);
    if (i >= 0 && rail.scrollWidth > rail.clientWidth) rail.scrollLeft = buttons[i].offsetLeft - rail.offsetLeft - 40;   // on a phone the list runs sideways: keep the topic in sight
    pager.style.display = i < 0 ? "none" : "";
    if (i >= 0) {
      back.style.visibility = i > 0 ? "" : "hidden"; next.style.visibility = i < secs.length - 1 ? "" : "hidden";
      if (i > 0) back.textContent = "← " + buttons[i - 1].textContent;
      if (i < secs.length - 1) next.textContent = buttons[i + 1].textContent + " →";
    }
    if (scroll && cols.getBoundingClientRect().top < 0) cols.scrollIntoView({block: "start"});
  }
  function fromHash(scroll) {
    var el = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    var i = el ? secs.findIndex(function (s) { return s === el || s.contains(el); }) : -1;
    if (i < 0) return false;
    show(i, false); if (scroll) el.scrollIntoView({block: "start"});
    return true;
  }
  window.addEventListener("hashchange", function () { fromHash(true); });
  page.addEventListener("click", function (e) {   // a second click on the same link does not change the address, so it is handled here too
    var a = e.target.closest && e.target.closest('a[href^="#"]');
    if (a && a.getAttribute("href") === location.hash) fromHash(true);
  });
  if (!fromHash(true)) show(0, false);
})();
