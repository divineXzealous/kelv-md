"""Group management, moderation and WhatsApp-account features. Needs TRANSPORT=baileys (see gateway/)."""
import io
import re
import time

import core
from core import (COIN, command, db, gget, gset, get_setting, set_setting, guard, is_owner, log, norm_number,
                  on_tick, rpc, send_file, send_text)
import gw

BAILEYS = core.TRANSPORT == "baileys"


def cmd(*a, **k):
    """Register only when the Baileys transport is active (the Cloud API can't do any of this)."""
    return command(*a, **k) if BAILEYS else (lambda f: f)


def _on(kind):
    return gw.on_event(kind) if BAILEYS else (lambda f: f)


def _guard(fn):
    return guard(fn) if BAILEYS else fn


def tag(jid):
    return "@" + str(jid).split("@")[0].split(":")[0]


def on_off(v):
    return str(v).lower() in ("on", "1", "yes", "true")


# ============================================================ per-group switches
G_SWITCH = {
    "welcome": "Greet new members",
    "goodbye": "Say goodbye to members who leave",
    "antitag": "Delete messages that tag 5+ people (non-admins)",
    "antibot": "Remove other bots' messages (heuristic, needs bot admin)",
    "antidemote": "Undo demotions done by anyone but the owner",
    "antipromote": "Undo promotions done by anyone but the owner",
    "antifake": "Remove joiners whose number doesn't start with the allowed country codes",
    "antigroupmention": "Delete group-mention status messages (non-admins)",
}


def _gswitch(name, desc):
    @cmd(name, "group", admin=True)
    def _h(ctx):
        v = ctx.arg.lower().split()
        if name == "antifake" and v and v[0] not in ("on", "off"):
            codes = ",".join(re.findall(r"\d+", ctx.arg))
            if not codes:
                return ctx.usage("on|off|<country codes e.g. 234,233>")
            gset(ctx.chat, "fakecodes", codes)
            gset(ctx.chat, name, "on")
            return ctx.reply(f"✅ antifake on. Allowed prefixes: {codes}")
        if v and v[0] in ("on", "off"):
            gset(ctx.chat, name, v[0])
            return ctx.reply(f"✅ {name}: {v[0]}" + ("\n⚠️ I need to be a group admin for this to work." if v[0] == "on" and name != "welcome"
                                                  and name != "goodbye" and not ctx.bot_admin else ""))
        ctx.reply(f"{name} is {gget(ctx.chat, name, 'off')}\n{desc}\n{ctx.prefix}{name} on|off")
    return _h


for _n, _d in G_SWITCH.items():
    _gswitch(_n, _d)


# ============================================================ welcome / goodbye
WELCOME = "👋 Welcome @user to *@group*!\n\n👥 Members: @count\n📜 @desc"
GOODBYE = "👋 @user left *@group*. Goodbye!"


def _fill(tpl, jids, g):
    return (tpl.replace("@user", " ".join(tag(j) for j in jids)).replace("@group", g.get("subject", "the group"))
            .replace("@desc", (g.get("desc") or "No description").strip()[:300]).replace("@count", str(g.get("size", ""))))


@cmd("setwelcome", "group", admin=True)
def setwelcome(ctx):
    if not ctx.arg:
        return ctx.usage("<text>  (use @user @group @desc @count)")
    gset(ctx.chat, "welcome_text", ctx.arg[:800])
    gset(ctx.chat, "welcome", "on")
    ctx.reply("✅ Welcome message saved and turned on.")


@cmd("setgoodbye", "group", admin=True)
def setgoodbye(ctx):
    if not ctx.arg:
        return ctx.usage("<text>  (use @user @group @desc @count)")
    gset(ctx.chat, "goodbye_text", ctx.arg[:800])
    gset(ctx.chat, "goodbye", "on")
    ctx.reply("✅ Goodbye message saved and turned on.")


