import html
import random
import time

import requests

from core import (COIN, add_coins, claude, command, db, is_owner, record_score, start_session,
                  end_session, get_user, claude as _claude)

GAME_LIST = {
    "Board": ["ttt", "connect4", "checkers", "reversi", "slide", "memory"],
    "Arcade": ["snake", "2048", "flap", "runner", "dodge", "slice", "mines", "mario", "pacman", "tetris", "doom", "maze"],
    "Word & quiz": ["wordle", "trivia", "flagquiz", "emojiquiz", "hangman", "scramble", "wcg", "wouldyourather"],
    "Fun": ["truth", "dare", "truthdetector", "riddle", "pickup", "meme", "race", "couple", "8ball", "dice", "rps"],
}


def reward(ctx, game, score=0, win=False, coins=0):
    """Record a score and pay coins to registered players."""
    record_score(ctx.sender, game, score, win)
    if coins and ctx.user["registered"]:
        add_coins(ctx.sender, coins, game)
        return f"\n💰 +{coins} {COIN}"
    return ""


@command("games", "games")
def games(ctx):
    out = ["🎮 *Games*  (type quit to leave a game)\n"]
    for group, names in GAME_LIST.items():
        out.append(f"*{group}*\n" + ", ".join(f"{ctx.prefix}{n}" for n in names))
    out.append(f"\n🏆 {ctx.prefix}score [game] for your records. Winners earn coins if registered.")
    ctx.reply("\n".join(out))


@command("score", "games")
def score(ctx):
    g = ctx.args[0].lower() if ctx.args else ""
    if g:
        rows = db("SELECT u.name, s.best, s.wins, s.plays FROM scores s JOIN users u ON u.id=s.uid "
                  "WHERE s.game=? ORDER BY s.best DESC, s.wins DESC LIMIT 5", (g,))
        if not rows:
            return ctx.reply("No scores for that game yet.")
        return ctx.reply(f"🏆 Top {g}\n\n" + "\n".join(
            f"{i + 1}. {r['name']} — best {r['best']}, {r['wins']} wins" for i, r in enumerate(rows)))
    rows = db("SELECT game, best, wins, plays FROM scores WHERE uid=? ORDER BY plays DESC", (ctx.sender,))
    if not rows:
        return ctx.reply("You haven't played yet. Try /games")
    ctx.reply("📊 Your scores\n\n" + "\n".join(
        f"{r['game']}: best {r['best']}, {r['wins']} wins in {r['plays']} plays" for r in rows))


@command("resetlboard", "games", owner=True)
def resetlboard(ctx):
    if ctx.arg:
        db("DELETE FROM scores WHERE game=?", (ctx.arg.lower(),))
        return ctx.reply(f"♻️ Cleared scores for {ctx.arg}.")
    db("DELETE FROM scores")
    ctx.reply("♻️ All game scores cleared.")


# -------------------------------------------------------------------- trivia
def _trivia_round(ctx, sess, text):
    st = sess["state"]
    pick = text.strip().lower()[:1]
    if pick not in "abcd" or not pick:
        return ctx.reply("Answer with A, B, C or D (or quit).")
    ok = "abcd".index(pick) == st["right"]
    if ok:
        st["streak"] += 1
        msg = f"✅ Correct! Streak: {st['streak']}"
    else:
        msg = f"❌ Nope, it was {'ABCD'[st['right']]}: {st['answer']}"
    if not ok:
        extra = reward(ctx, "trivia", st["streak"], st["streak"] >= 3, st["streak"] * 20)
        end_session(ctx.sender)
        return ctx.reply(f"{msg}\n🏁 Final streak: {st['streak']}{extra}")
    ctx.reply(msg)
    _ask(ctx, sess)


