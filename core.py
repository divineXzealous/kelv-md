"""Core: config, database, command registry, WhatsApp API helpers, Claude helper."""
import glob
import importlib
import json
import os
import re
import sqlite3
import threading
import time
from collections import OrderedDict, defaultdict, deque
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv

load_dotenv()

BOT_NAME = os.environ.get("BOT_NAME", "Kelvin MD")
OWNER_NAME = os.environ.get("OWNER_NAME", "Kelvin")
OWNER_NUMBER = re.sub(r"\D", "", os.environ.get("OWNER_NUMBER", ""))
DEFAULT_PREFIX = os.environ.get("PREFIX", "/")
REPO_URL = os.environ.get("REPO_URL", "")
VERSION = "3.0.0"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
PHONE_NUMBER_ID = os.environ.get("PHONE_NUMBER_ID", "")
DB_PATH = os.environ.get("DB_PATH", "bot.db")
GRAPH = "https://graph.facebook.com/v21.0"
# "cloud" = official WhatsApp Cloud API webhook; "baileys" = Node gateway (gateway/index.js) on a linked device
TRANSPORT = os.environ.get("TRANSPORT", "cloud").lower()
GW_URL = os.environ.get("GW_URL", "http://127.0.0.1:%s" % os.environ.get("GW_PORT", "3001"))
GW_SECRET = os.environ.get("GW_SECRET", "")
BOT_UID = ""   # the bot's own number, filled in when the gateway reports it
BOT_JIDS = set()

START = time.time()
WAT = timezone(timedelta(hours=1))
COIN = "🪙"

CAT_ORDER = [
    "ai", "anime", "chats", "converter", "download", "economy", "casino",
    "social", "games", "general", "tools", "group", "misc", "owner",
    "privacy", "religion", "search", "settings", "sticker", "utility",
]

LOGS = deque(maxlen=300)


def log(msg):
    line = f"{datetime.now(WAT).strftime('%d/%m %H:%M:%S')} {msg}"
    LOGS.append(line)
    print(line, flush=True)


# ---------------------------------------------------------------- text style
_SC = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ"))


def sc(text: str) -> str:
    """Convert text to small caps."""
    return "".join(_SC.get(c, c) for c in text.lower())


# ------------------------------------------------------------------ database
_db = sqlite3.connect(DB_PATH, check_same_thread=False)
_db.row_factory = sqlite3.Row
_lock = threading.RLock()
_tl = threading.local()  # remembers which command is running (for the ledger)