@_on("participants")
def participants_event(ev):
    chat, act, parts = ev["chat"], ev["action"], ev.get("participants") or []
    jids = [p["jid"] for p in parts]
    uids = [p["uid"] for p in parts]
    g = core.group_meta(chat, fresh=True) or {}
    author_ok = ev.get("authorUid") in (core.BOT_UID, core.OWNER_NUMBER) or is_owner(ev.get("authorUid", ""))
    if act == "add":
        if gget(chat, "antifake") == "on" and g.get("me_admin"):
            codes = gget(chat, "fakecodes", "234").split(",")
            bad = [p for p in parts if not any(p["uid"].startswith(c) for c in codes) and p["uid"] != core.BOT_UID]
            if bad:
                rpc("call", fn="groupParticipantsUpdate", args=[chat, [p["jid"] for p in bad], "remove"])
                send_text(chat, f"🚫 Removed {len(bad)} member(s) with a number outside the allowed country codes.")
                jids = [j for j in jids if j not in [p["jid"] for p in bad]]
        if jids and gget(chat, "welcome") == "on":
            send_text(chat, _fill(gget(chat, "welcome_text", WELCOME), jids, g), mentions=jids)
    elif act in ("remove", "leave"):
        if gget(chat, "goodbye") == "on" and core.BOT_UID not in uids:
            send_text(chat, _fill(gget(chat, "goodbye_text", GOODBYE), jids, g), mentions=jids)
    elif act == "promote" and gget(chat, "antipromote") == "on" and not author_ok and g.get("me_admin"):
        rpc("call", fn="groupParticipantsUpdate", args=[chat, jids, "demote"])
        send_text(chat, f"🛡️ antipromote: undid the promotion of {' '.join(tag(j) for j in jids)}.", mentions=jids)
    elif act == "demote" and gget(chat, "antidemote") == "on" and not author_ok and g.get("me_admin"):
        rpc("call", fn="groupParticipantsUpdate", args=[chat, jids, "promote"])
        send_text(chat, f"🛡️ antidemote: restored {' '.join(tag(j) for j in jids)}.", mentions=jids)


# ============================================================ moderation guard
BAD_DEFAULT = core.DEFAULT_BADWORDS
_LINK = re.compile(r"(https?://|www\.|chat\.whatsapp\.com/)\S+", re.I)


def _punish(ctx, why, kick=False):
    if ctx.bot_admin:
        rpc("call", fn="noop") if False else rpc("delete", id=ctx.msg_id)
        if kick:
            rpc("call", fn="groupParticipantsUpdate", args=[ctx.chat, [_jid_of(ctx)], "remove"])
            return ctx.reply(f"🚫 {why} Removed {tag(_jid_of(ctx))}.", mentions=[_jid_of(ctx)])
    ctx.reply(f"⚠️ {tag(_jid_of(ctx))} {why}", mentions=[_jid_of(ctx)])


def _jid_of(ctx):
    for p in (ctx.group or {}).get("participants", []):
        if p["uid"] == ctx.sender:
            return p["id"]
    return f"{ctx.sender}@s.whatsapp.net"


@_guard
def moderation(ctx, text, media):
    chat = ctx.chat
    on = {k: gget(chat, k) for k in ("antilink", "antibadword", "antimedia", "antispam", "antitag", "antibot")}
    if not any(v and v != "off" for v in on.values()):
        return False
    if ctx.sender == core.BOT_UID or is_owner(ctx.sender) or ctx.is_admin:
        return False
    if on["antilink"] in ("on", "kick") and text and _LINK.search(text):
        _punish(ctx, "links aren't allowed here.", kick=on["antilink"] == "kick")
        return True
    if on["antibadword"] == "on" and text:
        words = gget(chat, "badwords", BAD_DEFAULT).split(",")
        low = text.lower()
        if any(w and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low) for w in words):
            _punish(ctx, "watch your language.")
            return True
    if on["antimedia"] == "on" and media and media["kind"] != "sticker":
        _punish(ctx, "media isn't allowed here.")
        return True
    if on["antispam"] == "on" and core._spam((chat, ctx.sender)):
        _punish(ctx, "slow down, that's spam.")
        return True
    if on["antitag"] == "on" and len(ctx.mentions) >= 5:
        _punish(ctx, "mass tagging isn't allowed.")
        return True
    if on["antibot"] == "on" and ctx.msg_id and ctx.msg_id.startswith("BAE5") and len(ctx.msg_id) == 16:
        _punish(ctx, "bots aren't allowed here.", kick=True)
        return True
    return False


@_on("message")
def message_hooks(ev):
    if ev.get("fromMe"):
        return
    chat = ev["chat"]
    if ev.get("viewOnce") and ev.get("media") and get_setting("antiviewonce", "off") == "on" and core.OWNER_NUMBER:
        rpc("resend", id=ev["id"], to=core.OWNER_NUMBER,
            caption=f"👁️ View-once from {ev['sender']}" + (f" in {chat}" if ev.get("isGroup") else ""))
    if ev.get("isGroup") and ev.get("groupMention") and gget(chat, "antigroupmention") == "on":
        g = core.group_meta(chat) or {}
        if g.get("me_admin") and not any(p["uid"] == ev["sender"] and p["admin"] for p in g.get("participants", [])) \
                and not is_owner(ev["sender"]):
            rpc("delete", id=ev["id"])


