"""Receiver for the Baileys gateway (gateway/index.js). Active when TRANSPORT=baileys."""
import hmac
import threading
import time
from collections import defaultdict

from flask import Blueprint, jsonify, request

import core

bp = Blueprint("gw", __name__)
HANDLERS = defaultdict(list)
_seen = []

CONFIG_KEYS = ("autoread", "autotyping", "autorecording", "alwaysonline", "anticall", "autostatus",
               "autoreactstatus", "antiviewonce", "antidelete")


def on_event(kind):
    """Register fn(event_dict) for a gateway event: participants, delete, call, status, viewonce..."""
    def deco(fn):
        HANDLERS[kind].append(fn)
        return fn
    return deco


def _ok():
    return bool(core.GW_SECRET) and hmac.compare_digest(request.headers.get("x-secret", ""), core.GW_SECRET)


def _guard(fn, *a):
    try:
        fn(*a)
    except Exception as e:
        core.log(f"gateway handler error: {e!r}")


def _message(ev):
    media = ev.get("media")
    text = ev.get("text") or ""
    row = None
    if media:
        row = {"msg_id": ev["id"], "uid": ev["sender"], "kind": media["kind"], "media_id": ev["id"],
               "mime": media.get("mime", ""), "filename": media.get("filename", ""),
               "caption": media.get("caption", ""), "sha": media.get("sha", ""), "ts": time.time()}
        core.store_media(row)
        if media["kind"] == "sticker":
            bound = core.db("SELECT cmd FROM sticker_cmds WHERE sha=?", (row["sha"],))
            if bound:
                text = core.get_setting("prefix", core.DEFAULT_PREFIX) + bound[0]["cmd"]
    if ev.get("reply_to") and ev.get("quoted_text") and ev["reply_to"] not in core.TEXTS:
        core.remember_text(ev["reply_to"], ev["quoted_text"])
    for fn in HANDLERS["message"]:
        _guard(fn, ev)
    if not text and not row:
        return
    core.handle(ev["sender"], ev.get("name") or ev["sender"], text, ev["id"], ev.get("reply_to"), row,
                chat=ev["chat"], is_group=bool(ev.get("isGroup")), mentions=ev.get("mentions") or [],
                quoted_sender=ev.get("quoted_sender"), bot_mentioned=bool(ev.get("bot_mentioned")))


@bp.post("/gw/event")
def event():
    if not _ok():
        return "Forbidden", 403
    ev = request.get_json(silent=True) or {}
    kind = ev.get("type")
    if kind == "ready":
        core.BOT_UID = ev.get("uid", "")
        core.BOT_JIDS = set(ev.get("jids") or [])
        core.log(f"gateway ready as {core.BOT_UID}")
    elif kind == "message":
        if ev["id"] in _seen:
            return "dup", 200
        _seen.append(ev["id"])
        del _seen[:-800]
        threading.Thread(target=_guard, args=(_message, ev), daemon=True).start()
    else:
        for fn in HANDLERS[kind]:
            threading.Thread(target=_guard, args=(fn, ev), daemon=True).start()
    return "ok", 200


@bp.get("/gw/config")
def config():
    if not _ok():
        return "Forbidden", 403
    cfg = {k: core.get_setting(k, "off") == "on" for k in CONFIG_KEYS}
    cfg["prefix"] = core.get_setting("prefix", core.DEFAULT_PREFIX)
    return jsonify(cfg)
