"""
Test complet de tous les filtres pour les 3 modes de prédiction
Vérifie que les filtres fonctionnent correctement peu importe le mode sélectionné
"""

import sys
import time

print("="*60)
print("TEST COMPLET DES FILTRES - 3 MODES")
print("="*60)

# Test match data
test_match = {
    "I": "test-match-123",
    "O1": "Bayern Munich",
    "O2": "Real Madrid",
    "L": "FC26. Penalty",
    "LE": "FC26. Penalty",
    "S": (time.time() + 3600 * 24)  # 24 hours from now
}

print(f"\nMatch de test: {test_match['O1']} vs {test_match['O2']} ({test_match['L']})")

# Copier la fonction coupon_market_matches depuis fifa1.py
def coupon_market_matches(recommendation, market, auto_type):
    """Match a normalized prediction market with the user's coupon market filter."""
    family = str(recommendation.get("family") or "").strip().lower()
    target = str(auto_type if market == "Auto" else market or "").strip().lower()
    
    # Mapping des noms de famille anglais vers français (pour ORACXPRED/MASTER)
    family_mapping = {
        "1x2": "1x2",
        "one_x_two": "1x2",
        "double_chance": "double chance",
        "total_goals": "total de buts",
        "total": "total de buts",
        "btts": "les deux marquent",
        "exact_score": "score exact",
        "handicap": "handicap",
        "team_totals": "total individuel",
        "parity": "pair / impair"
    }
    
    # Convertir le family en français si nécessaire
    family_normalized = family_mapping.get(family, family)
    
    if market == "Auto" and target.startswith("automatique"):
        return True
    if target in ("jouables ≥1.50", "jouables >=1.50", ""):
        return True
    if target in ("1x2", "vainqueur 1x2"):
        return family_normalized == "1x2"
    if target in ("over / under", "total de buts"):
        return family_normalized in ("total", "total de buts")
    if target == "double chance":
        return family_normalized == "double chance"
    if target == "total individuel domicile":
        return family_normalized in ("total équipe domicile", "total individuel")
    if target == "total individuel extérieur":
        return family_normalized in ("total équipe extérieur", "total individuel")
    if target == "pair / impair":
        return family_normalized in ("pair / impair", "pair/impair")
    if target == "les deux marquent":
        return family_normalized in ("btts", "les deux équipes marquent", "les deux marquent")
    if target == "handicap":
        return family_normalized == "handicap"
    if target == "score exact":
        return family_normalized == "score exact"
    return False

# Copier la fonction analyze_for_coupon depuis fifa1.py
def analyze_for_coupon(match, engine):
    try:
        if engine == "oracxpred":
            # Utiliser ORACXPRED Engine (7 providers + ORACXPRED/MASTER + Smart Market Selector)
            from oracxpred_engine import analyze_match_oracxpred
            result = analyze_match_oracxpred(
                match.get("O1"),
                match.get("O2"),
                match.get("L") or match.get("LE") or "",
                match.get("O1") or "",
                match.get("O2") or "",
                None  # odds_1x2 optionnel
            )
            # Vérifier que result n'est pas None
            if not result or not isinstance(result, dict):
                print(f"  [WARN] ORACXPRED engine returned invalid result")
                return {"providers": [], "recommendations": []}
            
            # Adapter le format pour être compatible avec le code existant
            consensus_list = result.get("consensus", [])
            recommendations = []
            for cons in consensus_list:
                # Convertir MarketConsensusResult dataclass en dict
                if hasattr(cons, '__dict__'):
                    cons_dict = cons.__dict__
                else:
                    cons_dict = cons
                
                # Convertir les noms de famille anglais en français
                family_mapping = {
                    "1X2": "1X2",
                    "ONE_X_TWO": "1X2",
                    "DOUBLE_CHANCE": "double chance",
                    "TOTAL_GOALS": "total de buts",
                    "BTTS": "les deux marquent",
                    "EXACT_SCORE": "score exact",
                    "HANDICAP": "handicap",
                    "TEAM_TOTALS": "total individuel"
                }
                family_raw = cons_dict.get("family", "1X2")
                family_french = family_mapping.get(family_raw, family_raw)
                status = cons_dict.get("status")
                status = getattr(status, "value", status)
                probability = cons_dict.get("consensus_probability")
                selection = cons_dict.get("top_selection")
                # Un marché sans quorum ou en forte divergence n'a ni sélection
                # ni probabilité : il ne doit pas devenir une recommandation.
                if status != "CONSENSUS_REACHED" or probability is None or not selection:
                    continue

                # Créer le format attendu par le coupon
                recommendations.append({
                    "family": family_french,
                    "line": cons_dict.get("line"),
                    "selection": selection,
                    "probability": probability,
                    "fair_odds": cons_dict.get("fair_odds"),
                    "provider_count": len(cons_dict.get("contributing_providers", [])),
                    "provider_total": 7,  # 7 providers dans ORACXPRED
                    "confidence": cons_dict.get("disagreement_std", 0)  # Utiliser disagreement comme proxy
                })
            
            return {
                "providers": [
                    {"name": "Patterno", "ok": True},
                    {"name": "Score League IA", "ok": True},
                    {"name": "AI FIFA Guru", "ok": True},
                    {"name": "ParityAI", "ok": True},
                    {"name": "FURY X1", "ok": True},
                    {"name": "Score League Enhanced", "ok": True},
                    {"name": "ORACXPRED/MASTER", "ok": True}
                ],
                "recommendations": recommendations
            }
        elif engine == "master":
            # Utiliser ORACXPRED/MASTER only (très rapide, 3s)
            from hybrid_prediction_engine import OracxpredMasterClient
            master_client = OracxpredMasterClient()
            master_data = master_client.predict(
                league=match.get("L") or match.get("LE") or "",
                home=match.get("O1"),
                away=match.get("O2"),
                odds_1x2=None
            )
            
            # Vérifier que master_data n'est pas None
            if not master_data:
                print(f"  [WARN] MASTER engine returned invalid result")
                return {"providers": [], "recommendations": []}
            
            # Extraire TOUS les marchés de MASTER (pas seulement selected_market)
            master_markets = master_data.get("markets", [])
            print(f"  [DEBUG] MASTER returned {len(master_markets)} markets")
            
            # Convertir les noms de famille anglais en français
            family_mapping = {
                "1X2": "1X2",
                "DOUBLE_CHANCE": "double chance",
                "TOTAL": "total de buts",
                "BTTS": "les deux marquent",
                "PARITY": "pair / impair"
            }
            
            recommendations = []
            for market in master_markets:
                if market.get("status") != "CONSENSUS":
                    continue
                
                family_raw = market.get("family")
                family_french = family_mapping.get(family_raw, family_raw)
                
                prob = market.get("probability")
                if prob is None:
                    prob = 0.5
                
                recommendations.append({
                    "family": family_french,
                    "line": market.get("line"),
                    "selection": market.get("pick"),
                    "probability": prob,
                    "fair_odds": market.get("fairOdds"),
                    "provider_count": len(market.get("providers", [])),
                    "provider_total": 5,  # MASTER a 5 providers internes
                    "confidence": market.get("confidence")
                })
            
            return {
                "providers": [{"name": "ORACXPRED/MASTER", "ok": True}],
                "recommendations": recommendations
            }
        else:
            # Utiliser l'ancien système (5 providers) - default
            from match_prediction_consensus import analyze_match
            return analyze_match(match)
    except Exception as exc:
        print(f"  [ERROR] Exception: {exc}")
        import traceback
        traceback.print_exc()
        return {"providers": [], "recommendations": []}

