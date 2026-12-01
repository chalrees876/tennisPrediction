"""Turn parsed pages into pandas DataFrames.

Four frames are built:

* ``players``: one row per scraped player (rankings data + page bio).
* ``player_matches``: one row per match per scraped player, from that
  player's point of view. A match between two scraped players shows up twice,
  once from each side.
* ``matches``: one row per match in winner/loser form (like Jeff Sackmann's
  ``atp_matches_YYYY.csv``), with the duplicates above removed.
* ``all_players``: every player seen anywhere, scraped or only as an
  opponent, with the best-known id, country, hand, birth date and height.
"""

from __future__ import annotations

from typing import Any, Iterable

import pandas as pd

from .parse import MATCH_COLUMNS

INT_COLUMNS = [
    "rank", "best_of", "opp_rank", "opp_height", "opp_active", "minutes",
    "ace", "df", "svpt", "first_in", "first_won", "second_won", "sv_gms",
    "bp_saved", "bp_faced", "opp_ace", "opp_df", "opp_svpt", "opp_first_in",
    "opp_first_won", "opp_second_won", "opp_sv_gms", "opp_bp_saved",
    "opp_bp_faced", "round_num", "match_num", "opp_id",
]
DATE_COLUMNS = ["tourney_date", "opp_dob"]

# Serve stats in the order Sackmann's match CSVs use them.
SERVE_STATS = ["ace", "df", "svpt", "first_in", "first_won", "second_won",
               "sv_gms", "bp_saved", "bp_faced"]
SACKMANN_STAT_NAMES = {
    "ace": "ace", "df": "df", "svpt": "svpt", "first_in": "1stIn",
    "first_won": "1stWon", "second_won": "2ndWon", "sv_gms": "SvGms",
    "bp_saved": "bpSaved", "bp_faced": "bpFaced",
}
ROUND_ORDER = ["Q1", "Q2", "Q3", "Q4", "RR", "R128", "R64", "R32", "R16",
               "QF", "SF", "BR", "F"]


def _to_int(series: pd.Series) -> pd.Series:
    """Convert to nullable Int64, keeping floats if any value has a fraction.

    The site occasionally has values like "185.5" in whole-number columns;
    older pandas versions refuse to cast those to Int64.
    """
    if series.dtype == object or pd.api.types.is_string_dtype(series):
        series = series.replace("", pd.NA)
    num = pd.to_numeric(series, errors="coerce").astype("float64")
    present = num.dropna()
    if (present % 1 != 0).any():
        return num
    return num.astype("Int64")


def _to_date(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series.astype("string").str.strip().replace("", pd.NA),
                          format="%Y%m%d", errors="coerce")


def _blank_to_na(df: pd.DataFrame) -> pd.DataFrame:
    for col in df.columns:
        if df[col].dtype == object or pd.api.types.is_string_dtype(df[col]):
            df[col] = df[col].replace("", pd.NA)
    return df