@_on("delete")
def antidelete(ev):
    if get_setting("antidelete", "off") != "on" or not core.OWNER_NUMBER or ev.get("sender") == core.BOT_UID:
        return
    where = f" in {ev['chat']}" if ev.get("isGroup") else ""
    rpc("resend", id=ev["id"], to=core.OWNER_NUMBER, caption=f"🗑️ Deleted by {ev.get('sender')}{where}:")


@_on("edit")
def antiedit(ev):
    if get_setting("antiedit", "off") != "on" or not core.OWNER_NUMBER or ev.get("sender") == core.BOT_UID:
        return
    send_text(core.OWNER_NUMBER, f"✏️ Edited by {ev.get('sender')}:\nBefore: {ev.get('old') or '(unknown)'}\nAfter: {ev.get('text')}")


@_on("call")
def call_event(ev):
    if ev.get("rejected") and core.OWNER_NUMBER:
        send_text(core.OWNER_NUMBER, f"📵 Rejected a {'video' if ev.get('video') else 'voice'} call from {ev.get('from')}.")


# ============================================================ tagging
def _members(ctx):
    return (ctx.group or {}).get("participants", [])


@cmd("tagall", "group", admin=True)
def tagall(ctx):
    ps = _members(ctx)
    lines = "\n".join(f"• {tag(p['id'])}" for p in ps)
    ctx.reply(f"📢 *{ctx.arg or 'Attention everyone'}*\n\n{lines}", mentions=[p["id"] for p in ps])


@cmd("tagadmin", "group")
def tagadmin(ctx):
    ps = [p for p in _members(ctx) if p["admin"]]
    ctx.reply(f"🛡️ *Admins* {ctx.arg}\n\n" + "\n".join(f"• {tag(p['id'])}" for p in ps), mentions=[p["id"] for p in ps])


@cmd("hidetag", "group", admin=True, aliases=("htag",))
def hidetag(ctx):
    text = ctx.arg or ctx.quoted or "📢"
    send_text(ctx.chat, text, mentions=[p["id"] for p in _members(ctx)])


@cmd("mediatag", "group", admin=True)
def mediatag(ctx):
    got = ctx.get_media(hint=f"Reply to an image, video, audio or file with {ctx.prefix}mediatag to tag everyone with it.")
    if not got:
        return
    data, mime, m = got
    send_file(ctx.chat, m["kind"], data, mime or "application/octet-stream", m.get("filename") or "file",
              ctx.arg or m.get("caption", ""), mentions=[p["id"] for p in _members(ctx)])


# ============================================================ member management
def _update(ctx, action, verb):
    t = ctx.targets()
    if not t:
        return ctx.usage("@mention, reply to a message, or type the number")
    protected = {core.BOT_UID, core.OWNER_NUMBER} | {p["uid"] for p in _members(ctx) if p.get("super")}
    if action == "remove":
        keep = [j for j in t if re.sub(r"\D", "", j.split("@")[0]) not in protected
                and not any(p["id"] == j and (p["uid"] in protected) for p in _members(ctx))]
        if len(keep) < len(t):
            ctx.reply("🙅 I won't remove the bot, the owner or the group creator.")
        t = keep
        if not t:
            return
    res = rpc("call", fn="groupParticipantsUpdate", args=[ctx.chat, t, action])
    if res is None:
        return ctx.reply("⚠️ WhatsApp refused that. Am I an admin?")
    ok = [r for r in res if str(r.get("status")) == "200"] if isinstance(res, list) else []
    bad = [r for r in res if str(r.get("status")) != "200"] if isinstance(res, list) else []
    msg = f"✅ {verb}: " + " ".join(tag(r.get("jid", "")) for r in ok) if ok else ""
    for r in bad:
        st = str(r.get("status"))
        if action == "add" and st == "403":
            code = rpc("call", fn="groupInviteCode", args=[ctx.chat])
            if code:
                send_text(r["jid"], f"👋 You were invited to join {(_members(ctx) and ctx.group.get('subject')) or 'a group'}:\n"
                                    f"https://chat.whatsapp.com/{code}")
            msg += f"\n📨 {tag(r['jid'])} has privacy on, sent an invite link instead."
        elif st == "409":
            msg += f"\nℹ️ {tag(r.get('jid', ''))} is already in the group."
        else:
            msg += f"\n❌ {tag(r.get('jid', ''))} failed ({st})."
    ctx.reply(msg.strip() or "Done.", mentions=[r.get("jid") for r in (res if isinstance(res, list) else []) if r.get("jid")])


