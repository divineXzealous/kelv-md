import json
import random

from core import (COIN, add_coins, add_xp, bonus, command, cooldown, db, fmt_time, get_user,
                  norm_number, parse_amount, update_user, user_exists)

ITEMS = {
    "rod": ("🎣 Fishing Rod", 500),
    "pickaxe": ("⛏️ Pickaxe", 800),
    "bow": ("🏹 Hunting Bow", 700),
    "phone": ("📱 Phone", 1500),
    "laptop": ("💻 Laptop", 2000),
    "car": ("🚗 Car", 10000),
    "house": ("🏠 House", 50000),
}
JOBS = {"farmer": (100, 250), "driver": (150, 300), "developer": (250, 500),
        "doctor": (300, 600), "trader": (100, 700)}


def _inv(u):
    return json.loads(u["inv"] or "{}")


def _wait(ctx, left):
    ctx.reply(f"⏳ Try again in {fmt_time(left)}.")


@command("register", "economy")
def register(ctx):
    if ctx.user["registered"]:
        return ctx.reply("You're already registered.")
    update_user(ctx.sender, registered=1, coins=1000)
    ctx.reply(f"✅ Welcome, {ctx.name}! You got 1000 {COIN} to start.\nTry {ctx.prefix}daily and {ctx.prefix}work.")


@command("balance", "economy", reg=True)
def balance(ctx):
    u = ctx.user
    ctx.reply(f"👛 Wallet: {u['coins']} {COIN}\n🏦 Bank: {u['bank']} {COIN}")


@command("daily", "economy", reg=True)
def daily(ctx):
    left = cooldown(ctx.sender, "daily", 86400)
    if left:
        return _wait(ctx, left)
    amt = int(random.randint(500, 1000) * bonus(ctx.sender))
    add_coins(ctx.sender, amt)
    add_xp(ctx.sender, 20)
    ctx.reply(f"🎁 Daily reward: +{amt} {COIN}")


@command("job", "economy", reg=True)
def job(ctx):
    pick = ctx.arg.lower()
    if pick in JOBS:
        update_user(ctx.sender, job=pick)
        return ctx.reply(f"💼 You are now a {pick}. Use {ctx.prefix}work to earn.")
    lines = [f"• {j}: {lo}-{hi} {COIN}" for j, (lo, hi) in JOBS.items()]
    ctx.reply(f"Your job: {ctx.user['job']}\n\nAvailable:\n" + "\n".join(lines) + f"\n\nPick one: {ctx.prefix}job <name>")


@command("work", "economy", reg=True)
def work(ctx):
    left = cooldown(ctx.sender, "work", 3600)
    if left:
        return _wait(ctx, left)
    lo, hi = JOBS.get(ctx.user["job"], (50, 150))
    amt = int(random.randint(lo, hi) * bonus(ctx.sender))
    add_coins(ctx.sender, amt)
    add_xp(ctx.sender, 10)
    ctx.reply(f"💼 You worked hard and earned {amt} {COIN}")


def _activity(ctx, key, cd, lo, hi, emoji, ok, fail, fail_chance=0.2, tool=None):
    left = cooldown(ctx.sender, key, cd)
    if left:
        return _wait(ctx, left)
    if random.random() < fail_chance:
        return ctx.reply(f"{emoji} {fail}")
    amt = int(random.randint(lo, hi) * bonus(ctx.sender))
    bonus_txt = ""
    if tool and _inv(ctx.user).get(tool):
        amt *= 2
        bonus_txt = " (tool bonus ×2)"
    add_coins(ctx.sender, amt)
    add_xp(ctx.sender, 5)
    ctx.reply(f"{emoji} {ok} +{amt} {COIN}{bonus_txt}")


@command("beg", "economy", reg=True)
def beg(ctx):
    _activity(ctx, "beg", 300, 5, 60, "🙏", "A kind stranger helped you out.", "Everyone ignored you.", 0.35)