with _lock:
    _db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            id TEXT PRIMARY KEY, name TEXT, registered INTEGER DEFAULT 0,
            coins INTEGER DEFAULT 0, bank INTEGER DEFAULT 0, xp INTEGER DEFAULT 0,
            banned INTEGER DEFAULT 0, job TEXT DEFAULT 'none',
            inv TEXT DEFAULT '{}', cd TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS sudo(id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS reminders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user TEXT, due REAL, text TEXT);
        CREATE TABLE IF NOT EXISTS ledger(
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, uid TEXT, n INTEGER, why TEXT);
        CREATE TABLE IF NOT EXISTS usage(
            uid TEXT, day TEXT, cmd TEXT, n INTEGER DEFAULT 0, PRIMARY KEY(uid, day, cmd));
        CREATE TABLE IF NOT EXISTS media(
            msg_id TEXT PRIMARY KEY, uid TEXT, kind TEXT, media_id TEXT, mime TEXT,
            filename TEXT, caption TEXT, sha TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS filters(
            uid TEXT, kw TEXT, reply TEXT, PRIMARY KEY(uid, kw));
        CREATE TABLE IF NOT EXISTS schedules(
            id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT, hhmm TEXT, text TEXT, last TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS scores(
            uid TEXT, game TEXT, best INTEGER DEFAULT 0, wins INTEGER DEFAULT 0,
            plays INTEGER DEFAULT 0, PRIMARY KEY(uid, game));
        CREATE TABLE IF NOT EXISTS clans(
            name TEXT PRIMARY KEY, owner TEXT, treasury INTEGER DEFAULT 0, last_reward TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS clan_members(uid TEXT PRIMARY KEY, clan TEXT);
        CREATE TABLE IF NOT EXISTS market(
            id INTEGER PRIMARY KEY AUTOINCREMENT, seller TEXT, item TEXT, price INTEGER, qty INTEGER);
        CREATE TABLE IF NOT EXISTS bounties(
            id INTEGER PRIMARY KEY AUTOINCREMENT, target TEXT, placer TEXT, amount INTEGER);
        CREATE TABLE IF NOT EXISTS lottery(uid TEXT PRIMARY KEY, tickets INTEGER);
        CREATE TABLE IF NOT EXISTS sticker_cmds(sha TEXT PRIMARY KEY, cmd TEXT);
        CREATE TABLE IF NOT EXISTS gset(gid TEXT, key TEXT, val TEXT, PRIMARY KEY(gid,key));
        CREATE TABLE IF NOT EXISTS warns(gid TEXT, uid TEXT, n INTEGER DEFAULT 0, PRIMARY KEY(gid,uid));
        CREATE TABLE IF NOT EXISTS gactivity(gid TEXT, uid TEXT, n INTEGER DEFAULT 0, last REAL, PRIMARY KEY(gid,uid));
        """
    )
    if "meta" not in [r["name"] for r in _db.execute("PRAGMA table_info(users)")]:
        _db.execute("ALTER TABLE users ADD COLUMN meta TEXT DEFAULT '{}'")
    _db.commit()


def db(sql, params=()):
    with _lock:
        cur = _db.execute(sql, params)
        _db.commit()
        return [dict(r) for r in cur.fetchall()]


def get_user(uid, name=None):
    rows = db("SELECT * FROM users WHERE id=?", (uid,))
    if not rows:
        db("INSERT INTO users(id,name) VALUES(?,?)", (uid, name or uid))
        rows = db("SELECT * FROM users WHERE id=?", (uid,))
    elif name and name != rows[0]["name"] and not json.loads(rows[0].get("meta") or "{}").get("custom_name"):
        db("UPDATE users SET name=? WHERE id=?", (name, uid))
        rows[0]["name"] = name
    return rows[0]


def user_exists(uid):
    return bool(db("SELECT 1 FROM users WHERE id=?", (uid,)))


def update_user(uid, **fields):
    sets = ", ".join(f"{k}=?" for k in fields)
    db(f"UPDATE users SET {sets} WHERE id=?", (*fields.values(), uid))


def get_meta(uid):
    return json.loads(get_user(uid).get("meta") or "{}")


def set_meta(uid, **kv):
    m = get_meta(uid)
    for k, v in kv.items():
        if v is None:
            m.pop(k, None)
        else:
            m[k] = v
    update_user(uid, meta=json.dumps(m))
    return m


def add_coins(uid, n, why=None):
    n = int(n)
    db("UPDATE users SET coins=coins+? WHERE id=?", (n, uid))
    if n:
        db("INSERT INTO ledger(ts,uid,n,why) VALUES(?,?,?,?)",
           (time.time(), uid, n, why or getattr(_tl, "cmd", "") or "misc"))


def add_xp(uid, n):
    db("UPDATE users SET xp=xp+? WHERE id=?", (int(n), uid))


def level_of(xp):
    return xp // 100 + 1


def bonus(uid):
    """Income multiplier from upgrades, prestige and premium."""
    m = get_meta(uid)
    b = 1 + 0.05 * m.get("power", 0) + 0.10 * m.get("prestige", 0)
    if m.get("premium_until", 0) > time.time():
        b += 0.5
    if m.get("potion_until", 0) > time.time():
        b += 0.5
    b += 0.02 * len(m.get("wearing", []))
    return b


def get_setting(key, default=None):
    rows = db("SELECT v FROM settings WHERE k=?", (key,))
    return rows[0]["v"] if rows else default


def set_setting(key, value):
    db("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
       (key, str(value)))


def cooldown(uid, key, secs):
    """Return seconds left if on cooldown; otherwise start it and return 0."""
    cd = json.loads(get_user(uid)["cd"])
    now = time.time()
    left = cd.get(key, 0) + secs - now
    if left > 0:
        return int(left) + 1
    cd[key] = now
    update_user(uid, cd=json.dumps(cd))
    return 0


def fmt_time(secs):
    h, r = divmod(int(secs), 3600)
    m, s = divmod(r, 60)
    return " ".join(p for p in (f"{h}h" if h else "", f"{m}m" if m else "", f"{s}s" if s or not (h or m) else "") if p)


def norm_number(s):
    return re.sub(r"\D", "", s or "")


def today():
    return datetime.now(WAT).strftime("%Y-%m-%d")


def is_owner(uid):
    if (OWNER_NUMBER and uid == OWNER_NUMBER) or (BOT_UID and uid == BOT_UID):
        return True
    return bool(db("SELECT 1 FROM sudo WHERE id=?", (uid,)))


def parse_amount(ctx, raw, available):
    raw = (raw or "").lower()
    if raw == "all":
        n = available
    else:
        try:
            n = int(raw)
        except ValueError:
            ctx.reply("Enter a valid amount, e.g. 100 or all.")
            return None
    if n <= 0:
        ctx.reply("Amount must be more than 0.")
        return None
    if n > available:
        ctx.reply(f"You only have {available} {COIN}.")
        return None
    return n


def track(uid, cmd):
    for day in (today(), "all"):
        db("INSERT INTO usage(uid,day,cmd,n) VALUES(?,?,?,1) "
           "ON CONFLICT(uid,day,cmd) DO UPDATE SET n=n+1", (uid, day, cmd))


def usage_count(uid, cmds, day="all"):
    if isinstance(cmds, str):
        cmds = [cmds]
    q = ",".join("?" * len(cmds))
    r = db(f"SELECT COALESCE(SUM(n),0) AS n FROM usage WHERE uid=? AND day=? AND cmd IN ({q})", (uid, day, *cmds))
    return r[0]["n"]


def record_score(uid, game, score=0, win=False):
    db("INSERT INTO scores(uid,game,best,wins,plays) VALUES(?,?,?,?,1) "
       "ON CONFLICT(uid,game) DO UPDATE SET best=MAX(best,excluded.best), "
       "wins=wins+excluded.wins, plays=plays+1", (uid, game, int(score), 1 if win else 0))


# -------------------------------------------------------------------- Claude
_client = None
HISTORY = defaultdict(lambda: deque(maxlen=20))


def chat_system(uid=None):
    s = (f"You are {BOT_NAME}, a friendly assistant chatting on WhatsApp. "
         "Keep replies short and conversational, avoid heavy formatting, "
         "and reply in the language the person writes in.")
    if uid:
        lang = get_meta(uid).get("lang")
        if lang:
            s += f" The person prefers replies in {lang}."
    return s


GROQ_KEY = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
GROQ_VISION_MODEL = os.environ.get("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")


def _groq(prompt, system, max_tokens, history, images):
    import base64
    msgs = [{"role": "system", "content": system or chat_system()}]
    msgs += [m for m in (history or []) if m["role"] in ("user", "assistant")]
    if images:
        content = [{"type": "image_url", "image_url": {"url": f"data:{m};base64,{base64.b64encode(b).decode()}"}}
                   for b, m in images[:1]]
        content.append({"type": "text", "text": prompt})
    else:
        content = prompt
    msgs.append({"role": "user", "content": content})
    r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=60,
                      headers={"Authorization": f"Bearer {GROQ_KEY}"},
                      json={"model": GROQ_VISION_MODEL if images else GROQ_MODEL, "messages": msgs,
                            "max_tokens": max_tokens})
    if r.status_code == 429:
        raise RuntimeError("Groq rate limit reached")
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()


def claude(prompt, system=None, max_tokens=700, history=None, images=None):
    """Ask the AI (Groq when GROQ_API_KEY is set, otherwise Claude). images = list of (bytes, mime)."""
    global _client
    if GROQ_KEY:
        return _groq(prompt, system, max_tokens, history, images)
    if _client is None:
        from anthropic import Anthropic
        _client = Anthropic()
    msgs = list(history or [])
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    if images:
        import base64
        content = [{"type": "image", "source": {"type": "base64", "media_type": m,
                                                "data": base64.b64encode(b).decode()}} for b, m in images]
        content.append({"type": "text", "text": prompt})
    else:
        content = prompt
    msgs.append({"role": "user", "content": content})
    r = _client.messages.create(model=MODEL, max_tokens=max_tokens,
                                system=system or chat_system(), messages=msgs)
    return r.content[0].text.strip()


def chat(uid, text):
    h = HISTORY[uid]
    try:
        reply = claude(text, chat_system(uid), max_tokens=600, history=list(h))
    except Exception as e:
        log(f"Claude error: {e}")
        return "Sorry, I hit a problem. Please try again in a moment."
    h.append({"role": "user", "content": text})
    h.append({"role": "assistant", "content": reply})
    return reply



# ------------------------------------------------------------------ WhatsApp
def _auth():
    return {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}


def _post(payload):
    try:
        r = requests.post(f"{GRAPH}/{PHONE_NUMBER_ID}/messages", headers=_auth(),
                          json={"messaging_product": "whatsapp", **payload}, timeout=20)
    except requests.RequestException as e:  # a failed send must never crash a command
        log(f"WhatsApp send failed: {type(e).__name__}")
        return False
    if not r.ok:
        log(f"WhatsApp send error {r.status_code}: {r.text[:200]}")
    return r.ok


def rpc(op, timeout=60, **kw):
    """Call the Baileys gateway. Returns the decoded JSON result, or None on failure."""
    try:
        r = requests.post(f"{GW_URL}/rpc", json={"op": op, **kw}, timeout=timeout,
                          headers={"x-secret": GW_SECRET})
        j = r.json()
    except Exception as e:
        log(f"gateway {op} failed: {type(e).__name__}")
        return None
    if not j.get("ok"):
        log(f"gateway {op} error: {str(j.get('error'))[:200]}")
        return None
    return j.get("result", True)


def _chunks(text, limit=3800):
    out, cur = [], ""
    for para in text.split("\n\n"):
        if len(para) > limit:
            if cur:
                out.append(cur)
                cur = ""
            out += [para[i:i + limit] for i in range(0, len(para), limit)]
        elif cur and len(cur) + len(para) + 2 > limit:
            out.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        out.append(cur)
    return out


def send_text(to, text, mentions=None, quoted=None):
    for i, c in enumerate(_chunks(str(text))):
        if TRANSPORT == "baileys":
            rpc("send", to=to, text=c, mentions=mentions or [], quoted=quoted if i == 0 else None)
        else:
            _post({"to": to, "type": "text", "text": {"body": c}})


def send_image(to, url, caption=""):
    if TRANSPORT == "baileys":
        return rpc("send", to=to, kind="image", url=url, caption=caption[:1000])
    _post({"to": to, "type": "image", "image": {"link": url, "caption": caption[:1000]}})


def download_media(media_id):
    """Fetch a media file the user sent. Returns (bytes, mime)."""
    if TRANSPORT == "baileys":
        import base64
        r = rpc("download", id=media_id, timeout=120)
        if not r:
            raise RuntimeError("gateway could not download the media")
        return base64.b64decode(r["b64"]), r.get("mime", "")
    info = requests.get(f"{GRAPH}/{media_id}", headers=_auth(), timeout=20)
    info.raise_for_status()
    j = info.json()
    r = requests.get(j["url"], headers=_auth(), timeout=90)
    r.raise_for_status()
    return r.content, j.get("mime_type", "")


def upload_media(data, mime, filename="file"):
    r = requests.post(f"{GRAPH}/{PHONE_NUMBER_ID}/media", headers=_auth(),
                      data={"messaging_product": "whatsapp", "type": mime},
                      files={"file": (filename, data, mime)}, timeout=180)
    r.raise_for_status()
    return r.json()["id"]


def send_file(to, kind, data, mime, filename="file", caption="", mentions=None, **opts):
    """kind: image | video | audio | document | sticker"""
    if TRANSPORT == "baileys":
        import base64
        return rpc("send", to=to, kind=kind, b64=base64.b64encode(data).decode(), mime=mime,
                   filename=filename, caption=caption[:1000], mentions=mentions or [], timeout=180, **opts)
    obj = {"id": upload_media(data, mime, filename)}
    if kind in ("image", "video", "document") and caption:
        obj["caption"] = caption[:1000]
    if kind == "document":
        obj["filename"] = filename
    return _post({"to": to, "type": kind, kind: obj})


def mark_read(msg_id, typing=False):
    if TRANSPORT == "baileys":
        return rpc("read", id=msg_id, typing=typing)
    p = {"status": "read", "message_id": msg_id}
    if typing:
        p["typing_indicator"] = {"type": "text"}
    _post(p)


def react(to, msg_id, emoji):
    if TRANSPORT == "baileys":
        return rpc("react", id=msg_id, emoji=emoji)
    _post({"to": to, "type": "reaction", "reaction": {"message_id": msg_id, "emoji": emoji}})


# --------------------------------------------------------------------- media
def store_media(row):
    db("INSERT OR REPLACE INTO media(msg_id,uid,kind,media_id,mime,filename,caption,sha,ts) "
       "VALUES(:msg_id,:uid,:kind,:media_id,:mime,:filename,:caption,:sha,:ts)", row)


TEXTS = OrderedDict()  # recent text messages by id, so replies can use the quoted text


def remember_text(msg_id, text):
    TEXTS[msg_id] = text
    while len(TEXTS) > 2000:
        TEXTS.popitem(last=False)


# ------------------------------------------------------------------ commands
COMMANDS = {}
CATEGORY = {}


class Command:
    def __init__(self, name, cat, fn, owner, reg, group=False, admin=False, botadmin=False):
        self.name, self.cat, self.fn, self.owner, self.reg = name, cat, fn, owner, reg
        self.group, self.admin, self.botadmin = group, admin, botadmin


def command(name, cat, aliases=(), owner=False, reg=False, group=False, admin=False, botadmin=False):
    """group: only in groups. admin: group admins (or the owner) only. botadmin: the bot must be an admin."""
    def deco(fn):
        c = Command(name, cat, fn, owner, reg, group or admin or botadmin, admin, botadmin)
        for n in (name, *aliases):
            if n in COMMANDS:
                raise ValueError(f"Duplicate command: {n}")
            COMMANDS[n] = c
            CATEGORY.setdefault(cat, []).append(n)
        return fn
    return deco


class Ctx:
    def __init__(self, sender, name, text, cmd, arg, prefix, msg_id=None, reply_to=None, own_media=None):
        self.sender, self.name, self.text = sender, name, text
        self.cmd, self.arg, self.prefix = cmd, arg, prefix
        self.args = arg.split()
        self.msg_id, self.reply_to, self.own_media = msg_id, reply_to, own_media
        self.t0 = time.time()
        self._media = False
        self.chat, self.is_group = sender, False   # where replies go
        self.mentions, self.quoted_sender, self.bot_mentioned = [], None, False
        self._gm = None

    @property
    def user(self):
        return get_user(self.sender)

    @property
    def quoted(self):
        return TEXTS.get(self.reply_to) if self.reply_to else None

    @property
    def media(self):
        """Media attached to this message, the message replied to, or the user's last upload (10 min)."""
        if self._media is False:
            row = self.own_media
            if not row and self.reply_to:
                r = db("SELECT * FROM media WHERE msg_id=?", (self.reply_to,))
                row = r[0] if r else None
            if not row:
                r = db("SELECT * FROM media WHERE uid=? AND ts>? ORDER BY ts DESC LIMIT 1",
                       (self.sender, time.time() - 600))
                row = r[0] if r else None
            self._media = row
        return self._media

    def get_media(self, kinds=None, hint=None):
        """Download the relevant media. Replies with help and returns None if there is none."""
        m = self.media
        if not m or (kinds and m["kind"] not in kinds):
            want = "/".join(kinds) if kinds else "file"
            self.reply(hint or f"Send or reply to a {want} with {self.prefix}{self.cmd}")
            return None
        try:
            data, mime = download_media(m["media_id"])
        except Exception as e:
            log(f"media download failed: {e}")
            self.reply("I couldn't download that file. Please send it again.")
            return None
        return data, (mime or m["mime"] or ""), m

    def reply(self, text, mentions=None):
        send_text(self.chat, text, mentions=mentions, quoted=self.msg_id if self.is_group else None)

    def image(self, url, caption=""):
        send_image(self.chat, url, caption)

    def file(self, kind, data, mime, filename="file", caption="", **opts):
        send_file(self.chat, kind, data, mime, filename, caption, **opts)

    # ---- group helpers (baileys transport only)
    @property
    def group(self):
        """Group metadata dict (cached 45s) or None outside groups."""
        if not self.is_group:
            return None
        if self._gm is None:
            self._gm = group_meta(self.chat) or {}
        return self._gm

    @property
    def is_admin(self):
        if is_owner(self.sender):
            return True
        g = self.group or {}
        return any(p["uid"] == self.sender and p.get("admin") for p in g.get("participants", []))

    @property
    def bot_admin(self):
        return bool((self.group or {}).get("me_admin"))

    def targets(self):
        """JIDs the command refers to: @mentions, else the replied-to sender, else numbers typed as arguments."""
        out = list(self.mentions)
        if not out and self.quoted_sender:
            out = [self.quoted_sender]
        if not out:
            g = self.group or {}
            for a in self.args:
                n = norm_number(a)
                if len(n) >= 7:
                    hit = [p["id"] for p in g.get("participants", []) if p["uid"] == n]
                    out.append(hit[0] if hit else f"{n}@s.whatsapp.net")
        return list(dict.fromkeys(out))

    def usage(self, s):
        self.reply(f"Usage: {self.prefix}{self.cmd} {s}")


chat_reply = chat
_GM = {}


def group_meta(chat, fresh=False):
    c = _GM.get(chat)
    if c and not fresh and time.time() - c[0] < 45:
        return c[1]
    m = rpc("group_meta", jid=chat)
    if m:
        _GM[chat] = (time.time(), m)
    return m


def gget(gid, key, default=None):
    r = db("SELECT val FROM gset WHERE gid=? AND key=?", (gid, key))
    return r[0]["val"] if r else default


def gset(gid, key, val):
    db("INSERT INTO gset(gid,key,val) VALUES(?,?,?) ON CONFLICT(gid,key) DO UPDATE SET val=excluded.val",
       (gid, key, str(val)))


GUARDS = []   # fn(ctx, text, media) -> True when it consumed the message (group moderation)


def guard(fn):
    GUARDS.append(fn)
    return fn


# ------------------------------------------------------------------ sessions
# A session routes the user's plain (non-command) messages to a game or dialog.
SESSIONS = {}
SESSION_TTL = 1800


def start_session(uid, name, fn, state=None):
    SESSIONS[uid] = {"name": name, "fn": fn, "state": state if state is not None else {}, "ts": time.time()}
    return SESSIONS[uid]


def end_session(uid):
    SESSIONS.pop(uid, None)


# ------------------------------------------------------------------- hooks
TICKS = []


def on_tick(fn):
    TICKS.append(fn)
    return fn


_URL = re.compile(r"(https?://|www\.)\S+", re.I)
_SPAM = defaultdict(lambda: deque(maxlen=8))
DEFAULT_BADWORDS = "fuck,shit,bitch,asshole,bastard,dick,pussy,nigga,whore,slut"


def _spam(uid):
    d = _SPAM[uid]
    now = time.time()
    d.append(now)
    return len(d) >= 6 and now - d[0] < 8


def _signal(sender, msg_id):
    """Read receipts, typing indicator and auto reaction (owner-controlled toggles)."""
    if get_setting("autoread", "off") == "on" or get_setting("autotyping", "off") == "on":
        mark_read(msg_id, typing=get_setting("autotyping", "off") == "on")
    if get_setting("autoreact", "off") == "on":
        import random
        react(sender, msg_id, random.choice(["👍", "❤️", "🔥", "😂", "👏", "✨"]))


def _filter_reply(uid, text):
    low = text.lower()
    for r in db("SELECT kw,reply FROM filters WHERE uid IN (?,?)", (uid, "*")):
        if re.search(rf"(?<!\w){re.escape(r['kw'])}(?!\w)", low):
            return r["reply"]
    return None


def handle(sender, name, text, msg_id=None, reply_to=None, media=None, chat=None, is_group=False,
           mentions=(), quoted_sender=None, bot_mentioned=False):
    chat = chat or sender
    owner = is_owner(sender)
    u = get_user(sender, name)
    if u["banned"] and not owner:
        return
    prefix = get_setting("prefix", DEFAULT_PREFIX)
    text = (text or "").strip()
    if msg_id:
        remember_text(msg_id, text)
        _signal(sender, msg_id)

    def mk(cmd_, arg_):
        c = Ctx(sender, name, text, cmd_, arg_, prefix, msg_id, reply_to, media)
        c.chat, c.is_group, c.mentions = chat, is_group, list(mentions)
        c.quoted_sender, c.bot_mentioned = quoted_sender, bot_mentioned
        return c

    if is_group:
        db("INSERT INTO gactivity(gid,uid,n,last) VALUES(?,?,1,?) ON CONFLICT(gid,uid) "
           "DO UPDATE SET n=n+1,last=excluded.last", (chat, sender, time.time()))
        if gget(chat, "banned") == "1" and not owner:
            return
        gctx = mk("", text)
        for g in GUARDS:
            try:
                if g(gctx, text, media):
                    return
            except Exception as e:
                log(f"Guard error in {getattr(g, '__name__', g)}: {e!r}")

    if not owner:
        if get_setting("mode", "public") == "private":
            return
        if not is_group:
            if get_setting("pmblocker", "off") == "on" and not u["registered"] \
                    and not text.lower().startswith(f"{prefix}register"):
                return
            if get_setting("antispam", "off") == "on" and _spam(sender):
                if get_setting("autoblock", "off") == "on":
                    if TRANSPORT == "baileys":
                        rpc("call", fn="updateBlockStatus", args=[sender, "block"])
                    else:
                        try:
                            requests.post(f"{GRAPH}/{PHONE_NUMBER_ID}/block_users", headers=_auth(), timeout=15,
                                          json={"messaging_product": "whatsapp", "block_users": [{"user": sender}]})
                        except Exception:
                            pass
                return
            if media and get_setting("antimedia", "off") == "on":
                return send_text(chat, "🚫 Media isn't accepted right now.")
            if text and get_setting("antilink", "off") == "on" and _URL.search(text):
                return send_text(chat, "🚫 Links aren't allowed here.")
            if text and get_setting("antibadword", "off") == "on":
                words = get_setting("badwords", DEFAULT_BADWORDS).split(",")
                if any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text.lower()) for w in words if w):
                    return send_text(chat, "⚠️ Please keep it respectful.")

    is_cmd = bool(text) and text.startswith(prefix)

    if not is_cmd:
        sess = SESSIONS.get(sender)
        if sess and text:
            if time.time() - sess["ts"] > SESSION_TTL:
                end_session(sender)
            elif text.lower() in ("quit", "exit", "stop", "end"):
                end_session(sender)
                return send_text(chat, "🛑 Game ended.")
            else:
                sess["ts"] = time.time()
                ctx = mk(sess["name"], text)
                try:
                    return sess["fn"](ctx, sess, text)
                except Exception as e:
                    log(f"Session error in {sess['name']}: {e!r}")
                    end_session(sender)
                    return send_text(chat, "⚠️ The game hit a problem and was closed.")
        if media and not text:
            if is_group:
                return
            return send_text(chat, f"📎 Got your {media['kind']}. Reply to it with a command, "
                                     f"e.g. {prefix}menu converter or {prefix}menu sticker.")
        if not text:
            return
        hit = _filter_reply(sender, text)
        if hit:
            return send_text(chat, hit)
        if is_group and not bot_mentioned:
            return
        if get_setting("chatbot", "on" if TRANSPORT == "cloud" else "off") == "on" \
                and not get_meta(sender).get("muted"):
            send_text(chat, chat_reply(sender, text))
        return

    body = text[len(prefix):].strip()
    if not body:
        return
    parts = body.split(None, 1)
    name_ = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    ctx = mk(name_, arg)
    if not arg and ctx.quoted:  # replying to a text message uses that text as the input
        ctx.arg = ctx.quoted
        ctx.args = ctx.arg.split()
    cmd = COMMANDS.get(name_)
    if not cmd:
        return ctx.reply(f"Unknown command. Type {prefix}menu to see what I can do.")
    if cmd.owner and not owner:
        return ctx.reply("🔒 That command is for the owner only.")
    if cmd.group:
        if not is_group:
            return ctx.reply("👥 That command only works in groups.")
        if cmd.admin and not ctx.is_admin:
            return ctx.reply("🔒 Only group admins can use that.")
        if cmd.botadmin and not ctx.bot_admin:
            return ctx.reply("⚠️ Make me a group admin first, then try again.")
    if cmd.reg:
        if not u["registered"]:
            return ctx.reply(f"Register first with {prefix}register")
        if json.loads(u.get("meta") or "{}").get("econban"):
            return ctx.reply("🚫 You're banned from the economy.")
    _tl.cmd = name_
    try:
        cmd.fn(ctx)
        track(sender, name_)
    except Exception as e:
        log(f"Error in {prefix}{name_}: {e!r}")
        ctx.reply("⚠️ Something went wrong with that command. Try again in a moment.")
    finally:
        _tl.cmd = ""


# ----------------------------------------------------------------- scheduler
def _scheduler():
    while True:
        time.sleep(15)
        try:
            with _lock:
                due = db("SELECT * FROM reminders WHERE due<=?", (time.time(),))
                for r in due:
                    db("DELETE FROM reminders WHERE id=?", (r["id"],))
            for r in due:
                send_text(r["user"], f"⏰ Reminder: {r['text']}")
            hhmm = datetime.now(WAT).strftime("%H:%M")
            day = today()
            for s in db("SELECT * FROM schedules WHERE hhmm<=? AND last<>?", (hhmm, day)):
                db("UPDATE schedules SET last=? WHERE id=?", (day, s["id"]))
                send_text(s["uid"], f"📅 {s['text']}")
            for fn in TICKS:
                try:
                    fn()
                except Exception as e:
                    log(f"Tick error in {getattr(fn, '__name__', fn)}: {e!r}")
        except Exception as e:
            log(f"Scheduler error: {e!r}")


def start_scheduler():
    threading.Thread(target=_scheduler, daemon=True).start()


def load_plugins():
    here = os.path.dirname(os.path.abspath(__file__))
    for f in sorted(glob.glob(os.path.join(here, "plugin_*.py"))):
        importlib.import_module(os.path.basename(f)[:-3])
