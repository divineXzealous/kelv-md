import ast
import operator as op
import os
import re
import time
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo, available_timezones

import requests

from core import claude, command, db

# ------------------------------------------------------------------- helpers
_OPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
        ast.Pow: op.pow, ast.Mod: op.mod, ast.FloorDiv: op.floordiv}


def _safe_eval(expr):
    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return -ev(n.operand) if isinstance(n.op, ast.USub) else ev(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(b) > 100:
                raise ValueError("exponent too large")
            return _OPS[type(n.op)](a, b)
        raise ValueError("unsupported")
    return ev(ast.parse(expr, mode="eval").body)


def _get(url, **kw):
    r = requests.get(url, timeout=15, **kw)
    r.raise_for_status()
    return r


# ---------------------------------------------------------------- converter
@command("calc", "converter")
def calc(ctx):
    if not ctx.arg:
        return ctx.usage("<expression>  e.g. 12*(3+4)")
    try:
        ctx.reply(f"🧮 {ctx.arg} = {_safe_eval(ctx.arg.replace('^', '**').replace('x', '*'))}")
    except Exception:
        ctx.reply("I couldn't read that expression.")


@command("qr", "converter")
def qr(ctx):
    if not ctx.arg:
        return ctx.usage("<text or link>")
    ctx.image(f"https://api.qrserver.com/v1/create-qr-code/?size=500x500&data={quote(ctx.arg)}", "QR code")


@command("tiny", "converter")
def tiny(ctx):
    if not ctx.arg.startswith("http"):
        return ctx.usage("<link starting with http>")
    ctx.reply("🔗 " + _get("https://tinyurl.com/api-create.php", params={"url": ctx.arg}).text)


@command("reverse", "converter")
def reverse(ctx):
    ctx.reply(ctx.arg[::-1]) if ctx.arg else ctx.usage("<text>")


def _shift(text, up, low):
    return "".join(
        chr(up + ord(c) - 65) if "A" <= c <= "Z" else chr(low + ord(c) - 97) if "a" <= c <= "z" else c
        for c in text)


@command("fancy", "converter")
def fancy(ctx):
    if not ctx.arg:
        return ctx.usage("<text>")
    ctx.reply("\n".join([
        _shift(ctx.arg, 0x1D400, 0x1D41A),
        _shift(ctx.arg, 0x1D5D4, 0x1D5EE),
        _shift(ctx.arg, 0x1D670, 0x1D68A),
        _shift(ctx.arg, 0x24B6, 0x24D0),
    ]))


# ------------------------------------------------------------------- search
_WX = {0: "Clear ☀️", 1: "Mostly clear 🌤️", 2: "Partly cloudy ⛅", 3: "Overcast ☁️", 45: "Fog 🌫️",
       51: "Drizzle 🌦️", 61: "Rain 🌧️", 63: "Rain 🌧️", 65: "Heavy rain 🌧️", 80: "Showers 🌦️",
       95: "Thunderstorm ⛈️"}


@command("weather", "search")
def weather(ctx):
    if not ctx.arg:
        return ctx.usage("<city>")
    g = _get("https://geocoding-api.open-meteo.com/v1/search", params={"name": ctx.arg, "count": 1}).json()
    if not g.get("results"):
        return ctx.reply("City not found.")
    p = g["results"][0]
    c = _get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": p["latitude"], "longitude": p["longitude"],
        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"}).json()["current"]
    ctx.reply(f"🌍 {p['name']}, {p.get('country', '')}\n{_WX.get(c['weather_code'], 'Unsettled')}\n"
              f"🌡️ {c['temperature_2m']}°C\n💧 {c['relative_humidity_2m']}% humidity\n💨 {c['wind_speed_10m']} km/h")


@command("time", "search")
def time_cmd(ctx):
    name = ctx.arg.strip() or "Africa/Lagos"
    zone = next((z for z in available_timezones() if z.lower() == name.lower()), None)
    if not zone:
        key = name.lower().replace(" ", "_")
        zone = next((z for z in sorted(available_timezones()) if z.lower().endswith("/" + key)), None)
    if not zone:
        return ctx.reply("Zone not found. Try a city like Lagos or London.")
    ctx.reply(f"🕒 {zone}: {datetime.now(ZoneInfo(zone)).strftime('%A, %d %b %Y %I:%M %p')}")


@command("define", "search")
def define(ctx):
    if not ctx.arg:
        return ctx.usage("<word>")
    r = requests.get(f"https://api.dictionaryapi.dev/api/v2/entries/en/{quote(ctx.arg)}", timeout=15)
    if not r.ok:
        return ctx.reply("No definition found.")
    m = r.json()[0]["meanings"][0]
    d = m["definitions"][0]
    out = f"📖 *{ctx.arg}* ({m['partOfSpeech']})\n{d['definition']}"
    if d.get("example"):
        out += f"\n\nExample: {d['example']}"
    ctx.reply(out)


@command("translate", "search")
def translate(ctx):
    if len(ctx.args) < 2:
        return ctx.usage("<language> <text>")
    lang, text = ctx.args[0], ctx.arg.split(None, 1)[1]
    ctx.reply(claude(text, f"Translate the user's text into {lang}. Output only the translation.", max_tokens=500))


@command("github", "search")
def github(ctx):
    if not ctx.arg:
        return ctx.usage("<username>")
    r = requests.get(f"https://api.github.com/users/{quote(ctx.arg)}", timeout=15)
    if not r.ok:
        return ctx.reply("User not found.")
    u = r.json()
    ctx.reply(f"🐙 {u.get('name') or u['login']}\n{u.get('bio') or ''}\n"
              f"Repos: {u['public_repos']}  |  Followers: {u['followers']}\n{u['html_url']}")


@command("npm", "search")
def npm(ctx):
    if not ctx.arg:
        return ctx.usage("<package>")
    r = requests.get(f"https://registry.npmjs.org/{quote(ctx.arg)}/latest", timeout=15)
    if not r.ok:
        return ctx.reply("Package not found.")
    p = r.json()
    ctx.reply(f"📦 {p['name']} v{p['version']}\n{p.get('description', '')}")


@command("movie", "search")
def movie(ctx):
    key = os.environ.get("OMDB_API_KEY")
    if not key:
        return ctx.reply("Movie search isn't set up. The owner needs to add OMDB_API_KEY (free at omdbapi.com).")
    if not ctx.arg:
        return ctx.usage("<title>")
    m = _get("https://www.omdbapi.com/", params={"t": ctx.arg, "apikey": key}).json()
    if m.get("Response") != "True":
        return ctx.reply("Movie not found.")
    cap = f"🎬 *{m['Title']}* ({m['Year']})\n⭐ {m['imdbRating']}  |  {m['Genre']}\n\n{m['Plot']}"
    ctx.image(m["Poster"], cap) if m.get("Poster", "N/A") != "N/A" else ctx.reply(cap)


@command("ss", "search")
def screenshot(ctx):
    if not ctx.arg.startswith("http"):
        return ctx.usage("<link starting with http>")
    ctx.image(f"https://image.thum.io/get/width/1280/{ctx.arg}", ctx.arg)


# ------------------------------------------------------------------ utility
_CRYPTO = {"btc": "bitcoin", "eth": "ethereum", "usdt": "tether", "bnb": "binancecoin",
           "sol": "solana", "xrp": "ripple", "doge": "dogecoin", "ada": "cardano"}


@command("crypto", "utility")
def crypto(ctx):
    sym = (ctx.arg or "btc").lower()
    cid = _CRYPTO.get(sym, sym)
    d = _get("https://api.coingecko.com/api/v3/simple/price", params={
        "ids": cid, "vs_currencies": "usd,ngn", "include_24hr_change": "true"}).json()
    if cid not in d:
        return ctx.reply("Coin not found. Try btc, eth, sol, doge...")
    c = d[cid]
    ctx.reply(f"💹 {cid.title()}\n${c['usd']:,}\n₦{c['ngn']:,}\n24h: {c.get('usd_24h_change', 0):.2f}%")


@command("rate", "utility", aliases=("convert",))
def rate(ctx):
    a = ctx.args
    amount = 1.0
    if a and re.fullmatch(r"[\d.]+", a[0]):
        amount = float(a[0])
        a = a[1:]
    if len(a) < 2:
        return ctx.usage("[amount] <from> <to>  e.g. 100 usd ngn")
    src, dst = a[0].upper(), a[1].upper()
    d = _get(f"https://open.er-api.com/v6/latest/{src}").json()
    if d.get("result") != "success" or dst not in d["rates"]:
        return ctx.reply("Unknown currency code.")
    ctx.reply(f"💱 {amount:g} {src} = {amount * d['rates'][dst]:,.2f} {dst}")


@command("prayer", "utility")
def prayer(ctx):
    ctx.reply(claude(ctx.arg or "a short, uplifting prayer for the day",
                     "Write a short, sincere, inclusive prayer (under 100 words) on the given theme.", max_tokens=250))


@command("memegen", "utility")
def memegen(ctx):
    if "|" not in ctx.arg:
        return ctx.usage("<top text> | <bottom text>")
    top, bottom = [quote(t.strip().replace(" ", "_") or "_") for t in ctx.arg.split("|", 1)]
    ctx.image(f"https://api.memegen.link/images/drake/{top}/{bottom}.png")


def _parse_duration(s):
    m = re.fullmatch(r"(\d+)([smhd])", s.lower())
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)] if m else None


