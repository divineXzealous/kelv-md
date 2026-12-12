"""Arcade games: snake, 2048, flap, runner, dodge, slice, mario, tetris, doom."""
import random

from core import command, end_session, start_session
from plugin_quiz import reward

DIRS = {"w": (-1, 0), "s": (1, 0), "a": (0, -1), "d": (0, 1)}


# ============================================================================= snake
def _snake_view(st):
    n = st["n"]
    head = st["body"][-1]
    rows = []
    for r in range(n):
        rows.append("".join("🟢" if (r, c) == head else "🟩" if (r, c) in st["body"]
                            else "🍎" if (r, c) == st["food"] else "⬛" for c in range(n)))
    return "\n".join(rows) + f"\nScore: {len(st['body']) - 3}"


def _snake_food(st):
    free = [(r, c) for r in range(st["n"]) for c in range(st["n"]) if (r, c) not in st["body"]]
    return random.choice(free) if free else None


def _snake_move(ctx, sess, text):
    st, n = sess["state"], sess["state"]["n"]
    moved = False
    for ch in text.lower():
        if ch not in DIRS:
            continue
        dr, dc = DIRS[ch]
        if (dr, dc) == (-st["dir"][0], -st["dir"][1]):
            continue  # can't reverse into yourself
        st["dir"] = (dr, dc)
        hr, hc = st["body"][-1]
        nxt = (hr + dr, hc + dc)
        moved = True
        grows = nxt == st["food"]
        tail = [] if grows else [st["body"][0]]
        if not (0 <= nxt[0] < n and 0 <= nxt[1] < n) or (nxt in st["body"] and nxt not in tail):
            score = len(st["body"]) - 3
            end_session(ctx.sender)
            return ctx.reply(f"{_snake_view(st)}\n\n💀 Game over! Score {score}."
                             f"{reward(ctx, 'snake', score, score >= 5, min(100, score * 8))}")
        if not grows:
            st["body"].pop(0)
        st["body"].append(nxt)
        if grows:
            st["food"] = _snake_food(st)
            if st["food"] is None:
                end_session(ctx.sender)
                return ctx.reply(f"{_snake_view(st)}\n\n🏆 You filled the board!{reward(ctx, 'snake', 99, True, 100)}")
    ctx.reply(_snake_view(st) if moved else "Steer with w/a/s/d. Chain moves like: ddss")


@command("snake", "games")
def snake(ctx):
    st = {"n": 8, "body": [(4, 1), (4, 2), (4, 3)], "dir": (0, 1), "food": None}
    st["food"] = _snake_food(st)
    start_session(ctx.sender, "snake", _snake_move, st)
    ctx.reply("🐍 Snake! Eat 🍎 and don't hit walls or yourself. Steer with w/a/s/d; "
              "each letter moves the snake one step, so chain moves like: ddss.\n\n"
              + _snake_view(st))


# ============================================================================= 2048
def _slide_left(row):
    vals = [v for v in row if v]
    out, gained, i = [], 0, 0
    while i < len(vals):
        if i + 1 < len(vals) and vals[i] == vals[i + 1]:
            out.append(vals[i] * 2)
            gained += vals[i] * 2
            i += 2
        else:
            out.append(vals[i])
            i += 1
    return out + [0] * (4 - len(out)), gained


def _move2048(b, ch):
    g = [row[:] for row in b]
    if ch in "sd":
        g = [row[::-1] for row in g] if ch == "d" else g
    if ch in "ws":
        g = [list(col) for col in zip(*g)]
        if ch == "s":
            g = [row[::-1] for row in g]
    gained, res = 0, []
    for row in g:
        new, add = _slide_left(row)
        res.append(new)
        gained += add
    if ch in "ws":
        if ch == "s":
            res = [row[::-1] for row in res]
        res = [list(col) for col in zip(*res)]
    elif ch == "d":
        res = [row[::-1] for row in res]
    return res, gained