@cmd("kick", "group", admin=True, botadmin=True, aliases=("remove",))
def kick(ctx):
    _update(ctx, "remove", "Removed")


@cmd("add", "group", admin=True, botadmin=True)
def add(ctx):
    nums = [norm_number(a) for a in ctx.args if len(norm_number(a)) >= 7]
    if not nums:
        return ctx.usage("<number with country code> [more numbers]")
    ctx.mentions = [f"{n}@s.whatsapp.net" for n in nums]
    _update(ctx, "add", "Added")


@cmd("promote", "group", admin=True, botadmin=True)
def promote(ctx):
    _update(ctx, "promote", "Promoted")


@cmd("demote", "group", admin=True, botadmin=True)
def demote(ctx):
    _update(ctx, "demote", "Demoted")


@cmd("kickall", "group", admin=True, botadmin=True)
def kickall(ctx):
    victims = [p["id"] for p in _members(ctx) if not p["admin"] and p["uid"] not in (core.BOT_UID,)]
    if ctx.arg.lower() != "confirm":
        return ctx.reply(f"⚠️ This removes {len(victims)} non-admin members.\nType {ctx.prefix}kickall confirm to proceed.")
    for i in range(0, len(victims), 5):
        rpc("call", fn="groupParticipantsUpdate", args=[ctx.chat, victims[i:i + 5], "remove"])
        time.sleep(1.5)
    ctx.reply(f"✅ Removed {len(victims)} members.")


# ---- warnings
def _warns(gid, uid):
    r = db("SELECT n FROM warns WHERE gid=? AND uid=?", (gid, uid))
    return r[0]["n"] if r else 0


@cmd("warn", "group", admin=True)
def warn(ctx):
    t = ctx.targets()
    if not t:
        return ctx.usage("@mention or reply to a message  [reason]")
    uid = re.sub(r"\D", "", t[0].split("@")[0])
    for p in _members(ctx):
        if p["id"] == t[0]:
            uid = p["uid"]
    limit = int(gget(ctx.chat, "warnlimit", "3"))
    db("INSERT INTO warns(gid,uid,n) VALUES(?,?,1) ON CONFLICT(gid,uid) DO UPDATE SET n=n+1", (ctx.chat, uid))
    n = _warns(ctx.chat, uid)
    if n >= limit and ctx.bot_admin:
        rpc("call", fn="groupParticipantsUpdate", args=[ctx.chat, [t[0]], "remove"])
        db("DELETE FROM warns WHERE gid=? AND uid=?", (ctx.chat, uid))
        return ctx.reply(f"🚫 {tag(t[0])} reached {limit} warnings and was removed.", mentions=[t[0]])
    ctx.reply(f"⚠️ {tag(t[0])} warned ({n}/{limit})." + ("" if n < limit else "\nI'm not admin so I can't remove them."),
              mentions=[t[0]])


@cmd("checkwarn", "group")
def checkwarn(ctx):
    t = ctx.targets()
    uid = ctx.sender
    if t:
        uid = re.sub(r"\D", "", t[0].split("@")[0])
        for p in _members(ctx):
            if p["id"] == t[0]:
                uid = p["uid"]
    ctx.reply(f"⚠️ Warnings: {_warns(ctx.chat, uid)}/{gget(ctx.chat, 'warnlimit', '3')}")


@cmd("resetwarn", "group", admin=True)
def resetwarn(ctx):
    t = ctx.targets()
    if not t:
        return ctx.usage("@mention or reply to a message")
    uid = re.sub(r"\D", "", t[0].split("@")[0])
    for p in _members(ctx):
        if p["id"] == t[0]:
            uid = p["uid"]
    db("DELETE FROM warns WHERE gid=? AND uid=?", (ctx.chat, uid))
    ctx.reply("✅ Warnings cleared.")


@cmd("setwarn", "group", admin=True)
def setwarn(ctx):
    if not ctx.args or not ctx.args[0].isdigit() or not 1 <= int(ctx.args[0]) <= 20:
        return ctx.usage("<1-20>  (warnings before removal)")
    gset(ctx.chat, "warnlimit", ctx.args[0])
    ctx.reply(f"✅ Members are removed after {ctx.args[0]} warnings.")


