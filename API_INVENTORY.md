# 📡 Inventaire Complet des API Externes - FIFA Betting

Document répertoriant toutes les API externes utilisées dans le projet.

---

## 🎯 API de Données de Matchs (Source Principale)

### 1. **888Starz Live Feed** (API Matchs)
- **URL**: `https://starz-relay-dash.lovable.app/api/888/live`
- **Paramètres**: `?sports=85&count=40&lng=fr&country=96`
- **Méthode**: GET
- **Utilisation**: Récupération des matchs en temps réel
- **Fichiers**: `fifa1.py`, `cron_routes.py`
- **Headers requis**:
  - User-Agent: Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/139.0.0.0 Mobile Safari/537.36
  - Accept: application/json, text/plain, */*
  - Accept-Language: fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7
  - Cache-Control: public, max-age=5
  - Referer: https://888starz.bet/

#### Indicateurs handicap vérifiés dans le flux Relay

- `G=2` désigne le marché handicap asiatique.
- `T=7` sélectionne l'équipe domicile (`O1`) ; `T=8` sélectionne l'équipe extérieure (`O2`).
- `P` est la ligne signée du handicap et `C` la cote décimale réellement proposée.
- Il faut faire correspondre ensemble `G`, `T` et `P` pour retrouver une cote ; ne jamais déduire une cote d'un simple nom d'équipe.
- Si le moteur ne fournit pas la ligne `P`, le coupon doit signaler que le handicap n'est pas assez précis et ne pas afficher une cote réelle inventée.
- Pour « les deux équipes marquent », `G=19` avec `T=180` signifie Oui et `T=181` signifie Non ; `C` est la cote Relay à afficher avec l'indicateur `G/T`.
- Les totaux du match (`G=17/18`) doivent correspondre exactement à la ligne `P` et au côté `T` sélectionnés.
- Ne pas assimiler `G=62` à un total de buts individuel sans identifiant d'équipe : les entrées observées `T=13/14` ne distinguent pas `O1` et `O2`.
- Les cotes combinées historiques ne sont enregistrées comme réelles que si chaque sélection possède une cote Relay ; les cotes justes du modèle restent séparées.

---

## 🤖 API de Prédictions IA (7 fournisseurs)

### 2. **ORACXPRED/MASTER API**
- **URL**: `https://oracle-api-forecasts.lovable.app/api/public/v1/predict`
- **Méthode**: POST
- **Authentification**: Aucune clé requise
- **Version**: ORACX-RANK 2.0
- **Données consommées**: Consensus maître des 5 providers avec classement par fiabilité
- **Fichiers**: `oracxpred_engine.py`
- **Particularités**:
  - Classement automatique des providers par fiabilité (Score League IA = 93.86%, Patterno = 78.41%)
  - Statistiques historiques par ligue (177,694 matchs, 27 ligues)
  - Poids dynamiques basés sur la fiabilité²
  - Abstention automatique si désaccord > 12%
  - Détection de value bets intégrée
  - Healthcheck de 9 endpoints (incluant H2H, équipes, ligues)
- **Payload**: `{ "league": "FC26. Penalty", "home": "Bayern Munich", "away": "Real Madrid", "odds1x2": {"1": 2.25, "X": 7.5, "2": 2.15} }`

### 3. **Score League Enhanced API**
- **URL**: `https://score-league-api.lovable.app/api/public/predict`
- **Méthode**: POST
- **Authentification**: Aucune clé requise
- **Matchs d'entraînement**: ~181,000 (varie par ligue)
- **Données consommées**: 1X2, double chance, BTTS, totaux, parité, scores exacts (top 12)
- **Fichiers**: `oracxpred_engine.py`
- **Particularités**:
  - Support batch jusqu'à 50 matchs
  - Lignes personnalisables (over/under)
  - Modèle par ligue + modèle global de repli
  - Top 12 scores exacts les plus probables
- **Payload**: `{ "league": "Penalty", "home": "Arsenal", "away": "Barcelone", "lines": "7.5,8.5" }`

### 4. **FURY X1 API**
- **URL**: `https://fury-insight-api.lovable.app/api/public/v1/predict`
- **Méthode**: POST
- **Authentification**: Aucune clé requise
- **Précision 1X2**: 49.3%
- **Données consommées**: 1X2, double chance, BTTS, totaux, parité, scores exacts, totaux par équipe, handicaps
- **Fichiers**: `prediction_apis.py`, `match_prediction_consensus.py`
- **Payload**: `{ "source": "external_platform", "match": { I, S, O1, O2, L, LI, CN, CE, E, AE } }`

### 5. **AI FIFA Guru**
- **URL**: `https://ai-fifa-guru.lovable.app/api/public/predict`
- **Méthode**: POST
- **Authentification**: Aucune clé requise
- **Matchs d'entraînement**: 147,626
- **Données consommées**: 1X2, double chance, BTTS, totaux, parité, scores exacts, buts attendus, H2H, facteurs de confiance, value bets
- **Fichiers**: `prediction_apis.py`, `match_prediction_consensus.py`
- **Payload**: `{ "Id": 0, "Success": true, "Value": [match], "explain": false }`

### 6. **ParityAI**
- **URL**: `https://fifa-ai-trainer.lovable.app/api/public/predict`
- **Méthode**: GET
- **Authentification**: Aucune clé requise
- **Précision 1X2**: 53.2%
- **Données consommées**: 1X2, double chance, BTTS, lignes de buts, parité, score exact, buts attendus
- **Fichiers**: `prediction_apis.py`, `match_prediction_consensus.py`
- **Paramètres**: `league`, `home`, `away`

### 7. **Score League IA**
- **URL**: `https://score-league-api.lovable.app/api/public/predict`
- **Méthode**: POST
- **Authentification**: Aucune clé requise
- **Données consommées**: Gagnant 1X2, double chance, totaux Over/Under, pair/impair, BTTS, score exact, buts attendus, modèle/ligue, reconnaissance des équipes
- **Fichiers**: `match_prediction_consensus.py`
- **Payload**: `{ "league": "...", "home": "...", "away": "...", "lines": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5] }`

### 8. **Patterno API** (Données Historiques)
- **Base URL**: `https://pattern-match-finder.lovable.app/api/public/v1`
- **Endpoints**:
  - `GET /predict?home={slug}&away={slug}` - Prédiction basée sur historique
  - `GET /teams?limit=500` - Index des équipes
  - `GET /leagues` - Index des ligues
  - `GET /h2h?home={slug}&away={slug}` - Head-to-Head
  - `GET /teams/{slug}` - Détails équipe
  - `POST /explain` - Explication IA
- **Méthode**: GET/POST
- **Authentification**: Aucune clé requise
- **Cache**: 3-6 heures (configuré dans le code)
- **Fichiers**: `patterno_api.py`, `match_prediction_consensus.py`

---

## 🖼️ API de Logos et Images

### 9. **Logo Shield Buddy**
- **URL**: `https://logo-shield-buddy.lovable.app/api/logo`
- **Méthode**: GET
- **Utilisation**: Récupération des logos d'équipes
- **Fichiers**: `fifa1.py`

### 10. **888Starz Assets** (Images Directes)
- **Base URL**: `https://888starz.bet/sfiles/{folder}/{filename}`
- **Méthode**: GET
- **Utilisation**: Logos de ligues, images de sports
- **Headers requis**:
  - Accept: image/avif,image/webp,image/png,image/*,*/*;q=0.8
  - User-Agent: Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/139.0.0.0 Mobile Safari/537.36
  - Referer: https://888starz.bet/