def _spawn(b):
    free = [(r, c) for r in range(4) for c in range(4) if not b[r][c]]
    if free:
        r, c = random.choice(free)
        b[r][c] = 4 if random.random() < 0.1 else 2


def _view2048(st):
    rows = "\n".join("".join(f"{v or '·':>5}" for v in row) for row in st["b"])
    return f"```{rows}```\nScore: {st['score']}"


def _dead(b):
    return all(_move2048(b, ch)[0] == b for ch in "wasd")


def _g2048_move(ctx, sess, text):
    st = sess["state"]
    moved = False
    for ch in text.lower():
        if ch not in DIRS:
            continue
        nb, gain = _move2048(st["b"], ch)
        if nb == st["b"]:
            continue
        st["b"], st["score"] = nb, st["score"] + gain
        _spawn(st["b"])
        moved = True
        if any(v >= 2048 for row in st["b"] for v in row):
            end_session(ctx.sender)
            return ctx.reply(f"{_view2048(st)}\n\n🏆 2048! You win!{reward(ctx, '2048', st['score'], True, 150)}")
        if _dead(st["b"]):
            end_session(ctx.sender)
            return ctx.reply(f"{_view2048(st)}\n\n💀 No moves left!"
                             f"{reward(ctx, '2048', st['score'], st['score'] >= 1000, min(100, st['score'] // 40))}")
    ctx.reply(_view2048(st) if moved else "Slide with w/a/s/d (that move changes nothing). Chain moves like: wasd")


@command("2048", "games")
def game2048(ctx):
    st = {"b": [[0] * 4 for _ in range(4)], "score": 0}
    _spawn(st["b"])
    _spawn(st["b"])
    start_session(ctx.sender, "2048", _g2048_move, st)
    ctx.reply("🔢 2048! Merge equal tiles. Slide with w/a/s/d (chain moves like: wasd).\n\n" + _view2048(st))


# ============================================================================= flap
def _flap_view(st):
    nxt = st["pipes"][st["i"]:st["i"] + 2]
    rows = []
    for r in range(5):
        row = "🐦" if r == st["r"] else "⬛"
        for g in nxt:
            row += "⬛" if g <= r <= g + 1 else "🟩"
        rows.append(row)
    return "\n".join(rows) + f"\nPipes passed: {st['i']}/{len(st['pipes'])}"


def _flap_move(ctx, sess, text):
    st = sess["state"]
    t = text.lower().replace(" ", "")
    if not t or any(ch not in "uds" for ch in t):
        return ctx.reply("Send u (up), d (down) or s (stay). You can move up to 2 rows: uu, dd.")
    move = max(-2, min(2, t.count("d") - t.count("u")))
    st["r"] = max(0, min(4, st["r"] + move))
    g = st["pipes"][st["i"]]
    if not g <= st["r"] <= g + 1:
        end_session(ctx.sender)
        return ctx.reply(f"{_flap_view(st)}\n\n💥 Crashed into a pipe! Passed {st['i']}."
                         f"{reward(ctx, 'flap', st['i'], st['i'] >= 6, st['i'] * 4)}")
    st["i"] += 1
    if st["i"] >= len(st["pipes"]):
        end_session(ctx.sender)
        return ctx.reply(f"🏆 You flew through all {st['i']} pipes!{reward(ctx, 'flap', st['i'], True, 60)}")
    ctx.reply(_flap_view(st))


@command("flap", "games")
def flap(ctx):
    st = {"r": 2, "i": 0, "pipes": [random.randint(0, 3) for _ in range(12)]}
    start_session(ctx.sender, "flap", _flap_move, st)
    ctx.reply("🐦 Flappy bird! Fly through the gaps in 🟩 pipes. Each turn send u / d / s "
              "(uu or dd for 2 rows).\n\n" + _flap_view(st))


# =========================================================================== runner
def _runner_hazards(n=3):
    blocked = random.sample(range(n), random.choice((1, 2)))
    return {i for i in blocked}


