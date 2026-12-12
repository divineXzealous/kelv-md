import json
import random
import re
import time

from core import (COIN, add_coins, command, cooldown, db, fmt_time, get_meta, get_user, level_of,
                  norm_number, send_text, set_meta, update_user, user_exists)
from plugin_economy import ITEMS, _inv

MAX_MEMBERS = 20


# ----------------------------------------------------------------------- clans
def _clan_of(uid):
    r = db("SELECT clan FROM clan_members WHERE uid=?", (uid,))
    return r[0]["clan"] if r else None


def _members(clan):
    return [r["uid"] for r in db("SELECT uid FROM clan_members WHERE clan=?", (clan,))]


def _strength(clan):
    s = 0
    for uid in _members(clan):
        u = get_user(uid)
        s += u["xp"] + get_meta(uid).get("power", 0) * 100 + 50
    return s


@command("clan", "social", reg=True)
def clan(ctx):
    sub = ctx.args[0].lower() if ctx.args else "info"
    rest = " ".join(ctx.args[1:])
    mine = _clan_of(ctx.sender)
    if sub == "create":
        if mine:
            return ctx.reply("Leave your current clan first.")
        if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", rest):
            return ctx.reply("Clan names are 3-16 letters, numbers or underscores.")
        if db("SELECT 1 FROM clans WHERE lower(name)=lower(?)", (rest,)):
            return ctx.reply("That name is taken.")
        if ctx.user["coins"] < 2000:
            return ctx.reply(f"Creating a clan costs 2000 {COIN}.")
        add_coins(ctx.sender, -2000, "clan")
        db("INSERT INTO clans(name,owner) VALUES(?,?)", (rest, ctx.sender))
        db("INSERT INTO clan_members(uid,clan) VALUES(?,?)", (ctx.sender, rest))
        return ctx.reply(f"🏰 Clan *{rest}* founded! Others join with {ctx.prefix}clan join {rest}")
    if sub == "join":
        row = db("SELECT name FROM clans WHERE lower(name)=lower(?)", (rest,))
        if mine:
            return ctx.reply("Leave your current clan first.")
        if not row:
            return ctx.reply("No clan with that name.")
        if len(_members(row[0]["name"])) >= MAX_MEMBERS:
            return ctx.reply("That clan is full.")
        db("INSERT INTO clan_members(uid,clan) VALUES(?,?)", (ctx.sender, row[0]["name"]))
        return ctx.reply(f"✅ You joined {row[0]['name']}!")
    if sub == "leave":
        if not mine:
            return ctx.reply("You're not in a clan.")
        c = db("SELECT * FROM clans WHERE name=?", (mine,))[0]
        if c["owner"] == ctx.sender and len(_members(mine)) > 1:
            return ctx.reply("You're the leader. Use clan kick on everyone or hand over with clan lead <number>.")
        db("DELETE FROM clan_members WHERE uid=?", (ctx.sender,))
        if c["owner"] == ctx.sender:
            if c["treasury"]:
                add_coins(ctx.sender, c["treasury"], "clan treasury")
            db("DELETE FROM clans WHERE name=?", (mine,))
            return ctx.reply("🏚️ You disbanded the clan and took the treasury.")
        return ctx.reply("👋 You left the clan.")
    if sub in ("kick", "lead"):
        c = db("SELECT * FROM clans WHERE name=?", (mine,)) if mine else []
        t = norm_number(rest)
        if not c or c[0]["owner"] != ctx.sender:
            return ctx.reply("Only a clan leader can do that.")
        if t == ctx.sender or _clan_of(t) != mine:
            return ctx.reply("That player isn't a member of your clan.")
        if sub == "kick":
            db("DELETE FROM clan_members WHERE uid=?", (t,))
            return ctx.reply(f"🥾 Removed {t}.")
        db("UPDATE clans SET owner=? WHERE name=?", (t, mine))
        return ctx.reply(f"👑 {t} is now the leader.")
    if sub == "top":
        rows = db("SELECT name, treasury FROM clans")
        rows.sort(key=lambda r: _strength(r["name"]), reverse=True)
        if not rows:
            return ctx.reply("No clans yet.")
        return ctx.reply("🏆 Strongest clans\n\n" + "\n".join(
            f"{i + 1}. {r['name']} — power {_strength(r['name'])}, {len(_members(r['name']))} members"
            for i, r in enumerate(rows[:10])))
    name = rest or mine  # info
    c = db("SELECT * FROM clans WHERE lower(name)=lower(?)", (name or "",))
    if not c:
        return ctx.reply(f"You're not in a clan.\n{ctx.prefix}clan create <name> (2000 {COIN})\n"
                         f"{ctx.prefix}clan join <name>  |  {ctx.prefix}clan top")
    c = c[0]
    ms = _members(c["name"])
    names = ", ".join(("👑" if m == c["owner"] else "") + get_user(m)["name"] for m in ms[:10])
    ctx.reply(f"🏰 *{c['name']}*\nLeader: {get_user(c['owner'])['name']}\nMembers: {len(ms)}/{MAX_MEMBERS}\n"
              f"Power: {_strength(c['name'])}\nTreasury: {c['treasury']} {COIN}\n\n{names}")


