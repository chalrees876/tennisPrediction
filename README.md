# ATP data scraper

Scrapes ATP players and every singles match the site has for them from Jeff
Sackmann's [Tennis Abstract](https://www.tennisabstract.com) and turns them
into pandas DataFrames. It only collects and formats the data. There's no
modelling or analysis here.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

Scrape the top 100 and write CSVs to `data/`:

```bash
python -m tennis_scraper --max-rank 100
```

Scrape every ranked player (around 2,300 pages, about three and a half hours
at the default 5 second delay):

```bash
python -m tennis_scraper
```

Scrape specific players by their Tennis Abstract slug (the `p=` value in a
player page URL):

```bash
python -m tennis_scraper --player JannikSinner --player CarlosAlcaraz
```

Other options: `--min-rank`, `--out DIR`, `--format parquet` (needs
`pyarrow`), `--delay SECONDS`, `--refresh` (re-download cached pages) and
`--no-cache`.

If the site rate limits you (HTTP 429), the scraper waits as long as the site
asks and raises its delay by 50% for the rest of the run, up to 30 seconds.

Raw pages are cached gzipped in `data/raw/`, so if a run stops partway, run
the same command again and it'll skip straight past the players it already
has. Use `--refresh` to pick up new matches.

From Python:

```python
from tennis_scraper import scrape, load, TennisAbstractClient

data = scrape(TennisAbstractClient(delay=3), max_rank=50)
data.matches.head()

# or read back a previous run
data = load("data")
```

## Output

| Frame | One row per | Notes |
|---|---|---|
| `players` | scraped player | Bio from their page: country, birth date, height, hand, backhand, current and peak rank, Elo, ATP/ITF/Davis Cup ids, match count. |
| `player_matches` | match, from one scraped player's side | All 48 columns of the page's match table. Stats prefixed `opp_` are the opponent's. A match between two scraped players appears twice. Matches not played yet have a blank `result`. |
| `matches` | match | Winner/loser layout with Sackmann's column names (`w_ace`, `l_1stWon`, `w_bpFaced`, ...). Duplicates from both players' pages are merged, keeping the copy with the most stats. Unplayed matches are left out. |
| `player_elo` | rated player | Latest Elo after every match in the data: overall, hard, clay, grass and carpet, each with its match count, plus last match date. Look players up here when predicting a match that hasn't been played. |
| `all_players` | player seen anywhere | Scraped players plus every opponent they've faced, with id, country, hand, birth date, height and first/last match dates. |

`tourney_date` is the tournament's start date. The site doesn't record the day
each match was played, so `match_date` is filled in two ways:

* exact, for matches in the Match Charting Project, whose `charting_id` starts
  with the real date (`20260712-M-Wimbledon-F-...`)
* estimated for everything else: tournament start plus the typical number of
  days to reach that round at that level, learned from the charted matches

`match_date_estimated` is `True` for the estimated ones. Charted matches are
mostly tour level, so Challenger and ITF dates are nearly all estimates.

`matches` also has each player's Elo rating going into the match:
`winner_elo` / `loser_elo` (overall), `winner_surface_elo` /
`loser_surface_elo` (that surface only) and `winner_elo_matches` /
`loser_elo_matches` (rated matches played before this one) and
`winner_surface_elo_matches` / `loser_surface_elo_matches` (the same, on that
surface). Everyone starts at
1500, K = 250 / (matches_played + 5) ** 0.4, and walkovers don't count. The
ratings never include the match's own result, so they're safe to use as
features. They're only as good as the match history behind them: an opponent
who was never scraped is rated only on their matches against scraped players,
so scrape as many players as you can.

`player_id` / `winner_id` / `loser_id` are Sackmann player ids, the same
ones used in his `tennis_atp` CSVs, so the frames join cleanly with that data.

`tourney_level` codes: `G` Grand Slam, `M` Masters 1000, `A` other tour
level, `F` Tour Finals, `O` Olympics, `D` Davis Cup, `C` Challenger, `S`
ITF/Futures, `15` / `25` ITF M15 / M25.
Filter on it if you only want tour-level matches.

## How it works

* The player list comes from `/reports/atpRankings.html`.
* Each player's page (`/cgi-bin/player-classic.cgi?p=<slug>`) embeds their
  whole career as a JavaScript array (`matchmx`). The parser reads it directly,
  so no browser is needed.
* The client checks `robots.txt` before every request and waits between
  requests. The site disallows `/jsmatches/` and `/jsplayers/`, so those are
  never fetched. For the few players whose older matches live only in
  `/jsmatches/`, `players.career_complete` is `False`.

## Tests

```bash
python -m pytest
```

The tests run offline against trimmed copies of real pages in
`tests/fixtures/`.
