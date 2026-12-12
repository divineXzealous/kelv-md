import json
import random
import time
from datetime import datetime

from core import (COIN, WAT, add_coins, add_xp, bonus, command, db, get_meta, get_user, level_of,
                  norm_number, set_meta, update_user, usage_count, today, user_exists)
from plugin_economy import ITEMS, _inv, shop

# Extra shop items: consumables and wearables
ITEMS.update({
    "potion": ("🧪 Lucky Potion", 300),
    "lootbox": ("🎁 Loot Box", 400),
    "shades": ("🕶️ Shades", 800),
    "sneakers": ("👟 Sneakers", 1200),
    "chain": ("⛓️ Gold Chain", 3000),
    "crown": ("👑 Crown", 5000),
})
WEARABLES = ("shades", "sneakers", "chain", "crown")
THEMES = {"classic": "🪙", "ocean": "🌊", "fire": "🔥", "space": "🚀", "forest": "🌲", "candy": "🍬"}
CLASSES = ("warrior", "mage", "rogue", "archer")


@command("store", "economy")
def store(ctx):
    shop(ctx)


# ------------------------------------------------------------------ character
@command("character", "economy", reg=True)
def character(ctx):
    m = get_meta(ctx.sender)
    if ctx.args:
        cls = ctx.args[-1].lower() if ctx.args[-1].lower() in CLASSES else m.get("char", {}).get("class", "warrior")
        name = " ".join(a for a in ctx.args if a.lower() != cls)[:20] or ctx.name
        set_meta(ctx.sender, char={"name": name, "class": cls})
        m = get_meta(ctx.sender)
    ch = m.get("char")
    if not ch:
        return ctx.reply(f"Create your hero: {ctx.prefix}character <name> [{'|'.join(CLASSES)}]")
    u = get_user(ctx.sender)
    lvl, power = level_of(u["xp"]), m.get("power", 0)
    theme = THEMES.get(m.get("theme", "classic"), "🪙")
    worn = " ".join(ITEMS[w][0].split()[0] for w in m.get("wearing", []) if w in ITEMS) or "nothing"
    ctx.reply(f"{theme} *{ch['name']}* the {ch['class']}\n⭐ Level {lvl}  |  🏅 Prestige {m.get('prestige', 0)}\n"
              f"⚔️ ATK {lvl * 2 + power * 3}   🛡️ DEF {lvl + power * 2}   🍀 LUCK {5 + power}\n"
              f"👕 Wearing: {worn}\n📈 Income bonus: ×{bonus(ctx.sender):.2f}")


# ------------------------------------------------------------- closet / wear
@command("closet", "economy", reg=True)
def closet(ctx):
    inv, worn = _inv(ctx.user), get_meta(ctx.sender).get("wearing", [])
    owned = [k for k in WEARABLES if inv.get(k)]
    if not owned:
        return ctx.reply(f"👕 Your closet is empty. Buy something with {ctx.prefix}buy shades")
    ctx.reply("👕 Closet\n\n" + "\n".join(f"{ITEMS[k][0]}{'  ✅ worn' if k in worn else ''}" for k in owned)
              + f"\n\nEach worn item gives +2% income. Use {ctx.prefix}wear <item> (max 3).")


@command("wear", "economy", reg=True)
def wear(ctx):
    key = ctx.args[0].lower() if ctx.args else ""
    if key not in WEARABLES:
        return ctx.usage("<" + "|".join(WEARABLES) + ">")
    if not _inv(ctx.user).get(key):
        return ctx.reply("You don't own that.")
    worn = get_meta(ctx.sender).get("wearing", [])
    if key in worn:
        worn.remove(key)
        msg = f"👕 Took off {ITEMS[key][0]}"
    elif len(worn) >= 3:
        return ctx.reply("You can wear 3 items at most. Take one off first.")
    else:
        worn.append(key)
        msg = f"✅ Now wearing {ITEMS[key][0]}"
    set_meta(ctx.sender, wearing=worn)
    ctx.reply(msg)


# ------------------------------------------------------------------- upgrade
@command("upgrade", "economy", reg=True)
def upgrade(ctx):
    power = get_meta(ctx.sender).get("power", 0)
    cost = 500 * (power + 1)
    if power >= 20:
        return ctx.reply("💪 You're at max power (20).")
    if ctx.arg.lower() != "confirm":
        return ctx.reply(f"💪 Power {power} → {power + 1} costs {cost} {COIN} (+5% income).\n"
                         f"Confirm with {ctx.prefix}upgrade confirm")
    if ctx.user["coins"] < cost:
        return ctx.reply(f"You need {cost} {COIN}.")
    add_coins(ctx.sender, -cost)
    set_meta(ctx.sender, power=power + 1)
    ctx.reply(f"💪 Power is now {power + 1}. Income bonus ×{bonus(ctx.sender):.2f}")


