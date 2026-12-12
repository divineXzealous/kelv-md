"""Media commands: converters, audio effects, stickers, image tools. Needs Pillow; audio/video also need ffmpeg."""
import io
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
from urllib.parse import quote

import requests
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageSequence

from core import BOT_NAME, OWNER_NAME, claude, command, db, get_setting, log

LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
LIMITS = {"image": 5_000_000, "video": 16_000_000, "audio": 16_000_000, "document": 100_000_000}
HAS_FFMPEG = bool(shutil.which("ffmpeg"))


# -------------------------------------------------------------------- helpers
def ffmpeg(args, data, out_ext, timeout=150, in_ext=".bin"):
    """Run ffmpeg on bytes and return the output bytes."""
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in" + in_ext), os.path.join(d, "out" + out_ext)
        with open(src, "wb") as f:
            f.write(data)
        r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", src, *args, dst],
                           capture_output=True, timeout=timeout)
        if r.returncode:
            raise RuntimeError(r.stderr.decode(errors="ignore")[-300:])
        with open(dst, "rb") as f:
            return f.read()


def need_ffmpeg(ctx):
    if not HAS_FFMPEG:
        ctx.reply("⚠️ This command needs ffmpeg, which isn't installed on the bot's server.")
        return False
    return True


def safe(fn):
    """Wrap a media command so any conversion problem becomes a friendly message."""
    def wrapper(ctx):
        try:
            fn(ctx)
        except subprocess.TimeoutExpired:
            ctx.reply("⏱️ That file took too long to process. Try a shorter one.")
        except (RuntimeError, OSError, ValueError) as e:
            log(f"{ctx.cmd} failed: {e}")
            ctx.reply("⚠️ I couldn't process that file. Is it the right type?")
    wrapper.__name__ = fn.__name__
    return wrapper


def deliver(ctx, kind, data, mime, filename, caption=""):
    if len(data) > LIMITS.get(kind, 16_000_000):
        return ctx.reply("The result is too big for WhatsApp. Try a shorter or smaller file.")
    ctx.file(kind, data, mime, filename, caption)


def open_image(data):
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def _font(size, bold=True):
    names = ["DejaVuSans-Bold.ttf", "DejaVuSans.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf"]
    if not bold:
        names = names[1:2] + names[3:4]
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def pack_author():
    return get_setting("sticker_pack", BOT_NAME), get_setting("sticker_author", OWNER_NAME)


def _exif(pack, author):
    """WhatsApp sticker pack metadata block."""
    j = json.dumps({"sticker-pack-id": "kelvin.md." + re.sub(r"\W", "", pack)[:20], "sticker-pack-name": pack,
                    "sticker-pack-publisher": author, "emojis": [""]}).encode()
    head = bytes([0x49, 0x49, 0x2A, 0x00, 0x08, 0x00, 0x00, 0x00, 0x01, 0x00, 0x41, 0x57, 0x07, 0x00])
    return head + struct.pack("<I", len(j)) + bytes([0x16, 0x00, 0x00, 0x00]) + j