- **Fichiers**: `fifa1.py`

---

## 🤖 API IA Assistant (OpenAI-compatible)

L'assistant essaie les fournisseurs dans cet ordre : Bynara, DevX MiniModel, DevX Render.
Un fournisseur dont la clé est vide est ignoré ; le suivant prend le relais en cas d'échec.

### 11. **Bynara Router API**
- **URL**: `https://router.bynara.id/v1`
- **Modèle**: `laguna-s-2.1`
- **Méthode**: POST
- **Authentification**: Clé API requise (`BYNARA_API_KEY`)
- **Utilisation**: Assistant IA pour génération de contenu/prédictions
- **Variables**: `BYNARA_API_KEY`, `BYNARA_API_BASE`, `BYNARA_MODEL`
- **Fichiers**: `assistant_routes.py`, `.env.example`

### 11b. **DevX MiniModel API** (secours)
- **URL**: `https://devx-minimodel-apis.vercel.app/v1`
- **Modèle**: `openai-fast`
- **Authentification**: `DEVX_MINIMODEL_API_KEY`
- **Variables**: `DEVX_MINIMODEL_API_KEY`, `DEVX_MINIMODEL_API_BASE`, `DEVX_MINIMODEL_MODEL`
- **Fichiers**: `assistant_routes.py`, `.env.example`

### 11c. **DevX Render API** (secours)
- **URL**: `https://aimodelapi.onrender.com/v1`
- **Modèle**: `dev-x`
- **Authentification**: `DEVX_RENDER_API_KEY`
- **Variables**: `DEVX_RENDER_API_KEY`, `DEVX_RENDER_API_BASE`, `DEVX_RENDER_MODEL`
- **Fichiers**: `assistant_routes.py`, `.env.example`

---

## 📱 API Communication