@command("treasury", "social", reg=True)
def treasury(ctx):
    mine = _clan_of(ctx.sender)
    if not mine:
        return ctx.reply("Join a clan first.")
    c = db("SELECT * FROM clans WHERE name=?", (mine,))[0]
    sub = ctx.args[0].lower() if ctx.args else ""
    if sub in ("deposit", "withdraw") and len(ctx.args) > 1 and ctx.args[1].isdigit() and int(ctx.args[1]) > 0:
        n = int(ctx.args[1])
        if sub == "deposit":
            if n > ctx.user["coins"]:
                return ctx.reply(f"You only have {ctx.user['coins']} {COIN}.")
            add_coins(ctx.sender, -n, "treasury")
            db("UPDATE clans SET treasury=treasury+? WHERE name=?", (n, mine))
            return ctx.reply(f"🏦 Deposited {n} {COIN}. Treasury: {c['treasury'] + n}")
        if c["owner"] != ctx.sender:
            return ctx.reply("Only the clan leader can withdraw.")
        if n > c["treasury"]:
            return ctx.reply(f"The treasury holds {c['treasury']} {COIN}.")
        db("UPDATE clans SET treasury=treasury-? WHERE name=?", (n, mine))
        add_coins(ctx.sender, n, "treasury")
        return ctx.reply(f"💰 Withdrew {n} {COIN}.")
    ctx.reply(f"🏦 {mine} treasury: {c['treasury']} {COIN}\n{ctx.prefix}treasury deposit <n>  |  "
              f"{ctx.prefix}treasury withdraw <n> (leader)")


