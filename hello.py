"""Pokémon Draft League app. Run with: streamlit run hello.py"""

import json
import random
import re
from html import escape

import pandas as pd
import streamlit as st

import league as lg

st.set_page_config(page_title="Pokémon draft league", page_icon=":material/sports_esports:", layout="wide")

TEAM_COLORS = {
    "Royal Oak Rattatas": "#7b3fa0",
    "Morgantown Mudkips": "#1a6bb0",
    "Atlanta Arboks": "#46307f",
    "Cincinnati Scizors": "#bd1e2d",
    "Madison Machamps": "#4b6070",
    "Pontiac River Politoeds": "#25733a",
    "Woodbridge Wooly Mamoswines": "#77482a",
    "Ohio Orangurus": "#ad3d74",
}
DEFAULT_COLOR = "#b3172b"
TIER_NAMES = {"S": "meta defining", "A": "strong", "B": "viable", "C": "niche", "D": "situational"}
LOW_SECONDS = 20

try:
    TEAMS, PRICES, BOARD = lg.load_rules()
    # Every known entry and its types. Anything not on the tier board is unranked.
    TYPES = json.loads((lg.HERE / "pokemon.json").read_text(encoding="utf-8"))
except (OSError, ValueError, IndexError) as err:
    st.error(f"Problem reading the league files: {err}")
    st.stop()

UNRANKED_NAMES = sorted((n for n in TYPES if n not in BOARD), key=str.casefold)
POOL = [*BOARD, *UNRANKED_NAMES]

state = lg.load_state()
drafting = bool(state["order"])
round_no, queue = lg.turn_queue(state)
team = queue[0] if queue else None
# Widget keys change every turn, so a click in an out-of-date browser tab
# cannot be applied to the next team.
turn = len(state["events"])
owners = {lg.name_key(p["name"]): p["team"] for p in lg.picks(state)}


def save_and_rerun():
    lg.save_state(state)
    st.rerun()


def color(name):
    return TEAM_COLORS.get(name, DEFAULT_COLOR)


def short(name):
    return name.split()[-1]


def cost_of(name):
    return PRICES[BOARD.get(name, lg.UNRANKED)]


def blocked(name):
    """Why the team on the clock cannot draft this Pokémon, or "" if it can."""
    owner = owners.get(lg.name_key(name))
    if owner:
        return f"Taken by {short(owner)}"
    if team and cost_of(name) > lg.remaining(state, team):
        return "Over budget"
    if team and cost_of(name) > lg.max_bid(state, team):
        return "Leaves too few points"
    return ""


# ---------- Clock band ----------

@st.fragment(run_every=1)
def show_clock():
    left = int(lg.seconds_left(state))
    low = "low" if left <= LOW_SECONDS else ""
    note = '<p class="expired">Time\'s up. Skip this pick.</p>' if left == 0 else ""
    st.html(f'<div class="time {low}" role="timer">{left // 60}:{left % 60:02d}</div>{note}')


def setup_band():
    draft_line = re.search(r"^\*\*Draft:\*\*\s*(.+?)\s*$", lg.RULES_FILE.read_text(encoding="utf-8"), re.M)
    order = st.session_state.get("order", [])
    st.html(
        "<h1>Draw the draft order</h1>"
        + (f"<p>Draft night: {escape(draft_line[1])}</p>" if draft_line else "")
    )
    st.html('<div class="order">' + "".join(
        f"<div><b>{f'{i}. ' if order else ''}{escape(t)}</b><span>{escape(TEAMS[t])}</span></div>"
        for i, t in enumerate(order or TEAMS, 1)
    ) + "</div>")

    ready = len(order) == len(TEAMS)
    with st.container(horizontal=True):
        with st.container(key="bandbuttons" if ready else "go_draw", width="content"):
            if st.button("Draw again" if ready else "Draw the order"):
                st.session_state.order = random.SystemRandom().sample(list(TEAMS), len(TEAMS))
                st.rerun()
        if ready and st.button("Start the draft", key="go_start"):
            state["order"] = order
            save_and_rerun()


