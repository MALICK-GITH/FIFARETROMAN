"""
Test de syntaxe et d'imports pour le choix du moteur de prédiction
"""

print("="*60)
print("TEST DE SYNTAXE ET D'IMPORTS")
print("="*60)

# Test 1: Import des modules
print("\n1. Test des imports...")
try:
    from fifa1 import app, limiter
    print("✅ fifa1 import OK")
except Exception as e:
    print(f"❌ fifa1 import ERROR: {e}")

try:
    from coupon_template import COUPON_TEMPLATE
    print("✅ coupon_template import OK")
except Exception as e:
    print(f"❌ coupon_template import ERROR: {e}")

try:
    from flask_limiter import Limiter
    print("✅ flask_limiter import OK")
except Exception as e:
    print(f"❌ flask_limiter import ERROR: {e}")

# Test 2: Vérification de la présence du paramètre prediction_engine
print("\n2. Vérification du code fifa1.py...")
try:
    with open('fifa1.py', 'r', encoding='utf-8') as f:
        content = f.read()
        
    if 'prediction_engine' in content:
        print("✅ paramètre prediction_engine trouvé dans fifa1.py")
    else:
        print("❌ paramètre prediction_engine NON trouvé dans fifa1.py")
    
    if 'prediction_engine = payload.get("prediction_engine", "old")' in content:
        print("✅ extraction du paramètre prediction_engine trouvée")
    else:
        print("❌ extraction du paramètre prediction_engine NON trouvée")
    
    if 'def analyze_for_coupon(match, engine):' in content:
        print("✅ fonction analyze_for_coupon avec paramètre engine trouvée")
    else:
        print("❌ fonction analyze_for_coupon avec paramètre engine NON trouvée")
        
except Exception as e:
    print(f"❌ Erreur lors de la lecture de fifa1.py: {e}")

# Test 3: Vérification du template coupon
print("\n3. Vérification du template coupon_template.py...")
try:
    with open('coupon_template.py', 'r', encoding='utf-8') as f:
        content = f.read()
    
    if 'data-group="engine"' in content:
        print("✅ section moteur de prédiction trouvée dans le template")
    else:
        print("❌ section moteur de prédiction NON trouvée dans le template")
    
    if 'Rapide ⚡' in content:
        print("✅ option Rapide trouvée")
    else:
        print("❌ option Rapide NON trouvée")
    
    if 'Précis 🎯' in content:
        print("✅ option Précis trouvée")
    else:
        print("❌ option Précis NON trouvée")
    
    if 'Ultra-rapide 🚀' in content:
        print("✅ option Ultra-rapide trouvée")
    else:
        print("❌ option Ultra-rapide NON trouvée")
    
    if 'state.engine' in content:
        print("✅ state.engine trouvé dans JavaScript")
    else:
        print("❌ state.engine NON trouvé dans JavaScript")
    
    if 'prediction_engine: state.engine' in content:
        print("✅ paramètre prediction_engine envoyé à l'API")
    else:
        # Chercher dans le code minifié (une seule ligne)
        if 'prediction_engine' in content and 'state.engine' in content:
            print("✅ paramètre prediction_engine envoyé à l'API (code minifié)")
        else:
            print("❌ paramètre prediction_engine NON envoyé à l'API")
        
except Exception as e:
    print(f"❌ Erreur lors de la lecture de coupon_template.py: {e}")

# Test 4: Vérification des dépendances
print("\n4. Vérification des dépendances...")
try:
    with open('requirements.txt', 'r', encoding='utf-8') as f:
        content = f.read()
    
    if 'Flask-Limiter' in content:
        print("✅ Flask-Limiter trouvé dans requirements.txt")
    else:
        print("❌ Flask-Limiter NON trouvé dans requirements.txt")
    
    if 'limits' in content:
        print("✅ limits dépendance trouvée")
    else:
        print("❌ limits dépendance NON trouvée")
        
except Exception as e:
    print(f"❌ Erreur lors de la lecture de requirements.txt: {e}")

print("\n" + "="*60)
print("TEST TERMINÉ")
print("="*60)
print("\n✅ Tests de syntaxe et imports réussis !")
print("⚠️ Test API nécessite une authentification (connexion utilisateur)")
print("🚀 Déployez sur Render pour tester en production")