def _runner_view(st):
    return "".join("🪨" if i in st["h"] else "⬜" for i in range(3)) + f"\n🏃 Distance: {st['score']}/15"


def _runner_move(ctx, sess, text):
    st = sess["state"]
    t = text.strip().lower()
    lane = {"1": 0, "2": 1, "3": 2, "l": 0, "m": 1, "r": 2}.get(t)
    if lane is None:
        return ctx.reply("Pick a lane: 1 (left), 2 (middle) or 3 (right).")
    if lane in st["h"]:
        end_session(ctx.sender)
        return ctx.reply(f"💥 You ran into a rock! Distance: {st['score']}."
                         f"{reward(ctx, 'runner', st['score'], st['score'] >= 8, st['score'] * 3)}")
    st["score"] += 1
    if st["score"] >= 15:
        end_session(ctx.sender)
        return ctx.reply(f"🏁 Finish line!{reward(ctx, 'runner', 15, True, 60)}")
    st["h"] = _runner_hazards()
    ctx.reply(_runner_view(st))


@command("runner", "games")
def runner(ctx):
    st = {"h": _runner_hazards(), "score": 0}
    start_session(ctx.sender, "runner", _runner_move, st)
    ctx.reply("🏃 Runner! Rocks 🪨 block lanes. Send the lane you run in: 1, 2 or 3. Survive 15 rounds.\n\n"
              + _runner_view(st))


# ============================================================================ dodge
def _dodge_hazards(pos):
    while True:
        h = set(random.sample(range(5), random.choice((2, 3))))
        if any(c not in h for c in (pos - 1, pos, pos + 1) if 0 <= c < 5):
            return h


def _dodge_view(st):
    top = "".join("☄️" if i in st["h"] else "⬜" for i in range(5))
    me = "".join("😎" if i == st["pos"] else "⬛" for i in range(5))
    return f"{top}\n{me}\nDodged: {st['score']}/15"


def _dodge_move(ctx, sess, text):
    st = sess["state"]
    ch = text.strip().lower()[:1]
    step = {"a": -1, "d": 1, "s": 0}.get(ch)
    if step is None:
        return ctx.reply("Send a (left), d (right) or s (stay). You move one column per turn.")
    st["pos"] = max(0, min(4, st["pos"] + step))
    if st["pos"] in st["h"]:
        end_session(ctx.sender)
        return ctx.reply(f"💥 Hit by a meteor! Dodged {st['score']}."
                         f"{reward(ctx, 'dodge', st['score'], st['score'] >= 8, st['score'] * 3)}")
    st["score"] += 1
    if st["score"] >= 15:
        end_session(ctx.sender)
        return ctx.reply(f"🏆 You survived the shower!{reward(ctx, 'dodge', 15, True, 60)}")
    st["h"] = _dodge_hazards(st["pos"])
    ctx.reply(_dodge_view(st))


@command("dodge", "games")
def dodge(ctx):
    st = {"pos": 2, "score": 0}
    st["h"] = _dodge_hazards(2)
    start_session(ctx.sender, "dodge", _dodge_move, st)
    ctx.reply("☄️ Dodge! Meteors fall in the shown columns. Move a (left), d (right) or s (stay) "
              "so you're not under one. Survive 15 rounds.\n\n" + _dodge_view(st))


# ============================================================================= slice
FRUIT = ["🍎", "🍉", "🍊", "🍌", "🍓", "🍍"]


def _slice_round(st):
    st["items"] = [random.choice(FRUIT) if random.random() > 0.25 else "💣" for _ in range(5)]


def _slice_view(st):
    return (" ".join(f"{i + 1}️⃣{v}" for i, v in enumerate(st["items"]))
            + f"\nRound {st['round']}/8   Score {st['score']}   ❤️ {st['lives']}")