def clock_band():
    left_side, right_side = st.columns([3, 1], vertical_alignment="bottom")
    slot = (round_no - 1) * len(TEAMS) + lg.round_order(state["order"], round_no).index(team) + 1
    paused = state["deadline"] is None
    left_side.html(
        f"<p>Round {round_no}, pick {slot} of {len(TEAMS) * lg.ROSTER_SIZE}</p>"
        f"<h1>{escape(team)}</h1>"
        f"<p>{escape(TEAMS[team])} on the clock{', clock paused' if paused else ''}</p>"
    )
    with right_side:
        show_clock()

    slots = lg.ROSTER_SIZE - len(lg.roster(state, team))
    upcoming = queue[1:]
    if round_no < lg.ROSTER_SIZE:
        upcoming += lg.round_order(state["order"], round_no + 1)
    st.html(
        f'<div class="facts"><span><b>{lg.remaining(state, team)}</b> points left</span>'
        f'<span><b>{slots}</b> {"slot" if slots == 1 else "slots"} to fill</span>'
        f"<span>Can spend up to <b>{lg.max_bid(state, team)}</b> now</span></div>"
        + ('<div class="next">Up next ' + "".join(f"<span>{escape(short(t))}</span>" for t in upcoming[:7]) + "</div>"
           if upcoming else "")
    )

    with st.container(key="bandbuttons", horizontal=True):
        if paused:
            if st.button("Start clock" if turn == 0 else "Resume clock", key=f"resume{turn}"):
                lg.resume_clock(state)
                save_and_rerun()
        elif st.button("Pause clock", key=f"pause{turn}"):
            lg.pause_clock(state)
            save_and_rerun()
        if st.button("Skip pick", key=f"skip{turn}"):
            lg.skip_pick(state)
            save_and_rerun()
        if st.button("Undo last", key=f"undo{turn}", disabled=turn == 0):
            lg.undo(state)
            save_and_rerun()


def done_band():
    st.html("<h1>The draft is complete</h1><p>All picks are in. Rosters are locked until the mid-season window.</p>")
    with st.container(key="bandbuttons"):
        if st.button("Undo last", key=f"undo{turn}"):
            lg.undo(state)
            save_and_rerun()


# ---------- Pool ----------

def select(name):
    st.session_state.selected = (turn, name)


def pool_tab():
    c1, c2 = st.columns([3, 1])
    query = c1.text_input("Search Pokémon", placeholder="Search Pokémon", label_visibility="collapsed", live=True)
    all_types = sorted({t for types in TYPES.values() for t in types})
    wanted_type = c2.selectbox("Type", all_types, index=None, placeholder="All types", label_visibility="collapsed")
    with st.container(horizontal=True):
        tier_choice = st.pills("Tier", list(PRICES), label_visibility="collapsed", width="content")
        only = st.pills("Show only", ["Available", "Affordable"], selection_mode="multi",
                        default=["Available"], label_visibility="collapsed", width="content")

    def matches(name):
        reason = blocked(name)
        return (
            query.strip().casefold() in name.casefold()
            and (not wanted_type or wanted_type in TYPES.get(name, []))
            and not ("Available" in only and lg.name_key(name) in owners)
            and not ("Affordable" in only and reason)
        )

    found = False
    with st.container(key="pool"):
        for tier, points in PRICES.items():
            if tier_choice and tier != tier_choice:
                continue
            entries = [n for n in POOL if BOARD.get(n, lg.UNRANKED) == tier]
            shown = [n for n in entries if matches(n)]
            if not shown:
                continue
            found = True
            free = sum(lg.name_key(n) not in owners for n in entries)
            title, detail = (points, "points, unranked") if tier == lg.UNRANKED else (
                tier, f"{points} points, {TIER_NAMES.get(tier, '')}")
            st.html(f'<div class="tier"><strong>{title}</strong><span>{detail}</span>'
                    f'<span class="mute">{free} of {len(entries)} left</span></div>')
            with st.grid(min_column_width=190, gap=6):
                for name in shown:
                    reason = blocked(name)
                    st.button(
                        f"**{name}**  \n{reason or ' / '.join(TYPES.get(name, []))}",
                        key=f"mon{turn}_{POOL.index(name)}", width="stretch",
                        disabled=bool(reason) or not team, on_click=select, args=(name,),
                    )
    if not found:
        st.caption("Nothing matches these filters.")

    if team:
        with st.expander("Legal Pokémon missing from the pool?"):
            name = st.text_input("Pokémon and form", key=f"other{turn}", max_chars=40).strip()
            close = lg.similar_names(name, [*POOL, *(p["name"] for p in lg.picks(state))]) if name else []
            if close:
                st.warning("Similar entries already exist: " + ", ".join(close) + ". Make sure this is a different one.")
            legal = st.checkbox("I checked that this is legal in Reg M-D", key=f"legal{turn}")
            st.button(f"Select for {PRICES[lg.UNRANKED]} points", key=f"other_go{turn}",
                      disabled=not (name and legal), on_click=select, args=(name,))


