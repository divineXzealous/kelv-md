"""Board games: ttt, connect4, checkers, reversi, slide, memory, mines, maze, pacman."""
import random
import re

from core import command, end_session, start_session
from gridutil import KEYS, cells, render
from plugin_quiz import reward

# ===================================================================== tic-tac-toe
LINES = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]


def _twin(b):
    for a, c, d in LINES:
        if b[a] and b[a] == b[c] == b[d]:
            return b[a]
    return None


def _minimax(b, turn):
    w = _twin(b)
    if w:
        return 1 if w == "O" else -1
    free = [i for i in range(9) if not b[i]]
    if not free:
        return 0
    scores = []
    for i in free:
        b[i] = turn
        scores.append(_minimax(b, "X" if turn == "O" else "O"))
        b[i] = None
    return max(scores) if turn == "O" else min(scores)


def _tbot(b):
    free = [i for i in range(9) if not b[i]]
    if random.random() < 0.2:  # not unbeatable: a fifth of its moves are random
        return random.choice(free)
    best, bs = free[0], -2
    for i in free:
        b[i] = "O"
        s = _minimax(b, "X")
        b[i] = None
        if s > bs:
            best, bs = i, s
    return best


def _tview(b):
    sym = {"X": "❌", "O": "⭕", None: None}
    cell = [sym[v] or KEYS[i + 1] for i, v in enumerate(b)]
    return "\n".join("".join(cell[r * 3:r * 3 + 3]) for r in range(3))


def _ttt_move(ctx, sess, text):
    b = sess["state"]["b"]
    t = text.strip()
    if not t.isdigit() or not 1 <= int(t) <= 9 or b[int(t) - 1]:
        return ctx.reply("Pick a free square from 1 to 9.")
    b[int(t) - 1] = "X"
    if _twin(b) == "X":
        end_session(ctx.sender)
        return ctx.reply(f"{_tview(b)}\n\n🎉 You win!{reward(ctx, 'ttt', 1, True, 40)}")
    if all(b):
        end_session(ctx.sender)
        return ctx.reply(f"{_tview(b)}\n\n🤝 Draw.{reward(ctx, 'ttt', 0, False, 10)}")
    b[_tbot(b)] = "O"
    if _twin(b) == "O":
        end_session(ctx.sender)
        return ctx.reply(f"{_tview(b)}\n\n😎 I win!")
    if all(b):
        end_session(ctx.sender)
        return ctx.reply(f"{_tview(b)}\n\n🤝 Draw.{reward(ctx, 'ttt', 0, False, 10)}")
    ctx.reply(_tview(b))


@command("ttt", "games")
def ttt(ctx):
    st = {"b": [None] * 9}
    start_session(ctx.sender, "ttt", _ttt_move, st)
    ctx.reply(f"❌ Tic-tac-toe! You are ❌. Send a number 1-9.\n\n{_tview(st['b'])}")


# ========================================================================= connect 4
R4, C4 = 6, 7


def _drop(board, c, p):
    for r in range(R4 - 1, -1, -1):
        if board[r][c] == 0:
            board[r][c] = p
            return r
    return None


def _windows(board):
    for r in range(R4):
        for c in range(C4):
            for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                pos = [(r + i * dr, c + i * dc) for i in range(4)]
                if all(0 <= rr < R4 and 0 <= cc < C4 for rr, cc in pos):
                    yield [board[rr][cc] for rr, cc in pos]


def _won4(board, p):
    return any(w.count(p) == 4 for w in _windows(board))


def _eval4(board):
    s = 3 * sum(1 for r in range(R4) if board[r][3] == 2)
    for w in _windows(board):
        b, p, e = w.count(2), w.count(1), w.count(0)
        s += 5 if b == 3 and e == 1 else 2 if b == 2 and e == 2 else 0
        s -= 6 if p == 3 and e == 1 else 0
    return s


def _mm4(board, depth, alpha, beta, maxi):
    if _won4(board, 2):
        return None, 100000 + depth
    if _won4(board, 1):
        return None, -100000 - depth
    valid = sorted([c for c in range(C4) if board[0][c] == 0], key=lambda c: abs(c - 3))
    if depth == 0 or not valid:
        return None, _eval4(board)
    best_col = valid[0]
    best = -10 ** 9 if maxi else 10 ** 9
    for c in valid:
        r = _drop(board, c, 2 if maxi else 1)
        _, s = _mm4(board, depth - 1, alpha, beta, not maxi)
        board[r][c] = 0
        if (maxi and s > best) or (not maxi and s < best):
            best, best_col = s, c
        if maxi:
            alpha = max(alpha, best)
        else:
            beta = min(beta, best)
        if alpha >= beta:
            break
    return best_col, best


