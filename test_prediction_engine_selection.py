"""
Test du choix du moteur de prédiction dans la page Coupon
Teste les 3 moteurs : old, oracxpred, master
"""

import requests
import json

# URL locale pour tester (adapter selon votre configuration)
BASE_URL = "http://localhost:10000"

def test_engine_selection(engine):
    """Teste la génération de coupon avec un moteur spécifique"""
    print(f"\n{'='*60}")
    print(f"TEST: Moteur = {engine}")
    print(f"{'='*60}")

    payload = {
        "league": "Toutes",
        "market": "Jouables ≥1.50",
        "auto_type": "Automatique (meilleure valeur)",
        "count": 1,
        "risk_threshold": 55,
        "prediction_engine": engine
    }

    try:
        response = requests.post(
            f"{BASE_URL}/api/coupon/generate",
            json=payload,
            timeout=30000
        )

        print(f"Status Code: {response.status_code}")

        if response.status_code == 200:
            data = response.json()
            print(f"Success: {data.get('success')}")
            print(f"Message: {data.get('message', 'N/A')}")
            print(f"Selections count: {data.get('selections_count', 0)}")
            print(f"Providers: {len(data.get('providers', []))}")
            
            if data.get('picks'):
                print(f"Picks generated: {len(data['picks'])}")
                for i, pick in enumerate(data['picks'][:1]):  # Afficher le premier pick
                    print(f"\n--- Pick {i+1} ---")
                    print(f"Match: {pick.get('home')} vs {pick.get('away')}")
                    print(f"Market: {pick.get('market')}")
                    print(f"Selection: {pick.get('selection')}")
                    print(f"Probability: {pick.get('probability')}%")
        else:
            print(f"Error: {response.text}")
            
    except requests.exceptions.ConnectionError:
        print("ERREUR: Impossible de se connecter au serveur local")
        print("Assurez-vous que le serveur est démarré avec: python run.py")
    except requests.exceptions.Timeout:
        print("ERREUR: Timeout - le serveur a mis trop de temps à répondre")
    except Exception as e:
        print(f"ERREUR: {e}")

def main():
    print("="*60)
    print("TEST DU CHOIX DU MOTEUR DE PRÉDICTION")
    print("="*60)
    print(f"Base URL: {BASE_URL}")
    print("Assurez-vous que le serveur est démarré (python run.py)")
    print("Vous devez être connecté pour tester (redirection vers /login)")

    # Tester les 3 moteurs
    engines = ["old", "oracxpred", "master"]
    
    for engine in engines:
        test_engine_selection(engine)

    print(f"\n{'='*60}")
    print("TEST TERMINÉ")
    print(f"{'='*60}")

if __name__ == "__main__":
    main()
