"""Owner tools, settings toggles, personal features (filters, schedules, pins, birthdays...)."""
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

import requests

import core
from core import (BOT_NAME, COIN, GRAPH, HISTORY, MODEL, OWNER_NAME, OWNER_NUMBER, REPO_URL, START, VERSION, WAT,
                  add_coins, add_xp, command, db, download_media, fmt_time, get_meta, get_setting, get_user, is_owner,
                  level_of, log, norm_number, on_tick, send_text, set_meta, set_setting, today, update_user,
                  user_exists, _auth, _db, _lock)

SAVE_DIR = os.environ.get("SAVE_DIR", "saved")


def _target(ctx, idx=0):
    t = norm_number(ctx.args[idx]) if len(ctx.args) > idx else ""
    if not t:
        ctx.usage("<phone number>")
        return None
    return t


# ============================================================== settings toggles
TOGGLES = {
    "autoread": "Mark incoming messages as read",
    "autotyping": "Show a typing indicator while the bot works",
    "autoreact": "React to every incoming message with an emoji",
    "antispam": "Ignore users who flood the bot (6+ messages in 8 seconds)",
    "antilink": "Reject messages that contain links (owner exempt)",
    "antimedia": "Reject media messages (owner exempt)",
    "antibadword": "Warn on messages with offensive words (owner exempt)",
    "pmblocker": "Ignore people who haven't registered (owner exempt)",
    "autoblock": "Block users that trigger antispam (needs antispam on)",
}


GROUP_TOGGLES = ("antilink", "antibadword", "antimedia", "antispam")


def _toggle(name, desc):
    grp = name in GROUP_TOGGLES

    @command(name, "settings", owner=not grp)
    def _h(ctx):
        v = ctx.arg.lower()
        if ctx.is_group and grp:   # inside a group this is a per-group switch for admins
            if not ctx.is_admin:
                return ctx.reply("🔒 Only group admins can use that.")
            vals = ("on", "off", "kick") if name == "antilink" else ("on", "off")
            if v in vals:
                core.gset(ctx.chat, name, v)
                return ctx.reply(f"✅ {name}: {v} (this group)" + ("" if ctx.bot_admin else "\n⚠️ I need to be a group admin to act on it."))
            return ctx.reply(f"{name} is {core.gget(ctx.chat, name, 'off')} in this group\n{desc}\n{ctx.prefix}{name} {'|'.join(vals)}")
        if grp and not is_owner(ctx.sender):
            return ctx.reply("🔒 That command is for the owner only.")
        if v in ("on", "off"):
            set_setting(name, v)
            return ctx.reply(f"✅ {name}: {v}")
        ctx.reply(f"{name} is {get_setting(name, 'off')}\n{desc}\n{ctx.prefix}{name} on|off")
    return _h


for _n, _d in TOGGLES.items():
    _toggle(_n, _d)


@command("settings", "settings", owner=True)
def settings_overview(ctx):
    lines = [f"{'🟢' if get_setting(k, 'off') == 'on' else '⚪'} {k}" for k in TOGGLES]
    ctx.reply("⚙️ Toggles\n\n" + "\n".join(lines) + f"\n\nUse {ctx.prefix}<name> on|off")


# ====================================================================== chats
@command("archive", "chats")
def archive(ctx):
    h = list(HISTORY.get(ctx.sender, []))
    if not h:
        return ctx.reply("There's no chat memory to archive.")
    set_meta(ctx.sender, archived=h)
    HISTORY.pop(ctx.sender, None)
    ctx.reply(f"🗄️ Archived {len(h)} messages and started fresh. {ctx.prefix}unarchive brings them back.")


@command("unarchive", "chats")
def unarchive(ctx):
    h = get_meta(ctx.sender).get("archived")
    if not h:
        return ctx.reply("Nothing archived.")
    HISTORY[ctx.sender].clear()
    HISTORY[ctx.sender].extend(h)
    set_meta(ctx.sender, archived=None)
    ctx.reply(f"📂 Restored {len(h)} messages. We can continue where we left off.")