def pick_bar():
    picked_turn, name = st.session_state.get("selected", (None, None))
    if not team or picked_turn != turn:
        return
    if name in POOL:
        # Outline the chosen card.
        st.html(f"<style>.st-key-mon{turn}_{POOL.index(name)} button"
                "{border-color:currentColor;box-shadow:0 0 0 3px #ffd338}</style>")
    with st.bottom, st.container(key="pickbar", horizontal=True, vertical_alignment="center"):
        left = lg.remaining(state, team) - cost_of(name)
        st.html(f"<b>{escape(name)}</b> to {escape(team)}, {cost_of(name)} points. Leaves {left}.")
        if st.button("Draft Pokémon", key="go_confirm"):
            try:
                pick = lg.make_pick(state, name, PRICES, BOARD)
            except lg.DraftError as err:
                st.error(str(err))
            else:
                st.toast(f"{pick['name']} goes to {pick['team']}.")
                save_and_rerun()
        if st.button("Cancel", key="cancel"):
            del st.session_state.selected
            st.rerun()


# ---------- Board, rosters, rules ----------

def card(name):
    mons = lg.roster(state, name)
    left = lg.remaining(state, name)
    rows = [f"<li>{escape(p['name'])}<span class='mute'>{p['cost']}</span></li>" for p in mons]
    rows += ["<li><span class='mute'>Open</span></li>"] * (lg.ROSTER_SIZE - len(mons))
    spent = lg.BUDGET - left
    return (
        f'<div class="card"><header style="--c:{color(name)}"><b>{escape(name)}</b>'
        f"{escape(TEAMS[name])}. {spent} points spent, {left} left"
        f'<div class="bar"><i style="width:{spent * 100 // lg.BUDGET}%"></i></div></header>'
        f"<ol>{''.join(rows)}</ol></div>"
    )


def board_tab():
    order = state["order"] or list(TEAMS)
    made = {(p["round"], p["team"]): p for p in lg.picks(state)}
    head = "".join(f'<th style="--c:{color(t)}">{escape(t)}</th>' for t in order)
    body = ""
    for r in range(1, lg.ROSTER_SIZE + 1):
        body += f'<tr><th class="r">{r} {"→" if r % 2 else "←"}</th>'
        for t in order:
            pick = made.get((r, t))
            now = t == team and r == round_no
            if pick:
                cell = f"<b>{escape(pick['name'])}</b><small>{pick['cost']} points</small>"
            elif now:
                cell = "<small>On the clock</small>"
            elif drafting:
                slot = (r - 1) * len(order) + lg.round_order(order, r).index(t) + 1
                cell = f"<small>Pick {slot}</small>"
            else:
                cell = ""
            body += f'<td class="{"now" if now else ""}">{cell}</td>'
        body += "</tr>"
    st.html(f'<div class="scroll"><table class="board"><thead><tr><th class="r">Rd</th>{head}</tr></thead>'
            f"<tbody>{body}</tbody></table></div>")

    made = lg.picks(state)
    table = pd.DataFrame(
        [(i, p["round"], p["team"], TEAMS.get(p["team"], ""), p["name"], p["tier"], p["cost"])
         for i, p in enumerate(made, 1)],
        columns=["Pick", "Round", "Team", "Coach", "Pokémon", "Tier", "Points"],
    )
    # utf-8-sig so Excel shows the é in Pokémon correctly.
    st.download_button("Download picks (CSV)", table.to_csv(index=False).encode("utf-8-sig"),
                       "draft_picks.csv", "text/csv", disabled=not made)


def rules_tab():
    if drafting:
        with st.expander("Commissioner: start over"):
            st.write("Clears the order and every pick. The current draft is kept as a backup file.")
            sure = st.checkbox("Yes, reset the draft")
            if st.button("Reset draft", disabled=not sure):
                lg.archive_state()
                st.session_state.pop("order", None)
                st.rerun()
    else:
        with st.expander("Commissioner: enter the order by hand"):
            st.multiselect("Draft order (first selected picks first)", list(TEAMS), key="order")
    st.markdown(lg.RULES_FILE.read_text(encoding="utf-8"))


# ---------- Page ----------

st.html(lg.HERE / "style.css")
st.html(f"<style>.st-key-band{{--team:{color(team)}}}</style>")

with st.container(horizontal_alignment="center"), st.container(width=1240):
    with st.container(key="band"):
        st.html('<p class="brand">Pokémon draft league</p>')
        if team and drafting:
            clock_band()
        elif drafting:
            done_band()
        else:
            setup_band()

    pool, board, rosters, rules = st.tabs(["Pool", "Board", "Rosters", "Rules"])
    with pool:
        if team:
            main, side = st.columns([3.2, 1], gap="medium")
            side.html(card(team))
        else:
            main = st.container()
        with main:
            pool_tab()
    with board:
        board_tab()
    with rosters:
        st.html('<div class="cards">' + "".join(card(t) for t in state["order"] or TEAMS) + "</div>")
    with rules:
        rules_tab()

pick_bar()
