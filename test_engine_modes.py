"""
Test direct des 3 modes de prédiction pour vérifier qu'ils fonctionnent correctement
"""

import sys
import time

print("="*60)
print("TEST DES 3 MODES DE PREDICTION")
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

# Test 1: Mode "old" (5 providers)
print("\n" + "="*60)
print("TEST 1: Mode OLD (5 providers)")
print("="*60)
try:
    from match_prediction_consensus import analyze_match
    start = time.time()
    result_old = analyze_match(test_match)
    elapsed = time.time() - start
    
    print(f"Temps: {elapsed:.2f}s")
    print(f"Providers: {len(result_old.get('providers', []))}")
    print(f"Recommendations: {len(result_old.get('recommendations', []))}")
    
    if result_old.get('providers'):
        print("[OK] Mode OLD fonctionne")
        print(f"   Providers: {[p['name'] for p in result_old['providers']]}")
    else:
        print("[FAIL] Mode OLD echoue")
except Exception as e:
    print(f"[FAIL] Erreur mode OLD: {e}")
    import traceback
    traceback.print_exc()

# Test 2: Mode "oracxpred" (7 providers + ORACXPRED/MASTER + Smart Market Selector)
print("\n" + "="*60)
print("TEST 2: Mode ORACXPRED (7 providers)")
print("="*60)
try:
    from oracxpred_engine import analyze_match_oracxpred
    start = time.time()
    result_oracxpred = analyze_match_oracxpred(
        test_match["O1"],
        test_match["O2"],
        test_match["L"],
        test_match["O1"],  # home_slug
        test_match["O2"],  # away_slug
        None  # odds_1x2
    )
    elapsed = time.time() - start
    
    print(f"Temps: {elapsed:.2f}s")
    print(f"Total predictions: {result_oracxpred.get('total_normalized_predictions', 0)}")
    print(f"Markets analyzed: {result_oracxpred.get('markets_analyzed', 0)}")
    print(f"Consensus items: {len(result_oracxpred.get('consensus', []))}")
    
    if result_oracxpred.get('consensus'):
        print("[OK] Mode ORACXPRED fonctionne")
        # Afficher le premier consensus
        first_cons = result_oracxpred['consensus'][0]
        if hasattr(first_cons, '__dict__'):
            cons_dict = first_cons.__dict__
            print(f"   Premier consensus: {cons_dict.get('family')} - {cons_dict.get('top_selection')} ({cons_dict.get('consensus_probability', 0):.2%})")
        else:
            print(f"   Premier consensus: {first_cons}")
    else:
        print("[FAIL] Mode ORACXPRED échoué - pas de consensus")
except Exception as e:
    print(f"[FAIL] Erreur mode ORACXPRED: {e}")
    import traceback
    traceback.print_exc()

# Test 3: Mode "master" (ORACXPRED/MASTER only)
print("\n" + "="*60)
print("TEST 3: Mode MASTER (ORACXPRED/MASTER only)")
print("="*60)
try:
    from hybrid_prediction_engine import HybridPredictionEngine
    hybrid_engine = HybridPredictionEngine()
    start = time.time()
    result_master = hybrid_engine.predict(
        league=test_match["L"],
        home=test_match["O1"],
        away=test_match["O2"],
        home_slug=test_match["O1"],
        away_slug=test_match["O2"],
        odds_1x2=None,
        use_local=False  # MASTER only
    )
    elapsed = time.time() - start
    
    print(f"Temps: {elapsed:.2f}s")
    print(f"Source: {result_master.source}")
    print(f"Selected market: {result_master.selected_market}")
    print(f"Providers online: {result_master.providers_online}")
    
    if result_master.selected_market:
        print("[OK] Mode MASTER fonctionne")
        market = result_master.selected_market
        print(f"   Selection: {market.family} - {market.selection} ({market.probability:.2%})")
        print(f"   Providers: {market.providers}")
    else:
        print("[FAIL] Mode MASTER échoué - pas de marché sélectionné")
except Exception as e:
    print(f"[FAIL] Erreur mode MASTER: {e}")
    import traceback
    traceback.print_exc()

# Test 4: Mode "master" avec local (HYBRID)
print("\n" + "="*60)
print("TEST 4: Mode HYBRID (MASTER + LOCAL)")
print("="*60)
try:
    from hybrid_prediction_engine import HybridPredictionEngine
    hybrid_engine = HybridPredictionEngine()
    start = time.time()
    result_hybrid = hybrid_engine.predict(
        league=test_match["L"],
        home=test_match["O1"],
        away=test_match["O2"],
        home_slug=test_match["O1"],
        away_slug=test_match["O2"],
        odds_1x2=None,
        use_local=True  # HYBRID
    )
    elapsed = time.time() - start
    
    print(f"Temps: {elapsed:.2f}s")
    print(f"Source: {result_hybrid.source}")
    print(f"Selected market: {result_hybrid.selected_market}")
    print(f"Providers online: {result_hybrid.providers_online}")
    
    if result_hybrid.selected_market:
        print("[OK] Mode HYBRID fonctionne")
        market = result_hybrid.selected_market
        print(f"   Selection: {market.family} - {market.selection} ({market.probability:.2%})")
        print(f"   Providers: {market.providers}")
    else:
        print("[FAIL] Mode HYBRID échoué - pas de marché sélectionné")
except Exception as e:
    print(f"[FAIL] Erreur mode HYBRID: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "="*60)
print("TEST TERMINE")
print("="*60)
print("\nResume:")
print(" - Mode OLD: Utilise 5 providers (ancien systeme)")
print(" - Mode ORACXPRED: Utilise 7 providers + ORACXPRED/MASTER + Smart Market Selector")
print(" - Mode MASTER: Utilise ORACXPRED/MASTER only (rapide)")
print(" - Mode HYBRID: Combine MASTER + LOCAL (complet)")