def _c4view(board):
    sym = {0: "⚪", 1: "🔴", 2: "🟡"}
    return "".join(KEYS[i + 1] for i in range(C4)) + "\n" + "\n".join("".join(sym[v] for v in row) for row in board)


def _c4_move(ctx, sess, text):
    board = sess["state"]["b"]
    t = text.strip()
    if not t.isdigit() or not 1 <= int(t) <= C4:
        return ctx.reply(f"Pick a column from 1 to {C4}.")
    if _drop(board, int(t) - 1, 1) is None:
        return ctx.reply("That column is full.")
    if _won4(board, 1):
        end_session(ctx.sender)
        return ctx.reply(f"{_c4view(board)}\n\n🎉 Four in a row, you win!{reward(ctx, 'connect4', 1, True, 60)}")
    col, _ = _mm4(board, 4, -10 ** 9, 10 ** 9, True)
    if col is None:
        end_session(ctx.sender)
        return ctx.reply(f"{_c4view(board)}\n\n🤝 Board full. Draw.")
    _drop(board, col, 2)
    if _won4(board, 2):
        end_session(ctx.sender)
        return ctx.reply(f"{_c4view(board)}\n\n😎 I win!")
    ctx.reply(_c4view(board))


@command("connect4", "games")
def connect4(ctx):
    st = {"b": [[0] * C4 for _ in range(R4)]}
    start_session(ctx.sender, "connect4", _c4_move, st)
    ctx.reply(f"🔴 Connect 4! You are 🔴. Send a column number 1-{C4}.\n\n{_c4view(st['b'])}")


# =========================================================================== checkers
def _cmoves(b, side):
    caps, simple = [], []
    for r in range(8):
        for c in range(8):
            v = b[r][c]
            if v * side <= 0:
                continue
            dirs = [(-1, -1), (-1, 1), (1, -1), (1, 1)] if abs(v) == 2 else (
                [(-1, -1), (-1, 1)] if side == 1 else [(1, -1), (1, 1)])
            for dr, dc in dirs:
                r1, c1, r2, c2 = r + dr, c + dc, r + 2 * dr, c + 2 * dc
                if 0 <= r1 < 8 and 0 <= c1 < 8:
                    if b[r1][c1] == 0:
                        simple.append(((r, c), (r1, c1), None))
                    elif b[r1][c1] * side < 0 and 0 <= r2 < 8 and 0 <= c2 < 8 and b[r2][c2] == 0:
                        caps.append(((r, c), (r2, c2), (r1, c1)))
    return caps or simple


def _capply(b, mv):
    (fr, fc), (tr, tc), cap = mv
    b[tr][tc], b[fr][fc] = b[fr][fc], 0
    if cap:
        b[cap[0]][cap[1]] = 0
    promoted = False
    if b[tr][tc] == 1 and tr == 0:
        b[tr][tc], promoted = 2, True
    if b[tr][tc] == -1 and tr == 7:
        b[tr][tc], promoted = -2, True
    return promoted


def _cview(b):
    sym = {0: None, 1: "🔴", 2: "🟠", -1: "⚫", -2: "🟣"}
    return render([[sym[b[r][c]] or ("🟫" if (r + c) % 2 else "⬜") for c in range(8)] for r in range(8)])


def _cbot(b):
    chain = None
    while True:
        moves = [m for m in _cmoves(b, -1) if (chain is None or (m[0] == chain and m[2]))]
        if not moves:
            return
        if chain is None:
            def score(m):
                trial = [row[:] for row in b]
                _capply(trial, m)
                risk = any(x[2] == m[1] for x in _cmoves(trial, 1))
                return (10 if m[2] else 0) + m[1][0] - (6 if risk else 0) + random.random()
            mv = max(moves, key=score)
        else:
            mv = random.choice(moves)
        promoted = _capply(b, mv)
        if mv[2] and not promoted and any(m[0] == mv[1] and m[2] for m in _cmoves(b, -1)):
            chain = mv[1]
            continue
        return


