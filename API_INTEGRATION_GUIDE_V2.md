# 🌐 Guide d'Intégration des API de Prédiction

## 📋 Vue d'Ensemble

Le système utilise maintenant 3 APIs de prédiction externes avec un mécanisme de consensus automatique. Tous les modèles locaux ont été désactivés.

## 🔧 État Actuel

**Systèmes désactivés :**
- ❌ Système quantique
- ❌ Système alternatifs avancé
- ❌ Bots alternatifs (IA, Probabilités, Value Betting, Statistique)
- ❌ Maître des pronostics
- ❌ Alliance des systèmes

**Mode activé :**
- ✅ Mode API externe avec consensus
- ✅ 3 Providers intégrés : FURY X1, AI FIFA Guru, ParityAI
- ✅ Filtrage automatique des cotes >= 1.5
- ✅ Page de prédiction fonctionnelle

## 🎯 Providers Intégrés

### 1. FURY X1
- **URL :** https://fury-insight-api.lovable.app/api/public/v1/predict
- **Auth :** x-api-key (optionnel)
- **Précision 1X2 :** 49.3%
- **Matchs d'entraînement :** 120,826
- **Marchés :** 1X2, Over/Under, BTTS, Handicap, Score Exact, Pair/Impair

### 2. AI FIFA Guru
- **URL :** https://ai-fifa-guru.lovable.app/api/public/predict
- **Auth :** Aucune clé requise
- **Matchs d'entraînement :** 147,626
- **Ligues couvertes :** 20
- **Marchés :** 1X2, Double Chance, BTTS, Totals, Handicaps, Score Exact

### 3. ParityAI
- **URL :** https://fifa-ai-trainer.lovable.app/api/public/predict
- **Auth :** Aucune clé requise
- **Précision 1X2 :** 53.2%
- **Matchs d'entraînement :** 81,061
- **Marchés :** 1X2, Over/Under (1.5-8.5), Pair/Impair, Score Exact

## 🔌 Configuration

### Variables d'environnement (.env)

```bash
# Configuration Supabase
DATABASE_URL=postgresql://postgres.qdhwzoqddkbvqcxgwefq:MOONLUNA6624@aws-0-eu-west-1.pooler.supabase.com:5432/postgres
SECRET_KEY=oracxpred-secret-key-change-in-production-2024

# Clé API FURY X1 (optionnel - fonctionne sans clé)
FURY_X1_API_KEY=your_fury_x1_api_key_here
```

## 🤝 Système de Consensus

Le système automatiquement :
1. Appelle les 3 APIs en parallèle
2. Normalise les réponses dans un format commun
3. Crée un consensus par vote majoritaire
4. Filtre les prédictions avec cote < 1.5
5. Affiche le consensus final

### Format du Consensus

```json
{
  "1x2": {
    "home": 2,
    "draw": 0,
    "away": 1,
    "winner": "home",
    "confidence": 0.75,
    "fair_odds": 1.50
  },
  "totals": {
    "over": 2,
    "under": 1,
    "winner": "OVER",
    "confidence": 0.67,
    "line": 2.5
  },
  "btts": {
    "yes": 2,
    "no": 1,
    "winner": "YES",
    "confidence": 0.67
  },
  "correct_score": {
    "score": "2-1",
    "votes": 2
  },
  "overall_confidence": 0.72,
  "providers_count": 3,
  "providers": ["fury_x1", "ai_fifa_guru", "parity_ai"]
}
```

## 📊 Module d'Intégration

**Fichier :** `prediction_apis.py`

Ce module contient :
- `PredictionAPIs` : Classe principale
- `call_fury_x1()` : Appel API FURY X1
- `call_ai_fifa_guru()` : Appel API AI FIFA Guru
- `call_parity_ai()` : Appel API ParityAI
- `get_all_predictions()` : Récupère toutes les prédictions
- `create_consensus()` : Crée le consensus
- `filter_by_min_odds()` : Filtre par cote >= 1.5

## 🎯 Points d'Intégration dans fifa1.py

**Ligne ~1221 :** Bloc de prédiction API externe

Le système automatiquement :
1. Appelle `PredictionAPIs.get_all_predictions()`
2. Crée le consensus avec `create_consensus()`
3. Filtre avec `filter_by_min_odds()`
4. Construit `prediction_quantique` et `rapport_alliance`

## ✅ Vérification

L'application démarre avec :
```
[INFO] Mode API externe active - Systèmes de prédiction locaux désactivés
[INFO] APIs de prédiction chargées: FURY X1, AI FIFA Guru, ParityAI
🌐 Mode API externe activé - Prêt pour intégration des API de prédiction
```

## 🚀 Fonctionnement

1. **Si un match est analysé :**
   - Les 3 APIs sont appelées
   - Le consensus est calculé
   - Si cote >= 1.5, la prédiction est affichée
   - Si cote < 1.5, message "PAS DE VALIDITÉ"

2. **Si une API échoue :**
   - Le consensus est calculé avec les APIs restantes
   - Si toutes échouent, message "ERREUR API"

3. **Filtrage des cotes :**
   - Seules les prédictions avec cote >= 1.5 sont valides
   - Le seuil peut être ajusté dans `prediction_apis.py` (variable `min_odds`)

## 📝 Exemple d'Utilisation

```python
from prediction_apis import PredictionAPIs

apis = PredictionAPIs()
predictions = apis.get_all_predictions("Arsenal", "Chelsea", "FC 26. Champions League", [])
consensus = apis.create_consensus(predictions)
filtered = apis.filter_by_min_odds(consensus)
```

## 🔧 Personnalisation

Pour modifier le seuil de cote minimum :

```python
# Dans prediction_apis.py, ligne ~20
self.min_odds = 1.5  # Changez cette valeur
```

Pour désactiver un provider :

```python
# Commentez l'appel dans get_all_predictions()
# fury_pred = self.call_fury_x1(...)
```

---

**Le système est maintenant opérationnel avec les 3 APIs de prédiction !**
