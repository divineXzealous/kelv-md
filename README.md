# Kelvin MD: WhatsApp bot (Cloud API + Claude)

## Run it
1. `pip install -r requirements.txt` and install **ffmpeg** (`apt install ffmpeg`). ffmpeg is needed for audio/video/sticker-from-video commands.
2. Copy `.env.example` to `.env` and fill it in.
3. `python app.py`, expose with ngrok or deploy with `gunicorn app:app --workers 1 --threads 8`.
   Use ONE worker: games, duels and sessions are held in memory.
4. In Meta's WhatsApp configuration set the webhook to `https://your-host/webhook` and subscribe to `messages`.
5. Message the bot `/menu`. Owner commands work from OWNER_NUMBER.

## How things work
- Plain messages go to Claude. Messages starting with the prefix are commands.
- Reply to any image/audio/video/sticker with a command (e.g. `/sticker`, `/bass`, `/ocr`). Replying to text uses that text as the input.
- Plugins are the `plugin_*.py` files; drop a new one in and it loads automatically.
- WhatsApp only lets a bot message people who wrote to it in the last 24 hours (affects duel/marry alerts, forward, reminders).

## Not included (and why)
- Group admin commands (kick, tagall, welcome, antilink in groups...), status/story commands, view-once, profile-picture commands, anticall/alwaysonline/antidelete/antiedit:
  the official Cloud API doesn't expose them. They need an unofficial WhatsApp Web library (Baileys), which can get the number banned.
- Downloaders for YouTube/TikTok/Instagram/Spotify/Twitter/etc.: copyright and platform-terms problems. `/play` and `/video` return YouTube links instead.
- `lyrics` sends a Genius link (lyrics are copyrighted); `apk` links to Google Play; `gsmarena`, `igstalk`, `ytstalk` need scraping that isn't reliable.


## Baileys mode (`@itsliaaa/baileys`)

Adds the group, status, view-once, anticall, antidelete and profile commands that the Cloud API can't do.
`gateway/index.js` owns the WhatsApp connection and talks to the same Python bot over localhost, so all commands work in both modes.

1. Install Node 20+ and Python 3.10+, then `pip install -r requirements.txt` and `npm install`.
2. In `.env` set `TRANSPORT=baileys`, `PAIR_NUMBER=<bot number>`, `OWNER_NUMBER=<your number>`, `ANTHROPIC_API_KEY`.
3. `npm start` (this also launches and restarts the Python side). A pairing code is printed:
   WhatsApp > Linked devices > Link a device > Link with phone number instead.
4. Add the bot to a group and make it admin. Try `/menu`, `/tagall`, `/antilink on`, `/welcome on`.

Notes
- Unofficial libraries can get a number banned. Use a spare number.
- `chatbot` defaults to OFF in this mode so the bot doesn't answer your personal chats. `/chatbot on` enables it.
- Commands you type from the bot's own account work (prefix needed), plus the "message yourself" chat.
- Anti-delete / view-once / download only cover messages the bot saw since it started.

### Railway
1. The included `Dockerfile` installs Node, Python and ffmpeg. In Settings > Deploy, **clear any custom Start Command** (e.g. `gunicorn app:app`) so the Dockerfile's `CMD` is used.
2. Add a **Volume** mounted at `/data` (keeps the WhatsApp session and database between deploys; without it you must re-pair every deploy).
3. Variables: `PAIR_NUMBER`, `OWNER_NUMBER`, `ANTHROPIC_API_KEY`. `VERIFY_TOKEN` is not needed in Baileys mode.
4. Open the deploy logs and read the pairing code.
