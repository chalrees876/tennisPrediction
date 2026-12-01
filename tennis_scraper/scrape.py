"""Scrape players and their matches and return the DataFrames."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Iterable

import pandas as pd
import requests

from .elo import compute_elo
from .client import DisallowedByRobots, TennisAbstractClient
from .frames import build_all_players, build_matches, build_player_matches, build_players
from .parse import ParseError, parse_player_page, parse_rankings

log = logging.getLogger(__name__)


@dataclass
class TennisData:
    players: pd.DataFrame
    player_matches: pd.DataFrame
    matches: pd.DataFrame
    all_players: pd.DataFrame
    player_elo: pd.DataFrame = field(default_factory=pd.DataFrame)

    def frames(self) -> dict[str, pd.DataFrame]:
        return {
            "players": self.players,
            "player_matches": self.player_matches,
            "matches": self.matches,
            "all_players": self.all_players,
            "player_elo": self.player_elo,
        }


def fetch_rankings(client: TennisAbstractClient, refresh: bool = True) -> list[dict]:
    return parse_rankings(client.get(client.rankings_url(), refresh=refresh))


def scrape(
    client: TennisAbstractClient | None = None,
    min_rank: int = 1,
    max_rank: int | None = None,
    slugs: Iterable[str] | None = None,
    refresh: bool = False,
) -> TennisData:
    """Scrape ranked ATP players (or the given slugs) and build the frames.

    ``refresh=False`` reuses cached player pages from earlier runs; the
    rankings list is always fetched fresh unless only ``slugs`` are given.
    """
    client = client or TennisAbstractClient()

    if slugs:
        targets = [{"slug": s} for s in slugs]
    else:
        ranking = fetch_rankings(client)
        targets = [{"slug": r["slug"], "ranking": r} for r in ranking
                   if r["rank"] >= min_rank and (max_rank is None or r["rank"] <= max_rank)]
    log.info("Scraping %d players", len(targets))

    scraped = []
    for i, target in enumerate(targets, 1):
        slug = target["slug"]
        url = client.player_url(slug)
        cached = client.is_cached(url) and not refresh
        try:
            bio, matches = parse_player_page(client.get(url, refresh=refresh))
            scraped.append({**target, "bio": bio, "matches": matches, "n_matches": len(matches)})
            log.info("[%d/%d] %s: %d matches%s", i, len(targets), bio.get("name", slug),
                     len(matches), " (cached)" if cached else "")
            if str(bio.get("careerjs", "0")) == "1":
                log.warning("%s: site keeps older matches in a separate file that "
                            "robots.txt disallows; career is incomplete", slug)
        except (ParseError, DisallowedByRobots, requests.RequestException, RuntimeError) as exc:
            log.error("[%d/%d] %s: %s", i, len(targets), slug, exc)
            scraped.append({**target, "bio": {}, "matches": [], "error": str(exc)})

    players = build_players(scraped)
    player_matches = build_player_matches(scraped)
    matches, player_elo = compute_elo(build_matches(player_matches))
    all_players = build_all_players(players, player_matches)
    return TennisData(players, player_matches, matches, all_players, player_elo)
