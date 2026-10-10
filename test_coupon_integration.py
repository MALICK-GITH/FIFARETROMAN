"""
Test d'integration de analyze_for_coupon avec les 3 modes
Verifie que le format de sortie est compatible avec le code de generation de coupon
"""

import sys
import time

print("="*60)
print("TEST D'INTEGRATION analyze_for_coupon")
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
            # Adapter le format pour etre compatible avec le code existant
            consensus_list = result.get("consensus", [])
            recommendations = []
            for cons in consensus_list:
                # Convertir MarketConsensusResult dataclass en dict
                if hasattr(cons, '__dict__'):
                    cons_dict = cons.__dict__
                else:
                    cons_dict = cons
                
                # Creer le format attendu par le coupon
                recommendations.append({
                    "family": cons_dict.get("family", "1X2"),
                    "line": cons_dict.get("line"),
                    "selection": cons_dict.get("top_selection", "home"),
                    "probability": cons_dict.get("consensus_probability", 0.5),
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
            # Utiliser ORACXPRED/MASTER only (tres rapide, 3s)
            from hybrid_prediction_engine import HybridPredictionEngine
            hybrid_engine = HybridPredictionEngine()
            result = hybrid_engine.predict(
                league=match.get("L") or match.get("LE") or "",
                home=match.get("O1"),
                away=match.get("O2"),
                home_slug=match.get("O1") or "",
                away_slug=match.get("O2") or "",
                odds_1x2=None,
                use_local=False  # MASTER only
            )
            # Adapter le format - HybridPrediction a selected_market
            recommendations = []
            if result.selected_market:
                market = result.selected_market
                recommendations.append({
                    "family": market.family,
                    "line": market.line,
                    "selection": market.selection,
                    "probability": market.probability,
                    "fair_odds": market.fair_odds,
                    "provider_count": len(market.providers) if market.providers else 1,
                    "provider_total": 5,  # MASTER a 5 providers internes
                    "confidence": market.confidence
                })
            
            return {
                "providers": [{"name": "ORACXPRED/MASTER", "ok": True}],
                "recommendations": recommendations
            }
        else:
            # Utiliser l'ancien systeme (5 providers) - default
            from match_prediction_consensus import analyze_match
            return analyze_match(match)
    except Exception as exc:
        print(f"Erreur: {exc}")
        import traceback
        traceback.print_exc()
        return {"providers": [], "recommendations": []}

# Test les 3 modes
modes = ["old", "oracxpred", "master"]

for mode in modes:
    print("\n" + "="*60)
    print(f"TEST: Mode {mode.upper()}")
    print("="*60)
    
    start = time.time()
    result = analyze_for_coupon(test_match, mode)
    elapsed = time.time() - start
    
    print(f"Temps: {elapsed:.2f}s")
    print(f"Providers: {len(result.get('providers', []))}")
    print(f"Recommendations: {len(result.get('recommendations', []))}")
    
    # Verifier la structure
    if result.get('providers'):
        print("[OK] Providers presents")
        for p in result['providers'][:3]:  # Afficher les 3 premiers
            print(f"   - {p.get('name')}: ok={p.get('ok')}")
    else:
        print("[FAIL] Pas de providers")
    
    if result.get('recommendations'):
        print("[OK] Recommendations presentes")
        for r in result['recommendations'][:2]:  # Afficher les 2 premieres
            print(f"   - {r.get('family')} / {r.get('selection')}: {r.get('probability', 0):.2%} (providers: {r.get('provider_count')}/{r.get('provider_total')})")
    else:
        print("[FAIL] Pas de recommendations")
    
    # Verifier que les champs necessaires sont presents
    if result.get('recommendations'):
        first_rec = result['recommendations'][0]
        required_fields = ['family', 'selection', 'probability', 'fair_odds', 'provider_count', 'provider_total']
        missing = [f for f in required_fields if f not in first_rec]
        if missing:
            print(f"[FAIL] Champs manquants: {missing}")
        else:
            print("[OK] Tous les champs requis sont presents")

print("\n" + "="*60)
print("TEST TERMINE")
print("="*60)
print("\nResume:")
print("Les 3 modes doivent retourner un format compatible:")
print(" - providers: liste de dict avec 'name' et 'ok'")
print(" - recommendations: liste de dict avec 'family', 'selection', 'probability', 'fair_odds', 'provider_count', 'provider_total'")
