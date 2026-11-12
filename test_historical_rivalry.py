"""Tests du bilan de confrontations (total toutes compétitions + détail ligue)."""

import unittest

from historical_match_api import _rivalry
from prediction_layout import _historical_graphs

RIVALRY_ROW = {
    "opponent": "France", "opponent_slug": "france", "played": 335,
    "wins": 27, "draws": 279, "losses": 29,
    "goals_for": 83, "goals_against": 98,
}


def profile(rows):
    return {"head_to_head": rows}


def duel(result, home_goals, away_goals):
    return {"result": result, "home_goals": home_goals, "away_goals": away_goals,
            "date": "2026-11-10T20:00:00"}


def context(**overrides):
    value = {
        "data_available": True,
        "league": "FC 26. Championnat du monde",
        "latest_match_at": "2026-11-12T05:35:00+00:00",
        "snapshot_count": 0,
        "teams": {
            "home": {"name": "Italie", "stats": {"played": 76, "win_pct": 30},
                     "matches": [duel("V", 2, 1)]},
            "away": {"name": "France", "stats": {"played": 75, "win_pct": 35},
                     "matches": [duel("D", 1, 2)]},
        },
        "head_to_head": [duel("V", 2, 1), duel("N", 1, 1), duel("N", 0, 0), duel("D", 0, 2)],
    }
    value.update(overrides)
    return value


def duels_block(html):
    start = html.find("<article class='pl-history-duels'")
    end = html.find("</article>", start)
    return html[start:end + 10]


class RivalryCase(unittest.TestCase):
    def test_home_profile_keeps_the_a_b_orientation(self):
        row = _rivalry(profile([RIVALRY_ROW]), "france", "France", True)
        self.assertEqual(row, {"played": 335, "home_wins": 27, "draws": 279,
                               "away_wins": 29, "home_goals": 83, "away_goals": 98})

    def test_away_profile_flips_wins_and_goals(self):
        france_row = dict(RIVALRY_ROW, opponent="Italie", opponent_slug="italie",
                          wins=29, losses=27, goals_for=98, goals_against=83)
        row = _rivalry(profile([france_row]), "italie", "Italie", False)
        self.assertEqual(row["home_wins"], 27)
        self.assertEqual(row["away_wins"], 29)
        self.assertEqual((row["home_goals"], row["away_goals"]), (83, 98))

    def test_unknown_opponent_zero_played_or_missing_profile_is_none(self):
        self.assertIsNone(_rivalry(profile([RIVALRY_ROW]), "espagne", "Espagne", True))
        self.assertIsNone(_rivalry({}, "france", "France", True))
        self.assertIsNone(_rivalry(profile([dict(RIVALRY_ROW, played=0)]),
                                   "france", "France", True))


class DuelBlockCase(unittest.TestCase):
    def test_overall_total_comes_before_the_league_detail(self):
        html = duels_block(_historical_graphs(
            context(rivalry={"played": 335, "home_wins": 27, "draws": 279, "away_wins": 29}),
            "Italie", "France"))
        self.assertIn("<b>335</b> matchs entre Italie et France, toutes compétitions.", html)
        self.assertIn("<b>Nuls 279</b>", html)
        self.assertIn("Dans cette compétition : <b>4</b> matchs", html)

    def test_equal_totals_are_not_repeated(self):
        html = duels_block(_historical_graphs(
            context(rivalry={"played": 4, "home_wins": 1, "draws": 2, "away_wins": 1}),
            "Italie", "France"))
        self.assertIn("<b>4</b> matchs entre Italie et France, toutes compétitions.", html)
        self.assertNotIn("Dans cette compétition", html)

    def test_without_rivalry_the_league_count_stays_the_headline(self):
        html = duels_block(_historical_graphs(context(), "Italie", "France"))
        self.assertIn("<b>4</b> matchs entre Italie et France dans cette compétition.", html)
        self.assertNotIn("toutes compétitions", html)

    def test_overall_history_without_league_duels_is_still_shown(self):
        html = duels_block(_historical_graphs(
            context(head_to_head=[],
                    rivalry={"played": 335, "home_wins": 27, "draws": 279, "away_wins": 29}),
            "Italie", "France"))
        self.assertIn("<b>335</b> matchs entre Italie et France, toutes compétitions.", html)
        self.assertIn("Aucun match de cette compétition", html)


def form_row(result, scored, conceded, is_home):
    return {"result": result, "scored": float(scored), "conceded": float(conceded),
            "is_home": is_home, "date": "2026-11-10T20:00:00"}


class TeamFormCase(unittest.TestCase):
    def test_team_card_carries_scoring_trends_and_home_away_splits(self):
        home_matches = [
            form_row("V", 2, 1, True), form_row("N", 1, 1, True),
            form_row("V", 3, 0, True), form_row("D", 1, 2, True),
            form_row("N", 2, 2, True), form_row("V", 1, 0, True),
            form_row("N", 0, 0, False), form_row("D", 2, 3, False),
            form_row("V", 1, 0, False), form_row("D", 0, 1, False),
        ]
        html = _historical_graphs(context(teams={
            "home": {"name": "Italie", "stats": {"played": 76, "win_pct": 30},
                     "matches": home_matches},
            "away": {"name": "France", "stats": {"played": 75, "win_pct": 35},
                     "matches": [form_row("D", 1, 2, False)]},
        }), "Italie", "France")
        self.assertIn("Forme récente et contexte · historique FC", html)
        self.assertIn("Plus de 2,5 buts : <b>50 %</b>", html)
        self.assertIn("Les deux marquent : <b>50 %</b>", html)
        self.assertIn("Clean sheets : <b>40 %</b>", html)
        self.assertIn("Domicile · <b>6</b> matchs, <b>10</b> marqués–<b>6</b> encaissés", html)
        self.assertIn("Extérieur · <b>4</b> matchs, <b>3</b> marqués–<b>4</b> encaissés", html)
        self.assertNotIn("pl-patterno", html)

    def test_without_matches_the_trend_line_is_omitted(self):
        html = _historical_graphs(context(teams={
            "home": {"name": "Italie", "stats": {"played": 76, "win_pct": 30}, "matches": []},
            "away": {"name": "France", "stats": {"played": 75, "win_pct": 35}, "matches": []},
        }), "Italie", "France")
        self.assertNotIn("Plus de 2,5 buts", html)


if __name__ == "__main__":
    unittest.main()