### 12. **WhatsApp API**
- **URL**: `https://wa.me/{number}?text={message}`
- **Méthode**: GET (redirection)
- **Utilisation**: Contact WhatsApp pour ventes de prédictions
- **Fichiers**: `fifa1.py`
- **Paramètres**: Numéro de téléphone, message pré-rempli

---

## 📊 API Statistiques & Analytics

### 13. **Chart.js CDN**
- **URL**: `https://cdn.jsdelivr.net/npm/chart.js`
- **Méthode**: GET
- **Utilisation**: Bibliothèque JavaScript pour graphiques
- **Fichiers**: `fifa1.py` (template HTML)

### 14. **Flaticon Icons**
- **URL**: `https://cdn-icons-png.flaticon.com/512/197/197604.png`
- **Méthode**: GET
- **Utilisation**: Icône favicon
- **Fichiers**: `fifa1.py`

---

## 📱 Services Telegram

### 14. **Telegram Contact**
- **URL**: `https://t.me/Roidesombres225`
- **Utilisation**: Inbox Telegram support
- **Fichiers**: `fifa1.py`

### 14. **Telegram Channel**
- **URL**: `https://t.me/SOLITAIREHACK`
- **Utilisation**: Canal Telegram principal
- **Fichiers**: `fifa1.py`

---

## 📋 Résumé par Catégorie

### API de Données (2)
1. 888Starz Live Feed - Matchs en temps réel
2. Patterno API - Données historiques

### API de Prédictions IA (5)
1. FURY X1 - Prédictions avancées
2. AI FIFA Guru - 147K matchs entraînés
3. ParityAI - 53.2% précision
4. Score League IA - Analyses de ligues
5. Bynara Router - Assistant IA

### API de Médias (2)
1. Logo Shield Buddy - Logos équipes
2. 888Starz Assets - Images/logos

### API Communication (2)
1. WhatsApp API - Contact clients
2. Telegram - Support & canal

### CDN & Ressources (2)
1. Chart.js CDN - Graphiques
2. Flaticon - Icônes

---

## 🔧 Configuration Requise

### Variables d'Environnement (.env)

```bash
# API Matchs
MATCH_API_URL=https://starz-relay-dash.lovable.app/api/888/live?sports=85&count=40&lng=fr&country=96

# API IA Assistant
BYNARA_API_KEY=votre_clé_ici
BYNARA_API_BASE=https://router.bynara.id/v1
BYNARA_MODEL=laguna-s-2.1

# API Prédictions (optionnel - URLs par défaut dans le code)
FURY_X1_API_URL=https://fury-insight-api.lovable.app/api/public/v1/predict
```

---

## ⚠️ Points d'Attention

### API Sans Authentification (9/14)
La plupart des API de prédiction ne nécessitent pas de clé :
- FURY X1 ✅
- AI FIFA Guru ✅
- ParityAI ✅
- Score League IA ✅
- Patterno API ✅
- Logo Shield Buddy ✅
- 888Starz Assets ✅
- WhatsApp ✅
- Telegram ✅

### API Avec Authentification (1)
- Bynara Router API (BYNARA_API_KEY requis)

### API Statiques/Publics (4)
- Chart.js CDN
- Flaticon
- Telegram (réseaux sociaux)
- WhatsApp (redirection)

---

## 🚀 Dépendances Réseau

### API Critiques (Application ne fonctionne pas sans)
1. **888Starz Live Feed** - Source principale des matchs
2. **Patterno API** - Contexte historique des équipes

### API Importantes (Fonctionnalités avancées)
3. **FURY X1** - Prédictions
4. **AI FIFA Guru** - Prédictions
5. **ParityAI** - Prédictions
6. **Score League IA** - Prédictions

### API Optionnelles (Fonctionnalités secondaires)
7. **Logo Shield Buddy** - Logos (fallback disponible)
8. **888Starz Assets** - Images (fallback disponible)
9. **Bynara** - Assistant IA (optionnel)
10. **WhatsApp** - Contact clients (optionnel)

### CDN (Frontend uniquement)
11. **Chart.js** - Graphiques
12. **Flaticon** - Icônes

---

## 📊 Statistiques

- **Total API**: 14
- **API avec authentification**: 1 (7%)
- **API sans authentification**: 9 (64%)
- **CDN/Ressources statiques**: 4 (29%)
- **API de prédictions**: 5 (36%)
- **API de données**: 2 (14%)

---

## 🔍 Monitoring Recommandé

### À Surveiller (Toutes les 5 min)
- 888Starz Live Feed (cron/update-results)
- FURY X1
- AI FIFA Guru
- ParityAI

### À Surveiller (Toutes les 15 min)
- Score League IA
- Patterno API

### À Surveiller (Toutes les heures)
- Logo Shield Buddy
- 888Starz Assets

---

**Document généré automatiquement - Mise à jour requise si de nouvelles API sont ajoutées.**