def _check_move(ctx, sess, text):
    st = sess["state"]
    b = st["b"]
    pts = cells(text, 8, 8)
    if len(pts) != 2:
        return ctx.reply("Send a move like: c6 d5  (from, to).")
    moves = _cmoves(b, 1)
    if st["chain"]:
        moves = [m for m in moves if m[0] == st["chain"] and m[2]]
    mv = next((m for m in moves if m[0] == pts[0] and m[1] == pts[1]), None)
    if not mv:
        must = " You must capture when you can." if any(m[2] for m in moves) else ""
        return ctx.reply(f"That move isn't allowed.{must}")
    promoted = _capply(b, mv)
    if mv[2] and not promoted and any(m[0] == mv[1] and m[2] for m in _cmoves(b, 1)):
        st["chain"] = mv[1]
        return ctx.reply(f"{_cview(b)}\n\n🔁 Jump again with the same piece.")
    st["chain"] = None
    _cbot(b)
    if not _cmoves(b, -1) or not any(v < 0 for row in b for v in row):
        end_session(ctx.sender)
        return ctx.reply(f"{_cview(b)}\n\n🎉 You win!{reward(ctx, 'checkers', 1, True, 80)}")
    if not _cmoves(b, 1):
        end_session(ctx.sender)
        return ctx.reply(f"{_cview(b)}\n\n😎 I win!")
    ctx.reply(_cview(b))


@command("checkers", "games")
def checkers(ctx):
    b = [[0] * 8 for _ in range(8)]
    for r in range(8):
        for c in range(8):
            if (r + c) % 2:
                b[r][c] = -1 if r < 3 else 1 if r > 4 else 0
    start_session(ctx.sender, "checkers", _check_move, {"b": b, "chain": None})
    ctx.reply("🔴 Checkers! You are 🔴 (🟠 king) moving up the board. Captures are mandatory.\n"
              "Send moves like: b6 a5\n\n" + _cview(b))


# ============================================================================ reversi
DIRS8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
WEIGHT = [[100, -20, 10, 5, 5, 10, -20, 100], [-20, -50, -2, -2, -2, -2, -50, -20],
          [10, -2, 1, 1, 1, 1, -2, 10], [5, -2, 1, 0, 0, 1, -2, 5]] * 1
WEIGHT = WEIGHT + WEIGHT[::-1]


def _flips(b, r, c, p):
    if b[r][c]:
        return []
    out = []
    for dr, dc in DIRS8:
        line, rr, cc = [], r + dr, c + dc
        while 0 <= rr < 8 and 0 <= cc < 8 and b[rr][cc] == 3 - p:
            line.append((rr, cc))
            rr, cc = rr + dr, cc + dc
        if line and 0 <= rr < 8 and 0 <= cc < 8 and b[rr][cc] == p:
            out += line
    return out


def _legal(b, p):
    res = {}
    for r in range(8):
        for c in range(8):
            f = _flips(b, r, c, p)
            if f:
                res[(r, c)] = f
    return res


def _rview(b, hints=True):
    legal = _legal(b, 1) if hints else {}
    sym = {0: "🟩", 1: "⚫", 2: "⚪"}
    rows = [["🔸" if (r, c) in legal else sym[b[r][c]] for c in range(8)] for r in range(8)]
    n1, n2 = sum(row.count(1) for row in b), sum(row.count(2) for row in b)
    return f"{render(rows)}\n\n⚫ You {n1}  |  ⚪ Me {n2}   (🔸 = your options)"


def _rbot_turns(b):
    while True:
        mine = _legal(b, 2)
        if not mine:
            return
        (r, c), f = max(mine.items(), key=lambda kv: len(kv[1]) + WEIGHT[kv[0][0]][kv[0][1]] + random.random())
        b[r][c] = 2
        for rr, cc in f:
            b[rr][cc] = 2
        if _legal(b, 1):
            return


def _rev_end(ctx, b):
    n1, n2 = sum(row.count(1) for row in b), sum(row.count(2) for row in b)
    end_session(ctx.sender)
    if n1 > n2:
        return ctx.reply(f"{_rview(b, False)}\n\n🎉 You win {n1}-{n2}!{reward(ctx, 'reversi', n1, True, 80)}")
    return ctx.reply(f"{_rview(b, False)}\n\n{'🤝 Draw' if n1 == n2 else '😎 I win'} {n1}-{n2}.")