# ============================================================ group settings & info
def _setting(ctx, value, ok):
    r = rpc("call", fn="groupSettingUpdate", args=[ctx.chat, value])
    ctx.reply(ok if r is not None else "⚠️ WhatsApp refused that. Am I an admin?")


@cmd("close", "group", admin=True, botadmin=True, aliases=("mute", "lockchat"))
def close(ctx):
    _setting(ctx, "announcement", "🔒 Group closed. Only admins can send messages.")


@cmd("open", "group", admin=True, botadmin=True, aliases=("unmute",))
def open_(ctx):
    _setting(ctx, "not_announcement", "🔓 Group opened. Everyone can send messages.")


@cmd("lockgc", "group", admin=True, botadmin=True)
def lockgc(ctx):
    _setting(ctx, "locked", "🔐 Only admins can edit group info now.")


@cmd("unlockgc", "group", admin=True, botadmin=True)
def unlockgc(ctx):
    _setting(ctx, "unlocked", "🔓 Everyone can edit group info now.")


@cmd("approvejoin", "group", admin=True, botadmin=True)
def approvejoin(ctx):
    v = ctx.arg.lower()
    if v not in ("on", "off"):
        return ctx.usage("on|off  (admin approval for new members)")
    r = rpc("call", fn="groupJoinApprovalMode", args=[ctx.chat, v])
    ctx.reply(f"✅ Join approval {v}." if r is not None else "⚠️ WhatsApp refused that.")


@cmd("updategname", "group", admin=True, botadmin=True)
def updategname(ctx):
    if not ctx.arg:
        return ctx.usage("<new name>")
    r = rpc("call", fn="groupUpdateSubject", args=[ctx.chat, ctx.arg[:100]])
    ctx.reply("✅ Group name updated." if r is not None else "⚠️ Couldn't change it.")


@cmd("updategdesc", "group", admin=True, botadmin=True)
def updategdesc(ctx):
    if not ctx.arg:
        return ctx.usage("<new description>")
    r = rpc("call", fn="groupUpdateDescription", args=[ctx.chat, ctx.arg[:2000]])
    ctx.reply("✅ Description updated." if r is not None else "⚠️ Couldn't change it.")


@cmd("link", "group", botadmin=True, aliases=("grouplink",))
def link(ctx):
    code = rpc("call", fn="groupInviteCode", args=[ctx.chat])
    ctx.reply(f"🔗 https://chat.whatsapp.com/{code}" if code else "⚠️ Couldn't get the link.")


@cmd("revoke", "group", admin=True, botadmin=True, aliases=("resetlink",))
def revoke(ctx):
    code = rpc("call", fn="groupRevokeInvite", args=[ctx.chat])
    ctx.reply(f"♻️ Old link revoked.\n🔗 https://chat.whatsapp.com/{code}" if code else "⚠️ Couldn't revoke it.")


@cmd("invite", "group", admin=True, botadmin=True)
def invite(ctx):
    n = norm_number(ctx.arg)
    if len(n) < 7:
        return ctx.usage("<number with country code>")
    code = rpc("call", fn="groupInviteCode", args=[ctx.chat])
    if not code:
        return ctx.reply("⚠️ Couldn't get the link.")
    send_text(n, f"👋 {ctx.name} invited you to join {ctx.group.get('subject', 'a group')}:\nhttps://chat.whatsapp.com/{code}")
    ctx.reply(f"📨 Invite sent to {n}.")


@cmd("gjid", "group")
def gjid(ctx):
    ctx.reply(ctx.chat)


@cmd("ginfo", "group", aliases=("groupinfo",))
def ginfo(ctx):
    g = ctx.group
    admins = [p for p in g["participants"] if p["admin"]]
    made = time.strftime("%d %b %Y", time.gmtime(g["creation"])) if g.get("creation") else "unknown"
    ctx.reply(
        f"👥 *{g['subject']}*\n\n🆔 {g['id']}\n👑 Creator: {g.get('owner') or 'unknown'}\n📅 Created: {made}\n"
        f"👤 Members: {g['size']}  •  🛡️ Admins: {len(admins)}\n"
        f"💬 Messages: {'admins only' if g['announce'] else 'everyone'}\n✏️ Edit info: {'admins only' if g['restrict'] else 'everyone'}\n"
        f"🚪 Join approval: {'on' if g['joinApproval'] else 'off'}\n\n📜 {(g['desc'] or 'No description').strip()[:500]}")


