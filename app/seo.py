"""Being found on Google and other search engines (free, no account on our side): `/robots.txt`, `/sitemap.xml`, a description, a canonical address and social-card tags on every public page, and a "noindex" on the pages that
are private (My Account, Admin, sign-in, chat, member pages, the APIs).

What is public is what a visitor who is not signed in can see: the sitemap lists the menu's own pages as an anonymous visitor gets them (so a feature that is off or limited to members by Feature Access is not listed) and a few fixed pages.
Settings > Public Pages: Search Engines on or off (off tells every crawler to stay away and marks pages noindex), the description shown under the site's name in search results, and the verification codes that Google Search Console
and Bing Webmaster Tools hand out (a code is put in a meta tag on the home page; the site's address can also be verified in DNS, which needs no code here). Telling Google the site exists is done in Search Console: add the address,
verify it, and submit `/sitemap.xml`.

Crawler load (Flight History): every search, sort and page of `/history/` is its own address, so crawlers can ask for them without end. `robots.txt` turns the listed AI training crawlers away from the whole site and every crawler away from
history searches; those addresses say noindex and the links to them nofollow. For crawlers that pay no attention, a listed one is refused on history searches and a visitor who is not signed in gets only so many a minute from one address
(counted in each web worker's own memory, so with two workers the real ceiling can be up to twice the setting). All of it is in Settings > Public Pages."""
import ipaddress
import re
import threading
import time
from xml.sax.saxutils import escape

from flask import Blueprint, Response, request
from flask_login import current_user

from .clientip import client_ip
from .settings import cfg, cfg_int

bp = Blueprint("seo", __name__)

# Never indexed: private, per-person or machine pages
NOINDEX = ("/admin", "/my", "/share", "/chat", "/login", "/logout", "/members", "/api", "/internal", "/bridge", "/healthz")
FIXED = ("/", "/about", "/release-notes", "/roadmap", "/contact", "/status")
CODE_RE = re.compile(r"^[A-Za-z0-9_\-]{8,120}$")
AGENT_RE = re.compile(r"^[A-Za-z0-9 ._/\-]{3,60}$")
HISTORY = "/history/"
_hits_lock = threading.Lock()
_hits = {}   # visitor address -> (minute, history searches in it)
MAX_HITS = 5000   # bounds memory; not a user-facing tunable


def enabled():
    return cfg("seo_enabled") == "1"


def noindex_path(path):
    return any(path == p or path.startswith(p + "/") for p in NOINDEX)


def ai_agents():
    """The crawler names in Settings, one per comma or line. Anything that could not be a crawler's name is left out, so nothing else can get into robots.txt."""
    names = (n.strip() for n in re.split(r"[,\r\n]+", cfg("crawler_ai_agents")))
    return [n for n in names if AGENT_RE.match(n)]


def listed_agent(user_agent):
    ua = (user_agent or "").lower()
    return any(n.lower() in ua for n in ai_agents())


def history_search():
    """True for a Flight History address with a search, sort, period or page in it, and for its downloads. The plain page is not one."""
    return request.path.startswith(HISTORY) and (request.path != HISTORY or bool(request.query_string))


def history_noindex():
    return cfg("crawler_history_block") == "1" and history_search()