OFFLINE_TRIVIA = [
    ("What is the capital of Nigeria?", "Abuja", ["Lagos", "Kano", "Ibadan"]),
    ("Which planet is known as the Red Planet?", "Mars", ["Venus", "Jupiter", "Mercury"]),
    ("How many continents are there?", "7", ["5", "6", "8"]),
    ("Who painted the Mona Lisa?", "Leonardo da Vinci", ["Michelangelo", "Raphael", "Picasso"]),
    ("What is H2O commonly called?", "Water", ["Hydrogen", "Salt", "Oxygen"]),
    ("Which is the largest ocean?", "Pacific", ["Atlantic", "Indian", "Arctic"]),
    ("In which year did Nigeria gain independence?", "1960", ["1957", "1963", "1970"]),
    ("What is the fastest land animal?", "Cheetah", ["Lion", "Horse", "Leopard"]),
    ("How many players are on a football team on the pitch?", "11", ["9", "10", "12"]),
    ("Which gas do plants absorb from the air?", "Carbon dioxide", ["Oxygen", "Nitrogen", "Helium"]),
    ("What is the largest country in Africa by area?", "Algeria", ["Nigeria", "Egypt", "Sudan"]),
    ("Who wrote 'Things Fall Apart'?", "Chinua Achebe", ["Wole Soyinka", "Chimamanda Adichie", "Ben Okri"]),
    ("What is the hardest natural substance?", "Diamond", ["Gold", "Iron", "Quartz"]),
    ("How many sides does a hexagon have?", "6", ["5", "7", "8"]),
    ("Which element has the symbol Au?", "Gold", ["Silver", "Aluminium", "Argon"]),
]


def _question():
    try:
        r = requests.get("https://opentdb.com/api.php?amount=1&type=multiple", timeout=8).json()["results"][0]
        return (html.unescape(r["question"]), html.unescape(r["correct_answer"]),
                [html.unescape(x) for x in r["incorrect_answers"]])
    except Exception:
        return random.choice(OFFLINE_TRIVIA)


def _ask(ctx, sess):
    q, answer, wrong = _question()
    opts = wrong + [answer]
    random.shuffle(opts)
    sess["state"].update(right=opts.index(answer), answer=answer)
    ctx.reply(f"🧠 {q}\n\n" + "\n".join(f"{'ABCD'[i]}. {o}" for i, o in enumerate(opts)))


@command("trivia", "games")
def trivia(ctx):
    ctx.reply("🧠 Trivia! Answer with A/B/C/D. One miss ends the run. Streaks of 3+ earn coins.")
    _ask(ctx, start_session(ctx.sender, "trivia", _trivia_round, {"streak": 0}))


# ------------------------------------------------------------------ flag quiz
COUNTRIES = {
    "NG": "Nigeria", "GH": "Ghana", "KE": "Kenya", "ZA": "South Africa", "EG": "Egypt", "MA": "Morocco",
    "SN": "Senegal", "CM": "Cameroon", "ET": "Ethiopia", "TZ": "Tanzania", "UG": "Uganda", "DZ": "Algeria",
    "US": "United States", "CA": "Canada", "MX": "Mexico", "BR": "Brazil", "AR": "Argentina", "CO": "Colombia",
    "GB": "United Kingdom", "FR": "France", "DE": "Germany", "IT": "Italy", "ES": "Spain", "PT": "Portugal",
    "NL": "Netherlands", "SE": "Sweden", "NO": "Norway", "PL": "Poland", "GR": "Greece", "TR": "Turkey",
    "IN": "India", "CN": "China", "JP": "Japan", "KR": "South Korea", "PK": "Pakistan", "ID": "Indonesia",
    "SA": "Saudi Arabia", "AE": "United Arab Emirates", "IL": "Israel", "RU": "Russia", "AU": "Australia",
    "NZ": "New Zealand", "JM": "Jamaica", "CU": "Cuba", "IE": "Ireland", "CH": "Switzerland",
}


def _flag(code):
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in code)


def _flag_round(ctx, sess, text):
    st = sess["state"]
    if text.strip().lower() == st["answer"].lower():
        st["score"] += 1
        msg = f"✅ Correct! ({st['score']}/{st['n']})"
    else:
        msg = f"❌ It was {st['answer']}."
    if st["n"] >= 5:
        extra = reward(ctx, "flagquiz", st["score"], st["score"] >= 3, st["score"] * 15)
        end_session(ctx.sender)
        return ctx.reply(f"{msg}\n🏁 You got {st['score']}/5{extra}")
    ctx.reply(msg)
    _next_flag(ctx, sess)


def _next_flag(ctx, sess):
    code = random.choice(list(COUNTRIES))
    sess["state"].update(answer=COUNTRIES[code], n=sess["state"]["n"] + 1)
    ctx.reply(f"🚩 Flag {sess['state']['n']}/5: which country is this?\n\n{_flag(code)}")


@command("flagquiz", "games")
def flagquiz(ctx):
    sess = start_session(ctx.sender, "flagquiz", _flag_round, {"n": 0, "score": 0})
    _next_flag(ctx, sess)


