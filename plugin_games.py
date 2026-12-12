import random

import requests

from core import claude, command

BALL = ["Yes.", "No.", "Definitely!", "Not a chance.", "Ask again later.", "Signs point to yes.",
        "Very doubtful.", "It is certain.", "Don't count on it.", "Absolutely."]
TRUTHS = [
    "What's the most embarrassing thing you've done in public?",
    "What's a secret talent nobody knows you have?",
    "Who was your first crush?",
    "What's the biggest lie you've ever told?",
    "What's your most irrational fear?",
    "What's the worst gift you've ever received?",
    "What app do you waste the most time on?",
    "What's one thing you'd change about yourself?",
]
DARES = [
    "Send a voice note singing your favourite song.",
    "Change your profile picture to a funny face for an hour.",
    "Text the 5th person in your chat list 'I miss you'.",
    "Do 15 jumping jacks right now.",
    "Speak in Pidgin for the next 10 minutes.",
    "Send your last taken photo (if you're comfortable).",
    "Tell a joke so bad it makes someone groan.",
]
RIDDLES = {}


@command("8ball", "games")
def eight_ball(ctx):
    if not ctx.arg:
        return ctx.usage("<question>")
    ctx.reply(f"🎱 {random.choice(BALL)}")


@command("dice", "games")
def dice(ctx):
    sides = int(ctx.args[0]) if ctx.args and ctx.args[0].isdigit() and int(ctx.args[0]) > 1 else 6
    ctx.reply(f"🎲 You rolled a {random.randint(1, sides)} (d{sides})")


@command("rps", "games")
def rps(ctx):
    mine = ctx.arg.lower()
    if mine not in ("rock", "paper", "scissors"):
        return ctx.usage("<rock|paper|scissors>")
    bot = random.choice(["rock", "paper", "scissors"])
    wins = {("rock", "scissors"), ("paper", "rock"), ("scissors", "paper")}
    res = "It's a draw." if mine == bot else "You win! 🎉" if (mine, bot) in wins else "I win! 😎"
    ctx.reply(f"You: {mine}\nMe: {bot}\n\n{res}")


@command("truth", "games")
def truth(ctx):
    ctx.reply(f"🧠 Truth: {random.choice(TRUTHS)}")


@command("dare", "games")
def dare(ctx):
    ctx.reply(f"🔥 Dare: {random.choice(DARES)}")


@command("couple", "games")
def couple(ctx):
    if len(ctx.args) < 2:
        return ctx.usage("<name 1> <name 2>")
    ctx.reply(f"💘 {ctx.args[0]} + {ctx.args[1]} = {random.randint(1, 100)}% match")


@command("joke", "games")
def joke(ctx):
    j = requests.get("https://official-joke-api.appspot.com/random_joke", timeout=10).json()
    ctx.reply(f"😂 {j['setup']}\n\n{j['punchline']}")


@command("fact", "games")
def fact(ctx):
    f = requests.get("https://uselessfacts.jsph.pl/api/v2/facts/random?language=en", timeout=10).json()
    ctx.reply(f"💡 {f['text']}")


@command("cat", "games")
def cat(ctx):
    ctx.image(requests.get("https://api.thecatapi.com/v1/images/search", timeout=10).json()[0]["url"], "🐱")


@command("dog", "games")
def dog(ctx):
    ctx.image(requests.get("https://dog.ceo/api/breeds/image/random", timeout=10).json()["message"], "🐶")


@command("riddle", "games")
def riddle(ctx):
    if ctx.arg.lower() == "reveal":
        ans = RIDDLES.pop(ctx.sender, None)
        return ctx.reply(f"💭 Answer: {ans}" if ans else "No active riddle. Type riddle for a new one.")
    out = claude("Give me one clever riddle. Format exactly: RIDDLE: <riddle> ANSWER: <answer>",
                 "You write riddles.", max_tokens=150)
    q, _, a = out.partition("ANSWER:")
    RIDDLES[ctx.sender] = a.strip()
    ctx.reply(f"🧩 {q.replace('RIDDLE:', '').strip()}\n\nReveal with {ctx.prefix}riddle reveal")
