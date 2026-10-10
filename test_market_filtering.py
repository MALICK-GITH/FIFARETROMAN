"""
Test du filtrage des marchés pour les 3 moteurs
Verifie que les noms de marché anglais sont correctement convertis en français
"""

print("="*60)
print("TEST DU FILTRAGE DES MARCHÉS")
print("="*60)

# Test des recommendations avec differents noms de famille
test_recommendations = [
    {"family": "1X2", "selection": "home", "probability": 0.6},
    {"family": "ONE_X_TWO", "selection": "home", "probability": 0.6},
    {"family": "DOUBLE_CHANCE", "selection": "X2", "probability": 0.7},
    {"family": "TOTAL_GOALS", "selection": "over", "probability": 0.8},
    {"family": "TOTAL", "selection": "over", "probability": 0.8},
    {"family": "BTTS", "selection": "yes", "probability": 0.9},
    {"family": "EXACT_SCORE", "selection": "2-1", "probability": 0.15},
    {"family": "HANDICAP", "selection": "-1", "probability": 0.5},
    {"family": "PARITY", "selection": "even", "probability": 0.5},
    {"family": "score exact", "selection": "2-1", "probability": 0.15},
    {"family": "total de buts", "selection": "over", "probability": 0.8},
]

# Test de la fonction coupon_market_matches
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

# Tester chaque marché
markets_to_test = [
    ("1X2", "Vainqueur 1X2"),
    ("Double chance", "Double chance"),
    ("Total de buts", "Total de buts"),
    ("Les deux marquent", "Les deux marquent"),
    ("Score exact", "Score exact"),
    ("Handicap", "Handicap"),
    ("Pair / Impair", "Pair / Impair"),
]

print("\nTests de correspondance:")
for market_ui, market_name in markets_to_test:
    print(f"\n--- {market_name} ---")
    matching = []
    for rec in test_recommendations:
        if coupon_market_matches(rec, market_ui, "Automatique (meilleure valeur)"):
            matching.append(rec["family"])
    if matching:
        print(f"[OK] Correspondances: {', '.join(matching)}")
    else:
        print(f"[FAIL] Aucune correspondance")

# Test spécifique pour Score exact
print("\n" + "="*60)
print("TEST SPÉCIFIQUE: Score exact")
print("="*60)
exact_score_recs = [rec for rec in test_recommendations if "exact" in rec["family"].lower()]
print(f"Recommendations Score exact: {[rec['family'] for rec in exact_score_recs]}")
for rec in exact_score_recs:
    matches = coupon_market_matches(rec, "Score exact", "Automatique (meilleure valeur)")
    print(f"  {rec['family']}: {'[OK]' if matches else '[FAIL]'}")

print("\n" + "="*60)
print("TEST TERMINE")
print("="*60)
