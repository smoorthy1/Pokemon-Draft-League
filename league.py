"""Draft logic for the league. No Streamlit code lives here.

Teams, prices and the frozen tier board are read from "Drafting Rules.md".
The draft itself is a list of events (picks and skips). Whose turn it is, the
rosters and the budgets are all worked out by replaying that list, so undo is
simply removing the last event.
"""

import difflib
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
RULES_FILE = HERE / "Drafting Rules.md"
STATE_FILE = HERE / "draft_state.json"

BUDGET = 100
ROSTER_SIZE = 10
MIN_COST = 2
PICK_SECONDS = 120
UNRANKED = "Unranked"


class DraftError(Exception):
    """A pick or action that the rules do not allow."""


# ---------- Reading the rules ----------

def load_rules(path=RULES_FILE):
    """Return (teams, prices, board).

    teams:  {team name: coach}
    prices: {tier: points}
    board:  {entry name: tier}, in tier order
    """
    text = Path(path).read_text(encoding="utf-8")

    team_block = text.split("**Teams", 1)[1].split("---", 1)[0]
    teams = dict(re.findall(r"^\d+\.\s+(.+?)\s+—\s+(.+?)\s*$", team_block, re.M))

    prices, board = {}, {}
    sections = re.findall(
        r"^### (\S+)(?: Tier)? — (\d+) points(?: \((\d+) Pokémon\))?\s*\n+(.+)$", text, re.M
    )
    for tier, points, count, names in sections:
        prices[tier] = int(points)
        if tier == UNRANKED:
            continue
        entries = [n.strip() for n in names.split("·")]
        if count and len(entries) != int(count):
            raise ValueError(f"{tier} tier says {count} Pokémon but lists {len(entries)}.")
        for name in entries:
            if name in board:
                raise ValueError(f"{name} is listed twice on the draft board.")
            board[name] = tier

    if not teams or not board or UNRANKED not in prices:
        raise ValueError(f"Could not read the teams and tier board from {path}.")
    return teams, prices, board


# ---------- Saving ----------

def load_state(path=STATE_FILE):
    if Path(path).exists():
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return {"order": [], "events": [], "deadline": None, "paused_left": PICK_SECONDS}


def save_state(state, path=STATE_FILE):
    # Write a temporary file first so a crash cannot leave a half-written draft.
    tmp = Path(path).with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def archive_state(path=STATE_FILE):
    """Move the current draft aside instead of deleting it."""
    path = Path(path)
    if path.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        path.rename(path.with_name(f"draft_backup_{stamp}.json"))


# ---------- Whose turn it is ----------

def round_order(order, round_no):
    return list(order) if round_no % 2 == 1 else list(reversed(order))


def turn_queue(state):
    """Return (round number, teams still to pick this round, in order).

    A skipped team goes to the back of the current round's queue, which is the
    "made up at the end of that round" rule. The queue is empty when the draft
    is finished.
    """
    order = state["order"]
    round_no, queue = 1, round_order(order, 1)
    for event in state["events"]:
        team = queue.pop(0)
        if event["type"] == "skip":
            queue.append(team)
        if not queue and round_no < ROSTER_SIZE:
            round_no += 1
            queue = round_order(order, round_no)
    return round_no, queue


def picks(state):
    return [e for e in state["events"] if e["type"] == "pick"]


def roster(state, team):
    return [p for p in picks(state) if p["team"] == team]


# ---------- Budgets ----------

def remaining(state, team):
    return BUDGET - sum(p["cost"] for p in roster(state, team))


def max_bid(state, team):
    """The most a team can spend now and still fill its roster at 2 points a slot."""
    slots = ROSTER_SIZE - len(roster(state, team))
    if slots <= 0:
        return 0
    return remaining(state, team) - MIN_COST * (slots - 1)


# ---------- Names ----------

def name_key(name):
    """Ignore case, punctuation and word order: "raichu-y MEGA" == "Mega Raichu Y"."""
    return " ".join(sorted(re.findall(r"\w+", name.lower())))


def similar_names(name, candidates):
    keys = {name_key(c): c for c in candidates}
    return [keys[k] for k in difflib.get_close_matches(name_key(name), keys, n=3, cutoff=0.75)]


# ---------- Actions ----------

def restart_clock(state):
    state["deadline"] = time.time() + PICK_SECONDS
    state["paused_left"] = None


def pause_clock(state):
    if state["deadline"] is not None:
        state["paused_left"] = seconds_left(state)
        state["deadline"] = None


def resume_clock(state):
    if state["deadline"] is None:
        state["deadline"] = time.time() + state["paused_left"]
        state["paused_left"] = None


def seconds_left(state):
    if state["deadline"] is None:
        return state["paused_left"]
    return max(0, state["deadline"] - time.time())


def make_pick(state, name, prices, board):
    """Add a pick for the team on the clock, or raise DraftError."""
    round_no, queue = turn_queue(state)
    if not queue:
        raise DraftError("The draft is finished.")
    team = queue[0]

    name = " ".join(name.split())
    key = name_key(name)
    if not key:
        raise DraftError("Enter a Pokémon name.")
    for listed in board:
        if name_key(listed) == key:
            name = listed  # Use the board's spelling, and so its price.
    for p in picks(state):
        if name_key(p["name"]) == key:
            raise DraftError(f"{p['name']} was already drafted by {p['team']}.")

    tier = board.get(name, UNRANKED)
    cost = prices[tier]
    limit = max_bid(state, team)
    if cost > limit:
        raise DraftError(f"{name} costs {cost}, but {team} can spend at most {limit} on this pick.")

    pick = {"type": "pick", "round": round_no, "team": team, "name": name, "tier": tier, "cost": cost}
    state["events"].append(pick)
    restart_clock(state)
    return pick


def skip_pick(state):
    _, queue = turn_queue(state)
    if not queue:
        raise DraftError("The draft is finished.")
    state["events"].append({"type": "skip", "team": queue[0]})
    restart_clock(state)


def undo(state):
    if state["events"]:
        state["events"].pop()
        restart_clock(state)
