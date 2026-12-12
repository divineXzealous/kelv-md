import time

from core import (BOT_NAME, COIN, MODEL, OWNER_NAME, OWNER_NUMBER, HISTORY, VERSION, add_coins,
                  command, db, fmt_time, get_setting, get_user, norm_number, set_setting,
                  START, update_user, user_exists)


def _target(ctx, idx=0):
    t = norm_number(ctx.args[idx]) if len(ctx.args) > idx else ""
    if not t:
        ctx.usage("<phone number>" + (" <amount>" if idx == 0 and ctx.cmd in ("addcoins", "takecoins") else ""))
        return None
    return t


# ---------------------------------------------------------------- everyone
@command("owner", "owner")
def owner(ctx):
    afk = get_setting("afk")
    note = ""
    if afk:
        why, _, since = afk.rpartition("|")
        note = f"\n😴 AFK: {why} (for {fmt_time(time.time() - int(since))})"
    ctx.reply(f"👑 Owner: {OWNER_NAME}" + (f"\nhttps://wa.me/{OWNER_NUMBER}" if OWNER_NUMBER else "") + note)


@command("info", "misc")
def info(ctx):
    ctx.reply(f"🤖 {BOT_NAME} v{VERSION}\nPowered by Claude ({MODEL})\nOwner: {OWNER_NAME}\nCommands: type {ctx.prefix}menu")


@command("uptime", "misc")
def uptime(ctx):
    ctx.reply(f"⏱️ Online for {fmt_time(time.time() - START)}")


@command("clear", "chats", aliases=("reset",))
def clear(ctx):
    HISTORY.pop(ctx.sender, None)
    ctx.reply("🧹 Cleared our chat memory. Fresh start!")


# ------------------------------------------------------------- owner only
@command("setprefix", "misc", owner=True)
def setprefix(ctx):
    if not ctx.arg or len(ctx.arg) > 2:
        return ctx.usage("<1-2 characters>")
    set_setting("prefix", ctx.arg)
    ctx.reply(f"✅ Prefix is now {ctx.arg}")


@command("mode", "misc", owner=True)
def mode(ctx):
    if ctx.arg.lower() not in ("public", "private"):
        return ctx.usage("<public|private>")
    set_setting("mode", ctx.arg.lower())
    ctx.reply(f"✅ Mode: {ctx.arg.lower()}")


@command("public", "misc", owner=True)
def public(ctx):
    set_setting("mode", "public")
    ctx.reply("✅ Mode: public")


@command("chatbot", "settings", owner=True)
def chatbot(ctx):
    if ctx.arg.lower() not in ("on", "off"):
        return ctx.usage("<on|off>")
    set_setting("chatbot", ctx.arg.lower())
    ctx.reply(f"🤖 Chatbot replies: {ctx.arg.lower()}")


@command("getsettings", "settings", owner=True)
def getsettings(ctx):
    toggles = ["autoread", "autotyping", "autoreact", "antispam", "antilink", "antimedia", "antibadword", "pmblocker", "autoblock"]
    ctx.reply(f"Prefix: {get_setting('prefix', ctx.prefix)}\nMode: {get_setting('mode', 'public')}\n"
              f"Chatbot: {get_setting('chatbot', 'on')}\n" + "\n".join(f"{t}: {get_setting(t, 'off')}" for t in toggles))


@command("resetsettings", "settings", owner=True)
def resetsettings(ctx):
    db("DELETE FROM settings")
    ctx.reply("✅ Settings reset to defaults.")


@command("ban", "owner", owner=True)
def ban(ctx):
    t = _target(ctx)
    if t:
        get_user(t)
        update_user(t, banned=1)
        ctx.reply(f"🚫 Banned {t}")


@command("unban", "owner", owner=True)
def unban(ctx):
    t = _target(ctx)
    if t and user_exists(t):
        update_user(t, banned=0)
        ctx.reply(f"✅ Unbanned {t}")


@command("banlist", "owner", owner=True)
def banlist(ctx):
    rows = db("SELECT id FROM users WHERE banned=1")
    ctx.reply("🚫 Banned:\n" + "\n".join(r["id"] for r in rows) if rows else "No banned users.")


@command("addsudo", "owner", owner=True)
def addsudo(ctx):
    t = _target(ctx)
    if t:
        db("INSERT OR IGNORE INTO sudo(id) VALUES(?)", (t,))
        ctx.reply(f"✅ {t} is now a sudo user")


@command("delsudo", "owner", owner=True)
def delsudo(ctx):
    t = _target(ctx)
    if t:
        db("DELETE FROM sudo WHERE id=?", (t,))
        ctx.reply(f"✅ Removed {t} from sudo")


@command("sudolist", "owner", owner=True)
def sudolist(ctx):
    rows = db("SELECT id FROM sudo")
    ctx.reply("🛡️ Sudo users:\n" + "\n".join(r["id"] for r in rows) if rows else "No sudo users.")


def _coins(ctx, sign):
    t = _target(ctx)
    if not t:
        return
    if len(ctx.args) < 2 or not ctx.args[1].isdigit():
        return ctx.usage("<phone number> <amount>")
    get_user(t)
    add_coins(t, sign * int(ctx.args[1]))
    ctx.reply(f"✅ {'Added' if sign > 0 else 'Removed'} {ctx.args[1]} {COIN} for {t}")


@command("addcoins", "owner", owner=True)
def addcoins(ctx):
    _coins(ctx, 1)


@command("takecoins", "owner", owner=True)
def takecoins(ctx):
    _coins(ctx, -1)


@command("resetuser", "owner", owner=True)
def resetuser(ctx):
    t = _target(ctx)
    if t:
        db("DELETE FROM users WHERE id=?", (t,))
        ctx.reply(f"♻️ Reset {t}")


@command("stats", "owner", owner=True)
def stats(ctx):
    r = db("SELECT COUNT(*) AS n, SUM(registered) AS reg, SUM(banned) AS b FROM users")[0]
    ctx.reply(f"📈 Users: {r['n']}\nRegistered: {r['reg'] or 0}\nBanned: {r['b'] or 0}")


@command("economy", "owner", owner=True)
def economy(ctx):
    r = db("SELECT SUM(coins) AS c, SUM(bank) AS b FROM users")[0]
    ctx.reply(f"💰 In wallets: {r['c'] or 0} {COIN}\n🏦 In banks: {r['b'] or 0} {COIN}")


@command("aistatus", "owner", owner=True)
def aistatus(ctx):
    ctx.reply(f"🤖 Model: {MODEL}\nChatbot: {get_setting('chatbot', 'on')}\nActive chats in memory: {len(HISTORY)}")