def still_sticker(img, circle=False):
    pack, author = pack_author()
    img = img.convert("RGBA")
    canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    if circle:
        img = ImageOps.fit(img, (512, 512), LANCZOS)
        mask = Image.new("L", (512, 512), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 511, 511), fill=255)
        img.putalpha(ImageChops.darker(img.getchannel("A"), mask))
        canvas = img
    else:
        img.thumbnail((512, 512), LANCZOS)
        canvas.paste(img, ((512 - img.width) // 2, (512 - img.height) // 2), img)
    buf = io.BytesIO()
    for q in (85, 65, 45, 30, 15):  # WhatsApp stickers must stay under 100 KB
        buf = io.BytesIO()
        canvas.save(buf, "WEBP", quality=q, exif=_exif(pack, author))
        if buf.tell() <= 100_000:
            break
    return buf.getvalue()


def animated_sticker(frames, duration_ms):
    """frames: list of RGBA images. Shrinks until under the 500 KB limit."""
    pack, author = pack_author()
    out = b""
    for size, q in ((384, 50), (320, 40), (256, 35), (192, 30), (128, 25)):
        prepared = []
        for f in frames:
            f = f.convert("RGBA")
            f.thumbnail((size, size), LANCZOS)
            c = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            c.paste(f, ((size - f.width) // 2, (size - f.height) // 2), f)
            prepared.append(c.resize((512, 512), LANCZOS) if size < 512 else c)
        buf = io.BytesIO()
        prepared[0].save(buf, "WEBP", save_all=True, append_images=prepared[1:], duration=duration_ms,
                         loop=0, quality=q, exif=_exif(pack, author))
        out = buf.getvalue()
        if len(out) <= 500_000:
            break
    return out


def video_frames(data, seconds=6, fps=10):
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "in.bin")
        with open(src, "wb") as f:
            f.write(data)
        r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-t", str(seconds),
                            "-vf", f"fps={fps},scale=384:384:force_original_aspect_ratio=decrease",
                            os.path.join(d, "f%03d.png")], capture_output=True, timeout=120)
        if r.returncode:
            raise RuntimeError(r.stderr.decode(errors="ignore")[-200:])
        names = sorted(n for n in os.listdir(d) if n.startswith("f"))
        frames = []
        for n in names:
            im = Image.open(os.path.join(d, n))
            im.load()
            frames.append(im)
        return frames


def send_sticker(ctx, webp):
    deliver(ctx, "sticker", webp, "image/webp", "sticker.webp")


# ------------------------------------------------------------------ stickers
@command("sticker", "sticker", aliases=("s", "stiker"))
@safe
def sticker(ctx):
    got = ctx.get_media(("image", "video", "sticker"), f"Send or reply to an image or short video with {ctx.prefix}sticker")
    if not got:
        return
    data, mime, row = got
    if row["kind"] == "video":
        if not need_ffmpeg(ctx):
            return
        return send_sticker(ctx, animated_sticker(video_frames(data), 100))
    send_sticker(ctx, still_sticker(open_image(data)))


@command("circle", "sticker")
@safe
def circle(ctx):
    got = ctx.get_media(("image", "sticker"))
    if got:
        send_sticker(ctx, still_sticker(open_image(got[0]), circle=True))


@command("take", "sticker")
@safe
def take(ctx):
    got = ctx.get_media(("sticker",), "Reply to a sticker with take <pack> | <author>")
    if not got:
        return
    pack, author = pack_author()
    if ctx.arg:
        pack, _, a = ctx.arg.partition("|")
        pack, author = pack.strip()[:30] or pack_author()[0], a.strip()[:30] or author
    im = open_image(got[0])
    buf = io.BytesIO()
    if getattr(im, "is_animated", False):
        frames = [f.convert("RGBA").copy() for f in ImageSequence.Iterator(im)]
        frames[0].save(buf, "WEBP", save_all=True, append_images=frames[1:], duration=im.info.get("duration", 100),
                       loop=0, lossless=False, quality=50, exif=_exif(pack, author))
    else:
        im.convert("RGBA").save(buf, "WEBP", quality=80, exif=_exif(pack, author))
    send_sticker(ctx, buf.getvalue())


PALETTE = [(255, 59, 48), (255, 149, 0), (255, 204, 0), (52, 199, 89), (0, 122, 255), (175, 82, 222)]


@command("attp", "sticker")
@safe
def attp(ctx):
    if not ctx.arg:
        return ctx.usage("<text>")
    text = ctx.arg[:60]
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > 12 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines.append(cur)
    wrapped = "\n".join(lines)
    size = 150
    while size > 24:
        f = _font(size)
        l, t, r, b = ImageDraw.Draw(Image.new("RGBA", (1, 1))).multiline_textbbox((0, 0), wrapped, font=f, align="center")
        if r - l <= 470 and b - t <= 470:
            break
        size -= 6
    frames = []
    for color in PALETTE:
        im = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        ImageDraw.Draw(im).multiline_text((256, 256), wrapped, font=f, fill=color + (255,), anchor="mm",
                                          align="center", stroke_width=3, stroke_fill=(0, 0, 0, 255))
        frames.append(im)
    send_sticker(ctx, animated_sticker(frames, 160))


@command("emojimix", "sticker")
@safe
def emojimix(ctx):
    parts = [p for p in re.split(r"[+\s]+", ctx.arg.strip()) if p]
    if len(parts) != 2:
        return ctx.usage("<emoji>+<emoji>  e.g. 😀+😎")
    r = requests.get(f"https://emojik.vercel.app/s/{quote(parts[0])}_{quote(parts[1])}?size=512", timeout=20)
    if not r.ok or "image" not in r.headers.get("content-type", ""):
        return ctx.reply("Those two emojis can't be mixed. Try different ones.")
    send_sticker(ctx, still_sticker(open_image(r.content)))


@command("telesticker", "sticker")
@safe
def telesticker(ctx):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return ctx.reply("Not set up: the owner must add TELEGRAM_BOT_TOKEN (free from @BotFather).")
    m = re.search(r"addstickers/([\w]+)", ctx.arg) or re.fullmatch(r"([\w]+)", ctx.arg.strip())
    if not m:
        return ctx.usage("<t.me/addstickers/PackName>")
    r = requests.get(f"https://api.telegram.org/bot{token}/getStickerSet", params={"name": m.group(1)}, timeout=20).json()
    if not r.get("ok"):
        return ctx.reply("Sticker pack not found.")
    sent = 0
    for s in r["result"]["stickers"]:
        if s.get("is_animated") or s.get("is_video") or sent >= 8:
            continue
        info = requests.get(f"https://api.telegram.org/bot{token}/getFile", params={"file_id": s["file_id"]}, timeout=20).json()
        data = requests.get(f"https://api.telegram.org/file/bot{token}/{info['result']['file_path']}", timeout=30).content
        send_sticker(ctx, still_sticker(open_image(data)))
        sent += 1
    if not sent:
        ctx.reply("That pack only has animated stickers, which I can't convert.")


# ----------------------------------------------------------------- converters
@command("toimage", "converter")
@safe
def toimage(ctx):
    got = ctx.get_media(("sticker", "image"), f"Reply to a sticker with {ctx.prefix}toimage")
    if got:
        buf = io.BytesIO()
        open_image(got[0]).convert("RGBA").save(buf, "PNG")
        deliver(ctx, "image", buf.getvalue(), "image/png", "image.png")


@command("toaudio", "converter")
@safe
def toaudio(ctx):
    got = ctx.get_media(("video", "audio"), f"Reply to a video with {ctx.prefix}toaudio")
    if got and need_ffmpeg(ctx):
        deliver(ctx, "audio", ffmpeg(["-vn", "-c:a", "libmp3lame", "-q:a", "4"], got[0], ".mp3"), "audio/mpeg", "audio.mp3")


@command("toptt", "converter")
@safe
def toptt(ctx):
    got = ctx.get_media(("video", "audio"), f"Reply to audio or a video with {ctx.prefix}toptt")
    if got and need_ffmpeg(ctx):
        data = ffmpeg(["-vn", "-c:a", "libopus", "-b:a", "32k", "-ac", "1", "-ar", "48000"], got[0], ".ogg")
        deliver(ctx, "audio", data, "audio/ogg; codecs=opus", "voice.ogg")


def _tts_bytes(text, lang):
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        r = requests.post("https://api.openai.com/v1/audio/speech", timeout=60,
                          headers={"Authorization": f"Bearer {key}"},
                          json={"model": "tts-1", "voice": "alloy", "input": text, "response_format": "mp3"})
        r.raise_for_status()
        return r.content
    out = b""
    chunks = re.findall(r".{1,190}(?:\s|$)", text) or [text]
    for chunk in chunks:
        r = requests.get("https://translate.google.com/translate_tts", timeout=20,
                         params={"ie": "UTF-8", "q": chunk.strip(), "tl": lang, "client": "tw-ob"},
                         headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        out += r.content
    return out


@command("tts", "converter")
@safe
def tts(ctx):
    args = ctx.arg.split(None, 1)
    lang = "en"
    if len(args) == 2 and re.fullmatch(r"[a-z]{2}(-[A-Za-z]{2})?", args[0]):
        lang, text = args[0], args[1]
    else:
        text = ctx.arg
    if not text:
        return ctx.usage("[language code] <text>  e.g. tts fr Bonjour")
    if not need_ffmpeg(ctx):
        return
    try:
        mp3 = _tts_bytes(text[:600], lang)
    except requests.RequestException:
        return ctx.reply("The speech service isn't reachable right now. Try again later.")
    deliver(ctx, "audio", ffmpeg(["-c:a", "libopus", "-b:a", "32k", "-ac", "1", "-ar", "48000"], mp3, ".ogg"),
            "audio/ogg; codecs=opus", "speech.ogg")


@command("readqr", "converter")
@safe
def readqr(ctx):
    got = ctx.get_media(("image", "sticker"), f"Reply to a QR code image with {ctx.prefix}readqr")
    if not got:
        return
    r = requests.post("https://api.qrserver.com/v1/read-qr-code/", files={"file": ("qr.png", got[0])}, timeout=30)
    sym = r.json()[0]["symbol"][0]
    ctx.reply(f"🔍 {sym['data']}" if sym.get("data") else "I couldn't find a QR code in that image.")


# --- audio effects
def _effect(name, filt):
    @command(name, "converter")
    @safe
    def _h(ctx):
        got = ctx.get_media(("audio", "video"), f"Reply to audio with {ctx.prefix}{name}")
        if got and need_ffmpeg(ctx):
            data = ffmpeg(["-vn", "-af", filt, "-c:a", "libmp3lame", "-q:a", "4", "-t", "120"], got[0], ".mp3")
            deliver(ctx, "audio", data, "audio/mpeg", f"{name}.mp3")
    return _h


_effect("bass", "bass=g=18,alimiter=limit=0.9")
_effect("deep", "aresample=44100,asetrate=44100*0.78,aresample=44100,alimiter=limit=0.9")
_effect("robot", "afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75")
_effect("earrape", "volume=6dB,acrusher=level_in=4:level_out=6:bits=8:mode=log:aa=1,alimiter=limit=0.8")
_effect("blown", "bass=g=22,acrusher=level_in=3:level_out=6:bits=12:mode=log,alimiter=limit=0.85")


def _factor(ctx):
    try:
        f = float(ctx.args[0].rstrip("x%")) if ctx.args else 2.0
    except ValueError:
        f = 2.0
    if ctx.args and ctx.args[0].endswith("%"):
        f /= 100
    return max(0.1, min(f, 5.0))


@command("volaudio", "converter")
@safe
def volaudio(ctx):
    got = ctx.get_media(("audio", "video"), f"Reply to audio with {ctx.prefix}volaudio <0.1-5>  (2 = double)")
    if got and need_ffmpeg(ctx):
        data = ffmpeg(["-vn", "-af", f"volume={_factor(ctx)},alimiter=limit=0.95", "-c:a", "libmp3lame", "-q:a", "4"], got[0], ".mp3")
        deliver(ctx, "audio", data, "audio/mpeg", "volume.mp3")


@command("volvideo", "converter")
@safe
def volvideo(ctx):
    got = ctx.get_media(("video",), f"Reply to a video with {ctx.prefix}volvideo <0.1-5>  (2 = double)")
    if got and need_ffmpeg(ctx):
        data = ffmpeg(["-af", f"volume={_factor(ctx)},alimiter=limit=0.95", "-c:v", "copy", "-c:a", "aac"], got[0], ".mp4")
        deliver(ctx, "video", data, "video/mp4", "volume.mp4")


@command("togif", "converter")
@safe
def togif(ctx):
    got = ctx.get_media(("video", "sticker"), f"Reply to a video with {ctx.prefix}togif")
    if not got or not need_ffmpeg(ctx):
        return
    data, _, row = got
    if row["kind"] == "sticker":
        return _sticker_to_mp4(ctx, data)
    out = ffmpeg(["-t", "8", "-an", "-vf", "scale='min(480,iw)':-2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                  "-movflags", "+faststart"], data, ".mp4")
    deliver(ctx, "video", out, "video/mp4", "animation.mp4")


def _sticker_to_mp4(ctx, data):
    im = open_image(data)
    frames = [f.convert("RGB").copy() for f in ImageSequence.Iterator(im)] or [im.convert("RGB")]
    buf = io.BytesIO()
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=im.info.get("duration", 100), loop=0)
    out = ffmpeg(["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p"], buf.getvalue(), ".mp4")
    deliver(ctx, "video", out, "video/mp4", "sticker.mp4")


@command("tovideo", "converter")
@safe
def tovideo(ctx):
    got = ctx.get_media(("audio", "image", "sticker"), f"Reply to audio, an image or an animated sticker with {ctx.prefix}tovideo")
    if not got or not need_ffmpeg(ctx):
        return
    data, _, row = got
    if row["kind"] == "sticker":
        return _sticker_to_mp4(ctx, data)
    if row["kind"] == "image":
        out = ffmpeg(["-loop", "1", "-t", "5", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264",
                      "-pix_fmt", "yuv420p"], data, ".mp4")
    else:
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "a.bin"), os.path.join(d, "o.mp4")
            with open(src, "wb") as f:
                f.write(data)
            r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=480x480:r=2",
                                "-i", src, "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", dst],
                               capture_output=True, timeout=150)
            if r.returncode:
                raise RuntimeError(r.stderr.decode(errors="ignore")[-200:])
            with open(dst, "rb") as f:
                out = f.read()
    deliver(ctx, "video", out, "video/mp4", "video.mp4")