# ----------------------------------------------------------------- emoji quiz
EMOJIS = [
    ("🦁👑", "lion king"), ("🕷️🧑", "spider man"), ("🧊❄️👸", "frozen"), ("🦇🧔", "batman"),
    ("🚢🧊💔", "titanic"), ("🐠🔍", "finding nemo"), ("🧙‍♂️💍", "lord of the rings"),
    ("🦈🌊", "jaws"), ("👻🚫", "ghostbusters"), ("⚡👓🧙", "harry potter"), ("🏴‍☠️🌴", "pirates of the caribbean"),
    ("🤖🚗", "transformers"), ("🐼🥋", "kung fu panda"), ("🧞‍♂️🪔", "aladdin"), ("🍎📱", "apple"),
    ("🌧️☔", "umbrella"), ("🍕🐢", "ninja turtles"), ("🦖🏝️", "jurassic park"), ("🚀🌌", "interstellar"),
    ("🐝🍯", "honey bee"), ("☕🥐", "breakfast"), ("🌙⭐", "night sky"), ("⚽🏆", "world cup"),
]


def _emoji_round(ctx, sess, text):
    st = sess["state"]
    ans = st["answer"]
    guess = text.strip().lower()
    if guess == ans or (len(guess) > 3 and guess in ans):
        end_session(ctx.sender)
        return ctx.reply(f"🎉 Yes, {ans}!{reward(ctx, 'emojiquiz', 1, True, 30)}")
    st["tries"] -= 1
    if st["tries"] <= 0:
        end_session(ctx.sender)
        return ctx.reply(f"❌ Out of tries. It was *{ans}*.")
    ctx.reply(f"Not quite. {st['tries']} tries left. Hint: starts with '{ans[0]}', {len(ans)} letters.")


@command("emojiquiz", "games")
def emojiquiz(ctx):
    e, a = random.choice(EMOJIS)
    start_session(ctx.sender, "emojiquiz", _emoji_round, {"answer": a, "tries": 3})
    ctx.reply(f"🤔 Guess it from the emojis (3 tries):\n\n{e}")


# -------------------------------------------------------------------- hangman
WORDS = ("python planet rocket jungle castle guitar island window bridge cactus dragon forest garden hunter "
         "kitchen lantern market orange pencil rabbit silver tunnel violin wizard yellow zebra anchor basket "
         "camera desert engine falcon harbor jacket kettle ladder mirror needle oyster pirate quartz river "
         "saddle thunder umbrella village whisper puzzle monkey mango lagos abuja football jollof").split()
STAGES = ["😀", "🙂", "😐", "😟", "😨", "😱", "💀"]


def _hang_view(st):
    shown = " ".join(c if c in st["guessed"] else "_" for c in st["word"])
    return (f"{STAGES[st['wrong']]}  {shown}\nWrong: {', '.join(sorted(st['bad'])) or '-'}  "
            f"({6 - st['wrong']} lives)")


def _hang_round(ctx, sess, text):
    st, g = sess["state"], text.strip().lower()
    if len(g) > 1:
        if g == st["word"]:
            st["guessed"] |= set(st["word"])
        else:
            st["wrong"] += 1
    elif g.isalpha():
        if g in st["guessed"] | st["bad"]:
            return ctx.reply("You already tried that letter.")
        if g in st["word"]:
            st["guessed"].add(g)
        else:
            st["bad"].add(g)
            st["wrong"] += 1
    else:
        return ctx.reply("Send a letter or the whole word.")
    if all(c in st["guessed"] for c in st["word"]):
        end_session(ctx.sender)
        return ctx.reply(f"🎉 You got it: *{st['word']}*{reward(ctx, 'hangman', 6 - st['wrong'], True, 40)}")
    if st["wrong"] >= 6:
        end_session(ctx.sender)
        return ctx.reply(f"{STAGES[6]} Game over. The word was *{st['word']}*.")
    ctx.reply(_hang_view(st))


@command("hangman", "games")
def hangman(ctx):
    st = {"word": random.choice(WORDS), "guessed": set(), "bad": set(), "wrong": 0}
    start_session(ctx.sender, "hangman", _hang_round, st)
    ctx.reply("🪢 Hangman! Send a letter or guess the word.\n\n" + _hang_view(st))


# ------------------------------------------------------------------- scramble
def _scr_round(ctx, sess, text):
    st = sess["state"]
    if text.strip().lower() == st["word"]:
        end_session(ctx.sender)
        secs = int(time.time() - st["t0"])
        return ctx.reply(f"🎉 Correct in {secs}s!{reward(ctx, 'scramble', max(1, 60 - secs), True, 25)}")
    st["tries"] -= 1
    if st["tries"] <= 0:
        end_session(ctx.sender)
        return ctx.reply(f"❌ It was *{st['word']}*.")
    ctx.reply(f"Not it. {st['tries']} tries left.")