@cmd("getgpp", "group")
def getgpp(ctx):
    r = rpc("getpp", jid=ctx.chat)
    if not r:
        return ctx.reply("This group has no profile picture (or it's hidden).")
    import base64
    ctx.file("image", base64.b64decode(r["b64"]), "image/jpeg", "group.jpg", ctx.group.get("subject", ""))


def _square_jpeg(data, size=640):
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert("RGB")
    w, h = im.size
    s = min(w, h)
    im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)).resize((size, size))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=90)
    return out.getvalue()


@cmd("setgpp", "group", admin=True, botadmin=True)
def setgpp(ctx):
    got = ctx.get_media(["image"], f"Reply to an image with {ctx.prefix}setgpp")
    if not got:
        return
    import base64
    r = rpc("call", fn="updateProfilePicture", args=[ctx.chat, {"$b64": base64.b64encode(_square_jpeg(got[0])).decode()}])
    ctx.reply("✅ Group picture updated." if r is not None else "⚠️ Couldn't update it.")


@cmd("poll", "group")
def poll(ctx):
    parts = [p.strip() for p in ctx.arg.split("|") if p.strip()]
    if len(parts) < 3 or len(parts) > 13:
        return ctx.usage("Question | option 1 | option 2 | ...")
    rpc("send", to=ctx.chat, kind="poll", name=parts[0][:200], values=[p[:100] for p in parts[1:]])


@cmd("delete", "group", aliases=("del",))
def delete(ctx):
    if not ctx.reply_to:
        return ctx.reply("Reply to the message you want deleted.")
    if not ctx.is_admin:
        return ctx.reply("🔒 Only group admins can use that.")
    r = rpc("delete", id=ctx.reply_to)
    if r is None:
        ctx.reply("⚠️ I couldn't delete that (I need to be admin, and the message must be recent).")


@cmd("exit", "group", admin=True, aliases=("leavegc",))
def exit_(ctx):
    ctx.reply("👋 Goodbye everyone!")
    time.sleep(1)
    rpc("call", fn="groupLeave", args=[ctx.chat])


@cmd("newgc", "group", owner=True, aliases=("creategroup",))
def newgc(ctx):
    if not ctx.arg:
        return ctx.usage("<group name>")
    r = rpc("call", fn="groupCreate", args=[ctx.arg[:100], [f"{ctx.sender}@s.whatsapp.net"]])
    if not r:
        return ctx.reply("⚠️ Couldn't create the group.")
    code = rpc("call", fn="groupInviteCode", args=[r.get("id")])
    ctx.reply(f"✅ Created *{ctx.arg}*" + (f"\n🔗 https://chat.whatsapp.com/{code}" if code else ""))


@cmd("join", "group", owner=True)
def join(ctx):
    m = re.search(r"chat\.whatsapp\.com/([A-Za-z0-9]+)", ctx.arg)
    if not m:
        return ctx.usage("<group invite link>")
    r = rpc("call", fn="groupAcceptInvite", args=[m.group(1)])
    ctx.reply("✅ Joined." if r is not None else "⚠️ Couldn't join (link revoked, full, or needs approval).")


# ---- timed open/close
_UNITS = {"s": 1, "sec": 1, "second": 1, "m": 60, "min": 60, "minute": 60, "h": 3600, "hr": 3600, "hour": 3600, "d": 86400, "day": 86400}


def _timed(ctx, key, verb):
    m = re.fullmatch(r"(\d+)\s*([a-z]+?)s?", ctx.arg.lower().strip())
    if not m or m.group(2) not in _UNITS:
        return ctx.usage("<number> <seconds|minutes|hours|days>")
    secs = int(m.group(1)) * _UNITS[m.group(2)]
    gset(ctx.chat, key, time.time() + secs)
    ctx.reply(f"⏱️ I'll {verb} the group in {core.fmt_time(secs)}.")


@cmd("closetime", "group", admin=True, botadmin=True)
def closetime(ctx):
    _timed(ctx, "closeat", "close")


@cmd("opentime", "group", admin=True, botadmin=True)
def opentime(ctx):
    _timed(ctx, "openat", "open")


@on_tick
def _timers():
    if not BAILEYS:
        return
    now = time.time()
    for r in db("SELECT gid,key,val FROM gset WHERE key IN ('closeat','openat')"):
        if float(r["val"]) <= now:
            db("DELETE FROM gset WHERE gid=? AND key=?", (r["gid"], r["key"]))
            closing = r["key"] == "closeat"
            if rpc("call", fn="groupSettingUpdate", args=[r["gid"], "announcement" if closing else "not_announcement"]) is not None:
                send_text(r["gid"], "🔒 Group closed (timer)." if closing else "🔓 Group opened (timer).")