@command("search", "economy", reg=True)
def search(ctx):
    _activity(ctx, "search", 600, 20, 150, "🔍", "You searched around and found some cash.", "You found nothing but lint.")


@command("fish", "economy", reg=True)
def fish(ctx):
    _activity(ctx, "fish", 300, 40, 200, "🎣", "You caught a nice fish!", "Nothing bit today.", tool="rod")


@command("hunt", "economy", reg=True)
def hunt(ctx):
    _activity(ctx, "hunt", 300, 50, 250, "🏹", "You hunted successfully!", "The animals got away.", tool="bow")


@command("mine", "economy", reg=True)
def mine(ctx):
    _activity(ctx, "mine", 300, 60, 300, "⛏️", "You struck valuable ore!", "Just rocks this time.", tool="pickaxe")


@command("crime", "economy", reg=True)
def crime(ctx):
    left = cooldown(ctx.sender, "crime", 7200)
    if left:
        return _wait(ctx, left)
    if random.random() < 0.5:
        amt = random.randint(300, 800)
        add_coins(ctx.sender, amt)
        return ctx.reply(f"🕶️ The job went smoothly. +{amt} {COIN}")
    fine = min(random.randint(200, 400), ctx.user["coins"])
    add_coins(ctx.sender, -fine)
    ctx.reply(f"🚔 You got caught and fined {fine} {COIN}")


@command("rob", "economy", reg=True)
def rob(ctx):
    target = norm_number(ctx.args[0]) if ctx.args else ""
    if not target:
        return ctx.usage("<phone number>")
    if target == ctx.sender:
        return ctx.reply("You can't rob yourself 😅")
    if not user_exists(target) or not get_user(target)["registered"]:
        return ctx.reply("That person isn't registered.")
    left = cooldown(ctx.sender, "rob", 3600)
    if left:
        return _wait(ctx, left)
    victim = get_user(target)
    if victim["coins"] < 100:
        return ctx.reply("Not worth it, they're broke.")
    if random.random() < 0.4:
        amt = int(victim["coins"] * random.uniform(0.1, 0.3))
        add_coins(target, -amt)
        add_coins(ctx.sender, amt)
        extra = 0
        for b in db("SELECT * FROM bounties WHERE target=?", (target,)):
            extra += b["amount"]
        if extra:
            db("DELETE FROM bounties WHERE target=?", (target,))
            add_coins(ctx.sender, extra, "bounty")
        return ctx.reply(f"🦹 Success! You stole {amt} {COIN}" + (f"\n🎯 Bounty claimed: +{extra} {COIN}" if extra else ""))
    fine = min(random.randint(100, 300), ctx.user["coins"])
    add_coins(ctx.sender, -fine)
    ctx.reply(f"🚨 You were caught and paid {fine} {COIN} in fines.")


@command("deposit", "economy", reg=True)
def deposit(ctx):
    n = parse_amount(ctx, ctx.args[0] if ctx.args else "", ctx.user["coins"])
    if n is None:
        return
    db("UPDATE users SET coins=coins-?, bank=bank+? WHERE id=?", (n, n, ctx.sender))
    ctx.reply(f"🏦 Deposited {n} {COIN}")


@command("withdraw", "economy", reg=True)
def withdraw(ctx):
    n = parse_amount(ctx, ctx.args[0] if ctx.args else "", ctx.user["bank"])
    if n is None:
        return
    db("UPDATE users SET coins=coins+?, bank=bank-? WHERE id=?", (n, n, ctx.sender))
    ctx.reply(f"👛 Withdrew {n} {COIN}")


@command("give", "economy", reg=True)
def give(ctx):
    if len(ctx.args) < 2:
        return ctx.usage("<phone number> <amount>")
    target = norm_number(ctx.args[0])
    if target == ctx.sender or not user_exists(target) or not get_user(target)["registered"]:
        return ctx.reply("Pick a different, registered person.")
    n = parse_amount(ctx, ctx.args[1], ctx.user["coins"])
    if n is None:
        return
    add_coins(ctx.sender, -n)
    add_coins(target, n)
    ctx.reply(f"💸 Sent {n} {COIN} to {target}")


