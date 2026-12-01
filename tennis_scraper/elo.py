"""Pre-match Elo ratings, overall and by surface.

Uses the tennis Elo setup popularised by FiveThirtyEight and Tennis Abstract:

* every player starts at 1500
* expected score for A against B is 1 / (1 + 10 ** ((elo_B - elo_A) / 400))
* the K-factor shrinks as a player gets more matches:
  K = 250 / (matches_played + 5) ** 0.4, so new players move fast and
  established ones settle down

Surface Elo is the same calculation run separately for each surface, using
only matches on that surface.

Every rating written to the frame is the player's rating *before* the match,
so it never includes the result being predicted. Walkovers get pre-match
ratings but don't change anyone's rating.
"""

from __future__ import annotations

import pandas as pd

START = 1500.0

ROUND_ORDER = ["Q1", "Q2", "Q3", "Q4", "RR", "R128", "R64", "R32", "R16",
               "QF", "SF", "BR", "F"]


def expected_score(rating_a: float, rating_b: float) -> float:
    return 1.0 / (1.0 + 10 ** ((rating_b - rating_a) / 400.0))


def k_factor(matches_played: int) -> float:
    return 250.0 / (matches_played + 5) ** 0.4


def _player_key(player_id, name) -> str:
    return f"id:{int(player_id)}" if pd.notna(player_id) else f"name:{name}"


def _is_walkover(score) -> bool:
    return isinstance(score, str) and "W/O" in score.upper()


def add_elo(matches: pd.DataFrame, start: float = START) -> pd.DataFrame:
    """Return ``matches`` with pre-match Elo columns added.

    New columns: ``winner_elo``, ``loser_elo``, ``winner_surface_elo``,
    ``loser_surface_elo``, ``winner_elo_matches`` and ``loser_elo_matches``
    (how many rated matches each player had before this one, a rough guide
    to how settled the rating is).
    """
    if matches.empty:
        return matches

    df = matches.copy()
    # Tournament start date, then round, keeps every tournament in playing
    # order even where estimated match dates tie or overlap.
    round_rank = df["round"].astype("string").map({r: i for i, r in enumerate(ROUND_ORDER)})
    order = (df.assign(_r=round_rank)
               .sort_values(["tourney_date", "tourney_name", "_r", "match_num"],
                            na_position="last", kind="stable")
               .index)

    overall: dict[str, float] = {}
    played: dict[str, int] = {}
    surface: dict[tuple[str, str], float] = {}
    surface_played: dict[tuple[str, str], int] = {}

    cols = {c: [] for c in ["winner_elo", "loser_elo", "winner_surface_elo",
                            "loser_surface_elo", "winner_elo_matches", "loser_elo_matches"]}
    index = []

    rows = df.loc[order, ["winner_id", "winner_name", "loser_id", "loser_name",
                          "surface", "score"]]
    for idx, w_id, w_name, l_id, l_name, surf, score in zip(
            rows.index, rows["winner_id"].astype(object), rows["winner_name"],
            rows["loser_id"].astype(object), rows["loser_name"], rows["surface"],
            rows["score"]):
        w = _player_key(w_id, w_name)
        l = _player_key(l_id, l_name)
        surf = surf if pd.notna(surf) else None

        w_elo, l_elo = overall.get(w, start), overall.get(l, start)
        w_n, l_n = played.get(w, 0), played.get(l, 0)
        if surf:
            ws_elo = surface.get((w, surf), start)
            ls_elo = surface.get((l, surf), start)
        else:
            ws_elo = ls_elo = float("nan")

        index.append(idx)
        cols["winner_elo"].append(w_elo)
        cols["loser_elo"].append(l_elo)
        cols["winner_surface_elo"].append(ws_elo)
        cols["loser_surface_elo"].append(ls_elo)
        cols["winner_elo_matches"].append(w_n)
        cols["loser_elo_matches"].append(l_n)

        if _is_walkover(score):
            continue

        exp_w = expected_score(w_elo, l_elo)
        overall[w] = w_elo + k_factor(w_n) * (1 - exp_w)
        overall[l] = l_elo - k_factor(l_n) * (1 - exp_w)
        played[w], played[l] = w_n + 1, l_n + 1

        if surf:
            ws_n = surface_played.get((w, surf), 0)
            ls_n = surface_played.get((l, surf), 0)
            exp_ws = expected_score(ws_elo, ls_elo)
            surface[(w, surf)] = ws_elo + k_factor(ws_n) * (1 - exp_ws)
            surface[(l, surf)] = ls_elo - k_factor(ls_n) * (1 - exp_ws)
            surface_played[(w, surf)] = ws_n + 1
            surface_played[(l, surf)] = ls_n + 1

    elo = pd.DataFrame(cols, index=index)
    for col in ["winner_elo_matches", "loser_elo_matches"]:
        elo[col] = elo[col].astype("Int64")
    return df.drop(columns=[c for c in elo.columns if c in df.columns]).join(elo)