def _slice_move(ctx, sess, text):
    st = sess["state"]
    picks = {int(x) for x in text.replace(",", " ").split() if x.isdigit() and 1 <= int(x) <= 5}
    if not picks and text.strip().lower() not in ("none", "skip", "0"):
        return ctx.reply("Send the numbers of the fruits to slice, like: 1 3 4 (never the 💣).")
    for i, v in enumerate(st["items"]):
        if (i + 1) in picks:
            if v == "💣":
                st["lives"] -= 1
            else:
                st["score"] += 1
    if st["lives"] <= 0:
        end_session(ctx.sender)
        return ctx.reply(f"💥 Too many bombs! Final score {st['score']}."
                         f"{reward(ctx, 'slice', st['score'], st['score'] >= 15, st['score'] * 2)}")
    if st["round"] >= 8:
        end_session(ctx.sender)
        return ctx.reply(f"🏁 Done! Final score {st['score']}."
                         f"{reward(ctx, 'slice', st['score'], st['score'] >= 15, st['score'] * 3)}")
    st["round"] += 1
    _slice_round(st)
    ctx.reply(_slice_view(st))


@command("slice", "games")
def slice_game(ctx):
    st = {"round": 1, "score": 0, "lives": 3}
    _slice_round(st)
    start_session(ctx.sender, "slice", _slice_move, st)
    ctx.reply("🍉 Fruit slicer! Slice fruit by sending its number(s), like: 1 3. Avoid 💣 (3 lives). 8 rounds.\n\n"
              + _slice_view(st))


# ============================================================================= mario
MARIO = {"🍄": "stomp", "🕳️": "jump", "🔥": "duck", "🌿": "wait", "🪙": "grab"}


def _mario_view(st):
    return f"🍄 Round {st['round']}/10   ❤️ {st['lives']}   ⭐ {st['score']}\n\nIn your way: {st['ob']}  — what do you do?"


def _mario_move(ctx, sess, text):
    st = sess["state"]
    t = text.strip().lower()
    acts = list(MARIO.values())
    pick = next((a for a in acts if a == t or (len(t) == 1 and a[0] == t)), None)
    if not pick:
        return ctx.reply("Actions: stomp, jump, duck, wait, grab (or just the first letter).")
    if pick == MARIO[st["ob"]]:
        st["score"] += 1
        msg = "✅ Nice!"
    else:
        st["lives"] -= 1
        msg = f"❌ Wrong! {st['ob']} needs '{MARIO[st['ob']]}'."
    if st["lives"] <= 0:
        end_session(ctx.sender)
        return ctx.reply(f"{msg}\n💀 Game over. Score {st['score']}."
                         f"{reward(ctx, 'mario', st['score'], st['score'] >= 8, st['score'] * 2)}")
    if st["round"] >= 10:
        end_session(ctx.sender)
        return ctx.reply(f"{msg}\n🏁 Level complete! Score {st['score']}."
                         f"{reward(ctx, 'mario', st['score'], True, st['score'] * 4)}")
    st["round"] += 1
    st["ob"] = random.choice(list(MARIO))
    ctx.reply(f"{msg}\n\n{_mario_view(st)}")


@command("mario", "games")
def mario(ctx):
    st = {"round": 1, "lives": 3, "score": 0, "ob": random.choice(list(MARIO))}
    start_session(ctx.sender, "mario", _mario_move, st)
    legend = "\n".join(f"{k} → {v}" for k, v in MARIO.items())
    ctx.reply(f"🍄 Mario run! React to each obstacle:\n{legend}\n\n{_mario_view(st)}")


# ============================================================================ tetris
W, H = 8, 10
SHAPES = {"I": [(0, 0), (0, 1), (0, 2), (0, 3)], "O": [(0, 0), (0, 1), (1, 0), (1, 1)],
          "T": [(0, 0), (0, 1), (0, 2), (1, 1)], "L": [(0, 0), (1, 0), (2, 0), (2, 1)],
          "J": [(0, 1), (1, 1), (2, 1), (2, 0)], "S": [(0, 1), (0, 2), (1, 0), (1, 1)],
          "Z": [(0, 0), (0, 1), (1, 1), (1, 2)]}
