import random
import time

from core import (COIN, add_coins, command, db, get_setting, get_user, norm_number, on_tick,
                  parse_amount, send_text, set_setting, today, user_exists)

# ------------------------------------------------------------------ blackjack
BJ = {}
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


def _total(hand):
    t = sum(11 if c == "A" else 10 if c in "JQK" else int(c) for c in hand)
    aces = hand.count("A")
    while t > 21 and aces:
        t -= 10
        aces -= 1
    return t


def _show(hand):
    return " ".join(hand) + f"  ({_total(hand)})"


def _finish(ctx, g, reason=""):
    BJ.pop(ctx.sender, None)
    p, d = _total(g["p"]), _total(g["d"])
    while d < 17 and p <= 21:
        g["d"].append(random.choice(RANKS))
        d = _total(g["d"])
    bet = g["bet"]
    if p > 21:
        out, pay = f"💥 Bust! You lost {bet} {COIN}", 0
    elif d > 21 or p > d:
        out, pay = f"🎉 You win +{bet} {COIN}", bet * 2
    elif p == d:
        out, pay = "🤝 Push. Your bet is returned.", bet
    else:
        out, pay = f"💀 Dealer wins. You lost {bet} {COIN}", 0
    if pay:
        add_coins(ctx.sender, pay, "blackjack")
    ctx.reply(f"{reason}You: {_show(g['p'])}\nDealer: {_show(g['d'])}\n\n{out}")


@command("blackjack", "casino", reg=True)
def blackjack(ctx):
    if ctx.sender in BJ and time.time() - BJ[ctx.sender]["ts"] < 600:
        return ctx.reply(f"You're mid-game. {ctx.prefix}hit or {ctx.prefix}stand")
    n = parse_amount(ctx, ctx.args[0] if ctx.args else "", ctx.user["coins"])
    if n is None:
        return
    add_coins(ctx.sender, -n, "blackjack bet")
    g = BJ[ctx.sender] = {"bet": n, "ts": time.time(),
                          "p": [random.choice(RANKS), random.choice(RANKS)],
                          "d": [random.choice(RANKS), random.choice(RANKS)]}
    if _total(g["p"]) == 21:
        BJ.pop(ctx.sender)
        add_coins(ctx.sender, int(n * 2.5), "blackjack")
        return ctx.reply(f"🃏 Blackjack! {_show(g['p'])}\n🎉 You win +{int(n * 1.5)} {COIN}")
    ctx.reply(f"🃏 You: {_show(g['p'])}\nDealer: {g['d'][0]} ?\n\n{ctx.prefix}hit  or  {ctx.prefix}stand")


@command("hit", "casino", reg=True)
def hit(ctx):
    g = BJ.get(ctx.sender)
    if not g:
        return ctx.reply(f"No active game. Start one with {ctx.prefix}blackjack <bet>")
    g["p"].append(random.choice(RANKS))
    if _total(g["p"]) > 21:
        return _finish(ctx, g)
    ctx.reply(f"🃏 You: {_show(g['p'])}\nDealer: {g['d'][0]} ?\n\n{ctx.prefix}hit  or  {ctx.prefix}stand")


@command("stand", "casino", reg=True)
def stand(ctx):
    g = BJ.get(ctx.sender)
    if not g:
        return ctx.reply(f"No active game. Start one with {ctx.prefix}blackjack <bet>")
    _finish(ctx, g)


# ---------------------------------------------------------------------- duels
DUELS = {}


@command("duel", "casino", reg=True)
def duel(ctx):
    if len(ctx.args) < 2 or not ctx.args[1].isdigit():
        return ctx.usage("<phone number> <amount>")
    target, amt = norm_number(ctx.args[0]), int(ctx.args[1])
    if target == ctx.sender or not user_exists(target) or not get_user(target)["registered"]:
        return ctx.reply("Pick a different, registered player.")
    if amt < 10 or amt > ctx.user["coins"]:
        return ctx.reply(f"Bet at least 10 and at most {ctx.user['coins']} {COIN}.")
    DUELS[target] = {"from": ctx.sender, "amt": amt, "ts": time.time()}
    send_text(target, f"⚔️ {ctx.name} challenges you to a duel for {amt} {COIN}!\n"
                      f"{ctx.prefix}accept or {ctx.prefix}decline (expires in 5 min)")
    ctx.reply(f"⚔️ Challenge sent to {target}. They have 5 minutes to answer.")