def _secs(s):
    parts = [float(p) for p in s.split(":")]
    return sum(p * 60 ** i for i, p in enumerate(reversed(parts)))


@command("trim", "converter")
@safe
def trim(ctx):
    got = ctx.get_media(("audio", "video"), f"Reply to audio/video with {ctx.prefix}trim <start> <end>  e.g. 0:05 0:20")
    if not got:
        return
    try:
        start, end = _secs(ctx.args[0]), _secs(ctx.args[1])
        assert 0 <= start < end
    except (IndexError, ValueError, AssertionError):
        return ctx.usage("<start> <end>  e.g. 5 20 or 0:05 0:20 (reply to audio/video)")
    if not need_ffmpeg(ctx):
        return
    data, _, row = got
    if row["kind"] == "audio":
        out = ffmpeg(["-ss", str(start), "-to", str(end), "-c:a", "libmp3lame", "-q:a", "4"], data, ".mp3")
        return deliver(ctx, "audio", out, "audio/mpeg", "trim.mp3")
    out = ffmpeg(["-ss", str(start), "-to", str(end), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"], data, ".mp4")
    deliver(ctx, "video", out, "video/mp4", "trim.mp4")


@command("compress", "converter")
@safe
def compress(ctx):
    got = ctx.get_media(("image", "video"), f"Reply to an image or video with {ctx.prefix}compress")
    if not got:
        return
    data, _, row = got
    if row["kind"] == "image":
        im = open_image(data).convert("RGB")
        im.thumbnail((1280, 1280), LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=60, optimize=True)
        out, kind, mime, name = buf.getvalue(), "image", "image/jpeg", "compressed.jpg"
    else:
        if not need_ffmpeg(ctx):
            return
        out = ffmpeg(["-vf", "scale='min(640,iw)':-2", "-c:v", "libx264", "-crf", "32", "-preset", "veryfast",
                      "-c:a", "aac", "-b:a", "64k"], data, ".mp4")
        kind, mime, name = "video", "video/mp4", "compressed.mp4"
    deliver(ctx, kind, out, mime, name, f"📦 {len(data) // 1024} KB → {len(out) // 1024} KB")


def _pdf_from_images(images):
    pages = [i.convert("RGB") for i in images]
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", save_all=True, append_images=pages[1:], resolution=100)
    return buf.getvalue()


@command("imgtopdf", "converter")
@safe
def imgtopdf(ctx):
    if ctx.arg.lower() == "all":
        rows = db("SELECT * FROM media WHERE uid=? AND kind='image' AND ts>? ORDER BY ts LIMIT 10",
                  (ctx.sender, __import__("time").time() - 600))
        from core import download_media
        imgs = [open_image(download_media(r["media_id"])[0]) for r in rows]
        if not imgs:
            return ctx.reply("Send some images first, then use imgtopdf all (last 10 minutes, max 10).")
    else:
        got = ctx.get_media(("image",), f"Reply to an image with {ctx.prefix}imgtopdf (or send several and use imgtopdf all)")
        if not got:
            return
        imgs = [open_image(got[0])]
    deliver(ctx, "document", _pdf_from_images(imgs), "application/pdf", "images.pdf", f"📄 {len(imgs)} page(s)")


@command("texttopdf", "tools")
@safe
def texttopdf(ctx):
    if not ctx.arg:
        return ctx.usage("<text>  (or reply to a text message)")
    font = _font(26, bold=False)
    W, H, M = 1240, 1754, 100
    lines = []
    for para in ctx.arg.split("\n"):
        cur = ""
        for w in para.split(" "):
            t = f"{cur} {w}".strip()
            if ImageDraw.Draw(Image.new("L", (1, 1))).textlength(t, font=font) > W - 2 * M and cur:
                lines.append(cur)
                cur = w
            else:
                cur = t
        lines.append(cur)
    per_page = (H - 2 * M) // 40
    pages = []
    for i in range(0, len(lines), per_page):
        im = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(im)
        for j, line in enumerate(lines[i:i + per_page]):
            d.text((M, M + j * 40), line, fill="black", font=font)
        pages.append(im)
    deliver(ctx, "document", _pdf_from_images(pages or [Image.new("RGB", (W, H), "white")]),
            "application/pdf", "text.pdf", f"📄 {len(pages)} page(s)")


# ---------------------------------------------------------------- image tools
@command("upscale", "tools")
@safe
def upscale(ctx):
    got = ctx.get_media(("image",), f"Reply to an image with {ctx.prefix}upscale")
    if not got:
        return
    im = open_image(got[0]).convert("RGB")
    scale = 2 if max(im.size) <= 2000 else 1
    im = im.resize((im.width * scale, im.height * scale), LANCZOS).filter(ImageFilter.UnsharpMask(1.5, 80, 3))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    deliver(ctx, "image", buf.getvalue(), "image/jpeg", "upscaled.jpg", f"🔍 {im.width}×{im.height}")


@command("remini", "tools")
@safe
def remini(ctx):
    got = ctx.get_media(("image",), f"Reply to an image with {ctx.prefix}remini")
    if not got:
        return
    im = ImageOps.autocontrast(open_image(got[0]).convert("RGB"), cutoff=1)
    if max(im.size) <= 2000:
        im = im.resize((im.width * 2, im.height * 2), LANCZOS)
    im = ImageEnhance.Color(im).enhance(1.15).filter(ImageFilter.UnsharpMask(2, 120, 3))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    deliver(ctx, "image", buf.getvalue(), "image/jpeg", "enhanced.jpg", "✨ Enhanced (sharpened, contrast and colour boosted)")


@command("removebg", "tools")
@safe
def removebg(ctx):
    key = os.environ.get("REMOVEBG_API_KEY")
    if not key:
        return ctx.reply("Not set up: the owner must add REMOVEBG_API_KEY (free tier at remove.bg).")
    got = ctx.get_media(("image",), f"Reply to an image with {ctx.prefix}removebg")
    if not got:
        return
    r = requests.post("https://api.remove.bg/v1.0/removebg", headers={"X-Api-Key": key}, timeout=60,
                      files={"image_file": ("img.png", got[0])}, data={"size": "auto"})
    if not r.ok:
        return ctx.reply("The background remover failed. The image may be too small or the quota used up.")
    deliver(ctx, "document", r.content, "image/png", "no-background.png", "✅ Transparent PNG")


@command("ocr", "utility")
@safe
def ocr(ctx):
    got = ctx.get_media(("image", "sticker"), f"Reply to an image with {ctx.prefix}ocr")
    if not got:
        return
    buf = io.BytesIO()
    open_image(got[0]).convert("RGB").save(buf, "PNG")
    ctx.reply(claude("Extract all text from this image exactly as written. If there is none, say 'No text found'.",
                     "You are an OCR engine. Output only the text.", images=[(buf.getvalue(), "image/png")], max_tokens=1200))


@command("transcribe", "utility")
@safe
def transcribe(ctx):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        return ctx.reply("Not set up: the owner must add OPENAI_API_KEY to enable speech-to-text.")
    got = ctx.get_media(("audio", "video"), f"Reply to a voice note with {ctx.prefix}transcribe")
    if not got:
        return
    r = requests.post("https://api.openai.com/v1/audio/transcriptions", headers={"Authorization": f"Bearer {key}"},
                      files={"file": ("audio.ogg", got[0])}, data={"model": "whisper-1"}, timeout=120)
    ctx.reply(f"📝 {r.json().get('text', '').strip() or 'I could not hear any speech.'}" if r.ok
              else "The transcription service failed. Try again later.")


@command("shazam", "tools")
@safe
def shazam(ctx):
    key = os.environ.get("AUDD_API_TOKEN")
    if not key:
        return ctx.reply("Not set up: the owner must add AUDD_API_TOKEN (audd.io) to enable song recognition.")
    got = ctx.get_media(("audio", "video"), f"Reply to a short audio clip with {ctx.prefix}shazam")
    if not got:
        return
    r = requests.post("https://api.audd.io/", data={"api_token": key}, files={"file": ("clip.mp3", got[0])}, timeout=60).json()
    res = r.get("result")
    ctx.reply(f"🎵 {res['title']} — {res['artist']}\n{res.get('song_link', '')}" if res else "I couldn't recognise that song.")


@command("tourl", "tools")
@safe
def tourl(ctx):
    got = ctx.get_media(None, f"Reply to a file with {ctx.prefix}tourl")
    if not got:
        return
    data, mime, row = got
    r = requests.post("https://catbox.moe/user/api.php", data={"reqtype": "fileupload"}, timeout=120,
                      files={"fileToUpload": (row["filename"] or f"file.{(mime.split('/')[-1] or 'bin').split(';')[0]}", data)})
    if r.ok and r.text.startswith("http"):
        return ctx.reply(f"🔗 {r.text.strip()}\n(public link, anyone with it can open the file)")
    ctx.reply("The upload service refused the file. Try a smaller one.")


# ---------------------------------------------------------------- text art
def _text_canvas(text, size=(1024, 512), start=190):
    f = _font(start)
    d = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    while start > 30:
        l, t, r, b = d.textbbox((0, 0), text, font=f)
        if r - l <= size[0] - 120 and b - t <= size[1] - 120:
            break
        start -= 8
        f = _font(start)
    return f, d.textbbox((0, 0), text, font=f)


def _gradient(size, top, bottom):
    g = Image.new("RGB", size)
    px = ImageDraw.Draw(g)
    for y in range(size[1]):
        k = y / max(1, size[1] - 1)
        px.line([(0, y), (size[0], y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * k) for i in range(3)))
    return g


def art(text, style="logo"):
    W, H = 1024, 512
    f, (l, t, r, b) = _text_canvas(text)
    pos = ((W - (r - l)) // 2 - l, (H - (b - t)) // 2 - t)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).text(pos, text, font=f, fill=255)
    if style == "glow" or style == "neon":
        col = (0, 255, 200) if style == "glow" else (255, 40, 200)
        im = Image.new("RGB", (W, H), (5, 5, 15))
        for rad, a in ((40, 160), (20, 200), (8, 255)):
            layer = Image.new("RGB", (W, H), col)
            im.paste(layer, mask=mask.filter(ImageFilter.GaussianBlur(rad)).point(lambda v, a=a: min(255, v * a // 255)))
        im.paste(Image.new("RGB", (W, H), (255, 255, 255)), mask=mask)
        return im
    if style == "glitch":
        im = Image.new("RGB", (W, H), (10, 10, 12))
        for dx, ch in ((-8, 0), (8, 2), (0, 1)):
            layer = Image.new("RGB", (W, H), (0, 0, 0))
            col = [0, 0, 0]
            col[ch] = 255
            layer.paste(Image.new("RGB", (W, H), tuple(col)), mask=ImageChops.offset(mask, dx, 0))
            im = ImageChops.add(im, layer)
        px = im.load()
        import random
        for y in range(0, H, 6):
            shift = random.randint(-30, 30) if random.random() < 0.25 else 0
            if shift:
                im.paste(im.crop((0, y, W, y + 6)), (shift, y))
        d = ImageDraw.Draw(im)
        for y in range(0, H, 4):
            d.line([(0, y), (W, y)], fill=(0, 0, 0), width=1)
        return im
    palette = {"logo": ((255, 190, 11), (251, 86, 7), (20, 20, 40)), "fire": ((255, 240, 90), (220, 30, 0), (20, 5, 0)),
               "ice": ((230, 255, 255), (40, 140, 255), (5, 15, 40)), "gold": ((255, 236, 150), (170, 110, 10), (25, 18, 5)),
               "3d": ((255, 255, 255), (150, 160, 255), (30, 30, 60))}
    top, bottom, bg = palette.get(style, palette["logo"])
    im = Image.new("RGB", (W, H), bg)
    if style in ("3d", "gold", "logo"):
        for i in range(14, 0, -1):  # extruded shadow
            im.paste(Image.new("RGB", (W, H), tuple(c // 3 for c in bottom)), mask=ImageChops.offset(mask, i, i))
    im.paste(_gradient((W, H), top, bottom), mask=mask)
    return im


def _art_cmd(name, style, cat="tools"):
    @command(name, cat)
    @safe
    def _h(ctx):
        if not ctx.arg:
            return ctx.usage("<text>")
        buf = io.BytesIO()
        art(ctx.arg[:30], style).save(buf, "PNG")
        deliver(ctx, "image", buf.getvalue(), "image/png", f"{name}.png")
    return _h


_art_cmd("logo", "logo")
_art_cmd("glow", "glow")
_art_cmd("glitch", "glitch")

STYLES = ["neon", "fire", "ice", "gold", "3d", "glow", "glitch", "logo"]


@command("ephoto", "tools")
@safe
def ephoto(ctx):
    style = ctx.args[0].lower() if ctx.args else ""
    if style not in STYLES or len(ctx.args) < 2:
        return ctx.reply(f"🎨 Styles: {', '.join(STYLES)}\nUsage: {ctx.prefix}ephoto <style> <text>")
    buf = io.BytesIO()
    art(ctx.arg.split(None, 1)[1][:30], style).save(buf, "PNG")
    deliver(ctx, "image", buf.getvalue(), "image/png", f"{style}.png")
