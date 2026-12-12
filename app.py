import os
import threading
import time

from flask import Flask, request

import core

core.load_plugins()
core.start_scheduler()

TRANSPORT = core.TRANSPORT
VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "") if TRANSPORT == "baileys" else os.environ["VERIFY_TOKEN"]
app = Flask(__name__)
if TRANSPORT == "baileys":
    import gw
    app.register_blueprint(gw.bp)
seen_ids = []

MEDIA_KINDS = ("image", "video", "audio", "document", "sticker")


def _run(*args):
    try:
        core.handle(*args)
    except Exception as e:
        core.log(f"Handler error: {e!r}")


def _parse(msg):
    """Return (text, media_row_or_None) for an incoming message."""
    kind = msg.get("type")
    if kind == "text":
        return msg["text"]["body"], None
    if kind in MEDIA_KINDS:
        m = msg[kind]
        row = {
            "msg_id": msg["id"], "uid": msg["from"], "kind": kind, "media_id": m["id"],
            "mime": m.get("mime_type", ""), "filename": m.get("filename", ""),
            "caption": m.get("caption", ""), "sha": m.get("sha256", ""), "ts": time.time(),
        }
        core.store_media(row)
        text = m.get("caption", "")
        if kind == "sticker":  # a sticker can be bound to a command with the setstickercmd command
            bound = core.db("SELECT cmd FROM sticker_cmds WHERE sha=?", (row["sha"],))
            if bound:
                text = core.get_setting("prefix", core.DEFAULT_PREFIX) + bound[0]["cmd"]
        return text, row
    return None, None


@app.get("/webhook")
def verify():
    if VERIFY_TOKEN and (
        request.args.get("hub.mode") == "subscribe"
        and request.args.get("hub.verify_token") == VERIFY_TOKEN
    ):
        return request.args.get("hub.challenge", ""), 200
    return "Forbidden", 403


@app.post("/webhook")
def incoming():
    data = request.get_json(silent=True) or {}
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            names = {c.get("wa_id"): c.get("profile", {}).get("name") for c in value.get("contacts", [])}
            for msg in value.get("messages", []):
                if msg["id"] in seen_ids:
                    continue
                seen_ids.append(msg["id"])
                del seen_ids[:-500]
                sender = msg["from"]
                name = names.get(sender) or sender
                text, row = _parse(msg)
                if text is None:
                    if msg.get("type") != "reaction":
                        core.send_text(sender, "I can read text, images, audio, video, documents and stickers.")
                    continue
                reply_to = (msg.get("context") or {}).get("id")
                threading.Thread(target=_run, args=(sender, name, text, msg["id"], reply_to, row),
                                 daemon=True).start()
    return "ok", 200


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)))
