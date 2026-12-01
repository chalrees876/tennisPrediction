from pathlib import Path

import pandas as pd
import pytest

from tennis_scraper import TennisAbstractClient, load, parse_player_page, parse_rankings, save, scrape
from tennis_scraper.client import DisallowedByRobots
from tennis_scraper.frames import build_matches, build_player_matches, build_players
from tennis_scraper.parse import MATCH_COLUMNS, ParseError

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def test_parse_rankings():
    players = parse_rankings(fixture("rankings.html"))
    assert [p["rank"] for p in players] == [1, 2, 3]
    assert players[1] == {"rank": 2, "name": "Jannik Sinner", "slug": "JannikSinner",
                          "country": "ITA", "dob": "2001-08-16"}


def test_parse_player_page_bio_takes_first_definition():
    bio, matches = parse_player_page(fixture("player_sinner.html"))
    assert bio["name"] == "Jannik Sinner"
    assert bio["country"] == "ITA"  # not the later `var country = ''` in a function
    assert bio["height_cm"] == 191
    assert bio["atp_id"] == "S0AG"
    assert len(matches) == 3


def test_parse_player_page_columns():
    _, matches = parse_player_page(fixture("player_sinner.html"))
    final = matches[0]
    assert set(MATCH_COLUMNS) <= set(final)
    assert final["tourney_name"] == "Wimbledon"
    assert final["round"] == "F"
    assert final["result"] == "W"
    assert final["opp_name"] == "Alexander Zverev"
    assert final["opp_id"] == "100644"
    assert final["match_id"] == "2026-540-603"


def test_parse_player_page_rejects_other_pages():
    with pytest.raises(ParseError):
        parse_player_page("<html>nothing here</html>")


def test_short_rows_are_padded():
    page = ("var fullname = 'A B';\nvar matchmx = [[\"20200101\", \"X\", \"Hard\", \"A\", \"W\"]];")
    _, matches = parse_player_page(page)
    assert matches[0]["opp_id"] == ""


def _row(**kw):
    row = {c: "" for c in MATCH_COLUMNS}
    row.update(tourney_date="20250101", tourney_name="Test Open", surface="Hard",
               tourney_level="A", best_of="3", score="6-4 6-4")
    row.update({k: str(v) for k, v in kw.items()})
    return row


def _two_player_scrape():
    # The same final scraped from both players' pages, plus one other match.
    return [
        {"slug": "AnnA", "bio": {"name": "Ann A", "careerjs": 0},
         "matches": [_row(round="F", result="W", opp_name="Bob B", opp_id=2, ace=5, opp_ace=3),
                     _row(round="SF", result="W", opp_name="Cy C", opp_id=3)]},
        {"slug": "BobB", "bio": {"name": "Bob B", "careerjs": 0},
         "matches": [_row(round="F", result="L", opp_name="Ann A", opp_id=1, ace=3, opp_ace=5)]},
    ]


def test_build_frames_dedupes_and_fills_ids():
    scraped = _two_player_scrape()
    pm = build_player_matches(scraped)
    assert len(pm) == 3
    assert pm.loc[pm.player_name == "Ann A", "player_id"].iloc[0] == 1
    assert pm.loc[pm.player_name == "Bob B", "player_id"].iloc[0] == 2

    matches = build_matches(pm)
    assert len(matches) == 2
    final = matches[matches["round"] == "F"].iloc[0]
    assert (final.winner_name, final.loser_name) == ("Ann A", "Bob B")
    assert (final.winner_id, final.loser_id) == (1, 2)
    assert (final.w_ace, final.l_ace) == (5, 3)
    # Rounds sort in playing order.
    assert list(matches["round"]) == ["SF", "F"]


def test_unplayed_matches_kept_per_player_but_not_in_matches():
    scraped = [{"slug": "AnnA", "bio": {"name": "Ann A"},
                "matches": [_row(round="R32", result="", opp_name="Bob B")]}]
    pm = build_player_matches(scraped)
    assert len(pm) == 1 and pd.isna(pm.result.iloc[0])
    assert build_matches(pm).empty


