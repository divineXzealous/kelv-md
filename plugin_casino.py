import random

from core import COIN, add_coins, command, get_setting, parse_amount, set_setting

REDS = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def _bet(ctx):
    return parse_amount(ctx, ctx.args[0] if ctx.args else "", ctx.user["coins"])


def _settle(ctx, n, won, mult=2.0, label=""):
    if won:
        gain = int(n * mult) - n
        add_coins(ctx.sender, gain)
        ctx.reply(f"{label}🎉 You won +{gain} {COIN}")
    else:
        add_coins(ctx.sender, -n)
        set_setting("jackpot", int(get_setting("jackpot", 0)) + max(1, n // 20))
        ctx.reply(f"{label}💀 You lost {n} {COIN}")


@command("gamble", "casino", reg=True)
def gamble(ctx):
    n = _bet(ctx)
    if n is not None:
        _settle(ctx, n, random.random() < 0.45)


@command("dd", "casino", reg=True)
def double_or_nothing(ctx):
    n = _bet(ctx)
    if n is not None:
        _settle(ctx, n, random.random() < 0.48, label="🎲 Double or nothing... ")


@command("coinflip", "casino", reg=True)
def coinflip(ctx):
    if len(ctx.args) < 2 or ctx.args[1].lower() not in ("heads", "tails"):
        return ctx.usage("<amount> <heads|tails>")
    n = _bet(ctx)
    if n is None:
        return
    result = random.choice(["heads", "tails"])
    _settle(ctx, n, result == ctx.args[1].lower(), label=f"🪙 It landed on {result}. ")


@command("slots", "casino", reg=True)
def slots(ctx):
    n = _bet(ctx)
    if n is None:
        return
    sym = ["🍒", "🍋", "🍉", "⭐", "💎", "7️⃣"]
    r = [random.choice(sym) for _ in range(3)]
    shown = f"[ {' | '.join(r)} ]\n"
    if len(set(r)) == 1:
        _settle(ctx, n, True, 10 if r[0] == "💎" else 5, shown)
    elif len(set(r)) == 2:
        _settle(ctx, n, True, 1.5, shown)
    else:
        _settle(ctx, n, False, label=shown)


@command("roulette", "casino", reg=True)
def roulette(ctx):
    if len(ctx.args) < 2:
        return ctx.usage("<amount> <red|black|green|0-36>")
    n = _bet(ctx)
    if n is None:
        return
    pick = ctx.args[1].lower()
    spin = random.randint(0, 36)
    color = "green" if spin == 0 else "red" if spin in REDS else "black"
    label = f"🎡 The ball landed on {spin} ({color}). "
    if pick in ("red", "black"):
        _settle(ctx, n, color == pick, 2, label)
    elif pick == "green":
        _settle(ctx, n, color == "green", 14, label)
    elif pick.isdigit() and 0 <= int(pick) <= 36:
        _settle(ctx, n, spin == int(pick), 36, label)
    else:
        ctx.reply("Pick red, black, green or a number from 0 to 36.")