# ------------------------------------------------------------------- history
@command("history", "economy", reg=True)
def history(ctx):
    rows = db("SELECT ts,n,why FROM ledger WHERE uid=? ORDER BY id DESC LIMIT 12", (ctx.sender,))
    if not rows:
        return ctx.reply("No transactions yet.")
    ctx.reply("🧾 Recent activity\n\n" + "\n".join(
        f"{datetime.fromtimestamp(r['ts'], WAT).strftime('%d/%m %H:%M')}  {r['n']:+d} {COIN}  {r['why']}" for r in rows))


# ------------------------------------------------------------------- bounties
@command("bounty", "economy", reg=True)
def bounty(ctx):
    if len(ctx.args) < 2 or not ctx.args[1].isdigit():
        return ctx.usage("<phone number> <amount>  (min 100)")
    target, amt = norm_number(ctx.args[0]), int(ctx.args[1])
    if target == ctx.sender or not user_exists(target) or not get_user(target)["registered"]:
        return ctx.reply("Pick a different, registered player.")
    if amt < 100 or amt > ctx.user["coins"]:
        return ctx.reply(f"Amount must be 100 or more, and you have {ctx.user['coins']} {COIN}.")
    add_coins(ctx.sender, -amt, "bounty placed")
    db("INSERT INTO bounties(target,placer,amount) VALUES(?,?,?)", (target, ctx.sender, amt))
    ctx.reply(f"🎯 Bounty of {amt} {COIN} placed on {target}. Whoever robs them successfully collects it.")


@command("bounties", "economy")
def bounties(ctx):
    rows = db("SELECT target, SUM(amount) AS t FROM bounties GROUP BY target ORDER BY t DESC LIMIT 10")
    if not rows:
        return ctx.reply("🎯 No active bounties.")
    ctx.reply("🎯 Most wanted\n\n" + "\n".join(f"{i + 1}. {r['target']}: {r['t']} {COIN}" for i, r in enumerate(rows)))


# ----------------------------------------------------------------------- use
@command("use", "economy", reg=True)
def use(ctx):
    key = ctx.args[0].lower() if ctx.args else ""
    if key not in ("potion", "lootbox"):
        return ctx.usage("<potion|lootbox>")
    inv = _inv(ctx.user)
    if not inv.get(key):
        return ctx.reply("You don't have that. Check the shop.")
    inv[key] -= 1
    if not inv[key]:
        del inv[key]
    update_user(ctx.sender, inv=json.dumps(inv))
    if key == "potion":
        set_meta(ctx.sender, potion_until=time.time() + 3600)
        return ctx.reply("🧪 You feel lucky! +50% income for 1 hour.")
    win = random.randint(100, 900)
    add_coins(ctx.sender, win, "lootbox")
    ctx.reply(f"🎁 The loot box held {win} {COIN}!")


# --------------------------------------------------------------------- theme
@command("theme", "economy", reg=True)
def theme(ctx):
    pick = ctx.arg.lower()
    if pick in THEMES:
        set_meta(ctx.sender, theme=pick)
        return ctx.reply(f"{THEMES[pick]} Theme set to {pick}. See it on {ctx.prefix}character")
    ctx.reply("🎨 Themes: " + ", ".join(f"{e} {n}" for n, e in THEMES.items()) + f"\nPick one: {ctx.prefix}theme <name>")