def test_players_flags_incomplete_career():
    df = build_players([{"slug": "X", "bio": {"name": "X", "careerjs": 1}}])
    assert not df.career_complete.iloc[0]


class FakeClient(TennisAbstractClient):
    def __init__(self, pages):
        super().__init__(cache_dir=None, delay=0)
        self.pages = pages

    def get(self, url, refresh=False):
        return self.pages[url]


def test_scrape_end_to_end_and_round_trip(tmp_path):
    client = FakeClient({
        TennisAbstractClient.rankings_url(): fixture("rankings.html"),
        TennisAbstractClient.player_url("JannikSinner"): fixture("player_sinner.html"),
    })
    data = scrape(client, min_rank=2, max_rank=2)
    assert list(data.players.slug) == ["JannikSinner"]
    assert data.players.ranking_list_rank.iloc[0] == 2
    assert len(data.player_matches) == 3
    assert len(data.matches) == 3
    assert data.all_players.scraped.sum() == 1

    save(data, tmp_path)
    back = load(tmp_path)
    assert len(back.matches) == 3
    assert back.matches.tourney_date.dtype.kind == "M"
    assert back.players.atp_id.iloc[0] == "S0AG"


def test_client_respects_robots(monkeypatch):
    client = TennisAbstractClient(cache_dir=None, delay=0)
    import urllib.robotparser
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(["User-agent: *", "Disallow: /jsmatches/"])
    client._robots = rp
    with pytest.raises(DisallowedByRobots):
        client.get("https://www.tennisabstract.com/jsmatches/JannikSinnerCareer.js")
    assert client.allowed(TennisAbstractClient.player_url("JannikSinner"))


def test_fractional_values_in_int_columns_do_not_crash():
    scraped = [{"slug": "AnnA", "bio": {"name": "Ann A", "height_cm": "185.5"},
                "matches": [_row(round="F", result="W", opp_name="Bob B", opp_height="185.5",
                                 minutes="90"),
                            _row(round="SF", result="W", opp_name="Cy C", opp_height="",
                                 minutes="")]}]
    pm = build_player_matches(scraped)
    assert pm.opp_height.dtype == "float64"  # kept as float because of the .5
    assert pm.minutes.dtype == "Int64"
    build_players(scraped)
    build_matches(pm)


class _Resp:
    def __init__(self, status, text="ok", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}
        self.encoding = "utf-8"

    def raise_for_status(self):
        pass


def test_client_backs_off_on_429(monkeypatch):
    import urllib.robotparser
    from tennis_scraper import client as client_mod

    sleeps = []
    monkeypatch.setattr(client_mod.time, "sleep", lambda s: sleeps.append(s))
    c = TennisAbstractClient(cache_dir=None, delay=2)
    rp = urllib.robotparser.RobotFileParser()
    rp.parse([])
    c._robots = rp
    responses = iter([_Resp(429, headers={"Retry-After": "20"}), _Resp(200, "page")])
    monkeypatch.setattr(c.session, "get", lambda url, timeout: next(responses))

    assert c.get(TennisAbstractClient.player_url("X")) == "page"
    assert c.delay == 3  # slowed down for the rest of the run
    assert 20 in sleeps  # honoured Retry-After


def test_match_dates_exact_from_charting_id_and_estimated_otherwise():
    scraped = [{"slug": "AnnA", "bio": {"name": "Ann A"}, "matches": [
        _row(tourney_date="20250630", tourney_level="G", round="F", result="W", opp_name="Bob B",
             charting_id="20250713-M-Wimbledon-F-Ann_A-Bob_B"),
        _row(tourney_date="20240701", tourney_level="G", round="F", result="W", opp_name="Cy C"),
        _row(tourney_date="20240101", tourney_level="A", round="R32", result="W", opp_name="Di D"),
        _row(tourney_date="20240101", tourney_level="A", round="SF", result="W", opp_name="Ed E",
             charting_id="garbage"),
    ]}]
    pm = build_player_matches(scraped).set_index("opp_name")
    assert pm.loc["Bob B", "match_date"] == pd.Timestamp("2025-07-13")
    assert not pm.loc["Bob B", "match_date_estimated"]
    # Learned from the charted Grand Slam final: 13 days after the start.
    assert pm.loc["Cy C", "match_date"] == pd.Timestamp("2024-07-14")
    assert pm.loc["Cy C", "match_date_estimated"]
    # Nothing learned for these rounds, so they fall back to the start date.
    assert pm.loc["Di D", "match_date"] == pd.Timestamp("2024-01-01")
    assert pm.loc["Ed E", "match_date_estimated"]

    matches = build_matches(build_player_matches(scraped))
    assert {"match_date", "match_date_estimated"} <= set(matches.columns)