def _rev_move(ctx, sess, text):
    b = sess["state"]["b"]
    pts = cells(text, 8, 8)
    legal = _legal(b, 1)
    if len(pts) != 1 or pts[0] not in legal:
        return ctx.reply("Pick one of the 🔸 squares, like: d3")
    r, c = pts[0]
    b[r][c] = 1
    for rr, cc in legal[pts[0]]:
        b[rr][cc] = 1
    _rbot_turns(b)
    if not _legal(b, 1):
        while _legal(b, 2):  # player must pass; bot keeps moving
            _rbot_turns(b)
        return _rev_end(ctx, b)
    ctx.reply(_rview(b))


@command("reversi", "games")
def reversi(ctx):
    b = [[0] * 8 for _ in range(8)]
    b[3][3], b[4][4], b[3][4], b[4][3] = 2, 2, 1, 1
    start_session(ctx.sender, "reversi", _rev_move, {"b": b})
    ctx.reply("⚫ Reversi! You are ⚫. Flank my ⚪ discs to flip them. Send a square like: d3\n\n" + _rview(b))


# ============================================================================ slide
def _sview(t):
    rows = ["".join(KEYS[v] if v else "⬛" for v in t[i:i + 3]) for i in (0, 3, 6)]
    return "\n".join(rows)


