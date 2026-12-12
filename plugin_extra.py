"""Extra search, tools and anime commands."""
import io
import ipaddress
import json
import os
import platform
import re
import secrets
import socket
import string
import xml.etree.ElementTree as ET
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlparse

import requests

from core import WAT, claude, command
from plugin_tools import movie

UA = {"User-Agent": "Mozilla/5.0 (compatible; KelvinMD/3.0)"}


def _get(url, **kw):
    r = requests.get(url, timeout=15, **kw)
    r.raise_for_status()
    return r


# ---------------------------------------------------------------------- anime
@command("foxgirl", "anime")
def foxgirl(ctx):
    r = _get("https://nekos.best/api/v2/kitsune").json()["results"][0]
    ctx.image(r["url"], r.get("artist_name", ""))


@command("animeschedule", "anime")
def animeschedule(ctx):
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    day = ctx.args[0].lower() if ctx.args and ctx.args[0].lower() in days else days[datetime.now(WAT).weekday()]
    data = _get("https://api.jikan.moe/v4/schedules", params={"filter": day, "limit": 12}).json().get("data", [])
    if not data:
        return ctx.reply("No schedule found.")
    ctx.reply(f"📺 Anime airing on {day.title()}\n\n" + "\n".join(
        f"• {a['title']}" + (f" ({a['broadcast']['time']} JST)" if a.get("broadcast", {}).get("time") else "")
        for a in data))


@command("quoteanime", "anime")
def quoteanime(ctx):
    try:
        q = _get("https://api.animechan.io/v1/quotes/random").json()["data"]
        ctx.reply(f"🎌 \"{q['content']}\"\n— {q['character']['name']} ({q['anime']['name']})")
    except (requests.RequestException, KeyError, ValueError):
        ctx.reply("The quote service is unavailable right now. Try again later.")


# ----------------------------------------------------------------------- news
def _rss(query=None, edition="NG"):
    base = "https://news.google.com/rss"
    url = (f"{base}/search?q={quote(query)}&hl=en-{edition}&gl={edition}&ceid={edition}:en" if query
           else f"{base}?hl=en-{edition}&gl={edition}&ceid={edition}:en")
    items = ET.fromstring(_get(url, headers=UA).content).findall(".//item")[:8]
    return [(i.findtext("title", ""), i.findtext("link", "")) for i in items]


def _news(ctx, title, query=None, edition="NG"):
    try:
        items = _rss(query, edition)
    except (requests.RequestException, ET.ParseError):
        return ctx.reply("The news service is unavailable right now.")
    if not items:
        return ctx.reply("No stories found.")
    ctx.reply(f"{title}\n\n" + "\n\n".join(f"• {t}\n{l}" for t, l in items))


@command("news", "search")
def news(ctx):
    _news(ctx, f"📰 News{': ' + ctx.arg if ctx.arg else ''}", ctx.arg or None, "US")


@command("naijanews", "search")
def naijanews(ctx):
    _news(ctx, "🇳🇬 Nigeria headlines", ctx.arg or None, "NG")


@command("football", "search")
def football(ctx):
    _news(ctx, "⚽ Football news", f"football {ctx.arg}".strip(), "NG")


@command("wwenews", "tools")
def wwenews(ctx):
    _news(ctx, "🤼 WWE news", "WWE wrestling", "US")


# ---------------------------------------------------------------- search/links
def _yt_search(q, n=5):
    html = requests.get("https://www.youtube.com/results", params={"search_query": q}, timeout=15,
                        headers={**UA, "Accept-Language": "en", "Cookie": "CONSENT=YES+1"}).text
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    out = []

    def walk(o):
        if isinstance(o, dict):
            if "videoRenderer" in o:
                v = o["videoRenderer"]
                try:
                    out.append((v["videoId"], v["title"]["runs"][0]["text"],
                                v.get("ownerText", {}).get("runs", [{}])[0].get("text", ""),
                                v.get("lengthText", {}).get("simpleText", "live")))
                except (KeyError, IndexError):
                    pass
            for x in o.values():
                walk(x)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    if m:
        walk(json.loads(m.group(1)))
    return out[:n]


def _yt(ctx, limit):
    if not ctx.arg:
        return ctx.usage("<search words>")
    try:
        res = _yt_search(ctx.arg, limit)
    except (requests.RequestException, ValueError):
        res = []
    if not res:
        return ctx.reply("I couldn't search YouTube right now.")
    ctx.reply("▶️ YouTube\n\n" + "\n\n".join(f"{t}\n{ch} · {ln}\nhttps://youtu.be/{vid}" for vid, t, ch, ln in res))


@command("ytsearch", "search")
def ytsearch(ctx):
    _yt(ctx, 5)


@command("play", "download")
def play(ctx):
    _yt(ctx, 1)


@command("video", "download")
def video(ctx):
    _yt(ctx, 1)


@command("lyrics", "search")
def lyrics(ctx):
    if not ctx.arg:
        return ctx.usage("<song title and artist>")
    ctx.reply(f"🎤 I can't share song lyrics here, but you can read them on Genius:\n"
              f"https://genius.com/search?q={quote(ctx.arg)}")