# --------------------------------------------------------------------- vault
def _vault_tick(uid):
    m = get_meta(uid)
    v, ts = m.get("vault", 0), m.get("vault_ts", time.time())
    days = min(30, int((time.time() - ts) // 86400))
    if v and days > 0:  # 1% interest per full day, max 30 days at a time
        v += int(v * 0.01 * days)
        set_meta(uid, vault=v, vault_ts=ts + days * 86400)
    return v


@command("vault", "economy", reg=True)
def vault(ctx):
    v = _vault_tick(ctx.sender)
    sub = ctx.args[0].lower() if ctx.args else ""
    if sub in ("deposit", "withdraw") and len(ctx.args) > 1 and ctx.args[1].isdigit():
        n = int(ctx.args[1])
        if n <= 0:
            return ctx.reply("Enter an amount above 0.")
        if sub == "deposit":
            if n > ctx.user["coins"]:
                return ctx.reply(f"You only have {ctx.user['coins']} {COIN}.")
            add_coins(ctx.sender, -n, "vault")
            set_meta(ctx.sender, vault=v + n, vault_ts=time.time() if not v else get_meta(ctx.sender).get("vault_ts"))
            return ctx.reply(f"🔐 Locked {n} {COIN}. Vault: {v + n} {COIN}")
        if n > v:
            return ctx.reply(f"Your vault holds {v} {COIN}.")
        add_coins(ctx.sender, n, "vault")
        set_meta(ctx.sender, vault=v - n)
        return ctx.reply(f"🔓 Took out {n} {COIN}. Vault: {v - n} {COIN}")
    ctx.reply(f"🔐 Vault: {v} {COIN}\nSafe from robbers and earns 1% interest per day.\n"
              f"{ctx.prefix}vault deposit <n>  |  {ctx.prefix}vault withdraw <n>")


# -------------------------------------------------------------------- quests
QUESTS = [
    ("work", "Work 3 times", ["work"], 3, 300),
    ("gather", "Fish, hunt or mine 4 times", ["fish", "hunt", "mine"], 4, 250),
    ("casino", "Play 3 casino games", ["gamble", "slots", "coinflip", "roulette", "dd", "blackjack"], 3, 300),
    ("daily", "Claim your daily reward", ["daily"], 1, 100),
]


@command("quests", "economy", reg=True)
def quests(ctx):
    day = today()
    claimed = get_meta(ctx.sender).get("q_claimed", {})
    done_today = claimed.get(day, [])
    lines, total = [], 0
    for qid, desc, cmds, target, reward in QUESTS:
        n = usage_count(ctx.sender, cmds, day)
        ok = n >= target
        if qid in done_today:
            mark = "🏁 claimed"
        elif ok:
            mark = "✅ ready"
            if ctx.arg.lower() == "claim":
                total += reward
                done_today.append(qid)
                mark = f"🎉 +{reward} {COIN}"
        else:
            mark = f"{n}/{target}"
        lines.append(f"• {desc} — {reward} {COIN}  [{mark}]")
    if total:
        add_coins(ctx.sender, total, "quests")
        set_meta(ctx.sender, q_claimed={day: done_today})
    ctx.reply("📜 Daily quests\n\n" + "\n".join(lines) + (f"\n\nCollected {total} {COIN}!" if total
              else f"\n\nClaim finished ones with {ctx.prefix}quests claim"))


# -------------------------------------------------------------------- badges
@command("badges", "economy", reg=True)
def badges(ctx):
    u, m = get_user(ctx.sender), get_meta(ctx.sender)
    inv = _inv(u)
    checks = [
        ("💰 Rich", u["coins"] + u["bank"] >= 10000),
        ("🏦 Banker", u["bank"] >= 5000),
        ("💼 Hard worker", usage_count(ctx.sender, "work") >= 50),
        ("🎰 High roller", usage_count(ctx.sender, ["gamble", "slots", "coinflip", "roulette", "dd", "blackjack"]) >= 50),
        ("🛒 Collector", len([k for k in inv if k in ITEMS]) >= 5),
        ("💍 Married", bool(m.get("spouse"))),
        ("🏅 Prestige", m.get("prestige", 0) >= 1),
        ("🔥 Veteran", level_of(u["xp"]) >= 10),
    ]
    have = [b for b, ok in checks if ok]
    todo = [b for b, ok in checks if not ok]
    ctx.reply("🏆 Badges\n\n" + ("\n".join(have) if have else "None yet") + "\n\nLocked: " + (", ".join(todo) or "none!"))


# -------------------------------------------------------------------- season
@command("season", "economy")
def season(ctx):
    now = datetime.now(WAT)
    start = datetime(now.year, now.month, 1, tzinfo=WAT).timestamp()
    rows = db("SELECT l.uid, u.name, SUM(l.n) AS t FROM ledger l JOIN users u ON u.id=l.uid "
              "WHERE l.ts>=? AND l.n>0 GROUP BY l.uid ORDER BY t DESC LIMIT 10", (start,))
    head = f"🏁 Season: {now.strftime('%B %Y')}\nTop earners this month\n\n"
    if not rows:
        return ctx.reply(head + "No earnings yet. Be the first!")
    ctx.reply(head + "\n".join(f"{i + 1}. {r['name']}: {r['t']} {COIN}" for i, r in enumerate(rows)))


# ------------------------------------------------------------------ prestige
@command("prestige", "economy", reg=True)
def prestige(ctx):
    u, m = get_user(ctx.sender), get_meta(ctx.sender)
    lvl = level_of(u["xp"])
    if lvl < 10:
        return ctx.reply(f"🏅 Prestige unlocks at level 10 (you're level {lvl}).\n"
                         "It resets your coins, bank, XP, items and power for a permanent +10% income star.")
    if ctx.arg.lower() != "confirm":
        return ctx.reply(f"🏅 Prestige {m.get('prestige', 0)} → {m.get('prestige', 0) + 1}\n"
                         "⚠️ This resets your coins, bank, XP, items and power. You keep badges and your vault.\n"
                         f"Confirm with {ctx.prefix}prestige confirm")
    update_user(ctx.sender, coins=1000, bank=0, xp=0, inv="{}")
    set_meta(ctx.sender, prestige=m.get("prestige", 0) + 1, power=None, wearing=None)
    ctx.reply(f"🏅 Prestige {m.get('prestige', 0) + 1} reached! Permanent income bonus is now ×{bonus(ctx.sender):.2f}")