# ---- activity
def _activity(ctx):
    rows = {r["uid"]: r for r in db("SELECT uid,n,last FROM gactivity WHERE gid=?", (ctx.chat,))}
    return rows


@cmd("listactive", "group")
def listactive(ctx):
    rows = sorted(_activity(ctx).values(), key=lambda r: -r["n"])[:15]
    if not rows:
        return ctx.reply("No activity recorded yet. I count messages from the moment I joined.")
    ids = {p["uid"]: p["id"] for p in _members(ctx)}
    jids = [ids[r["uid"]] for r in rows if r["uid"] in ids]
    ctx.reply("🔥 *Most active*\n\n" + "\n".join(f"{i + 1}. {tag(ids.get(r['uid'], r['uid']))} — {r['n']} msgs"
                                                  for i, r in enumerate(rows)), mentions=jids)


def _inactive(ctx):
    days = int(ctx.args[0]) if ctx.args and ctx.args[0].isdigit() else 7
    act = _activity(ctx)
    cut = time.time() - days * 86400
    return days, [p for p in _members(ctx) if not p["admin"] and p["uid"] != core.BOT_UID
                  and (p["uid"] not in act or act[p["uid"]]["last"] < cut)]


@cmd("listinactive", "group", admin=True)
def listinactive(ctx):
    days, ps = _inactive(ctx)
    if not ps:
        return ctx.reply(f"Everyone spoke in the last {days} days.")
    ctx.reply(f"😴 *Silent for {days}+ days* (counted since I joined)\n\n" + "\n".join(f"• {tag(p['id'])}" for p in ps[:60]),
              mentions=[p["id"] for p in ps[:60]])


@cmd("kickinactive", "group", admin=True, botadmin=True)
def kickinactive(ctx):
    days, ps = _inactive(ctx)
    if ctx.args[1:2] != ["confirm"]:
        return ctx.reply(f"⚠️ This removes {len(ps)} members who haven't spoken in {days} days "
                         f"(only counted since I joined).\nType {ctx.prefix}kickinactive {days} confirm")
    for i in range(0, len(ps), 5):
        rpc("call", fn="groupParticipantsUpdate", args=[ctx.chat, [p["id"] for p in ps[i:i + 5]], "remove"])
        time.sleep(1.5)
    ctx.reply(f"✅ Removed {len(ps)} inactive members.")


# ---- join requests
def _requests(ctx):
    r = rpc("call", fn="groupRequestParticipantsList", args=[ctx.chat])
    return [x.get("jid") or x.get("id") for x in (r or []) if isinstance(x, dict)]


@cmd("listrequests", "group", admin=True, botadmin=True)
def listrequests(ctx):
    j = _requests(ctx)
    ctx.reply("📋 Pending requests\n\n" + "\n".join(f"• {tag(x)}" for x in j) if j else "No pending join requests.", mentions=j)


@cmd("approveall", "group", admin=True, botadmin=True)
def approveall(ctx):
    j = _requests(ctx)
    if not j:
        return ctx.reply("No pending join requests.")
    rpc("call", fn="groupRequestParticipantsUpdate", args=[ctx.chat, j, "approve"])
    ctx.reply(f"✅ Approved {len(j)}.")


@cmd("disapproveall", "group", admin=True, botadmin=True)
def disapproveall(ctx):
    j = _requests(ctx)
    if not j:
        return ctx.reply("No pending join requests.")
    rpc("call", fn="groupRequestParticipantsUpdate", args=[ctx.chat, j, "reject"])
    ctx.reply(f"✅ Rejected {len(j)}.")


@cmd("vcf", "group", admin=True)
def vcf(ctx):
    ps = _members(ctx)
    card = "".join(f"BEGIN:VCARD\nVERSION:3.0\nFN:{(ctx.group.get('subject') or 'Group')[:20]} {i + 1}\n"
                   f"TEL;type=CELL;waid={p['uid']}:+{p['uid']}\nEND:VCARD\n" for i, p in enumerate(ps))
    ctx.file("document", card.encode(), "text/vcard", "group-contacts.vcf", f"📇 {len(ps)} contacts")


# ============================================================ WhatsApp account features (owner)
def _jid_arg(ctx):
    t = ctx.targets() if ctx.is_group else []
    if t:
        return t[0]
    n = norm_number(ctx.arg)
    if n:
        return f"{n}@s.whatsapp.net"
    return ctx.sender if not ctx.is_group else f"{ctx.sender}@s.whatsapp.net"