@command("pin", "chats")
def pin(ctx):
    pins = get_meta(ctx.sender).get("pins", [])
    if not ctx.arg:
        return ctx.reply("📌 Your pins\n\n" + "\n".join(f"{i + 1}. {p}" for i, p in enumerate(pins))
                         if pins else f"No pins. Save one with {ctx.prefix}pin <text>")
    if len(pins) >= 10:
        return ctx.reply("You can pin 10 notes. Remove one with unpin <number>.")
    set_meta(ctx.sender, pins=pins + [ctx.arg[:300]])
    ctx.reply("📌 Pinned.")


@command("unpin", "chats")
def unpin(ctx):
    pins = get_meta(ctx.sender).get("pins", [])
    if not ctx.arg.isdigit() or not 1 <= int(ctx.arg) <= len(pins):
        return ctx.usage("<number>  (see the list with pin)")
    removed = pins.pop(int(ctx.arg) - 1)
    set_meta(ctx.sender, pins=pins)
    ctx.reply(f"🗑️ Unpinned: {removed[:60]}")


@command("mutechat", "chats")
def mutechat(ctx):
    set_meta(ctx.sender, muted=True)
    ctx.reply(f"🔕 I'll stop chatting unless you use a command. {ctx.prefix}unmutechat turns it back on.")


@command("unmutechat", "chats")
def unmutechat(ctx):
    set_meta(ctx.sender, muted=None)
    ctx.reply("🔔 Chatting is back on.")


# ====================================================================== privacy
@command("getbio", "privacy")
def getbio(ctx):
    t = norm_number(ctx.arg) or ctx.sender
    if not user_exists(t):
        return ctx.reply("I don't know that person.")
    u = get_user(t)
    ctx.reply(f"👤 {u['name']}\n{get_meta(t).get('bio', 'No bio yet.')}")


@command("updatebio", "privacy")
def updatebio(ctx):
    if not ctx.arg:
        return ctx.usage("<text up to 100 characters>")
    set_meta(ctx.sender, bio=ctx.arg[:100])
    ctx.reply("✅ Bio updated.")


@command("setmyname", "privacy")
def setmyname(ctx):
    if not ctx.arg or len(ctx.arg) > 25:
        return ctx.usage("<name up to 25 characters>")
    update_user(ctx.sender, name=ctx.arg)
    set_meta(ctx.sender, custom_name=True)
    ctx.reply(f"✅ I'll call you {ctx.arg}.")


@command("blocklist", "privacy", owner=True)
def blocklist(ctx):
    r = requests.get(f"{GRAPH}/{core.PHONE_NUMBER_ID}/block_users", headers=_auth(), timeout=15)
    if not r.ok:
        return ctx.reply("I couldn't read the block list from WhatsApp.")
    users = [x.get("wa_id") or x.get("input") for x in r.json().get("data", [])]
    ctx.reply("🚫 WhatsApp block list:\n" + "\n".join(users) if users else "Your WhatsApp block list is empty.")


# ======================================================================== owner
def _block_api(num, block=True):
    r = requests.request("POST" if block else "DELETE", f"{GRAPH}/{core.PHONE_NUMBER_ID}/block_users", headers=_auth(),
                         json={"messaging_product": "whatsapp", "block_users": [{"user": num}]}, timeout=15)
    return r.ok


@command("block", "owner", owner=True)
def block(ctx):
    t = _target(ctx)
    if t:
        get_user(t)
        update_user(t, banned=1)
        ctx.reply(f"🚫 Blocked {t}" + ("" if _block_api(t) else " (banned in the bot; WhatsApp-level block failed)"))


@command("unblock", "owner", owner=True)
def unblock(ctx):
    t = _target(ctx)
    if t:
        if user_exists(t):
            update_user(t, banned=0)
        ctx.reply(f"✅ Unblocked {t}" + ("" if _block_api(t, False) else " (WhatsApp-level unblock failed)"))


@command("afk", "owner", owner=True)
def afk(ctx):
    set_setting("afk", f"{ctx.arg or 'Away'}|{int(time.time())}")
    ctx.reply("😴 AFK mode on. People who use the owner command will see it.")


