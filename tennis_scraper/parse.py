"""Parsers for tennisabstract.com pages.

Two page types are used:

* ``/reports/atpRankings.html``: the current ATP ranking list, one table row
  per ranked player with a link to their player page.
* ``/cgi-bin/player-classic.cgi?p=<Slug>``: a player's page. The bio is set in
  a block of ``var name = value;`` lines and every singles match the site has
  for the player is embedded as a JavaScript array called ``matchmx``.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any

# Column order of each ``matchmx`` row, taken from the ``matchhead`` array in
# the page's own JavaScript, renamed to readable snake_case. Everything is
# from the page owner's point of view; ``opp_*`` is the opponent. Serve stat
# names follow Jeff Sackmann's tennis_atp CSVs (svpt, 1stIn, 1stWon, ...).
MATCH_COLUMNS: list[str] = [
    "tourney_date",      # date: tournament start date, YYYYMMDD
    "tourney_name",      # tourn
    "surface",           # surf
    "tourney_level",     # level: G, M, A, C, S, F, D, ...
    "result",            # wl: W or L (blank if not played yet)
    "rank",              # rank: player's ATP rank at the time
    "seed",              # seed
    "entry",             # entry: Q, WC, LL, PR, ...
    "round",             # round
    "score",             # score
    "best_of",           # max
    "opp_name",          # opp
    "opp_rank",          # orank
    "opp_seed",          # oseed
    "opp_entry",         # oentry
    "opp_hand",          # ohand
    "opp_dob",           # obday
    "opp_height",        # oht
    "opp_country",       # ocountry
    "opp_active",        # oactive
    "minutes",           # time
    "ace",               # aces
    "df",                # dfs
    "svpt",              # pts: serve points played
    "first_in",          # firsts
    "first_won",         # fwon
    "second_won",        # swon
    "sv_gms",            # games: service games
    "bp_saved",          # saved
    "bp_faced",          # chances
    "opp_ace",           # oaces
    "opp_df",            # odfs
    "opp_svpt",          # opts
    "opp_first_in",      # ofirsts
    "opp_first_won",     # ofwon
    "opp_second_won",    # oswon
    "opp_sv_gms",        # ogames
    "opp_bp_saved",      # osaved
    "opp_bp_faced",      # ochances
    "opp_backhand",      # obackhand
    "charting_id",       # chartlink: Match Charting Project id
    "pointbypoint_id",   # pslink
    "whserver",          # whserver
    "match_id",          # matchid
    "wh",                # wh
    "round_num",         # roundnum
    "match_num",         # matchnum
    "opp_id",            # Sackmann player id of the opponent
]

# Bio variables read from the top of a player page.
BIO_VARS: dict[str, str] = {
    "fullname": "name",
    "lastname": "last_name",
    "currentrank": "current_rank",
    "peakrank": "peak_rank",
    "peakfirst": "peak_rank_first",
    "peaklast": "peak_rank_last",
    "dob": "dob",
    "ht": "height_cm",
    "hand": "hand",
    "backhand": "backhand",
    "country": "country",
    "active": "active",
    "careerjs": "careerjs",
    "atp_id": "atp_id",
    "itf_id": "itf_id",
    "dc_id": "dc_id",
    "wiki_id": "wiki_id",
    "elo_rating": "elo_rating",
    "elo_rank": "elo_rank",
}

_VAR_RE = re.compile(r"^\s*var\s+(\w+)\s*=\s*(.*?);?\s*$", re.M)
_SLUG_RE = re.compile(r"[?&]p=([^&\"']+)")
_ROW_RE = re.compile(r"<tr>(.*?)</tr>", re.S | re.I)
_CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")


class ParseError(ValueError):
    pass


def _clean(cell: str) -> str:
    return html_lib.unescape(_TAG_RE.sub("", cell)).replace("\xa0", " ").strip()


def _js_value(raw: str) -> Any:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return raw[1:-1]
    try:
        return int(raw)
    except ValueError:
        try:
            return float(raw)
        except ValueError:
            return raw


def parse_rankings(page: str) -> list[dict[str, Any]]:
    """Parse the ATP rankings report into a list of player dicts."""
    players = []
    for row in _ROW_RE.findall(page):
        cells = _CELL_RE.findall(row)
        if len(cells) < 4:
            continue
        slug = _SLUG_RE.search(cells[1])
        rank = _clean(cells[0])
        if not slug or not rank.isdigit():
            continue
        players.append({
            "rank": int(rank),
            "name": _clean(cells[1]),
            "slug": html_lib.unescape(slug.group(1)),
            "country": _clean(cells[2]),
            "dob": _clean(cells[3]),
        })
    if not players:
        raise ParseError("no ranking rows found")
    return players


def parse_rankings_date(page: str) -> str | None:
    """Return the 'as of' date printed on the rankings report, if present."""
    m = re.search(r"(\d{4}-\d{2}-\d{2})", page.split("reportable")[0])
    return m.group(1) if m else None


def _extract_js_array(page: str, var_name: str) -> list[list[Any]]:
    marker = re.search(rf"var\s+{var_name}\s*=\s*", page)
    if not marker:
        raise ParseError(f"{var_name} not found")
    start = marker.end()
    decoder = json.JSONDecoder()
    try:
        value, _ = decoder.raw_decode(page, start)
        return value
    except json.JSONDecodeError:
        # Fall back to bracket matching, tolerating trailing commas.
        depth, in_str, esc = 0, False, False
        for i in range(start, len(page)):
            ch = page[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    text = re.sub(r",\s*([\]}])", r"\1", page[start:i + 1])
                    return json.loads(text)
        raise ParseError(f"could not decode {var_name}")


def parse_player_page(page: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Parse a player-classic page into (bio, matches).

    ``matches`` is a list of dicts keyed by :data:`MATCH_COLUMNS`. Rows with
    more columns than known are kept in an ``extra`` list; shorter rows are
    padded with empty strings, the same way the site's own JavaScript does.
    """
    head_end = page.find("var matchmx")
    if head_end == -1:
        raise ParseError("matchmx not found (not a player page?)")
    bio: dict[str, Any] = {}
    for name, raw in _VAR_RE.findall(page[:head_end]):
        if name in BIO_VARS and BIO_VARS[name] not in bio:
            bio[BIO_VARS[name]] = _js_value(raw)
    if "name" not in bio:
        raise ParseError("player name not found")

    rows = _extract_js_array(page, "matchmx")
    n = len(MATCH_COLUMNS)
    matches = []
    for row in rows:
        values = [str(v) if v is not None else "" for v in row]
        record = dict(zip(MATCH_COLUMNS, values + [""] * (n - len(values))))
        if len(values) > n:
            record["extra"] = values[n:]
        matches.append(record)
    return bio, matches
