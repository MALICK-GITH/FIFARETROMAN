# 🌐 Guide d'Intégration des API de Prédiction

## 📋 Vue d'Ensemble

Tous les modèles de prédiction locaux ont été désactivés. Le système est maintenant prêt à recevoir des prédictions via des API externes.

## 🔧 État Actuel

**Systèmes désactivés :**
- ❌ Système quantique
- ❌ Système alternatifs avancé
- ❌ Bots alternatifs (IA, Probabilités, Value Betting, Statistique)
- ❌ Maître des pronostics
- ❌ Alliance des systèmes

**Mode activé :**
- ✅ Mode API externe
- ✅ Page de prédiction fonctionnelle
- ✅ Structure prête pour l'intégration

## 🎯 Points d'Intégration

### 1. Prédictions Quantiques

**Fichier :** `fifa1.py` (ligne ~1260)

```python
# 🌐 PRÉDICTIONS VIA API EXTERNE (mode activé)
prediction_quantique = {
    'prediction_finale': {
        'resultat': '🌐 API EXTERNE - EN ATTENTE DE CONFIGURATION',
        'score': 0.0,
        'confiance': 0.0,
        'niveau': '⏳ MODE API EXTERNE',
        'recommandation': 'CONFIGUREZ LES API DE PRÉDICTION',
        'meilleur_pari': {
            'pari': 'En attente API',
            'type': 'API_EXTERN',
            'confiance': 0
        }
    },
    'facteurs_quantiques': {
        'source': 'API_EXTERNE',
        'status': 'PENDING_CONFIGURATION'
    }
}
```

**Format attendu de l'API :**
```json
{
    "prediction_finale": {
        "resultat": "Victoire Real Madrid",
        "score": 85.5,
        "confiance": 85.5,
        "niveau": "CONFIAANCE ÉLEVÉE",
        "recommandation": "MISE RECOMMANDÉE",
        "meilleur_pari": {
            "pari": "Victoire Real Madrid",
            "type": "MATCH_WINNER",
            "confiance": 85
        }
    },
    "facteurs_quantiques": {
        "source": "API_EXTERNE",
        "status": "ACTIVE"
    }
}
```

### 2. Alliance des Systèmes

**Fichier :** `fifa1.py` (ligne ~6920)

```python
# 🤝 ALLIANCE DE TOUS LES SYSTÈMES (version API externe)
rapport_alliance = {
    'prediction_alliance': 'MODE API EXTERNE ACTIVÉ',
    'score_alliance': 0.0,
    'niveau_alliance': '⏳ EN ATTENTE DES API',
    'recommandation': 'INTEGRATION DES API DE PRÉDICTION REQUISE',
    'systeme_dominant': 'API Externe',
    'convergence': '⏳ EN ATTENTE',
    'details_systemes': {
        'api_externe': {'prediction': 'En attente de configuration', 'confiance': 0},
        'status': 'PENDING_API_SETUP'
    },
    'meta': {
        'systemes_actifs': 0,
        'methode': 'API_EXTERN',
        'version': 'API-2024'
    }
}
```

### 3. Bots de Prédiction

**Fichier :** `fifa1.py` (ligne ~1217)

```python
# 🌐 BOTS DÉSACTIVÉS - PRÊT POUR API EXTERNE
bot_unifie = {'decision': 'API EXTERNE', 'confiance': 0}
bot_ia = {'decision': 'API EXTERNE', 'confiance': 0}
bot_probabilites = {'decision': 'API EXTERNE', 'confiance': 0}
bot_value = {'opportunities': [], 'decision': 'API EXTERNE'}
bot_stats = {'decision': 'API EXTERNE', 'confiance': 0}
```

## 🔌 Comment Intégrer les API

### Étape 1 : Créer une fonction d'appel API

Ajoutez cette fonction dans `fifa1.py` :

```python
def fetch_prediction_from_api(team1, team2, league, odds_data):
    """Récupère les prédictions depuis une API externe"""
    api_url = os.getenv('PREDICTION_API_URL', 'https://api.example.com/predict')
    api_key = os.getenv('PREDICTION_API_KEY', '')

    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {api_key}'
    }

    payload = {
        'team1': team1,
        'team2': team2,
        'league': league,
        'odds': odds_data
    }

    try:
        response = requests.post(api_url, json=payload, headers=headers, timeout=10)
        if response.status_code == 200:
            return response.json()
        else:
            print(f"Erreur API: {response.status_code}")
            return None
    except Exception as e:
        print(f"Erreur lors de l'appel API: {e}")
        return None
```

### Étape 2 : Configurer les variables d'environnement

Ajoutez dans `.env` :

```bash
PREDICTION_API_URL=https://votre-api.com/predict
PREDICTION_API_KEY=votre_cle_api
```

### Étape 3 : Remplacer les stubs par les appels API

Remplacez les sections marquées "API EXTERNE" par des appels réels à votre API.

## 📊 Structure de Données Attendue

### Format de réponse API recommandé :

```json
{
    "prediction": {
        "result": "home_win",
        "confidence": 85.5,
        "recommended_odd": 2.1,
        "analysis": "Analyse détaillée..."
    },
    "alternative_bets": [
        {
            "type": "over_under",
            "value": "over 2.5",
            "confidence": 75.0,
            "odd": 1.85
        }
    ],
    "stats": {
        "team1_strength": 80,
        "team2_strength": 65,
        "head_to_head": {...}
    }
}
```

## ✅ Vérification

L'application démarre maintenant avec le message :
```
[INFO] Mode API externe active - Systèmes de prédiction locaux désactivés
🌐 Mode API externe activé - Prêt pour intégration des API de prédiction
```

## 🚀 Prochaines Étapes

1. Fournir les URLs et clés API
2. Configurer les endpoints dans `.env`
3. Tester les appels API
4. Intégrer les réponses dans la page de prédiction
5. Vérifier l'affichage des prédictions

---

**Le système est prêt à recevoir vos API de prédiction !**