@command("reward", "social", reg=True)
def reward(ctx):
    mine = _clan_of(ctx.sender)
    if not mine:
        return ctx.reply("Join a clan to get clan rewards.")
    left = cooldown(ctx.sender, "clanreward", 86400)
    if left:
        return ctx.reply(f"⏳ Next clan reward in {fmt_time(left)}.")
    n = len(_members(mine))
    amt = 100 + 50 * n
    add_coins(ctx.sender, amt, "clan reward")
    db("UPDATE clans SET treasury=treasury+? WHERE name=?", (amt // 10, mine))
    ctx.reply(f"🎁 Clan reward: +{amt} {COIN} ({n} members). {amt // 10} also went to the treasury.")


@command("groupwar", "social", reg=True)
def groupwar(ctx):
    mine = _clan_of(ctx.sender)
    c = db("SELECT * FROM clans WHERE name=?", (mine,)) if mine else []
    if not c or c[0]["owner"] != ctx.sender:
        return ctx.reply("Only a clan leader can declare war.")
    foe = db("SELECT * FROM clans WHERE lower(name)=lower(?)", (ctx.arg,))
    if not foe or foe[0]["name"] == mine:
        return ctx.usage("<enemy clan name>")
    left = cooldown(ctx.sender, "groupwar", 3600)
    if left:
        return ctx.reply(f"⏳ Your clan can fight again in {fmt_time(left)}.")
    a, b = _strength(mine), _strength(foe[0]["name"])
    win_a = random.random() < a / max(1, a + b)
    w, l = (c[0], foe[0]) if win_a else (foe[0], c[0])
    loot = min(1000, max(0, l["treasury"] // 10))
    db("UPDATE clans SET treasury=treasury-? WHERE name=?", (loot, l["name"]))
    db("UPDATE clans SET treasury=treasury+? WHERE name=?", (loot, w["name"]))
    msg = (f"⚔️ *{mine}* ({a}) vs *{foe[0]['name']}* ({b})\n🏆 {w['name']} wins and takes {loot} {COIN} from "
           f"{l['name']}'s treasury!")
    ctx.reply(msg)
    send_text(foe[0]["owner"], msg)


# -------------------------------------------------------------------- marriage
PROPOSALS = {}


@command("marry", "social", reg=True)
def marry(ctx):
    me = get_meta(ctx.sender)
    sub = ctx.args[0].lower() if ctx.args else ""
    if sub in ("accept", "decline"):
        p = PROPOSALS.pop(ctx.sender, None)
        if not p or time.time() - p["ts"] > 600:
            return ctx.reply("No proposal waiting for you.")
        if sub == "decline":
            send_text(p["from"], f"💔 {ctx.name} said no.")
            return ctx.reply("You declined.")
        if me.get("spouse") or get_meta(p["from"]).get("spouse"):
            return ctx.reply("Someone is already married.")
        set_meta(ctx.sender, spouse=p["from"])
        set_meta(p["from"], spouse=ctx.sender)
        send_text(p["from"], f"💍 {ctx.name} said yes! You're married!")
        return ctx.reply("💍 Congratulations, you're married!")
    target = norm_number(ctx.arg)
    if not target:
        return ctx.usage("<phone number>  |  accept  |  decline")
    if me.get("spouse"):
        return ctx.reply("You're already married. Use divorce first.")
    if target == ctx.sender or not user_exists(target) or not get_user(target)["registered"]:
        return ctx.reply("Pick a different, registered player.")
    if get_meta(target).get("spouse"):
        return ctx.reply("They're already married.")
    if ctx.user["coins"] < 1000:
        return ctx.reply(f"A ring costs 1000 {COIN}.")
    add_coins(ctx.sender, -1000, "ring")
    PROPOSALS[target] = {"from": ctx.sender, "ts": time.time()}
    send_text(target, f"💍 {ctx.name} proposes to you!\n{ctx.prefix}marry accept  or  {ctx.prefix}marry decline")
    ctx.reply("💍 Proposal sent. They have 10 minutes to answer.")


@command("divorce", "social", reg=True)
def divorce(ctx):
    sp = get_meta(ctx.sender).get("spouse")
    if not sp:
        return ctx.reply("You're not married.")
    if ctx.user["coins"] < 500:
        return ctx.reply(f"A divorce costs 500 {COIN}.")
    add_coins(ctx.sender, -500, "divorce")
    set_meta(ctx.sender, spouse=None)
    set_meta(sp, spouse=None)
    send_text(sp, f"💔 {ctx.name} divorced you.")
    ctx.reply("💔 You're divorced.")


# ---------------------------------------------------------------------- market
@command("market", "social", reg=True)
def market(ctx):
    sub = ctx.args[0].lower() if ctx.args else "list"
    if sub == "sell":
        if len(ctx.args) < 4 or not ctx.args[2].isdigit() or not ctx.args[3].isdigit():
            return ctx.usage("sell <item> <qty> <price each>")
        key, qty, price = ctx.args[1].lower(), int(ctx.args[2]), int(ctx.args[3])
        inv = _inv(ctx.user)
        if key not in ITEMS or qty < 1 or price < 1 or inv.get(key, 0) < qty:
            return ctx.reply("Check the item, quantity and that you own enough.")
        inv[key] -= qty
        if not inv[key]:
            del inv[key]
        update_user(ctx.sender, inv=json.dumps(inv))
        db("INSERT INTO market(seller,item,price,qty) VALUES(?,?,?,?)", (ctx.sender, key, price, qty))
        return ctx.reply(f"📦 Listed {qty} × {ITEMS[key][0]} at {price} {COIN} each.")
    if sub == "cancel" and len(ctx.args) > 1 and ctx.args[1].isdigit():
        row = db("SELECT * FROM market WHERE id=? AND seller=?", (int(ctx.args[1]), ctx.sender))
        if not row:
            return ctx.reply("That isn't your listing.")
        db("DELETE FROM market WHERE id=?", (row[0]["id"],))
        inv = _inv(ctx.user)
        inv[row[0]["item"]] = inv.get(row[0]["item"], 0) + row[0]["qty"]
        update_user(ctx.sender, inv=json.dumps(inv))
        return ctx.reply("↩️ Listing cancelled and items returned.")
    if sub == "buy" and len(ctx.args) > 1 and ctx.args[1].isdigit():
        row = db("SELECT * FROM market WHERE id=?", (int(ctx.args[1]),))
        if not row:
            return ctx.reply("No such listing.")
        row = row[0]
        qty = int(ctx.args[2]) if len(ctx.args) > 2 and ctx.args[2].isdigit() else 1
        qty = max(1, min(qty, row["qty"]))
        cost = qty * row["price"]
        if row["seller"] == ctx.sender:
            return ctx.reply("That's your own listing. Use market cancel.")
        if ctx.user["coins"] < cost:
            return ctx.reply(f"You need {cost} {COIN}.")
        add_coins(ctx.sender, -cost, "market buy")
        add_coins(row["seller"], int(cost * 0.95), "market sale")
        if qty == row["qty"]:
            db("DELETE FROM market WHERE id=?", (row["id"],))
        else:
            db("UPDATE market SET qty=qty-? WHERE id=?", (qty, row["id"]))
        inv = _inv(ctx.user)
        inv[row["item"]] = inv.get(row["item"], 0) + qty
        update_user(ctx.sender, inv=json.dumps(inv))
        send_text(row["seller"], f"💰 Sold {qty} × {ITEMS[row['item']][0]} for {int(cost * 0.95)} {COIN} (5% fee).")
        return ctx.reply(f"✅ Bought {qty} × {ITEMS[row['item']][0]} for {cost} {COIN}.")
    rows = db("SELECT * FROM market ORDER BY id DESC LIMIT 15")
    if not rows:
        return ctx.reply(f"🏪 The market is empty. List something: {ctx.prefix}market sell <item> <qty> <price>")
    ctx.reply("🏪 Market\n\n" + "\n".join(
        f"#{r['id']} {r['qty']} × {ITEMS[r['item']][0]} — {r['price']} {COIN} each" for r in rows)
        + f"\n\n{ctx.prefix}market buy <id> [qty]  |  sell  |  cancel <id>  (5% seller fee)")


@command("prices", "social")
def prices(ctx):
    low = {r["item"]: r["p"] for r in db("SELECT item, MIN(price) AS p FROM market GROUP BY item")}
    ctx.reply("💹 Prices\n\n" + "\n".join(
        f"{ITEMS[k][0]}: shop {v[1]} {COIN}" + (f"  |  market from {low[k]}" if k in low else "")
        for k, v in ITEMS.items()))