def _pending(ctx):
    d = DUELS.pop(ctx.sender, None)
    if not d or time.time() - d["ts"] > 300:
        ctx.reply("You have no pending duel.")
        return None
    return d


@command("accept", "casino", reg=True)
def accept(ctx):
    d = _pending(ctx)
    if not d:
        return
    a, b, amt = d["from"], ctx.sender, d["amt"]
    if get_user(a)["coins"] < amt or get_user(b)["coins"] < amt:
        send_text(a, "⚔️ The duel was cancelled: someone can't cover the bet.")
        return ctx.reply("The duel was cancelled: someone can't cover the bet.")
    win, lose = random.choice([(a, b), (b, a)])
    add_coins(lose, -amt, "duel")
    add_coins(win, amt, "duel")
    msg = f"⚔️ Duel finished! The winner takes {amt} {COIN}."
    send_text(win, msg + "\n🏆 You won!")
    send_text(lose, msg + "\n💀 You lost.")


@command("decline", "casino", reg=True)
def decline(ctx):
    d = _pending(ctx)
    if d:
        send_text(d["from"], f"⚔️ {ctx.name} declined your duel.")
        ctx.reply("You declined the duel.")


# -------------------------------------------------------------------- lottery
TICKET = 100


@command("lottery", "casino", reg=True)
def lottery(ctx):
    sub = ctx.args[0].lower() if ctx.args else ""
    if sub == "buy":
        have = (db("SELECT tickets FROM lottery WHERE uid=?", (ctx.sender,)) or [{"tickets": 0}])[0]["tickets"]
        qty = int(ctx.args[1]) if len(ctx.args) > 1 and ctx.args[1].isdigit() else 1
        qty = max(1, min(qty, 10 - have))
        if have >= 10:
            return ctx.reply("You already hold the maximum of 10 tickets.")
        if ctx.user["coins"] < qty * TICKET:
            return ctx.reply(f"Tickets cost {TICKET} {COIN} each.")
        add_coins(ctx.sender, -qty * TICKET, "lottery")
        db("INSERT INTO lottery(uid,tickets) VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET tickets=tickets+?",
           (ctx.sender, qty, qty))
        return ctx.reply(f"🎟️ Bought {qty} ticket(s). Good luck! The draw is at midnight (WAT).")
    row = db("SELECT COALESCE(SUM(tickets),0) AS t, COUNT(*) AS p FROM lottery")[0]
    mine = (db("SELECT tickets FROM lottery WHERE uid=?", (ctx.sender,)) or [{"tickets": 0}])[0]["tickets"]
    ctx.reply(f"🎟️ Lottery\nPot: {row['t'] * TICKET} {COIN}  |  Players: {row['p']}\nYour tickets: {mine}\n"
              f"Buy: {ctx.prefix}lottery buy <1-10> ({TICKET} {COIN} each). The winner gets 90% of the pot.")


@on_tick
def _lottery_draw():
    if get_setting("lottery_day") == today():
        return
    first = get_setting("lottery_day") is None
    set_setting("lottery_day", today())
    rows = db("SELECT uid,tickets FROM lottery")
    if first or not rows:
        return
    pool = [r["uid"] for r in rows for _ in range(r["tickets"])]
    winner = random.choice(pool)
    prize = int(len(pool) * TICKET * 0.9)
    db("DELETE FROM lottery")
    add_coins(winner, prize, "lottery win")
    send_text(winner, f"🎉 You won the lottery! +{prize} {COIN}")
    for r in rows:
        if r["uid"] != winner:
            send_text(r["uid"], f"🎟️ The lottery was drawn. {prize} {COIN} went to another player. Try again!")


# -------------------------------------------------------------------- jackpot
@command("jackpot", "casino", reg=True)
def jackpot(ctx):
    pot = int(get_setting("jackpot", 0))
    if ctx.arg.lower() != "play":
        return ctx.reply(f"💎 Jackpot pot: {pot} {COIN}\nEvery lost bet feeds it. Try your luck for 200 {COIN} "
                         f"(2% chance): {ctx.prefix}jackpot play")
    if ctx.user["coins"] < 200:
        return ctx.reply("You need 200 coins to play.")
    add_coins(ctx.sender, -200, "jackpot")
    if random.random() < 0.02:
        add_coins(ctx.sender, pot + 200, "jackpot win")
        set_setting("jackpot", 0)
        return ctx.reply(f"💎🎉 JACKPOT! You won {pot + 200} {COIN}!")
    set_setting("jackpot", pot + 200)
    ctx.reply("💨 No luck this time. Your 200 went into the pot.")
