from urllib.parse import quote

from core import claude, command


def _simple(name, system, usage, aliases=(), max_tokens=700):
    @command(name, "ai", aliases=aliases)
    def _handler(ctx):
        if not ctx.arg:
            return ctx.usage(usage)
        ctx.reply(claude(ctx.arg, system, max_tokens=max_tokens))
    return _handler


_simple("ai", "You are a helpful assistant replying on WhatsApp. Be concise and clear.",
        "<question>", aliases=("gpt", "gemini", "blackbox"))
_simple("code", "You are an expert programmer. Give working code in a fenced block, then a very short explanation.",
        "<what to build>")
_simple("analyze", "Analyze the given text, idea or situation. Give key points, strengths, weaknesses and a takeaway, compactly.",
        "<text or idea>")
_simple("summarize", "Summarize the text in a few short bullet points.", "<text>")
_simple("story", "Write an engaging short story (under 300 words) based on the prompt.", "<idea>", max_tokens=900)
_simple("solve", "Solve the problem step by step and state the final answer clearly.", "<problem>")
_simple("fix", "Fix the bugs or errors in the code or text provided. Show the corrected version and say briefly what changed.",
        "<code or text>")
_simple("rewrite", "Rewrite the text to be clearer and more polished while keeping its meaning. Return only the rewritten text.",
        "<text>")
_simple("roast", "Write a funny, lighthearted roast of the subject. Keep it playful: no slurs, no cruelty, nothing about protected traits.",
        "<name or thing>", max_tokens=300)
_simple("horoscope", "Write a fun, short daily horoscope for the given zodiac sign, for entertainment only.",
        "<zodiac sign>", max_tokens=300)
_simple("pidgin", "Reply entirely in Nigerian Pidgin English.", "<message>")
_simple("yoruba", "Reply entirely in Yoruba (with tone marks where helpful), then add a one-line English gloss.", "<message>")
_simple("igbo", "Reply entirely in Igbo, then add a one-line English gloss.", "<message>")
_simple("hausa", "Reply entirely in Hausa, then add a one-line English gloss.", "<message>")


def _img(ctx, style=""):
    if not ctx.arg:
        return ctx.usage("<description>")
    prompt = f"{ctx.arg}, {style}" if style else ctx.arg
    url = f"https://image.pollinations.ai/prompt/{quote(prompt)}?width=1024&height=1024&nologo=true"
    ctx.reply("🎨 Creating your image...")
    ctx.image(url, ctx.arg[:200])


@command("imagine", "ai", aliases=("dalle", "imagen", "generate"))
def imagine(ctx):
    _img(ctx)


@command("cartoon", "ai")
def cartoon(ctx):
    _img(ctx, "cartoon style, colorful illustration")
