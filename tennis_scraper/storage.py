"""Save and load the scraped DataFrames."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .scrape import TennisData

DATE_COLS = {
    "players": ["dob", "peak_rank_first", "peak_rank_last"],
    "player_matches": ["tourney_date", "match_date", "opp_dob"],
    "matches": ["tourney_date", "match_date"],
    "all_players": ["dob", "first_seen", "last_seen"],
    "player_elo": ["last_match_date"],
}

# Ids that look numeric but must stay text (leading zeros, letters, no NaN floats).
TEXT_COLS = {c: "string" for c in ["atp_id", "itf_id", "dc_id", "wiki_id", "match_id",
                                    "charting_id", "pointbypoint_id", "slug"]}


def save(data: TennisData, out_dir: str | Path, fmt: str = "csv") -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, df in data.frames().items():
        path = out / f"{name}.{fmt}"
        if fmt == "parquet":
            df.to_parquet(path, index=False)
        else:
            df.to_csv(path, index=False)
        paths[name] = path
    return paths


def load(out_dir: str | Path = "data", fmt: str = "csv") -> TennisData:
    """Read frames written by :func:`save` back in, with dates parsed."""
    out = Path(out_dir)
    frames = {}
    for name, dates in DATE_COLS.items():
        path = out / f"{name}.{fmt}"
        if not path.exists() and name == "player_elo":
            frames[name] = pd.DataFrame()  # output from before this table existed
            continue
        if fmt == "parquet":
            df = pd.read_parquet(path)
        else:
            df = pd.read_csv(path, low_memory=False, dtype=TEXT_COLS)
            for col in dates:
                if col in df:
                    df[col] = pd.to_datetime(df[col], errors="coerce")
        frames[name] = df
    return TennisData(**frames)
