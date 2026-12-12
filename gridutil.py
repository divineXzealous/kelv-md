"""Helpers for emoji grids used by the board/arcade games (not a plugin)."""
import re

KEYS = ["0️⃣", "1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣"]


def fw(i):
    """Full-width letter A, B, C... (same width as an emoji, so columns line up)."""
    return chr(0xFF21 + i)


def render(grid):
    """grid: list of rows, each a list of emoji strings. Adds letter header and number labels."""
    head = "⬛" + "".join(fw(i) for i in range(len(grid[0])))
    return "\n".join([head] + [KEYS[r + 1] + "".join(row) for r, row in enumerate(grid)])


def cells(text, rows, cols):
    """Find coordinates like 'd3' (column letter + row number) in text. Returns [(r, c), ...]."""
    out = []
    for letter, num in re.findall(r"([a-z])\s*([1-9])", text.lower()):
        r, c = int(num) - 1, ord(letter) - 97
        if 0 <= r < rows and 0 <= c < cols:
            out.append((r, c))
    return out