@command("remind", "utility")
def remind(ctx):
    secs = _parse_duration(ctx.args[0]) if ctx.args else None
    if not secs or len(ctx.args) < 2:
        return ctx.usage("<10m|2h|1d> <what to remember>")
    text = ctx.arg.split(None, 1)[1]
    db("INSERT INTO reminders(user,due,text) VALUES(?,?,?)", (ctx.sender, time.time() + secs, text))
    ctx.reply(f"⏰ Got it, I'll remind you in {ctx.args[0]}.")


@command("reminders", "utility")
def reminders(ctx):
    rows = db("SELECT id,due,text FROM reminders WHERE user=? ORDER BY due", (ctx.sender,))
    if not rows:
        return ctx.reply("No reminders set.")
    ctx.reply("\n".join(f"#{r['id']} in {int((r['due'] - time.time()) / 60)}m: {r['text']}" for r in rows))


@command("delremind", "utility")
def delremind(ctx):
    if not ctx.arg.isdigit():
        return ctx.usage("<id>")
    db("DELETE FROM reminders WHERE id=? AND user=?", (int(ctx.arg), ctx.sender))
    ctx.reply("🗑️ Removed.")


@command("quote", "tools")
def quote_cmd(ctx):
    q = _get("https://zenquotes.io/api/random").json()[0]
    ctx.reply(f"💬 {q['q']}\n— {q['a']}")


# ----------------------------------------------------------------- religion
@command("bible", "religion")
def bible(ctx):
    if not ctx.arg:
        return ctx.usage("<reference>  e.g. john 3:16")
    r = requests.get(f"https://bible-api.com/{quote(ctx.arg)}", timeout=15)
    if not r.ok:
        return ctx.reply("Verse not found.")
    j = r.json()
    ctx.reply(f"📖 {j['reference']}\n\n{j['text'].strip()}")


@command("quran", "religion")
def quran(ctx):
    if not re.fullmatch(r"\d+:\d+", ctx.arg or ""):
        return ctx.usage("<surah:ayah>  e.g. 2:255")
    r = requests.get(f"https://api.alquran.cloud/v1/ayah/{ctx.arg}/en.asad", timeout=15)
    if not r.ok:
        return ctx.reply("Verse not found.")
    d = r.json()["data"]
    ctx.reply(f"📗 {d['surah']['englishName']} {ctx.arg}\n\n{d['text']}")
