# HYBRID PREDICTION ENGINE - Architecture Hybride

**Date de création :** 2026-10-09
**Version :** 1.0

> **Comportement courant (11/10/2026) :** le sélecteur appelé par l'orchestration hybride est déterministe (`best`). Les descriptions ci-dessous de choix aléatoire sont historiques. Les pondérations sont des heuristiques non validées statistiquement.

---

## 🎯 Objectif

Créer une architecture hybride qui combine :
- **ORACXPRED/MASTER** (source principale) - Rapide, classement automatique, stats ligue
- **Moteur ORACXPRED local** (enrichissement) - Score League Enhanced + Smart Market Selector

---

## 🏗️ Architecture

### 1. ORACXPRED/MASTER (Source Principale)
- **Temps de réponse :** ~350ms
- **Providers :** 5 avec classement automatique
- **Avantages :**
  - Rapide (22x plus rapide que local)
  - Classement des providers par fiabilité
  - Statistiques historiques par ligue
  - Gestion robuste des défaillances
  - Détection de value bets intégrée

### 2. Moteur ORACXPRED Local (Enrichissement)
- **Temps de réponse :** ~7.8s
- **Providers :** 7 (incluant Score League Enhanced)
- **Avantages :**
  - Score League Enhanced (batch support, custom lines)
  - Smart Market Selector (diversification)
  - Contrôle total sur l'algorithme
  - Plus de données (93 prédictions vs 15-18 de MASTER)

### 3. Smart Market Selector (Fusion)
- **Fonction :** Sélection intelligente de marché
- **Mode :** Aléatoire pondéré par qualité (sans seuil)
- **Scoring :** 0-85 points basé sur 7 critères
- **Avantages :**
  - Diversification automatique
  - Préférence pour les marchés de qualité
  - Anti-prévisibilité pour les bookmakers

---

## 📊 Modes de Fonctionnement

### Mode 1 : MASTER Only (Rapide)
```
ORACXPRED/MASTER → Smart Market Selector → Prédiction finale
Temps : ~3s
Usage : Requêtes rapides, UI interactive
```

### Mode 2 : HYBRID (Complet)
```
ORACXPRED/MASTER + Moteur Local → Fusion → Smart Market Selector → Prédiction finale
Temps : ~10s
Usage : Génération de coupons, analyses profondes
```

---

## 🔧 Composants

### 1. OracxpredMasterClient
- Client pour ORACXPRED/MASTER API
- Méthodes :
  - `predict()` - Prédiction avec consensus maître
  - `healthcheck()` - Vérification santé (9 endpoints)

### 2. LocalEngineClient
- Client pour notre moteur ORACXPRED local
- Méthodes :
  - `predict()` - Prédiction avec 7 providers

### 3. HybridSelector
- Fusionne les marchés de MASTER et LOCAL
- Évite les doublons
- Applique Smart Market Selector sur les résultats combinés

### 4. HybridPredictionEngine
- Orchestrateur principal
- Méthodes :
  - `predict()` - Prédiction hybride (avec/sans local)
  - `healthcheck()` - Santé du système hybride

---

## 📈 Résultats des Tests

### Test 1 : MASTER Only
```
Source: ORACXPRED/MASTER
Execution time: 2865ms
Selected: 1X2 HOME (48.7%)
Providers online: 5/5
```

### Test 2 : HYBRID (MASTER + LOCAL)
```
Source: HYBRID
Execution time: 9890ms
Selected: TOTAL_GOALS OVER (83.8%)
Source of selection: ORACXPRED_LOCAL
Markets scored: 30 (15 MASTER + 15 LOCAL)
```

### Healthcheck
```json
{
  "master": {
    "status": "OK",
    "online": 9,
    "total": 9
  },
  "local": {
    "status": "AVAILABLE",
    "online": 7,
    "total": 7
  },
  "hybrid": {
    "status": "OK"
  }
}
```

---

## 🎯 Avantages de l'Architecture Hybride

### 1. **Performance Optimisée**
- Mode MASTER : 3s pour les requêtes rapides
- Mode HYBRID : 10s pour les analyses complètes
- Choix flexible selon le cas d'usage

### 2. **Meilleure Précision**
- MASTER : Classement automatique des providers
- LOCAL : Plus de données (Score League Enhanced)
- Fusion : Combinaison intelligente des deux

### 3. **Diversification**
- Smart Market Selector sur les marchés combinés
- Sélection aléatoire pondérée par qualité
- Anti-prévisibilité pour les bookmakers

### 4. **Robustesse**
- Fonctionne même si MASTER est offline (fallback sur LOCAL)
- Fonctionne même si LOCAL est lent (fallback sur MASTER)
- Gestion automatique des défaillances

---

## 🔌 Intégration dans fifa1.py

### Nouveaux Endpoints Admin

1. **`/admin/test-hybrid-master`**
   - Test du mode MASTER only (rapide)
   - Temps : ~3s
   - Usage : Requêtes rapides

2. **`/admin/test-hybrid-full`**
   - Test du mode HYBRID complet
   - Temps : ~10s
   - Usage : Analyses profondes

3. **`/admin/hybrid-health`**
   - Healthcheck du système hybride
   - Vérifie MASTER et LOCAL

### Fonction Helper

```python
from hybrid_prediction_engine import analyze_match_hybrid

result = analyze_match_hybrid(
    league="FC26. Penalty",
    home="Bayern Munich",
    away="Real Madrid",
    home_slug="bayern-munich",
    away_slug="real-madrid",
    odds_1x2={"1": 2.25, "X": 7.50, "2": 2.15},
    use_local=True  # True = HYBRID, False = MASTER only
)
```

---

## 📋 Recommandations d'Utilisation

### Pour l'UI Interactive
- Utiliser **Mode MASTER** (use_local=False)
- Temps de réponse acceptable (~3s)
- Expérience utilisateur fluide

### Pour la Génération de Coupons
- Utiliser **Mode HYBRID** (use_local=True)
- Plus de données disponibles
- Meilleure diversification
- Meilleure qualité des prédictions

### Pour les Analyses de fond
- Utiliser **Mode HYBRID** (use_local=True)
- Accès à Score League Enhanced
- Smart Market Selector sur plus de marchés
- Statistiques complètes

---

## 🔮 Évolutions Futures Possibles

1. **Cache Intelligent**
   - Mettre en cache les résultats MASTER
   - Réutiliser pour plusieurs requêtes
   - Réduire le temps de réponse

2. **Mode Adaptatif**
   - Choisir automatiquement MASTER ou HYBRID
   - Basé sur la charge du serveur
   - Basé sur le nombre de matchs à analyser

3. **A/B Testing**
   - Comparer les résultats MASTER vs HYBRID
   - Mesurer le taux de réussite
   - Optimiser automatiquement

4. **Fusion Pondérée**
   - Pondérer les résultats de MASTER et LOCAL
   - Basé sur la fiabilité historique
   - Adapter dynamiquement les poids

---

## 📝 Conclusion

L'architecture hybride offre le meilleur des deux mondes :

✅ **Rapidité** de ORACXPRED/MASTER (~3s)
✅ **Complétude** du moteur local (Score League Enhanced)
✅ **Diversification** du Smart Market Selector
✅ **Robustesse** avec fallback automatique
✅ **Flexibilité** avec deux modes de fonctionnement

**C'est maintenant un système de prédiction de niveau production très sophistiqué !** 🚀