def _visitor_key(ip):
    """One IPv6 customer holds a whole /64, so it counts as one visitor."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip or ""
    return str(ipaddress.ip_network(f"{a}/64", strict=False)) if a.version == 6 else str(a)


def over_limit(key, limit, now=None):
    """Counts one history search for this visitor. Returns the seconds to wait when that is more than `limit` this minute, else 0."""
    now = time.time() if now is None else now
    minute = int(now // 60)
    with _hits_lock:
        if key not in _hits and len(_hits) >= MAX_HITS:
            for k in [k for k, v in _hits.items() if v[0] != minute] or list(_hits)[: MAX_HITS // 10]:
                _hits.pop(k, None)
        was, n = _hits.get(key, (minute, 0))
        n = n + 1 if was == minute else 1
        _hits[key] = (minute, n)
    return 60 - int(now % 60) if n > limit else 0


def _refusal(status, text, wait=0):
    """Plain text on purpose: a refusal must cost next to nothing."""
    r = Response(text + "\n", status=status, mimetype="text/plain")
    r.headers["Cache-Control"] = "no-store"
    if wait:
        r.headers["Retry-After"] = str(wait)
    return r


@bp.before_app_request
def history_load():
    """Keeps crawlers that ignore robots.txt from running history searches without end."""
    if request.method not in ("GET", "HEAD") or not history_search():
        return None
    if cfg("crawler_refuse_listed") == "1" and listed_agent(request.headers.get("User-Agent")):
        return _refusal(403, "Automated crawlers may not search the flight history. See /robots.txt.")
    limit = cfg_int("crawler_history_per_minute")
    if limit <= 0 or current_user.is_authenticated:
        return None
    wait = over_limit(_visitor_key(client_ip()), limit)
    if wait:
        return _refusal(429, f"Too many flight history searches from your address. Try again in {wait} seconds, or sign in.", wait)
    return None


def base_url():
    """The address search engines should use: the Main Address setting (https), else the address this request came to."""
    main = (cfg("main_address") or "").strip().lower()
    return ("https://" + main) if main else request.url_root.rstrip("/")


def page_info():
    """What the page head needs: {on, description, canonical, noindex, google, bing, title_default}."""
    path = request.path
    return {"on": enabled(), "description": cfg("seo_description"), "canonical": base_url() + (path if path != "/" else "/"), "noindex": (not enabled()) or noindex_path(path) or history_noindex() or request.method != "GET",
            "google": cfg("seo_google_verification") if path == "/" else "", "bing": cfg("seo_bing_verification") if path == "/" else ""}


@bp.route("/robots.txt")
def robots():
    if not enabled():
        body = "User-agent: *\nDisallow: /\n"
    else:
        lines = ["User-agent: *"] + [f"Disallow: {p}/" if p != "/healthz" else f"Disallow: {p}" for p in NOINDEX]
        if cfg("crawler_history_block") == "1":
            lines += [f"Disallow: {HISTORY}?", f"Disallow: {HISTORY}export"]
        agents = ai_agents() if cfg("crawler_block_ai") == "1" else []
        if agents:
            lines += [""] + [f"User-agent: {n}" for n in agents] + ["Disallow: /"]
        lines += ["", f"Sitemap: {base_url()}/sitemap.xml"]
        body = "\n".join(lines) + "\n"
    r = Response(body, mimetype="text/plain")
    r.headers["Cache-Control"] = "public, max-age=3600"
    return r


def urls():
    """The public pages, in menu order, without duplicates."""
    from . import navmenu, tools
    out, seen = [], set()

    def add(href):
        if not href or not href.startswith("/") or any(c in href for c in "?#{}") or noindex_path(href.rstrip("/") or "/"):
            return
        if href not in seen:
            seen.add(href)
            out.append(href)
    for h in FIXED[:1]:
        add(h)
    for g in navmenu.groups(tools.list_enabled()):
        add(g.get("home"))
        for _label, href in g["items"]:
            add(href)
    for h in FIXED[1:]:
        add(h)
    return out


@bp.route("/sitemap.xml")
def sitemap():
    if not enabled():
        return Response("", status=404)
    base = base_url()
    body = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(f"  <url><loc>{escape(base + h)}</loc></url>\n" for h in urls()) + "</urlset>\n"
    r = Response(body, mimetype="application/xml")
    r.headers["Cache-Control"] = "public, max-age=3600"
    return r


@bp.after_app_request
def robots_header(resp):
    """Private pages also say noindex in a header (this covers pages that are not HTML, and redirects)."""
    try:
        if (not enabled() or noindex_path(request.path) or history_noindex()) and "X-Robots-Tag" not in resp.headers:
            resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    except Exception:
        pass
    return resp
