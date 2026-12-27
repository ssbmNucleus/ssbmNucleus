"""Highlight score: how good a combo looks in a combo video. The one idea of "best" in Tracker: the
Combos tab's Best sort, the app MCP's `tracker_combos` and the coach's `find_moments` all use it.

It began as a one-off replay miner for a Pichu combo video, tuned by its owner's notes: sorting by
damage surfaced chain throws and two-hit clips; "a tight string without a kill is still good", one
aerial over and over is fine, and a kill counts only when the opponent dies from the hit. A combo's
``did_kill`` says exactly that: it ends once the opponent has been in control for 20 frames, so a
recovery they fail after it is their own mistake and earns nothing here.

``score_combo`` reads only columns the combo index already stores, so no replay is ever read again to
rank one, and names no character: move ids are Slippi's "last attack landed" ids.

A change to a weight bumps ``SCORE_VERSION``: the ``combo_rank`` job (combo_index.py) then scores every
stored row again.
"""
from itertools import groupby

SCORE_VERSION = 1

# Slippi move ids ("last attack landed"), the same for every character.
MISC = 1
PUMMEL = 52
THROWS = frozenset(range(53, 61))            # forward, back, up, down, and DK's four cargo throws
AERIALS = frozenset({13, 14, 15, 16, 17})   # nair, fair, bair, uair, dair
# One kind each for variety: jab 1/2/3/rapid, both getup attacks, both ledge attacks.
_KIND = {3: 2, 4: 2, 5: 2, 51: 50, 62: 61}
# Kill finishers that do not read as a kill move: misc, jabs, getup and ledge attacks, pummel.
WEAK_FINISHERS = frozenset({MISC, 2, 3, 4, 5, 50, 51, PUMMEL, 61, 62})

# --- weights (points) ---------------------------------------------------------------------
KILL = 32                 # the opponent died from it
PER_MOVE = 7              # per move, up to MOVES_CAP
MOVES_CAP = 8
FOUR_MOVES = 5            # bonus at 4+ moves
SIX_MOVES = 5             # bonus at 6+ moves
PER_EXTRA_KIND = 6        # per different move past the first, up to KINDS_CAP kinds
KINDS_CAP = 6
REPEAT = -5               # per use of one ground move or throw past its second in a row (aerials never)
EXTRA_THROW = -6          # per throw past the first (chain grabs)
SPEED = 4                 # per move a second, up to 3 a second
TRUE_COMBO = 10           # 3+ moves and the opponent never got control back
EARLY_KILL = 0.3          # per percent the kill landed under 90%
KILL_DAMAGE = 0.1         # per percent of damage on a kill, up to 90
NO_KILL_DAMAGE = 0.3      # per percent of damage without a kill, up to 110
ZERO_TO_DEATH = 15        # a kill that started under 5% (0%, or one laser)
WEAK_FINISHER = -4        # a kill finished with a jab, pummel, getup or ledge attack
SHORT = -25               # under 3 moves
TOO_LONG = -15            # over 12 seconds from the first move to the last
CPU = -50                 # either player is a CPU


def score_combo(c):
    """(score, reasons) for one combo; the reasons are short phrases, the strongest first.

    ``c`` maps the combo index's columns: ``moves_list`` ([{move_id, frame, hits, damage}]),
    ``did_kill``, ``start_percent``, ``end_percent``, ``damage``, ``true_combo``, and ``cpu``
    (either player a CPU).
    """
    # 0 = not the attacker's own hit; a pummel is not a move
    moves = [m for m in c["moves_list"] if m["move_id"] not in (0, PUMMEL)]
    kinds = [_KIND.get(m["move_id"], m["move_id"]) for m in moves]
    n, distinct = len(moves), len(set(kinds))
    runs = [(move, len(list(run))) for move, run in groupby(m["move_id"] for m in moves)]
    repeats = [length for move, length in runs if move not in AERIALS and length > 2]
    throws = sum(m["move_id"] in THROWS for m in moves)
    seconds = (moves[-1]["frame"] - moves[0]["frame"]) / 60 if moves else 0.0
    per_second = n / max(seconds, 0.5) if n > 1 else 0.0
    kill, true = bool(c["did_kill"]), bool(c["true_combo"]) and n >= 3
    start, end, damage = c["start_percent"] or 0.0, c["end_percent"] or 0.0, c["damage"] or 0.0
    zero = kill and start < 5

    s = PER_MOVE * min(n, MOVES_CAP) + (FOUR_MOVES if n >= 4 else 0) + (SIX_MOVES if n >= 6 else 0)
    s += PER_EXTRA_KIND * max(0, min(distinct, KINDS_CAP) - 1)
    s += REPEAT * sum(length - 2 for length in repeats) + EXTRA_THROW * max(0, throws - 1)
    s += SPEED * min(per_second, 3.0) + (TRUE_COMBO if true else 0)
    if kill:
        s += KILL + EARLY_KILL * max(0.0, 90 - end) + KILL_DAMAGE * min(damage, 90)
        s += (ZERO_TO_DEATH if zero else 0)
        s += WEAK_FINISHER if c["moves_list"][-1]["move_id"] in WEAK_FINISHERS else 0
    else:
        s += NO_KILL_DAMAGE * min(damage, 110)
    s += (SHORT if n < 3 else 0) + (TOO_LONG if seconds > 12 else 0) + (CPU if c["cpu"] else 0)

    why = []
    if kill:
        why.append("zero-to-death" if zero else f"{'early ' if end < 60 else ''}kill at {end:.0f}%")
    if distinct >= 4:
        why.append(f"{distinct} different moves")
    if true:
        why.append("true combo")
    if n >= 3 and per_second >= 1.5:
        why.append("fast")
    if repeats:
        why.append(f"same move x{max(repeats)}")
    if throws > 1:
        why.append(f"{throws} throws")
    if seconds > 12:
        why.append(f"long ({seconds:.0f}s)")
    if c["cpu"]:
        why.append("CPU")
    if not why:
        why.append(f"{n} moves" if n > 1 else "one move" if n else "only pummels")
    return round(s, 1), why
