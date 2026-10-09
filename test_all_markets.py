"""
Test du Moteur Hybride sur TOUS les Marchés
Teste la sélection sur différentes catégories de marchés
"""

import requests
import json
from hybrid_prediction_engine import HybridPredictionEngine

def test_market_selection(match_name, league, home, away, home_slug, away_slug, odds):
    """Teste la sélection de marché pour un match donné"""
    print(f"\n{'='*60}")
    print(f"TEST: {match_name}")
    print(f"{'='*60}")

    engine = HybridPredictionEngine()

    # Test en mode HYBRID (MASTER + LOCAL)
    prediction = engine.predict(
        league=league,
        home=home,
        away=away,
        home_slug=home_slug,
        away_slug=away_slug,
        odds_1x2=odds,
        use_local=True  # HYBRID complet
    )

    print(f"Source: {prediction.source.value}")
    print(f"Temps: {prediction.execution_time_ms}ms")
    print(f"Providers MASTER: {prediction.providers_online.get('master', {}).get('online', 0)}/5")
    print(f"Providers LOCAL: {prediction.providers_online.get('local', {}).get('online', 0)}/7")

    if prediction.selected_market:
        print(f"\n--- MARCHÉ SÉLECTIONNÉ ---")
        print(f"Family: {prediction.selected_market.family}")
        print(f"Line: {prediction.selected_market.line}")
        print(f"Selection: {prediction.selected_market.selection}")
        print(f"Probability: {prediction.selected_market.probability*100:.1f}%")
        print(f"Fair Odds: {prediction.selected_market.fair_odds}")
        print(f"Source: {prediction.selected_market.source.value}")
        print(f"Value Bet: {'OUI' if prediction.selected_market.is_value_bet else 'NON'}")
        if prediction.selected_market.expected_value:
            print(f"Expected Value: {prediction.selected_market.expected_value}%")
        print(f"Providers: {prediction.selected_market.providers}")
    else:
        print("\nAucun marché sélectionné")

    # Stats ligue si disponibles
    if prediction.league_stats:
        print(f"\n--- STATS LIGUE ---")
        print(f"Matchs: {prediction.league_stats.get('matches')}")
        print(f"Home Win: {prediction.league_stats.get('homeWin', 0)*100:.1f}%")
        print(f"Draw: {prediction.league_stats.get('draw', 0)*100:.1f}%")
        print(f"Away Win: {prediction.league_stats.get('awayWin', 0)*100:.1f}%")

    return prediction

def main():
    print("="*60)
    print("TEST DU MOTEUR HYBRIDE SUR TOUS LES MARCHÉS")
    print("="*60)

    # Tests sur différents matchs avec différentes ligues
    # Utilisation de slugs corrects pour Patterno (testés avec succès)
    tests = [
        {
            "name": "1X2 - Penalty",
            "league": "FC26. Penalty",
            "home": "Bayern Munich",
            "away": "Real Madrid",
            "home_slug": "bayern-munich",
            "away_slug": "real-madrid",
            "odds": {"1": 2.25, "X": 7.50, "2": 2.15}
        },
        {
            "name": "Champions League - Equilibré",
            "league": "FC 26. Champions League",
            "home": "Bayern Munich",
            "away": "Liverpool",
            "home_slug": "bayern-munich",
            "away_slug": "liverpool",
            "odds": {"1": 2.10, "X": 3.40, "2": 3.20}
        },
        {
            "name": "BTTS - High Scoring",
            "league": "FC25. Penalty",
            "home": "Arsenal",
            "away": "Barcelone",
            "home_slug": "arsenal",
            "away_slug": "barcelona",
            "odds": {"1": 2.10, "X": 3.40, "2": 3.20}
        },
        {
            "name": "Handicap - FAVORITE",
            "league": "FIFA23. Penalty",
            "home": "PSG",
            "away": "Manchester City",
            "home_slug": "psg",
            "away_slug": "manchester-city",
            "odds": {"1": 2.50, "X": 3.20, "2": 2.70}
        }
    ]

    results = []
    for test in tests:
        try:
            prediction = test_market_selection(
                test["name"],
                test["league"],
                test["home"],
                test["away"],
                test["home_slug"],
                test["away_slug"],
                test["odds"]
            )
            results.append({
                "test": test["name"],
                "selected": prediction.selected_market.family if prediction.selected_market else None,
                "selection": prediction.selected_market.selection if prediction.selected_market else None,
                "probability": prediction.selected_market.probability if prediction.selected_market else None,
                "source": prediction.selected_market.source.value if prediction.selected_market else None,
                "time_ms": prediction.execution_time_ms
            })
        except Exception as e:
            print(f"ERREUR: {e}")
            results.append({
                "test": test["name"],
                "error": str(e)
            })

    # Résumé final
    print(f"\n{'='*60}")
    print("RÉSUMÉ DES TESTS")
    print(f"{'='*60}")

    print(f"\n{'Test':<30} {'Market':<15} {'Selection':<10} {'Prob':<8} {'Source':<15} {'Temps':<8}")
    print("-"*90)

    for r in results:
        if "error" in r:
            print(f"{r['test']:<30} {'ERROR':<15} {'-':<10} {'-':<8} {'-':<15} {'-':<8}")
        else:
            prob_str = f"{r['probability']*100:.1f}%" if r['probability'] else "-"
            print(f"{r['test']:<30} {r['selected']:<15} {r['selection']:<10} {prob_str:<8} {r['source']:<15} {r['time_ms']:.0f}ms")

    # Statistiques
    print(f"\n--- STATISTIQUES ---")
    successful = [r for r in results if "error" not in r]
    print(f"Tests réussis: {len(successful)}/{len(results)}")

    if successful:
        sources = {}
        for r in successful:
            source = r['source']
            sources[source] = sources.get(source, 0) + 1

        print(f"\nDistribution des sources:")
        for source, count in sources.items():
            print(f"  {source}: {count}/{len(successful)} ({count/len(successful)*100:.1f}%)")

        families = {}
        for r in successful:
            family = r['selected']
            families[family] = families.get(family, 0) + 1

        print(f"\nDistribution des marchés:")
        for family, count in families.items():
            print(f"  {family}: {count}/{len(successful)} ({count/len(successful)*100:.1f}%)")

if __name__ == "__main__":
    main()
