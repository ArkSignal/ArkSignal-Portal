"""Being found on Google: robots.txt, sitemap.xml, the description, canonical address and social-card tags on public pages, noindex on private ones (a meta tag and a header), the search-engine switch, and the Search Console and Bing
verification codes (home page only, escaped). Then the crawler limits on Flight History: robots.txt rules for AI crawlers and history searches, noindex and nofollow, the refusal and the per-minute limit. Needs the test box."""
import re, subprocess, requests, time
import xml.etree.ElementTree as ET
exec(open("roles_test.py", encoding="utf-8").read().split("ok_all=True")[0])
ok_all = True
def check(name, cond, extra=""):
    global ok_all
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra); ok_all &= bool(cond)
def psql(sql):
    return subprocess.run(["ssh", "-q", "nastemp", f"echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker exec adsb-portal-db psql -U portal -d portal -tA -c \"{sql}\""], capture_output=True, text=True).stdout.strip()
def setting(k, v):
    psql(f"INSERT INTO settings (key, value) VALUES ('{k}','{v}') ON CONFLICT (key) DO UPDATE SET value = '{v}'")
psql("DELETE FROM settings WHERE key LIKE 'seo_%' OR key = 'main_address'")
anon = requests.Session()
rb = anon.get(B + "/robots.txt")
check("robots.txt is served as plain text, keeps the private areas out and names the sitemap", rb.status_code == 200 and rb.headers["Content-Type"].startswith("text/plain") and all(x in rb.text for x in ("User-agent: *", "Disallow: /admin/", "Disallow: /my/", "Disallow: /chat/", "Disallow: /api/")) and re.search(r"Sitemap: https?://[^/]+/sitemap.xml", rb.text) and "Disallow: /" not in rb.text.split("User-agent: GPTBot")[0].splitlines(), rb.text)
sm = anon.get(B + "/sitemap.xml")
root = ET.fromstring(sm.content)
locs = [e.text for e in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
paths = [re.sub(r"^https?://[^/]+", "", l) for l in locs]
check("the sitemap is valid XML listing the public pages: home, the menu's pages, About, Release Notes and Roadmap", sm.status_code == 200 and "xml" in sm.headers["Content-Type"] and {"/", "/about", "/roadmap", "/release-notes", "/aircraft"} <= set(paths) and len(paths) == len(set(paths)), paths[:8])
check("and none of the private areas", not any(p.startswith(("/admin", "/my", "/chat", "/login", "/members", "/api")) for p in paths), [p for p in paths if p.startswith(("/admin", "/my", "/chat"))])
home = anon.get(B + "/").text
check("the home page has a description, a canonical address and the social-card tags", all(x in home for x in ('<meta name="description" content="', '<link rel="canonical" href="', 'property="og:title"', 'property="og:description"', 'property="og:url"', 'name="twitter:card"')) and 'name="robots"' not in home.split("</head>")[0])
check("a public page carries no noindex header", "X-Robots-Tag" not in anon.get(B + "/about").headers)
lg = anon.get(B + "/my/login")
check("private pages say noindex in the page and in a header", 'name="robots" content="noindex, nofollow"' in lg.text and lg.headers.get("X-Robots-Tag") == "noindex, nofollow" and anon.get(B + "/admin/", allow_redirects=False).headers.get("X-Robots-Tag") == "noindex, nofollow")
about = anon.get(B + "/about").text
check("each page's own address is its canonical one", 'rel="canonical" href="' in about and about.split('rel="canonical" href="')[1].split('"')[0].endswith("/about"))
setting("seo_google_verification", "abcDEF123_-xyz<script>alert(1)</script>")
setting("seo_bing_verification", "BING1234567890ABCD")
h2 = anon.get(B + "/").text
check("the Search Console and Bing codes are put on the home page, escaped, and nowhere else", 'name="google-site-verification" content="abcDEF123_-xyz&lt;script&gt;' in h2 and 'name="msvalidate.01" content="BING1234567890ABCD"' in h2 and "<script>alert(1)" not in h2 and "google-site-verification" not in anon.get(B + "/about").text)
setting("seo_description", "A custom description for search results.")
check("the description is a setting", 'content="A custom description for search results."' in anon.get(B + "/").text)
adm = sess("marty", PW)
st = adm.get(B + "/admin/settings").text
check("the settings are in Settings > Public Pages", all(x in st for x in ("Search Engines", "Search Result Description", "Google Search Console Code", "Bing Webmaster Tools Code")))
setting("seo_enabled", "0")
rb0 = anon.get(B + "/robots.txt").text
check("switched off: every crawler is told to stay away, the sitemap is gone and pages say noindex", "Disallow: /\n" in rb0 and anon.get(B + "/sitemap.xml").status_code == 404 and 'name="robots" content="noindex, nofollow"' in anon.get(B + "/").text and anon.get(B + "/about").headers.get("X-Robots-Tag") == "noindex, nofollow")
psql("DELETE FROM settings WHERE key LIKE 'seo_%' OR key LIKE 'crawler_%'")

# ---- crawler load on Flight History
def group(text, agent):
    return next((g for g in text.split("\n\n") if f"User-agent: {agent}\n" in g + "\n"), "")
setting("crawler_history_per_minute", "0")
rb = anon.get(B + "/robots.txt").text
check("robots.txt turns the AI training crawlers away from the whole site and leaves search engines and fetches a person asked for alone", group(rb, "GPTBot").endswith("Disallow: /") and "User-agent: Amazonbot" in group(rb, "GPTBot") and not any(n in rb for n in ("Googlebot", "bingbot", "ChatGPT-User", "Claude-User", "OAI-SearchBot")), rb)
check("and keeps every other crawler off history searches and downloads, not the plain page", all(x in group(rb, "*") for x in ("Disallow: /history/?", "Disallow: /history/export")) and "Disallow: /history/\n" not in rb, rb)
plain, found = anon.get(B + "/history/"), anon.get(B + "/history/?q=zzq&duration=24")
check("the plain history page is listed; a search says noindex in the page and in a header", "X-Robots-Tag" not in plain.headers and 'name="robots"' not in plain.text.split("</head>")[0] and found.headers.get("X-Robots-Tag") == "noindex, nofollow" and 'name="robots" content="noindex, nofollow"' in found.text)
check("sort headings are marked nofollow", plain.text.count('<a rel="nofollow" href="?') >= 7, plain.text.count('<a rel="nofollow" href="?'))
bot = {"User-Agent": "Mozilla/5.0 (compatible; GPTBot/1.2; +https://openai.com/gptbot)"}
r = anon.get(B + "/history/?q=zzq", headers=bot)
check("a listed crawler that searches anyway is refused with a short answer; the plain page still opens", r.status_code == 403 and len(r.content) < 300 and anon.get(B + "/history/", headers=bot).status_code == 200 and anon.get(B + "/history/export.csv", headers=bot, allow_redirects=False).status_code == 403, r.status_code)
setting("crawler_refuse_listed", "0")
check("the refusal is a setting", anon.get(B + "/history/?q=zzq", headers=bot).status_code == 200)
setting("crawler_history_per_minute", "5")
who = {"X-Real-IP": "203.0.113.77"}
time.sleep(61 - time.time() % 60)
codes = [anon.get(B + "/history/?q=zzq", headers=who).status_code for _ in range(14)]   # two web workers each count: at least 4 of 14 must be turned back
last = anon.get(B + "/history/?q=zzq", headers=who)
check("an address that is not signed in is asked to wait after its searches for the minute", codes[:5] == [200] * 5 and codes.count(429) >= 4 and (last.status_code != 429 or int(last.headers["Retry-After"]) <= 60), codes)
check("the plain page, another address and a signed-in person are not held back", anon.get(B + "/history/", headers=who).status_code == 200 and anon.get(B + "/history/?q=zzq", headers={"X-Real-IP": "203.0.113.78"}).status_code == 200 and all(adm.get(B + "/history/?q=zzq", headers=who).status_code == 200 for _ in range(14)))
setting("crawler_block_ai", "0"); setting("crawler_history_block", "0")
rb = anon.get(B + "/robots.txt").text
check("both robots.txt rules can be switched off", "GPTBot" not in rb and "/history/" not in rb and "X-Robots-Tag" not in anon.get(B + "/history/?q=zzq").headers, rb)
setting("crawler_block_ai", "1"); setting("crawler_ai_agents", "MyBot, bad<name>, Other Bot")
rb = anon.get(B + "/robots.txt").text
check("the crawler names are a setting, and nothing but a name gets into robots.txt", "User-agent: MyBot\nUser-agent: Other Bot\nDisallow: /" in rb and "<" not in rb and "GPTBot" not in rb, rb)
st = adm.get(B + "/admin/settings").text
check("the crawler settings are in Settings > Public Pages", all(x in st for x in ("AI Training Crawlers", "AI Training Crawler Names", "Keep Crawlers Off History Searches", "Refuse Listed Crawlers on History Searches", "History Searches per Minute")))
psql("DELETE FROM settings WHERE key LIKE 'crawler_%'")
print("ALL PASS" if ok_all else "SOME FAILED")