def _slide_move(ctx, sess, text):
    st = sess["state"]
    t = st["t"]
    if not text.strip().isdigit() or not 1 <= int(text) <= 8:
        return ctx.reply("Send the number of a tile next to the gap (1-8).")
    i, z = t.index(int(text)), t.index(0)
    if abs(i // 3 - z // 3) + abs(i % 3 - z % 3) != 1:
        return ctx.reply("That tile isn't next to the gap.")
    t[i], t[z] = t[z], t[i]
    st["moves"] += 1
    if t == [1, 2, 3, 4, 5, 6, 7, 8, 0]:
        end_session(ctx.sender)
        return ctx.reply(f"{_sview(t)}\n\n🎉 Solved in {st['moves']} moves!"
                         f"{reward(ctx, 'slide', max(1, 200 - st['moves']), True, max(10, 60 - st['moves'] // 2))}")
    ctx.reply(f"{_sview(t)}\nMoves: {st['moves']}")


@command("slide", "games")
def slide(ctx):
    t = [1, 2, 3, 4, 5, 6, 7, 8, 0]
    for _ in range(120):  # random legal moves from the solved state keep it solvable
        z = t.index(0)
        opts = [z + d for d, ok in ((-3, z > 2), (3, z < 6), (-1, z % 3), (1, z % 3 < 2)) if ok]
        n = random.choice(opts)
        t[z], t[n] = t[n], t[z]
    start_session(ctx.sender, "slide", _slide_move, {"t": t, "moves": 0})
    ctx.reply("🧩 Slide puzzle! Put the tiles in order 1-8 with the gap (⬛) last. "
              "Send the number of the tile to slide.\n\n" + _sview(t))


# =========================================================================== memory
MEM_EMOJI = ["🍎", "🚗", "🐶", "⚽", "🎸", "🌸", "🍕", "🚀"]


def _mview(st, show=()):
    grid = [["🟦"] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            if (r, c) in st["done"] or (r, c) in show:
                grid[r][c] = st["b"][r][c]
    return render(grid)


def _mem_move(ctx, sess, text):
    st = sess["state"]
    pts = list(dict.fromkeys(cells(text, 4, 4)))
    if len(pts) != 2 or any(p in st["done"] for p in pts):
        return ctx.reply("Flip two hidden cards, like: a1 b3")
    st["moves"] += 1
    (r1, c1), (r2, c2) = pts
    if st["b"][r1][c1] == st["b"][r2][c2]:
        st["done"] |= set(pts)
        if len(st["done"]) == 16:
            end_session(ctx.sender)
            return ctx.reply(f"{_mview(st)}\n\n🎉 All pairs found in {st['moves']} moves!"
                             f"{reward(ctx, 'memory', max(1, 60 - st['moves']), True, max(10, 70 - st['moves'] * 3))}")
        return ctx.reply(f"✅ Match!\n{_mview(st)}")
    ctx.reply(f"❌ No match. Remember them!\n{_mview(st, show=pts)}")


@command("memory", "games")
def memory(ctx):
    cards = MEM_EMOJI * 2
    random.shuffle(cards)
    st = {"b": [cards[i * 4:(i + 1) * 4] for i in range(4)], "done": set(), "moves": 0}
    start_session(ctx.sender, "memory", _mem_move, st)
    ctx.reply("🧠 Memory! Find all 8 pairs. Flip two cards per turn, like: a1 b3\n\n" + _mview(st))


# =========================================================================== mines
def _nbrs(r, c, n):
    return [(r + dr, c + dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1)
            if (dr or dc) and 0 <= r + dr < n and 0 <= c + dc < n]


def _minview(st, reveal_all=False):
    n = 6
    grid = []
    for r in range(n):
        row = []
        for c in range(n):
            if (r, c) in st["mines"] and reveal_all:
                row.append("💣")
            elif (r, c) in st["open"]:
                k = sum((x in st["mines"]) for x in _nbrs(r, c, n))
                row.append(KEYS[k] if k else "⬜")
            else:
                row.append("🚩" if (r, c) in st["flags"] else "🟦")
        grid.append(row)
    return render(grid)


def _mines_move(ctx, sess, text):
    st, n = sess["state"], 6
    flag = text.strip().lower().startswith("f")
    pts = cells(text, n, n)
    if len(pts) != 1:
        return ctx.reply("Reveal with: b2   Flag/unflag with: f b2")
    p = pts[0]
    if flag:
        st["flags"] ^= {p} if p not in st["open"] else set()
        return ctx.reply(_minview(st))
    if p in st["flags"] or p in st["open"]:
        return ctx.reply("Pick a hidden square without a flag.")
    if not st["started"]:  # first click is always safe
        st["started"] = True
        pool = [(r, c) for r in range(n) for c in range(n) if (r, c) != p and (r, c) not in _nbrs(*p, n)]
        st["mines"] = set(random.sample(pool, 6))
    if p in st["mines"]:
        end_session(ctx.sender)
        return ctx.reply(f"{_minview(st, True)}\n\n💥 Boom! You hit a mine.")
    stack = [p]
    while stack:
        r, c = stack.pop()
        if (r, c) in st["open"] or (r, c) in st["mines"]:
            continue
        st["open"].add((r, c))
        if not any(x in st["mines"] for x in _nbrs(r, c, n)):
            stack += [x for x in _nbrs(r, c, n) if x not in st["open"]]
    if len(st["open"]) == n * n - 6:
        end_session(ctx.sender)
        return ctx.reply(f"{_minview(st, True)}\n\n🎉 Field cleared!{reward(ctx, 'mines', 1, True, 60)}")
    ctx.reply(_minview(st))


@command("mines", "games")
def mines(ctx):
    start_session(ctx.sender, "mines", _mines_move, {"mines": set(), "open": set(), "flags": set(), "started": False})
    ctx.reply("💣 Minesweeper 6×6 with 6 mines. Numbers count neighbouring mines.\n"
              "Reveal: b2   |   Flag: f b2\n\n" + _minview({"mines": set(), "open": set(), "flags": set()}))


# ============================================================================ maze
def _make_maze(n=6):
    size = n * 2 + 1
    g = [[1] * size for _ in range(size)]
    stack, seen = [(0, 0)], {(0, 0)}
    g[1][1] = 0
    while stack:
        r, c = stack[-1]
        opts = [(r + dr, c + dc, dr, dc) for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1))
                if 0 <= r + dr < n and 0 <= c + dc < n and (r + dr, c + dc) not in seen]
        if not opts:
            stack.pop()
            continue
        nr, nc, dr, dc = random.choice(opts)
        g[2 * r + 1 + dr][2 * c + 1 + dc] = 0
        g[2 * nr + 1][2 * nc + 1] = 0
        seen.add((nr, nc))
        stack.append((nr, nc))
    return g


DIR_KEYS = {"w": (-1, 0), "s": (1, 0), "a": (0, -1), "d": (0, 1)}


def _maze_view(st):
    g, (pr, pc) = st["g"], st["p"]
    last = len(g) - 2
    return "\n".join("".join("🙂" if (r, c) == (pr, pc) else "🚪" if (r, c) == (last, last)
                             else "⬛" if g[r][c] else "⬜" for c in range(len(g))) for r in range(len(g)))