# Configurations de test
test_configs = [
    {"engine": "old", "market": "1X2", "auto_type": "Automatique (meilleure valeur)", "min_prob": 0.4},
    {"engine": "old", "market": "Score exact", "auto_type": "Automatique (meilleure valeur)", "min_prob": 0.1},
    {"engine": "oracxpred", "market": "1X2", "auto_type": "Automatique (meilleure valeur)", "min_prob": 0.4},
    {"engine": "oracxpred", "market": "Score exact", "auto_type": "Automatique (meilleure valeur)", "min_prob": 0.1},
    {"engine": "oracxpred", "market": "Total de buts", "auto_type": "Automatique (meilleure valeur)", "min_prob": 0.4},
    {"engine": "master", "market": "1X2", "auto_type": "Automatique (meilleure valeur)", "min_prob": 0.4},
    {"engine": "master", "market": "Total de buts", "auto_type": "Automatique (meilleure valeur)", "min_prob": 0.4},
]

print("\n" + "="*60)
print("TESTS DE FILTRAGE")
print("="*60)

for config in test_configs:
    engine = config["engine"]
    market = config["market"]
    auto_type = config["auto_type"]
    min_prob = config["min_prob"]
    
    print(f"\n--- Engine: {engine.upper()} | Marché: {market} | Min prob: {min_prob*100:.0f}% ---")
    
    start = time.time()
    result = analyze_for_coupon(test_match, engine)
    elapsed = time.time() - start
    
    print(f"Temps: {elapsed:.2f}s")
    print(f"Providers: {len(result.get('providers', []))}")
    print(f"Recommendations brutes: {len(result.get('recommendations', []))}")
    
    # Appliquer les filtres comme dans fifa1.py
    min_provider_count = 2 if engine == "old" else 1
    eligible = [item for item in result.get("recommendations", [])
                if item.get("provider_count", 0) >= min_provider_count
                and (item.get("probability") or 0.5) >= min_prob
                and coupon_market_matches(item, market, auto_type)]
    
    print(f"Recommendations filtrées: {len(eligible)}")
    
    if eligible:
        print(f"[OK] Filtrage fonctionne - {len(eligible)} match(s)")
        for item in eligible[:2]:
            print(f"   - {item.get('family')} / {item.get('selection')}: {(item.get('probability') or 0):.2%}")
    else:
        print(f"[FAIL] Aucune recommendation après filtrage")
        if result.get('recommendations'):
            print(f"   Détail des recommendations brutes:")
            for item in result.get('recommendations')[:3]:
                print(f"   - {item.get('family')} / {item.get('selection')}: {(item.get('probability') or 0):.2%} (provider_count: {item.get('provider_count')})")
                matches_market = coupon_market_matches(item, market, auto_type)
                meets_prob = item.get('probability', 0) >= min_prob
                meets_provider = item.get('provider_count', 0) >= min_provider_count
                print(f"     Match marché: {matches_market}, Probabilité OK: {meets_prob}, Providers OK: {meets_provider}")

print("\n" + "="*60)
print("TEST TERMINE")
print("="*60)
