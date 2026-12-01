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


SURFACES = ["Hard", "Clay", "Grass", "Carpet"]

MATCH_COLUMNS = ["winner_elo", "loser_elo", "winner_surface_elo", "loser_surface_elo",
                 "winner_elo_matches", "loser_elo_matches",
                 "winner_surface_elo_matches", "loser_surface_elo_matches"]


def compute_elo(matches: pd.DataFrame, start: float = START) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Run Elo over ``matches`` in playing order.

    Returns ``(matches_with_elo, player_elo)``:

    * ``matches_with_elo``: ``matches`` plus each player's ratings going into
      the match. ``*_elo_matches`` counts rated matches overall and
      ``*_surface_elo_matches`` counts them on that match's surface, as a
      guide to how settled each rating is.
    * ``player_elo``: one row per player with their latest ratings after
      every match in the data, overall and for each surface, with match
      counts. This is what to look up when predicting a match that hasn't
      been played yet. A surface a player has never played on shows the
      1500 starting rating and 0 matches.
    """
    if matches.empty:
        return matches, pd.DataFrame()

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
    info: dict[str, dict] = {}  # latest name, id and match date per player

    cols: dict[str, list] = {c: [] for c in MATCH_COLUMNS}
    index = []

    date_col = "match_date" if "match_date" in df.columns else "tourney_date"
    rows = df.loc[order, ["winner_id", "winner_name", "loser_id", "loser_name",
                          "surface", "score", date_col]]
    for idx, w_id, w_name, l_id, l_name, surf, score, date in zip(
            rows.index, rows["winner_id"].astype(object), rows["winner_name"],
            rows["loser_id"].astype(object), rows["loser_name"], rows["surface"],
            rows["score"], rows[date_col]):
        w = _player_key(w_id, w_name)
        l = _player_key(l_id, l_name)
        surf = surf if pd.notna(surf) else None

        w_elo, l_elo = overall.get(w, start), overall.get(l, start)
        w_n, l_n = played.get(w, 0), played.get(l, 0)
        if surf:
            ws_elo = surface.get((w, surf), start)
            ls_elo = surface.get((l, surf), start)
            ws_n = surface_played.get((w, surf), 0)
            ls_n = surface_played.get((l, surf), 0)
        else:
            ws_elo = ls_elo = float("nan")
            ws_n = ls_n = None

        index.append(idx)
        for col, value in zip(MATCH_COLUMNS, [w_elo, l_elo, ws_elo, ls_elo,
                                              w_n, l_n, ws_n, ls_n]):
            cols[col].append(value)

        if _is_walkover(score):
            continue

        for key, pid, name in ((w, w_id, w_name), (l, l_id, l_name)):
            info[key] = {"name": name, "player_id": pid, "last_match_date": date}

        exp_w = expected_score(w_elo, l_elo)
        overall[w] = w_elo + k_factor(w_n) * (1 - exp_w)
        overall[l] = l_elo - k_factor(l_n) * (1 - exp_w)
        played[w], played[l] = w_n + 1, l_n + 1

        if surf:
            exp_ws = expected_score(ws_elo, ls_elo)
            surface[(w, surf)] = ws_elo + k_factor(ws_n) * (1 - exp_ws)
            surface[(l, surf)] = ls_elo - k_factor(ls_n) * (1 - exp_ws)
            surface_played[(w, surf)] = ws_n + 1
            surface_played[(l, surf)] = ls_n + 1

    elo = pd.DataFrame(cols, index=index)
    for col in MATCH_COLUMNS:
        if col.endswith("_matches"):
            elo[col] = pd.to_numeric(elo[col]).astype("Int64")
    with_elo = df.drop(columns=[c for c in elo.columns if c in df.columns]).join(elo)

    records = []
    for key, meta in info.items():
        rec = {"name": meta["name"], "player_id": meta["player_id"],
               "elo": overall[key], "elo_matches": played[key]}
        for surf in SURFACES:
            rec[f"{surf.lower()}_elo"] = surface.get((key, surf), start)
            rec[f"{surf.lower()}_matches"] = surface_played.get((key, surf), 0)
        rec["last_match_date"] = meta["last_match_date"]
        records.append(rec)
    player_elo = pd.DataFrame.from_records(records)
    player_elo["player_id"] = pd.to_numeric(player_elo["player_id"], errors="coerce").astype("Int64")
    player_elo = player_elo.sort_values("elo", ascending=False).reset_index(drop=True)
    return with_elo, player_elo


def add_elo(matches: pd.DataFrame, start: float = START) -> pd.DataFrame:
    """``matches`` with pre-match Elo columns added (see :func:`compute_elo`)."""
    return compute_elo(matches, start)[0]


def current_elo(matches: pd.DataFrame, start: float = START) -> pd.DataFrame:
    """Latest ratings per player after every match (see :func:`compute_elo`)."""
    return compute_elo(matches, start)[1]