@command("unafk", "owner", owner=True)
def unafk(ctx):
    db("DELETE FROM settings WHERE k='afk'")
    ctx.reply("👋 Welcome back! AFK mode off.")


@command("jid", "owner")
def jid(ctx):
    t = norm_number(ctx.arg) or ctx.sender
    ctx.reply(f"🆔 {t}@s.whatsapp.net")


@command("save", "owner", owner=True)
def save(ctx):
    got = ctx.get_media(None, f"Reply to a file with {ctx.prefix}save")
    if not got:
        return
    data, mime, row = got
    os.makedirs(SAVE_DIR, exist_ok=True)
    ext = (mime.split("/")[-1].split(";")[0] or "bin")
    path = os.path.join(SAVE_DIR, f"{int(time.time())}.{ext}")
    with open(path, "wb") as f:
        f.write(data)
    ctx.reply(f"💾 Saved on the server as {path} ({len(data) // 1024} KB)")


@command("setstickercmd", "owner", owner=True)
def setstickercmd(ctx):
    m = ctx.media
    if not ctx.arg or not m or m["kind"] != "sticker":
        return ctx.usage("<command>  (reply to a sticker)")
    cmd = ctx.arg.lower().lstrip(ctx.prefix)
    if cmd.split()[0] not in core.COMMANDS:
        return ctx.reply("That command doesn't exist.")
    db("INSERT OR REPLACE INTO sticker_cmds(sha,cmd) VALUES(?,?)", (m["sha"], cmd))
    ctx.reply(f"✅ Sending that sticker now runs {ctx.prefix}{cmd}")


@command("delstickercmd", "owner", owner=True)
def delstickercmd(ctx):
    m = ctx.media
    if not m or m["kind"] != "sticker":
        return ctx.reply("Reply to the sticker you want to unbind.")
    db("DELETE FROM sticker_cmds WHERE sha=?", (m["sha"],))
    ctx.reply("🗑️ Sticker command removed.")


@command("stickerbook", "owner", owner=True)
def stickerbook(ctx):
    rows = db("SELECT cmd FROM sticker_cmds")
    ctx.reply("📒 Sticker commands bound: " + (", ".join(r["cmd"] for r in rows) if rows else "none"))


@command("clean", "owner", owner=True)
def clean(ctx):
    now = time.time()
    m = db("SELECT COUNT(*) AS n FROM media WHERE ts<?", (now - 86400,))[0]["n"]
    db("DELETE FROM media WHERE ts<?", (now - 86400,))
    db("DELETE FROM ledger WHERE ts<?", (now - 90 * 86400,))
    db("DELETE FROM usage WHERE day<>'all' AND day<?", (datetime.fromtimestamp(now - 30 * 86400, WAT).strftime("%Y-%m-%d"),))
    core.TEXTS.clear()
    with _lock:
        _db.execute("VACUUM")
    ctx.reply(f"🧹 Cleaned: {m} old media records, ledger older than 90 days, old usage stats.")


@command("selftest", "owner", owner=True)
def selftest(ctx):
    import shutil
    checks = []

    def chk(name, ok, extra=""):
        checks.append(f"{'✅' if ok else '❌'} {name}{' — ' + extra if extra else ''}")
    chk("Database", bool(db("SELECT 1 AS x")))
    chk("AI key (Groq or Anthropic)", bool(os.environ.get("GROQ_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")))
    try:
        r = requests.get(f"{GRAPH}/{core.PHONE_NUMBER_ID}", headers=_auth(), params={"fields": "display_phone_number"}, timeout=10)
        chk("WhatsApp token", r.ok, r.json().get("display_phone_number", "") if r.ok else f"HTTP {r.status_code}")
    except requests.RequestException:
        chk("WhatsApp token", False, "unreachable")
    chk("ffmpeg", bool(shutil.which("ffmpeg")), "needed for audio/video commands")
    try:
        import PIL
        chk("Pillow", True, PIL.__version__)
    except ImportError:
        chk("Pillow", False, "needed for stickers and images")
    for k in ("OPENAI_API_KEY", "REMOVEBG_API_KEY", "OMDB_API_KEY", "AUDD_API_TOKEN", "TELEGRAM_BOT_TOKEN"):
        chk(k, bool(os.environ.get(k)), "optional")
    ctx.reply("🩺 Self-test\n\n" + "\n".join(checks))