def _maze_move(ctx, sess, text):
    st = sess["state"]
    g, last = st["g"], len(st["g"]) - 2
    moved = False
    for ch in text.lower():
        if ch in DIR_KEYS:
            dr, dc = DIR_KEYS[ch]
            r, c = st["p"][0] + dr, st["p"][1] + dc
            if not g[r][c]:
                st["p"] = (r, c)
                st["steps"] += 1
                moved = True
                if st["p"] == (last, last):
                    end_session(ctx.sender)
                    return ctx.reply(f"{_maze_view(st)}\n\n🎉 Escaped in {st['steps']} steps!"
                                     f"{reward(ctx, 'maze', max(1, 300 - st['steps']), True, 40)}")
    ctx.reply(_maze_view(st) if moved else "Use w (up), a (left), s (down), d (right). You can chain them: ddsd")


@command("maze", "games")
def maze(ctx):
    st = {"g": _make_maze(), "p": (1, 1), "steps": 0}
    start_session(ctx.sender, "maze", _maze_move, st)
    ctx.reply("🌀 Maze! Get 🙂 to the 🚪. Move with w/a/s/d, chain moves like: ddsd\n\n" + _maze_view(st))


# =========================================================================== pacman
PAC_MAP = ["#########", "#.......#", "#.##.##.#", "#.......#", "#.#...#.#",
           "#.......#", "#.##.##.#", "#...P...#", "#########"]


def _pac_view(st):
    out = []
    for r in range(9):
        row = ""
        for c in range(9):
            if (r, c) == st["g"]:
                row += "👻"
            elif (r, c) == st["p"]:
                row += "😮"
            elif PAC_MAP[r][c] == "#":
                row += "🟦"
            else:
                row += "🔸" if (r, c) in st["dots"] else "⬛"
        out.append(row)
    return "\n".join(out) + f"\n🔸 left: {len(st['dots'])}"


def _pac_move(ctx, sess, text):
    st = sess["state"]
    moved = False
    for ch in text.lower():
        if ch not in DIR_KEYS:
            continue
        dr, dc = DIR_KEYS[ch]
        np_ = (st["p"][0] + dr, st["p"][1] + dc)
        if PAC_MAP[np_[0]][np_[1]] == "#":
            continue
        moved = True
        old_p, old_g = st["p"], st["g"]
        st["p"] = np_
        st["dots"].discard(np_)
        if st["p"] == st["g"]:
            return _pac_end(ctx, st, False)
        if not st["dots"]:
            return _pac_end(ctx, st, True)
        opts = [(old_g[0] + a, old_g[1] + b) for a, b in DIR_KEYS.values()
                if PAC_MAP[old_g[0] + a][old_g[1] + b] != "#"]
        if random.random() < 0.7:
            opts.sort(key=lambda x: abs(x[0] - st["p"][0]) + abs(x[1] - st["p"][1]))
            st["g"] = opts[0]
        else:
            st["g"] = random.choice(opts)
        if st["g"] == st["p"] or (st["g"] == old_p and st["p"] == old_g):
            return _pac_end(ctx, st, False)
    ctx.reply(_pac_view(st) if moved else "Use w/a/s/d, chain moves like: ddss")


def _pac_end(ctx, st, won):
    end_session(ctx.sender)
    eaten = st["total"] - len(st["dots"])
    if won:
        return ctx.reply(f"{_pac_view(st)}\n\n🎉 You cleared the maze!{reward(ctx, 'pacman', eaten, True, 50)}")
    ctx.reply(f"{_pac_view(st)}\n\n💀 The ghost got you.{reward(ctx, 'pacman', eaten, False, 0)}")


@command("pacman", "games")
def pacman(ctx):
    dots = {(r, c) for r in range(9) for c in range(9) if PAC_MAP[r][c] == "."}
    dots.discard((4, 4))
    st = {"p": (7, 4), "g": (4, 4), "dots": dots, "total": len(dots)}
    start_session(ctx.sender, "pacman", _pac_move, st)
    ctx.reply("😮 Pac-Man! Eat all 🔸 and avoid 👻. Move with w/a/s/d, chain moves like: ddss\n\n" + _pac_view(st))