COLORS = {"I": "🟦", "O": "🟨", "T": "🟪", "L": "🟧", "J": "🟫", "S": "🟩", "Z": "🟥"}


def _rotations(cells_):
    rots, cur = [], cells_
    for _ in range(4):
        mr, mc = min(r for r, _ in cur), min(c for _, c in cur)
        norm = sorted((r - mr, c - mc) for r, c in cur)
        if norm not in rots:
            rots.append(norm)
        cur = [(c, -r) for r, c in cur]
    return rots


ROTS = {k: _rotations(v) for k, v in SHAPES.items()}


def _fits(board, cells_, top, left):
    return all(0 <= top + r < H and 0 <= left + c < W and not board[top + r][left + c] for r, c in cells_)


def _tview(st):
    rows = "\n".join("".join(COLORS.get(v, "⬜") if v else "⬜" for v in row) for row in st["b"])
    rot_lines = []
    for i, cells_ in enumerate(ROTS[st["piece"]]):
        h = max(r for r, _ in cells_) + 1
        w = max(c for _, c in cells_) + 1
        rot_lines.append(f"{i + 1}) " + " / ".join(
            "".join(COLORS[st["piece"]] if (r, c) in cells_ else "⬛" for c in range(w)) for r in range(h)))
    return (f"{rows}\nScore {st['score']}  |  Pieces {st['n']}/30  |  Next: {COLORS[st['next']]}\n\n"
            f"Piece {COLORS[st['piece']]} rotations:\n" + "\n".join(rot_lines)
            + "\n\nSend: column rotation  e.g. 3 1")


def _can_place(st):
    for cells_ in ROTS[st["piece"]]:
        w = max(c for _, c in cells_) + 1
        if any(_fits(st["b"], cells_, 0, left) for left in range(W - w + 1)):
            return True
    return False


def _tetris_move(ctx, sess, text):
    st = sess["state"]
    nums = [int(x) for x in text.replace(",", " ").split() if x.isdigit()]
    rots = ROTS[st["piece"]]
    if len(nums) == 1:
        nums.append(1)
    if len(nums) != 2 or not 1 <= nums[0] <= W or not 1 <= nums[1] <= len(rots):
        return ctx.reply(f"Send: column (1-{W}) and rotation (1-{len(rots)}), e.g. 3 1")
    cells_, left = rots[nums[1] - 1], nums[0] - 1
    w = max(c for _, c in cells_) + 1
    if left + w > W:
        return ctx.reply("That piece doesn't fit that far right. Pick a column further left.")
    if not _fits(st["b"], cells_, 0, left):
        return ctx.reply("No room to drop there. Try another column or rotation.")
    top = 0
    while _fits(st["b"], cells_, top + 1, left):
        top += 1
    for r, c in cells_:
        st["b"][top + r][left + c] = st["piece"]
    full = [r for r in range(H) if all(st["b"][r])]
    for r in full:
        del st["b"][r]
        st["b"].insert(0, [None] * W)
    st["score"] += [10, 100, 300, 500, 800][len(full)]
    st["n"] += 1
    st["piece"], st["next"] = st["next"], random.choice(list(SHAPES))
    if st["n"] >= 30 or not _can_place(st):
        end_session(ctx.sender)
        why = "⏱️ 30 pieces done!" if st["n"] >= 30 else "💀 The stack reached the top!"
        return ctx.reply(f"{_tview(st).split('Piece ')[0]}\n{why} Final score {st['score']}."
                         f"{reward(ctx, 'tetris', st['score'], st['score'] >= 500, min(100, st['score'] // 10))}")
    ctx.reply(_tview(st))