@command("leaderboard", "economy")
def leaderboard(ctx):
    rows = db("SELECT name, coins+bank AS t FROM users WHERE registered=1 ORDER BY t DESC LIMIT 10")
    if not rows:
        return ctx.reply("No one has registered yet.")
    medals = ["🥇", "🥈", "🥉"]
    lines = [f"{medals[i] if i < 3 else str(i + 1) + '.'} {r['name']}: {r['t']} {COIN}" for i, r in enumerate(rows)]
    ctx.reply("🏆 Richest players\n\n" + "\n".join(lines))


@command("profile", "economy", reg=True)
def profile(ctx):
    u = ctx.user
    ctx.reply(f"👤 {u['name']}\n⭐ Level {u['xp'] // 100 + 1} ({u['xp']} XP)\n💼 Job: {u['job']}\n"
              f"👛 {u['coins']} {COIN}  |  🏦 {u['bank']} {COIN}")


@command("rank", "economy", reg=True)
def rank(ctx):
    u = ctx.user
    pos = db("SELECT COUNT(*)+1 AS p FROM users WHERE registered=1 AND coins+bank > ?", (u["coins"] + u["bank"],))[0]["p"]
    ctx.reply(f"📊 You're #{pos} on the richest list, level {u['xp'] // 100 + 1}.")


@command("shop", "economy")
def shop(ctx):
    lines = [f"{key}: {name} — {price} {COIN}" for key, (name, price) in ITEMS.items()]
    ctx.reply("🛒 Shop\n\n" + "\n".join(lines) + f"\n\nBuy with {ctx.prefix}buy <item> [qty]")


@command("buy", "economy", reg=True)
def buy(ctx):
    if not ctx.args or ctx.args[0].lower() not in ITEMS:
        return ctx.usage("<item> [qty]  (see shop)")
    key = ctx.args[0].lower()
    qty = int(ctx.args[1]) if len(ctx.args) > 1 and ctx.args[1].isdigit() else 1
    qty = max(1, min(qty, 99))
    cost = ITEMS[key][1] * qty
    u = ctx.user
    if u["coins"] < cost:
        return ctx.reply(f"You need {cost} {COIN} but have {u['coins']}.")
    inv = _inv(u)
    inv[key] = inv.get(key, 0) + qty
    add_coins(ctx.sender, -cost)
    update_user(ctx.sender, inv=json.dumps(inv))
    ctx.reply(f"✅ Bought {qty} × {ITEMS[key][0]} for {cost} {COIN}")


@command("sell", "economy", reg=True)
def sell(ctx):
    if not ctx.args or ctx.args[0].lower() not in ITEMS:
        return ctx.usage("<item> [qty]")
    key = ctx.args[0].lower()
    u = ctx.user
    inv = _inv(u)
    qty = int(ctx.args[1]) if len(ctx.args) > 1 and ctx.args[1].isdigit() else 1
    if inv.get(key, 0) < qty or qty < 1:
        return ctx.reply("You don't have that many.")
    inv[key] -= qty
    if inv[key] == 0:
        del inv[key]
    gain = int(ITEMS[key][1] * 0.6) * qty
    add_coins(ctx.sender, gain)
    update_user(ctx.sender, inv=json.dumps(inv))
    ctx.reply(f"💰 Sold {qty} × {ITEMS[key][0]} for {gain} {COIN} (60% of price)")


@command("inventory", "economy", reg=True)
def inventory(ctx):
    inv = _inv(ctx.user)
    if not inv:
        return ctx.reply("🎒 Your inventory is empty. Visit the shop!")
    ctx.reply("🎒 Inventory\n\n" + "\n".join(f"{ITEMS[k][0]} × {v}" for k, v in inv.items() if k in ITEMS))