@cmd("getpp", "owner", aliases=("pp",))
def getpp(ctx):
    r = rpc("getpp", jid=_jid_arg(ctx))
    if not r:
        return ctx.reply("No profile picture found (it may be hidden).")
    import base64
    ctx.file("image", base64.b64decode(r["b64"]), "image/jpeg", "pp.jpg", "🖼️ Profile picture")


@cmd("setpp", "owner", owner=True, aliases=("setbotpp",))
def setpp(ctx):
    got = ctx.get_media(["image"], f"Reply to an image with {ctx.prefix}setpp")
    if not got:
        return
    import base64
    me_jid = f"{core.BOT_UID}@s.whatsapp.net"
    r = rpc("call", fn="updateProfilePicture", args=[me_jid, {"$b64": base64.b64encode(_square_jpeg(got[0])).decode()}])
    ctx.reply("✅ Profile picture updated." if r is not None else "⚠️ Couldn't update it.")


@cmd("vv", "owner", owner=True, aliases=("readviewonce",))
def vv(ctx):
    if not ctx.reply_to:
        return ctx.reply("Reply to a view-once photo, video or voice note with " + ctx.prefix + "vv")
    r = rpc("resend", id=ctx.reply_to, to=ctx.chat, caption="👁️ Unlocked")
    if r is None:
        ctx.reply("⚠️ I can't see that message. It must have arrived while I was online.")


@cmd("toviewonce", "owner", owner=True, aliases=("tovo",))
def toviewonce(ctx):
    got = ctx.get_media(["image", "video", "audio"], f"Reply to an image, video or audio with {ctx.prefix}toviewonce")
    if got:
        data, mime, m = got
        ctx.file(m["kind"], data, mime, m.get("filename") or "file", ctx.arg, viewOnce=True)


@cmd("tostatus", "owner", owner=True, aliases=("poststatus",))
def tostatus(ctx):
    m = ctx.media
    if m and m["kind"] in ("image", "video", "audio"):
        got = ctx.get_media()
        if not got:
            return
        import base64
        r = rpc("status", kind=m["kind"], b64=base64.b64encode(got[0]).decode(), mime=got[1], caption=ctx.arg, timeout=180)
    elif ctx.arg:
        r = rpc("status", kind="text", text=ctx.arg[:700])
    else:
        return ctx.reply(f"Reply to an image/video, or type text: {ctx.prefix}tostatus <text>")
    ctx.reply(f"✅ Posted to your status (visible to {r['audience']} contacts)." if r else "⚠️ Couldn't post the status.")


@cmd("savestatus", "owner", owner=True, aliases=("ss2",))
def savestatus(ctx):
    got = ctx.get_media(["image", "video", "audio"], "Reply to a status update (swipe right on it) with " + ctx.prefix + "savestatus")
    if got:
        data, mime, m = got
        ctx.file(m["kind"], data, mime, m.get("filename") or "status", "💾 Saved status")


# ---- owner toggles that need the gateway
GLOBAL = {
    "anticall": "Reject incoming calls",
    "alwaysonline": "Stay shown as online",
    "autorecording": "Show 'recording audio' when a message arrives",
    "antidelete": "Send you any message that someone deletes (only ones I saw)",
    "antiedit": "Send you the before/after of edited messages",
    "antiviewonce": "Send you view-once media people send me",
    "autostatus": "View everyone's status automatically",
    "autoreactstatus": "React 💚 to statuses automatically",
    "autobio": "Keep your About text updated with the bot's uptime",
}


def _global(name, desc):
    @cmd(name, "settings", owner=True)
    def _h(ctx):
        v = ctx.arg.lower()
        if v in ("on", "off"):
            set_setting(name, v)
            return ctx.reply(f"✅ {name}: {v}")
        ctx.reply(f"{name} is {get_setting(name, 'off')}\n{desc}\n{ctx.prefix}{name} on|off")
    return _h


for _n, _d in GLOBAL.items():
    _global(_n, _d)


_last_bio = [0]


@on_tick
def _autobio():
    if not BAILEYS or get_setting("autobio", "off") != "on" or time.time() - _last_bio[0] < 300:
        return
    _last_bio[0] = time.time()
    rpc("call", fn="updateProfileStatus", args=[f"🤖 {core.BOT_NAME} • up {core.fmt_time(time.time() - core.START)}"])