def test_elo_is_pre_match_and_tracks_surfaces():
    from tennis_scraper.elo import add_elo, expected_score, k_factor

    scraped = [{"slug": "AnnA", "bio": {"name": "Ann A"}, "matches": [
        _row(tourney_date="20240101", round="R32", surface="Hard", result="W",
             opp_name="Bob B", opp_id=2),
        _row(tourney_date="20240101", round="R16", surface="Hard", result="W",
             opp_name="Bob B", opp_id=2),
        _row(tourney_date="20240201", round="R32", surface="Clay", result="L",
             opp_name="Bob B", opp_id=2),
        _row(tourney_date="20240301", round="R32", surface="Clay", result="W",
             opp_name="Cy C", opp_id=3, score="W/O"),
        _row(tourney_date="20240401", round="R32", surface="Clay", result="W",
             opp_name="Cy C", opp_id=3),
    ]}]
    m = add_elo(build_matches(build_player_matches(scraped)))

    first, second, clay, walkover, after_wo = (m.iloc[i] for i in range(5))
    # Everyone starts at 1500 and the first match's own result isn't included.
    assert first.winner_elo == first.loser_elo == 1500
    assert first.winner_elo_matches == 0

    gain = k_factor(0) * (1 - expected_score(1500, 1500))
    assert second.winner_elo == pytest.approx(1500 + gain)
    assert second.loser_elo == pytest.approx(1500 - gain)
    assert second.winner_surface_elo == pytest.approx(1500 + gain)

    # First clay match: surface Elo starts fresh, overall Elo carries over.
    assert clay.winner_name == "Bob B"
    assert clay.winner_surface_elo == clay.loser_surface_elo == 1500
    assert clay.loser_elo > 1500 + gain  # Ann won both hard court matches

    # Walkovers don't move ratings.
    assert after_wo.winner_elo == walkover.winner_elo
    assert after_wo.winner_elo_matches == walkover.winner_elo_matches


def test_player_elo_table_matches_next_pre_match_rating():
    from tennis_scraper.elo import compute_elo

    def scraped(extra=()):
        rows = [
            _row(tourney_date="20240101", round="R32", surface="Hard", result="W",
                 opp_name="Bob B", opp_id=2),
            _row(tourney_date="20240201", round="R32", surface="Clay", result="L",
                 opp_name="Bob B", opp_id=2),
            _row(tourney_date="20240301", round="R32", surface="Hard", result="W",
                 opp_name="Cy C", opp_id=3),
        ]
        return [{"slug": "AnnA", "bio": {"name": "Ann A"}, "matches": rows + list(extra)}]

    matches, table = compute_elo(build_matches(build_player_matches(scraped())))
    assert list(matches.winner_surface_elo_matches) == [0, 0, 1]
    ann = table.set_index("name").loc["Ann A"]
    assert (ann.elo_matches, ann.hard_matches, ann.clay_matches, ann.grass_matches) == (3, 2, 1, 0)
    assert ann.grass_elo == 1500

    # The table must equal what the next match would see going in.
    nxt = _row(tourney_date="20240401", round="R32", surface="Clay", result="W",
               opp_name="Bob B", opp_id=2)
    m2, _ = compute_elo(build_matches(build_player_matches(scraped([nxt]))))
    last = m2.iloc[-1]
    assert last.winner_elo == pytest.approx(ann.elo)
    assert last.winner_surface_elo == pytest.approx(ann.clay_elo)
    assert last.winner_surface_elo_matches == ann.clay_matches