@command("lore", "owner")
def lore(ctx):
    ctx.reply(f"📜 *{BOT_NAME}* v{VERSION}\nBuilt for {OWNER_NAME} and powered by Claude. "
              f"It chats, plays games, runs a small economy and edits your media, all from WhatsApp.\n"
              f"Online for {fmt_time(time.time() - START)} and counting.")


@command("logs", "owner", owner=True)
def logs(ctx):
    n = int(ctx.args[0]) if ctx.args and ctx.args[0].isdigit() else 20
    ctx.reply("🧾 Recent log\n\n" + ("\n".join(list(core.LOGS)[-min(n, 40):]) or "Empty."))


def _db_snapshot():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    dst = sqlite3.connect(path)
    with _lock:
        _db.backup(dst)
    dst.close()
    with open(path, "rb") as f:
        data = f.read()
    os.remove(path)
    return data


@command("backup", "owner", owner=True)
def backup(ctx):
    data = _db_snapshot()
    ctx.file("document", data, "application/octet-stream", f"backup-{today()}.db", f"💾 Database backup ({len(data) // 1024} KB)")


@command("restore", "owner", owner=True)
def restore(ctx):
    m = ctx.media
    if not m or m["kind"] != "document":
        return ctx.reply(f"Reply to a backup .db file with {ctx.prefix}restore confirm")
    if ctx.arg.lower() != "confirm":
        return ctx.reply("⚠️ This replaces ALL current data with the backup. Confirm with: "
                         f"{ctx.prefix}restore confirm (reply to the file)")
    data, _, _ = ctx.get_media(("document",)) or (None, None, None)
    if not data:
        return
    if not data.startswith(b"SQLite format 3"):
        return ctx.reply("That file isn't a valid database backup.")
    before = _db_snapshot()
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    with open(path, "wb") as f:
        f.write(data)
    try:
        src = sqlite3.connect(path)
        if not {"users", "settings"} <= {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
            src.close()
            return ctx.reply("That database doesn't look like this bot's.")
        with _lock:
            src.backup(_db)
        src.close()
    except sqlite3.Error as e:
        with open(path, "wb") as f:
            f.write(before)
        log(f"restore failed: {e}")
        return ctx.reply("Restore failed; nothing was changed.")
    finally:
        os.remove(path)
    ctx.reply("✅ Database restored.")


@command("addxp", "owner", owner=True)
def addxp(ctx):
    t = _target(ctx)
    if t and len(ctx.args) > 1 and ctx.args[1].lstrip("-").isdigit():
        get_user(t)
        add_xp(t, int(ctx.args[1]))
        return ctx.reply(f"✅ XP changed by {ctx.args[1]} for {t}")
    if t:
        ctx.usage("<phone number> <amount>")


@command("ledger", "owner", owner=True)
def ledger(ctx):
    rows = db("SELECT ts,uid,n,why FROM ledger ORDER BY id DESC LIMIT 20")
    ctx.reply("🧾 Latest coin movements\n\n" + "\n".join(
        f"{datetime.fromtimestamp(r['ts'], WAT).strftime('%d/%m %H:%M')} {r['uid'][-6:]} {r['n']:+d} {r['why']}"
        for r in rows) if rows else "No movements yet.")


@command("econban", "owner", owner=True)
def econban(ctx):
    t = _target(ctx)
    if t:
        get_user(t)
        set_meta(t, econban=True)
        ctx.reply(f"🚫 {t} is banned from the economy.")


@command("econunban", "owner", owner=True)
def econunban(ctx):
    t = _target(ctx)
    if t:
        set_meta(t, econban=None)
        ctx.reply(f"✅ {t} can use the economy again.")


@command("premium", "owner")
def premium(ctx):
    if ctx.args and ctx.args[0].lower() == "add" and is_owner(ctx.sender):
        t = norm_number(ctx.args[1]) if len(ctx.args) > 1 else ""
        days = int(ctx.args[2]) if len(ctx.args) > 2 and ctx.args[2].isdigit() else 30
        if not t:
            return ctx.usage("add <phone number> [days]")
        get_user(t)
        set_meta(t, premium_until=max(time.time(), get_meta(t).get("premium_until", 0)) + days * 86400)
        send_text(t, f"⭐ You now have Premium for {days} days: +50% income on everything!")
        return ctx.reply(f"⭐ Premium added for {t}: {days} days.")
    until = get_meta(ctx.sender).get("premium_until", 0)
    if until > time.time():
        return ctx.reply(f"⭐ Premium active for another {fmt_time(until - time.time())}. +50% income!")
    price = get_setting("premium_price", "")
    ctx.reply("⭐ Premium gives +50% income on daily, work and activities."
              + (f"\nPrice: {price}\nContact the owner: {ctx.prefix}owner" if price else f"\nAsk the owner: {ctx.prefix}owner"))


@command("setprice", "owner", owner=True)
def setprice(ctx):
    if not ctx.arg:
        return ctx.usage("<text shown on the premium command, e.g. ₦2000 / month>")
    set_setting("premium_price", ctx.arg[:80])
    ctx.reply("✅ Premium price text updated.")


# ========================================================================== misc
@command("repo", "misc")
def repo(ctx):
    ctx.reply(f"📦 {BOT_NAME} v{VERSION}\n" + (REPO_URL or "The owner hasn't published the source."))


@command("restart", "misc", owner=True)
def restart(ctx):
    ctx.reply("🔄 Restarting... (works when the bot runs under a process manager like systemd, Docker or a host that auto-restarts)")
    threading.Timer(1.5, lambda: os._exit(0)).start()


@command("update", "misc", owner=True)
def update(ctx):
    here = os.path.dirname(os.path.abspath(__file__))
    if not os.path.isdir(os.path.join(here, ".git")):
        return ctx.reply("This install isn't a git checkout, so I can't self-update.")
    r = subprocess.run(["git", "pull", "--ff-only"], cwd=here, capture_output=True, text=True, timeout=60)
    ctx.reply(f"⬇️ {(r.stdout or r.stderr).strip()[:600]}\nUse {ctx.prefix}restart to apply.")


@command("lang", "misc")
def lang(ctx):
    if not ctx.arg:
        cur = get_meta(ctx.sender).get("lang")
        return ctx.reply(f"🌍 Your chat language: {cur or 'automatic'}\n{ctx.prefix}lang <language>  |  {ctx.prefix}lang off")
    if ctx.arg.lower() in ("off", "auto"):
        set_meta(ctx.sender, lang=None)
        return ctx.reply("🌍 I'll match the language you write in.")
    set_meta(ctx.sender, lang=ctx.arg[:30])
    ctx.reply(f"🌍 I'll chat with you in {ctx.arg[:30]}.")


def _add_filter(ctx, uid):
    kw, _, reply = ctx.arg.partition("|")
    if not kw.strip() or not reply.strip():
        return ctx.usage("<keyword> | <reply>")
    db("INSERT OR REPLACE INTO filters(uid,kw,reply) VALUES(?,?,?)", (uid, kw.strip().lower()[:40], reply.strip()[:500]))
    ctx.reply(f"✅ When someone says \"{kw.strip().lower()}\" I'll reply with that.")


@command("filter", "misc")
def filter_cmd(ctx):
    if not ctx.arg:
        rows = db("SELECT kw FROM filters WHERE uid=?", (ctx.sender,))
        return ctx.reply("🔎 Your filters: " + (", ".join(r["kw"] for r in rows) if rows else "none")
                         + f"\nAdd: {ctx.prefix}filter <keyword> | <reply>")
    _add_filter(ctx, ctx.sender)


@command("gfilter", "misc", owner=True)
def gfilter(ctx):
    _add_filter(ctx, "*")


@command("delfilter", "misc")
def delfilter(ctx):
    uid = "*" if is_owner(ctx.sender) and ctx.arg.startswith("*") else ctx.sender
    kw = ctx.arg.lstrip("*").strip().lower()
    db("DELETE FROM filters WHERE uid=? AND kw=?", (uid, kw))
    ctx.reply(f"🗑️ Removed filter \"{kw}\".")


@command("forward", "misc", owner=True)
def forward(ctx):
    if not ctx.arg:
        return ctx.usage("<message for every registered user>")
    users = [r["id"] for r in db("SELECT id FROM users WHERE registered=1 AND banned=0")]
    ok = 0
    for uid in users:
        if core._post({"to": uid, "type": "text", "text": {"body": f"📢 {ctx.arg[:3500]}"}}):
            ok += 1
        time.sleep(0.15)
    ctx.reply(f"📢 Delivered to {ok} of {len(users)} users. (WhatsApp only delivers to people who messaged within the last 24 hours.)")


@command("schedule", "misc")
def schedule(ctx):
    m = re.match(r"([01]?\d|2[0-3]):([0-5]\d)\s+(.+)", ctx.arg)
    if not m:
        rows = db("SELECT id,hhmm,text FROM schedules WHERE uid=?", (ctx.sender,))
        return ctx.reply("📅 Your daily messages\n\n" + "\n".join(f"#{r['id']} {r['hhmm']} — {r['text']}" for r in rows)
                         + f"\n\nAdd: {ctx.prefix}schedule 08:30 Take your vitamins\nTimes are WAT."
                         if rows else f"Add a daily message: {ctx.prefix}schedule 08:30 Take your vitamins (times are WAT)")
    if db("SELECT COUNT(*) AS n FROM schedules WHERE uid=?", (ctx.sender,))[0]["n"] >= 10:
        return ctx.reply("You can have 10 scheduled messages. Remove one with unschedule <id>.")
    hhmm = f"{int(m.group(1)):02d}:{m.group(2)}"
    db("INSERT INTO schedules(uid,hhmm,text,last) VALUES(?,?,?,?)", (ctx.sender, hhmm, m.group(3)[:300], today()
       if hhmm <= datetime.now(WAT).strftime("%H:%M") else ""))
    ctx.reply(f"📅 I'll message you every day at {hhmm} (WAT): {m.group(3)[:100]}")


@command("unschedule", "misc")
def unschedule(ctx):
    if not ctx.arg.isdigit():
        return ctx.usage("<id>  (see the list with schedule)")
    db("DELETE FROM schedules WHERE id=? AND uid=?", (int(ctx.arg), ctx.sender))
    ctx.reply("🗑️ Removed.")


@command("setmenu", "misc", owner=True)
def setmenu(ctx):
    if ctx.arg.lower() == "reset":
        db("DELETE FROM settings WHERE k IN ('menu_title','menu_footer')")
        return ctx.reply("♻️ Menu text reset.")
    title, _, footer = ctx.arg.partition("|")
    if not title.strip():
        return ctx.usage("<title> | <footer>   or   reset")
    set_setting("menu_title", title.strip()[:30])
    if footer.strip():
        set_setting("menu_footer", footer.strip()[:60])
    ctx.reply("✅ Menu updated. Try it with the menu command.")


@command("setmenuimage", "misc", owner=True)
def setmenuimage(ctx):
    if ctx.arg.lower() == "off":
        db("DELETE FROM settings WHERE k IN ('menu_image','menu_image_id')")
        return ctx.reply("🖼️ Menu image removed.")
    if ctx.arg.startswith("http"):
        set_setting("menu_image", ctx.arg)
        db("DELETE FROM settings WHERE k='menu_image_id'")
        return ctx.reply("🖼️ Menu image set.")
    m = ctx.media
    if m and m["kind"] == "image":
        data, mime, _ = ctx.get_media(("image",))
        set_setting("menu_image_id", core.upload_media(data, mime or "image/jpeg", "menu.jpg"))
        db("DELETE FROM settings WHERE k='menu_image'")
        return ctx.reply("🖼️ Menu image set.")
    ctx.usage("<image link>  |  reply to an image  |  off")


@command("setstickerpackname", "misc", owner=True)
def setstickerpackname(ctx):
    if not ctx.arg:
        return ctx.usage("<pack name>")
    set_setting("sticker_pack", ctx.arg[:30])
    ctx.reply(f"✅ Sticker pack name: {ctx.arg[:30]}")


@command("setstickerauthor", "misc", owner=True)
def setstickerauthor(ctx):
    if not ctx.arg:
        return ctx.usage("<author name>")
    set_setting("sticker_author", ctx.arg[:30])
    ctx.reply(f"✅ Sticker author: {ctx.arg[:30]}")


# ===================================================== community-style commands
@command("report", "group")
def report(ctx):
    if not ctx.arg or not OWNER_NUMBER:
        return ctx.usage("<what happened>")
    send_text(OWNER_NUMBER, f"🚩 Report from {ctx.name} ({ctx.sender}):\n{ctx.arg[:800]}")
    ctx.reply("✅ Sent to the owner. Thank you.")


@command("anonbox", "group")
def anonbox(ctx):
    if not ctx.arg or not OWNER_NUMBER:
        return ctx.usage("<message for the owner, sent without your name>")
    send_text(OWNER_NUMBER, f"📮 Anonymous message:\n{ctx.arg[:800]}")
    ctx.reply("📮 Delivered anonymously.")


@command("levelup", "group")
def levelup(ctx):
    u = get_user(ctx.sender)
    lvl, into = level_of(u["xp"]), u["xp"] % 100
    ctx.reply(f"⭐ Level {lvl}\n{'█' * (into // 10)}{'░' * (10 - into // 10)} {into}/100 XP to level {lvl + 1}\n"
              "Earn XP with daily, work, fishing, hunting and mining.")


@command("rules", "group")
def rules(ctx):
    default = get_setting("rules", "1. Be respectful.\n2. No spam.\n3. Have fun!")
    ctx.reply("📜 Rules\n\n" + (core.gget(ctx.chat, "rules", default) if ctx.is_group else default))


@command("setrules", "group")
def setrules(ctx):
    if not (ctx.is_admin if ctx.is_group else is_owner(ctx.sender)):
        return ctx.reply("🔒 Only group admins (or the owner) can use that.")
    if not ctx.arg:
        return ctx.usage("<rules text>")
    if ctx.is_group:
        core.gset(ctx.chat, "rules", ctx.arg[:900])
    else:
        set_setting("rules", ctx.arg[:900])
    ctx.reply("✅ Rules updated.")


@command("groupstats", "group")
def groupstats(ctx):
    rows = db("SELECT u.name, SUM(g.n) AS t FROM usage g JOIN users u ON u.id=g.uid WHERE g.day='all' "
              "GROUP BY g.uid ORDER BY t DESC LIMIT 5")
    tot = db("SELECT COUNT(*) AS n FROM users")[0]["n"]
    ctx.reply(f"📊 {tot} users\n\nMost active\n" + "\n".join(f"{i + 1}. {r['name']}: {r['t']} commands"
                                                             for i, r in enumerate(rows)) if rows else "No activity yet.")


@command("birthday", "group")
def birthday(ctx):
    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})", ctx.arg.strip())
    if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12:
        set_meta(ctx.sender, bday=f"{int(m.group(1)):02d}/{int(m.group(2)):02d}")
        return ctx.reply(f"🎂 Saved! I'll wish you on {int(m.group(1)):02d}/{int(m.group(2)):02d}.")
    cur = get_meta(ctx.sender).get("bday")
    ctx.reply(f"🎂 Your birthday: {cur}" if cur else f"Set it with {ctx.prefix}birthday DD/MM")


@on_tick
def _birthdays():
    now = datetime.now(WAT)
    if now.hour < 8 or get_setting("bday_day") == today():
        return
    set_setting("bday_day", today())
    key = now.strftime("%d/%m")
    for r in db("SELECT id,name,meta FROM users WHERE meta LIKE ?", (f'%"bday": "{key}"%',)):
        send_text(r["id"], f"🎉🎂 Happy birthday, {r['name']}! Wishing you a wonderful year ahead.")