@command("scramble", "games")
def scramble(ctx):
    w = random.choice(WORDS)
    s = w
    while s == w:
        s = "".join(random.sample(w, len(w)))
    start_session(ctx.sender, "scramble", _scr_round, {"word": w, "tries": 3, "t0": time.time()})
    ctx.reply(f"🔤 Unscramble this word (3 tries):\n\n*{s.upper()}*")


# ------------------------------------------------------------ word chain game
def _wcg_round(ctx, sess, text):
    st, w = sess["state"], text.strip().lower()
    if not w.isalpha() or len(w) < 3:
        return ctx.reply("Send a single word of 3+ letters (or quit).")
    if w[0] != st["last"]:
        return ctx.reply(f"Your word must start with '{st['last']}'.")
    if w in st["used"]:
        return ctx.reply("That word was already used.")
    try:
        if requests.get(f"https://api.dictionaryapi.dev/api/v2/entries/en/{w}", timeout=8).status_code == 404:
            return ctx.reply("I can't find that word in the dictionary.")
    except Exception:
        pass
    st["used"].add(w)
    st["turns"] += 1
    mine = None
    for _ in range(3):
        try:
            cand = claude(f"One common English word starting with '{w[-1]}', not in: {', '.join(sorted(st['used']))}. "
                          "Reply with only the word.", "You play the word chain game.", max_tokens=10).strip().lower()
        except Exception:
            break
        if cand.isalpha() and cand[0] == w[-1] and cand not in st["used"]:
            mine = cand
            break
    if not mine:
        end_session(ctx.sender)
        return ctx.reply(f"🏆 I'm stumped, you win! Chain length: {st['turns']}"
                         f"{reward(ctx, 'wcg', st['turns'], True, min(100, st['turns'] * 10))}")
    st["used"].add(mine)
    st["last"] = mine[-1]
    ctx.reply(f"🔗 {mine}\nYour word must start with '{st['last']}'. Chain: {st['turns']}")


@command("wcg", "games")
def wcg(ctx):
    first = random.choice(WORDS)
    start_session(ctx.sender, "wcg", _wcg_round, {"used": {first}, "last": first[-1], "turns": 0})
    ctx.reply(f"🔗 Word chain! Each word must start with the last letter of the previous one.\n\n"
              f"I start: *{first}*\nYour word starts with '{first[-1]}'.")


# ---------------------------------------------------------- would you rather
WYR = [
    ("be able to fly", "be invisible"), ("always be 10 minutes late", "always be 20 minutes early"),
    ("have unlimited data", "have unlimited airtime"), ("live without music", "live without movies"),
    ("speak every language", "talk to animals"), ("never use social media again", "never watch TV again"),
    ("be rich but lonely", "be poor but surrounded by love"), ("have a rewind button", "have a pause button"),
    ("eat jollof forever", "eat pizza forever"), ("lose your phone", "lose your wallet"),
    ("know how you die", "know when you die"), ("travel to the past", "travel to the future"),
    ("always win arguments", "always be right but never convince anyone"), ("be famous", "be wealthy and unknown"),
    ("have no internet for a month", "have no electricity for a week"),
]


@command("wouldyourather", "games")
def wouldyourather(ctx):
    a, b = random.choice(WYR)
    ctx.reply(f"🤷 Would you rather...\n\n🅰️ {a}\n\n🅱️ {b}\n\nReply with your pick!")


# ------------------------------------------------------------- truth detector
@command("truthdetector", "games")
def truthdetector(ctx):
    if not ctx.arg:
        return ctx.usage("<statement>")
    p = random.randint(3, 97)
    verdict = "✅ Looks truthful" if p > 65 else "🤔 Suspicious" if p > 35 else "🚨 That's a lie!"
    ctx.reply(f"🕵️ \"{ctx.arg[:150]}\"\n\nTruth meter: {'█' * (p // 10)}{'░' * (10 - p // 10)} {p}%\n{verdict}\n"
              "_(just for fun, I can't really tell)_")


# --------------------------------------------------------------------- pickup
PICKUPS = [
    "Are you a campfire? Because you're hot and I want s'more.",
    "Do you have a map? I keep getting lost in your eyes.",
    "Is your name Wi-Fi? Because I'm feeling a connection.",
    "Are you jollof rice? Because everyone argues about you but I know you're the best.",
    "Do you believe in love at first text, or should I message again?",
    "If you were a vegetable, you'd be a cute-cumber.",
    "Are you a charger? Because I'm dying without you.",
    "Is your dad a baker? Because you're a cutie pie.",
    "I'm not a photographer, but I can picture us together.",
    "Are you made of copper and tellurium? Because you're Cu-Te.",
]