def build_players(scraped: Iterable[dict[str, Any]]) -> pd.DataFrame:
    """``scraped`` items: {"slug", "ranking": {...}, "bio": {...}, "n_matches"}."""
    rows = []
    for item in scraped:
        bio = item.get("bio") or {}
        ranking = item.get("ranking") or {}
        rows.append({
            "slug": item["slug"],
            "name": bio.get("name") or ranking.get("name"),
            "last_name": bio.get("last_name"),
            "country": bio.get("country") or ranking.get("country"),
            "dob": bio.get("dob") or ranking.get("dob", "").replace("-", ""),
            "height_cm": bio.get("height_cm"),
            "hand": bio.get("hand"),
            "backhand": bio.get("backhand"),
            "ranking_list_rank": ranking.get("rank"),
            "current_rank": bio.get("current_rank"),
            "peak_rank": bio.get("peak_rank"),
            "peak_rank_first": bio.get("peak_rank_first"),
            "peak_rank_last": bio.get("peak_rank_last"),
            "elo_rating": bio.get("elo_rating"),
            "elo_rank": bio.get("elo_rank"),
            "active": bio.get("active"),
            "atp_id": bio.get("atp_id"),
            "itf_id": bio.get("itf_id"),
            "dc_id": bio.get("dc_id"),
            "wiki_id": bio.get("wiki_id"),
            "n_matches": item.get("n_matches", 0),
            # careerjs == 1 means the site keeps older matches in a separate
            # file under /jsmatches/, which robots.txt asks us not to fetch.
            "career_complete": bio.get("careerjs", 0) in (0, "0", ""),
            "scrape_error": item.get("error"),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = _blank_to_na(df)
    for col in ["height_cm", "ranking_list_rank", "current_rank", "peak_rank",
                "elo_rating", "elo_rank", "active", "n_matches"]:
        df[col] = _to_int(df[col])
    for col in ["dob", "peak_rank_first", "peak_rank_last"]:
        df[col] = _to_date(df[col].astype("string"))
    for col in ["atp_id", "itf_id", "dc_id", "wiki_id"]:
        df[col] = df[col].astype("string")
    return df.sort_values(["ranking_list_rank", "name"], na_position="last").reset_index(drop=True)


def build_player_matches(scraped: Iterable[dict[str, Any]]) -> pd.DataFrame:
    """``scraped`` items: {"slug", "bio": {...}, "matches": [...]}."""
    records = []
    for item in scraped:
        name = (item.get("bio") or {}).get("name")
        for m in item.get("matches") or []:
            rec = {k: m.get(k, "") for k in MATCH_COLUMNS}
            rec["player_slug"] = item["slug"]
            rec["player_name"] = name
            records.append(rec)
    cols = ["player_slug", "player_name"] + MATCH_COLUMNS
    df = pd.DataFrame.from_records(records, columns=cols)
    if df.empty:
        return df
    df = _blank_to_na(df)
    for col in INT_COLUMNS:
        df[col] = _to_int(df[col])
    for col in DATE_COLUMNS:
        df[col] = _to_date(df[col])
    df["result"] = df["result"].where(df["result"].isin(["W", "L"]))

    id_map = infer_player_ids(df)
    df.insert(2, "player_id", _to_int(df["player_name"].map(id_map)))
    df["opp_id"] = _to_int(df["opp_id"].fillna(df["opp_name"].map(id_map)))
    df = add_match_dates(df)
    return df.sort_values(["player_name", "tourney_date", "round_num", "match_num"],
                          na_position="last").reset_index(drop=True)


def add_match_dates(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``match_date`` and ``match_date_estimated`` after ``tourney_date``.

    The site only gives the tournament start date. Matches in the Match
    Charting Project have the real day as the first 8 characters of
    ``charting_id``. Every other match gets tournament start plus the median
    number of days to that round at that level, learned from the charted
    matches in the same data (falling back to the round alone, then 0).
    """
    exact = _to_date(df["charting_id"].astype("string").str[:8])
    offset = (exact - df["tourney_date"]).dt.days
    exact = exact.where(offset.between(-7, 28))  # ignore ids with a bad date

    level = df["tourney_level"].astype("string").fillna("")
    rnd = df["round"].astype("string").fillna("")
    known = pd.DataFrame({"level": level, "round": rnd, "offset": offset})[exact.notna()]
    by_level_round = known.groupby(["level", "round"])["offset"].median()
    by_level_round.index = [f"{lv}|{r}" for lv, r in by_level_round.index]
    by_round = known.groupby("round")["offset"].median()

    days = ((level + "|" + rnd).map(by_level_round)
            .fillna(rnd.map(by_round))
            .fillna(0)
            .astype(float).round())
    estimate = df["tourney_date"] + pd.to_timedelta(days, unit="D")

    out = df.copy()
    pos = out.columns.get_loc("tourney_date") + 1
    out.insert(pos, "match_date", exact.fillna(estimate))
    out.insert(pos + 1, "match_date_estimated", exact.isna() & out["match_date"].notna())
    return out


def infer_player_ids(player_matches: pd.DataFrame) -> dict[str, int]:
    """Map player name -> Sackmann id, using how opponents are labelled.

    A player's own page doesn't carry their Sackmann id, but every opponent
    row does, so each scraped player's id can be read off other players'
    pages.
    """
    pairs = player_matches[["opp_name", "opp_id"]].dropna()
    if pairs.empty:
        return {}
    counts = pairs.groupby(["opp_name", "opp_id"]).size().reset_index(name="n")
    best = counts.sort_values("n", ascending=False).drop_duplicates("opp_name")
    return dict(zip(best["opp_name"], best["opp_id"].astype(int)))


def build_matches(player_matches: pd.DataFrame) -> pd.DataFrame:
    """Collapse player-perspective rows into one winner/loser row per match."""
    if player_matches.empty:
        return pd.DataFrame()
    pm = player_matches[player_matches["result"].notna()].copy()

    won = pm["result"] == "W"
    side = {
        "name": ("player_name", "opp_name"),
        "id": ("player_id", "opp_id"),
        "rank": ("rank", "opp_rank"),
        "seed": ("seed", "opp_seed"),
        "entry": ("entry", "opp_entry"),
    }
    out = pd.DataFrame({
        "tourney_date": pm["tourney_date"],
        "match_date": pm["match_date"],
        "match_date_estimated": pm["match_date_estimated"],
        "tourney_name": pm["tourney_name"],
        "surface": pm["surface"],
        "tourney_level": pm["tourney_level"],
        "best_of": pm["best_of"],
        "round": pm["round"],
        "score": pm["score"],
        "minutes": pm["minutes"],
    })
    for key, (own, opp) in side.items():
        out[f"winner_{key}"] = pm[own].where(won, pm[opp])
        out[f"loser_{key}"] = pm[opp].where(won, pm[own])
    for stat in SERVE_STATS:
        label = SACKMANN_STAT_NAMES[stat]
        out[f"w_{label}"] = pm[stat].where(won, pm[f"opp_{stat}"])
        out[f"l_{label}"] = pm[f"opp_{stat}"].where(won, pm[stat])
    for col in ["match_id", "charting_id", "pointbypoint_id", "round_num", "match_num"]:
        out[col] = pm[col]
    out["source_player"] = pm["player_slug"]

    # Dedupe: the same match scraped from both players' pages.
    a = out["winner_name"].fillna("").str.lower()
    b = out["loser_name"].fillna("").str.lower()
    out["_key"] = (out["tourney_date"].astype("string").fillna("") + "|"
                   + out["tourney_name"].fillna("").str.lower() + "|"
                   + out["round"].fillna("") + "|" + a.where(a < b, b) + "|"
                   + b.where(a < b, a))
    stat_cols = [c for c in out.columns if c.startswith(("w_", "l_"))]
    out["_filled"] = out[stat_cols + ["minutes", "winner_id", "loser_id"]].notna().sum(axis=1)
    out = (out.sort_values("_filled", ascending=False)
              .drop_duplicates("_key")
              .drop(columns=["_key", "_filled"]))

    out["round"] = out["round"].astype("string")
    round_rank = out["round"].map({r: i for i, r in enumerate(ROUND_ORDER)})
    out = (out.assign(_r=round_rank)
              .sort_values(["tourney_date", "tourney_name", "_r", "match_num"], na_position="last")
              .drop(columns="_r")
              .reset_index(drop=True))
    return out


def build_all_players(players: pd.DataFrame, player_matches: pd.DataFrame) -> pd.DataFrame:
    """Every player seen, as a scraped player or as an opponent."""
    if player_matches.empty:
        return players[["name"]].assign(scraped=True) if not players.empty else pd.DataFrame()
    opp = player_matches.sort_values("tourney_date")
    seen = (opp.groupby("opp_name")
               .agg(player_id=("opp_id", lambda s: s.dropna().mode().iloc[0] if s.notna().any() else pd.NA),
                    country=("opp_country", "last"),
                    hand=("opp_hand", "last"),
                    backhand=("opp_backhand", "last"),
                    dob=("opp_dob", "last"),
                    height_cm=("opp_height", "last"),
                    first_seen=("tourney_date", "min"),
                    last_seen=("tourney_date", "max"),
                    matches_seen=("tourney_date", "size"))
               .reset_index()
               .rename(columns={"opp_name": "name"}))
    seen["slug"] = pd.NA
    seen["scraped"] = False

    if not players.empty:
        ids = player_matches.dropna(subset=["player_id"]).drop_duplicates("player_name")
        id_map = dict(zip(ids["player_name"], ids["player_id"]))
        own = players.assign(
            player_id=players["name"].map(id_map),
            scraped=True,
        )[["name", "slug", "player_id", "country", "hand", "backhand", "dob", "height_cm", "scraped"]]
        own_stats = (player_matches.groupby("player_name")
                     .agg(first_seen=("tourney_date", "min"),
                          last_seen=("tourney_date", "max"),
                          matches_seen=("tourney_date", "size"))
                     .reset_index().rename(columns={"player_name": "name"}))
        own = own.merge(own_stats, on="name", how="left")
        seen = seen[~seen["name"].isin(own["name"])]
        seen = pd.concat([own, seen], ignore_index=True)

    seen["player_id"] = _to_int(seen["player_id"])
    seen["height_cm"] = _to_int(seen["height_cm"])
    cols = ["name", "player_id", "slug", "scraped", "country", "hand", "backhand",
            "dob", "height_cm", "first_seen", "last_seen", "matches_seen"]
    return seen[cols].sort_values("name").reset_index(drop=True)
