import requests

from core import command


def _waifu(name):
    @command(name, "anime")
    def _h(ctx):
        r = requests.get(f"https://api.waifu.pics/sfw/{name}", timeout=15).json()
        ctx.image(r["url"])
    return _h


for _n in ("neko", "waifu", "shinobu"):
    _waifu(_n)


def _jikan(kind):
    def _h(ctx):
        if not ctx.arg:
            return ctx.usage("<title>")
        data = requests.get(f"https://api.jikan.moe/v4/{kind}", params={"q": ctx.arg, "limit": 1}, timeout=15).json().get("data")
        if not data:
            return ctx.reply("Nothing found.")
        a = data[0]
        syn = (a.get("synopsis") or "No synopsis.")[:450]
        count = a.get("episodes") if kind == "anime" else a.get("chapters")
        label = "Episodes" if kind == "anime" else "Chapters"
        cap = (f"*{a.get('title')}*\n⭐ {a.get('score')}  |  {label}: {count}  |  {a.get('status')}\n\n{syn}")
        img = a.get("images", {}).get("jpg", {}).get("image_url")
        ctx.image(img, cap) if img else ctx.reply(cap)
    return _h


command("animesearch", "anime")(_jikan("anime"))
command("manga", "anime")(_jikan("manga"))