@command("pickup", "games")
def pickup(ctx):
    ctx.reply("💘 " + random.choice(PICKUPS))


# ----------------------------------------------------------------------- meme
@command("meme", "games")
def meme(ctx):
    r = requests.get("https://meme-api.com/gimme", timeout=12).json()
    if r.get("nsfw"):
        return ctx.reply("Got a spicy one, try again.")
    ctx.image(r["url"], r.get("title", "")[:200])


# ----------------------------------------------------------------------- race
@command("race", "games")
def race(ctx):
    runners = ["🐎", "🐕", "🐇", "🐢", "🦄"]
    pick = int(ctx.args[0]) if ctx.args and ctx.args[0].isdigit() and 1 <= int(ctx.args[0]) <= 5 else None
    pos = [0] * 5
    while max(pos) < 15:
        for i in range(5):
            pos[i] += random.randint(0, 3)
    order = sorted(range(5), key=lambda i: -pos[i])
    track = "\n".join(f"{i + 1}. {'·' * min(15, pos[i])}{runners[i]}" for i in range(5))
    text = f"🏁 Race!\n\n{track}\n\n🥇 Winner: #{order[0] + 1} {runners[order[0]]}"
    if pick:
        won = pick - 1 == order[0]
        text += "\n🎉 Your pick won!" + reward(ctx, "race", 1, True, 30) if won else "\n😅 Your pick lost."
    else:
        text += f"\n(pick a runner with {ctx.prefix}race <1-5> to play for coins)"
    ctx.reply(text)


# ----------------------------------------------------------------------- ship
@command("ship", "group")
def ship(ctx):
    if len(ctx.args) < 2:
        return ctx.usage("<name 1> <name 2>")
    a, b = ctx.args[0], ctx.args[1]
    pct = (sum(map(ord, (a + b).lower())) * 7) % 101
    ctx.reply(f"🚢 {a} ❤️ {b}\n{'💗' * (pct // 10)}{'🖤' * (10 - pct // 10)} {pct}%")


# --------------------------------------------------------------------- wordle
WORDLE = ("about above actor adult alarm album alert alive angry apple arena armor audio baker beach beard begin "
          "black blame bread brick brush candy chair chalk charm chase cheap chess child cloud coast cream crown "
          "dance depth dream drink eagle early earth fancy field flame float flour frame fresh fruit ghost giant "
          "glass grape green happy heart horse house juice knife lemon light magic mango money month mouse music "
          "night ocean olive paint paper party peace pearl phone pilot pizza plant queen quiet radio river robot "
          "salad sheep shirt smile snake sound spice sport stone storm sugar table tiger toast tower train water "
          "whale wheel world young zebra").split()


def _wordle_row(guess, answer):
    res = ["⬛"] * 5
    left = list(answer)
    for i, c in enumerate(guess):
        if c == answer[i]:
            res[i] = "🟩"
            left.remove(c)
    for i, c in enumerate(guess):
        if res[i] == "⬛" and c in left:
            res[i] = "🟨"
            left.remove(c)
    return "".join(res)


def _wordle_round(ctx, sess, text):
    st, g = sess["state"], text.strip().lower()
    if len(g) != 5 or not g.isalpha():
        return ctx.reply("Send a 5-letter word.")
    st["rows"].append(f"{_wordle_row(g, st['word'])}  {g.upper()}")
    board = "\n".join(st["rows"])
    if g == st["word"]:
        end_session(ctx.sender)
        return ctx.reply(f"{board}\n\n🎉 Solved in {len(st['rows'])}/6!"
                         f"{reward(ctx, 'wordle', 7 - len(st['rows']), True, 20 * (7 - len(st['rows'])))}")
    if len(st["rows"]) >= 6:
        end_session(ctx.sender)
        return ctx.reply(f"{board}\n\n❌ Out of tries. The word was *{st['word']}*.")
    ctx.reply(f"{board}\n\n{6 - len(st['rows'])} tries left.")


@command("wordle", "games")
def wordle(ctx):
    start_session(ctx.sender, "wordle", _wordle_round, {"word": random.choice(WORDLE), "rows": []})
    ctx.reply("🟩 Wordle! Guess the 5-letter word in 6 tries.\n🟩 right spot  🟨 wrong spot  ⬛ not in word")