@command("tetris", "games")
def tetris(ctx):
    st = {"b": [[None] * W for _ in range(H)], "score": 0, "n": 0,
          "piece": random.choice(list(SHAPES)), "next": random.choice(list(SHAPES))}
    start_session(ctx.sender, "tetris", _tetris_move, st)
    ctx.reply("🧱 Tetris! Pieces hard-drop from the top. Choose the column and rotation. "
              "Complete rows to clear them. 30 pieces per game.\n\n" + _tview(st))


# ============================================================================== doom
ENEMIES = [("👹 Imp", 40, (8, 15)), ("👁️ Cacodemon", 70, (12, 22)), ("😈 Baron of Hell", 110, (18, 30))]


def _doom_spawn(kills):
    name, hp, dmg = ENEMIES[0 if kills < 2 else 1 if kills < 4 else 2]
    return {"name": name, "hp": hp, "max": hp, "dmg": dmg}


def _bar(v, m, n=10):
    k = max(0, round(n * v / m))
    return "█" * k + "░" * (n - k)


def _doom_view(st):
    e = st["e"]
    return (f"{e['name']}  {_bar(e['hp'], e['max'])} {e['hp']}\n"
            f"❤️ {_bar(st['hp'], 100)} {st['hp']}   🔫 {st['ammo']}/6   🩹 {st['med']}   ☠️ {st['kills']}/5\n"
            "shoot · reload · dodge · medkit")


def _doom_move(ctx, sess, text):
    st = sess["state"]
    a = text.strip().lower()
    a = {"s": "shoot", "r": "reload", "d": "dodge", "m": "medkit", "heal": "medkit", "fire": "shoot"}.get(a, a)
    if a not in ("shoot", "reload", "dodge", "medkit"):
        return ctx.reply("Actions: shoot, reload, dodge, medkit")
    e, log = st["e"], []
    guard = 1.0
    if a == "shoot":
        if st["ammo"] <= 0:
            return ctx.reply("🔫 Click! Out of ammo. Reload!")
        st["ammo"] -= 1
        if random.random() < 0.8:
            d = random.randint(20, 40)
            e["hp"] -= d
            log.append(f"💥 You hit for {d}.")
        else:
            log.append("💨 You missed!")
    elif a == "reload":
        st["ammo"] = 6
        log.append("🔄 Reloaded.")
    elif a == "dodge":
        guard = 0.4
        log.append("🏃 You brace to dodge.")
    else:
        if st["med"] <= 0:
            return ctx.reply("No medkits left!")
        st["med"] -= 1
        st["hp"] = min(100, st["hp"] + 35)
        log.append("🩹 +35 health.")
    if e["hp"] <= 0:
        st["kills"] += 1
        log.append(f"☠️ {e['name']} is dead!")
        if st["kills"] >= 5:
            end_session(ctx.sender)
            return ctx.reply("\n".join(log) + f"\n\n🏆 Hell is cleared!{reward(ctx, 'doom', 5, True, 100)}")
        st["e"] = _doom_spawn(st["kills"])
        st["ammo"] = min(6, st["ammo"] + 2)
        log.append("A new demon appears. (+2 ammo from the corpse)")
    else:
        d = int(random.randint(*e["dmg"]) * guard) if random.random() < 0.85 else 0
        st["hp"] -= d
        log.append(f"{e['name']} hits you for {d}!" if d else f"{e['name']} misses.")
    if st["hp"] <= 0:
        end_session(ctx.sender)
        return ctx.reply("\n".join(log) + f"\n\n💀 You died. Demons slain: {st['kills']}."
                         f"{reward(ctx, 'doom', st['kills'], False, st['kills'] * 12)}")
    ctx.reply("\n".join(log) + "\n\n" + _doom_view(st))


@command("doom", "games")
def doom(ctx):
    st = {"hp": 100, "ammo": 6, "med": 2, "kills": 0, "e": _doom_spawn(0)}
    start_session(ctx.sender, "doom", _doom_move, st)
    ctx.reply("🔫 DOOM! Slay 5 demons. Dodge cuts the next hit by 60%.\n\n" + _doom_view(st))