@command("apk", "search")
def apk(ctx):
    if not ctx.arg:
        return ctx.usage("<app name>")
    ctx.reply(f"📲 Get it safely from Google Play:\nhttps://play.google.com/store/search?q={quote(ctx.arg)}&c=apps")


@command("apple", "search")
def apple(ctx):
    if not ctx.arg:
        return ctx.usage("<song, artist or app>")
    res = _get("https://itunes.apple.com/search", params={"term": ctx.arg, "limit": 5}).json().get("results", [])
    if not res:
        return ctx.reply("Nothing found on Apple.")
    ctx.reply("🍎 Apple results\n\n" + "\n\n".join(
        f"{r.get('trackName') or r.get('collectionName')} — {r.get('artistName', '')}\n"
        f"{r.get('kind', r.get('wrapperType', ''))}\n{r.get('trackViewUrl') or r.get('collectionViewUrl', '')}"
        for r in res))


@command("imdb", "tools")
def imdb(ctx):
    movie(ctx)


@command("wallpaper", "tools")
def wallpaper(ctx):
    if not ctx.arg:
        return ctx.usage("<theme>  e.g. mountains at sunset")
    ctx.reply("🖼️ Creating your wallpaper...")
    ctx.image("https://image.pollinations.ai/prompt/" + quote(f"{ctx.arg}, ultra detailed wallpaper, 4k")
              + "?width=1280&height=720&nologo=true", ctx.arg[:200])


@command("short", "tools")
def short(ctx):
    if not ctx.arg.startswith("http"):
        return ctx.usage("<link starting with http>")
    ctx.reply("🔗 " + _get("https://tinyurl.com/api-create.php", params={"url": ctx.arg}).text)


@command("genpass", "tools")
def genpass(ctx):
    n = int(ctx.args[0]) if ctx.args and ctx.args[0].isdigit() else 16
    n = max(8, min(n, 64))
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*-_=+?"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(n))
        if any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw) \
                and any(c in "!@#$%^&*-_=+?" for c in pw):
            break
    ctx.reply(f"🔐 {pw}\n\nGenerated on the spot and not stored. Save it in a password manager.")


@command("device", "tools")
def device(ctx):
    mem = "n/a"
    try:
        tot = int([l for l in open("/proc/meminfo") if l.startswith("MemTotal")][0].split()[1]) // 1024
        mem = f"{tot} MB"
    except Exception:
        pass
    ctx.reply(f"🖥️ Bot server\nOS: {platform.system()} {platform.release()}\nPython: {platform.python_version()}\n"
              f"CPU cores: {os.cpu_count()}\nRAM: {mem}")


@command("gitclone", "download")
def gitclone(ctx):
    m = re.fullmatch(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?", ctx.arg.strip())
    if not m:
        return ctx.usage("https://github.com/user/repo")
    r = requests.get(f"https://codeload.github.com/{m.group(1)}/{m.group(2)}/zip/HEAD", timeout=60, stream=True)
    if not r.ok:
        return ctx.reply("Repository not found (it must be public).")
    data = b""
    for chunk in r.iter_content(1 << 20):
        data += chunk
        if len(data) > 60_000_000:
            return ctx.reply("That repository is too large to send (limit about 60 MB).")
    ctx.file("document", data, "application/zip", f"{m.group(2)}.zip", f"📦 {m.group(1)}/{m.group(2)}")


# ---------------------------------------------------------------- web browsing
def _is_public_host(host):
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return True


def safe_fetch(url, max_bytes=1_500_000):
    """Fetch a public web page. Refuses private/internal addresses, including after redirects."""
    for _ in range(4):
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname or not _is_public_host(u.hostname):
            raise ValueError("blocked")
        r = requests.get(url, timeout=15, allow_redirects=False, stream=True, headers=UA)
        if r.is_redirect and r.headers.get("location"):
            url = urljoin(url, r.headers["location"])
            continue
        data = b""
        for chunk in r.iter_content(65536):
            data += chunk
            if len(data) > max_bytes:
                break
        return r, data
    raise ValueError("too many redirects")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer"}

    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())


@command("browse", "tools")
def browse(ctx):
    url = ctx.args[0] if ctx.args else ""
    if not url.startswith("http"):
        return ctx.usage("<link>  (I'll read the page and summarise it)")
    try:
        r, data = safe_fetch(url)
    except ValueError:
        return ctx.reply("I can only open public web pages.")
    except requests.RequestException:
        return ctx.reply("I couldn't reach that page.")
    p = _Text()
    p.feed(data.decode(r.encoding or "utf-8", errors="ignore"))
    text = " ".join(p.parts)[:14000]
    if len(text) < 80:
        return ctx.reply("That page has no readable text.")
    ctx.reply("🌐 " + claude(f"Summarise this web page in 5 short bullet points.\n\n{text}",
                             "You summarise web pages for WhatsApp. Be brief and factual.", max_tokens=500))
