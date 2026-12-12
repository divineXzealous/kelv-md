import time
from datetime import datetime

import core

from core import (BOT_NAME, CAT_ORDER, CATEGORY, COMMANDS, OWNER_NAME, OWNER_NUMBER,
                  START, VERSION, WAT, command, db, get_setting, sc)


def _mem():
    try:
        rss = int([l for l in open("/proc/self/status") if l.startswith("VmRSS")][0].split()[1]) // 1024
        tot = int([l for l in open("/proc/meminfo") if l.startswith("MemTotal")][0].split()[1]) // 1024
        return f"{rss}MB/{tot}MB"
    except Exception:
        return "n/a"


def _title():
    t = get_setting("menu_title", BOT_NAME)
    return t[0] + sc(t[1:])


def _row(label, value):
    return f"┃𓂃 │▸ {sc(label)}{' ' * (9 - len(label))}: {value}"


def header(ctx):
    now = datetime.now(WAT)
    up = int(time.time() - START)
    d, r = divmod(up, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    rows = [
        _row("user", f"@{ctx.name}"),
        _row("owner", OWNER_NAME),
        _row("prefix", f"[{ctx.prefix}]"),
        _row("mode", sc(get_setting("mode", "public"))),
        _row("chat", sc("private")),
        _row("date", now.strftime("%d/%m/%y")),
        _row("day", sc(now.strftime("%A"))),
        _row("time", now.strftime("%I:%M:%S %p") + " WAT"),
        _row("mem", _mem()),
        _row("uptime", f"{d}ᴅ {h}ʜ {m}ᴍ {s}s"),
        _row("plugins", len(COMMANDS)),
        _row("version", VERSION),
    ]
    return f"╭━━〔 {_title()} 〕━━┈⸎\n" + "\n".join(rows) + "\n╰━━━━━━━━━━┈⸎"


def section(cat, prefix):
    lines = [f"╭━━〔 {sc(cat)} 〕━━┈⸎"]
    lines += [f"┃𓂃 │▸ {prefix}{sc(n)}" for n in CATEGORY[cat]]
    lines.append("╰━━━━━━━━━━┈⸎")
    return "\n".join(lines)


def _ordered():
    known = [c for c in CAT_ORDER if c in CATEGORY]
    return known + [c for c in CATEGORY if c not in CAT_ORDER]


@command("menu", "general")
def menu(ctx):
    cat = ctx.arg.lower().strip()
    if cat:
        if cat not in CATEGORY:
            return ctx.reply("Unknown category. Available: " + ", ".join(_ordered()))
        body = section(cat, ctx.prefix)
    else:
        body = "\n\n".join(section(c, ctx.prefix) for c in _ordered())
    foot = get_setting("menu_footer")
    footer = f"_{sc(f'type {ctx.prefix}menu category for one section')}_\n\n> {sc(foot) if foot else _title()}"
    mid, url = get_setting("menu_image_id"), get_setting("menu_image")
    if mid:
        core._post({"to": ctx.sender, "type": "image", "image": {"id": mid}})
    elif url:
        ctx.image(url)
    ctx.reply(f"{header(ctx)}\n\n{body}\n\n{footer}")


@command("list", "general")
def list_cmd(ctx):
    lines = [f"• {c} ({len(CATEGORY[c])})" for c in _ordered()]
    ctx.reply("Categories:\n" + "\n".join(lines) + f"\n\nUse {ctx.prefix}menu <category>")


@command("alive", "general")
def alive(ctx):
    ctx.reply(f"✅ {BOT_NAME} is online and ready. Type {ctx.prefix}menu to start.")


@command("ping", "general")
def ping(ctx):
    ctx.reply(f"🏓 Pong! {int((time.time() - ctx.t0) * 1000)}ms")


@command("botstatus", "general")
def botstatus(ctx):
    users = db("SELECT COUNT(*) AS n FROM users")[0]["n"]
    ctx.reply(
        f"🤖 {BOT_NAME} v{VERSION}\n"
        f"Mode: {get_setting('mode', 'public')}\n"
        f"Chatbot: {get_setting('chatbot', 'on')}\n"
        f"Commands: {len(COMMANDS)}\nUsers: {users}"
    )
