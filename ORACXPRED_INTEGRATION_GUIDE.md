# 🔌 Guide d'Intégration du Moteur ORACXPRED

Comment intégrer le moteur ORACXPRED amélioré dans votre projet FIFA Betting.

---

## 📦 Fichier Créé

`oracxpred_engine.py` - Moteur de consensus amélioré avec :
- ✅ SSL activé (requests)
- ✅ Logging structuré
- ✅ Cache intelligent (lru_cache)
- ✅ Parallélisation (ThreadPoolExecutor)
- ✅ 5 APIs de prédiction
- ✅ Algorithme de consensus avancé
- ✅ Détection de value bets

---

## 🚀 Intégration Rapide (3 étapes)

### Étape 1 : Ajouter dans fifa1.py

Au début de `fifa1.py`, ajoutez :

```python
from oracxpred_engine import analyze_match_oracxpred, OracxpredSystem
```

### Étape 2 : Créer un endpoint de test

Ajoutez ce route dans `fifa1.py` :

```python
@app.route("/admin/test-oracxpred")
def test_oracxpred():
    """Endpoint de test pour le moteur ORACXPRED"""
    if not session.get('user_id'):
        return redirect(url_for('login'))
    
    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403
    
    # Test avec un match réel
    result = analyze_match_oracxpred(
        home="Bayern Munich",
        away="Real Madrid",
        league="FIFA23. Penalty",
        home_slug="bayern-munich",
        away_slug="real-madrid",
        bookmaker_odds={"1": 2.25, "X": 7.50, "2": 2.15}
    )
    
    return jsonify(result)
```

### Étape 3 : Créer un endpoint de healthcheck

```python
@app.route("/admin/oracxpred-health")
def oracxpred_health():
    """Healthcheck des 5 APIs de prédiction"""
    if not session.get('user_id'):
        return redirect(url_for('login'))
    
    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403
    
    system = OracxpredSystem()
    health = system.run_healthcheck()
    
    return jsonify(health)
```

---

## 🎯 Utilisation dans les Routes Existantes

### Exemple : Remplacer l'analyse de match actuelle

Dans vos routes de match, remplacez :

```python
# ANCIEN CODE
from match_prediction_consensus import analyze_match
result = analyze_match(match_data)
```

Par :

```python
# NOUVEAU CODE
from oracxpred_engine import analyze_match_oracxpred

# Générer les slugs (vous pouvez utiliser votre système existant)
home_slug = generate_slug(match['home'])
away_slug = generate_slug(match['away'])

# Extraire les cotes du bookmaker
bookmaker_odds = {
    "1": match.get('odds_home'),
    "X": match.get('odds_draw'),
    "2": match.get('odds_away')
}

result = analyze_match_oracxpred(
    home=match['home'],
    away=match['away'],
    league=match['league'],
    home_slug=home_slug,
    away_slug=away_slug,
    bookmaker_odds=bookmaker_odds
)
```

---

## 📊 Format de Réponse

Le moteur retourne :

```json
{
  "match": {
    "home": "Bayern Munich",
    "away": "Real Madrid",
    "league": "FIFA23. Penalty"
  },
  "total_normalized_predictions": 35,
  "markets_analyzed": 12,
  "processing_time_ms": 17,
  "consensus": [
    {
      "family": "1X2",
      "line": null,
      "status": "CONSENSUS_REACHED",
      "top_selection": "1",
      "consensus_probability": 0.4267,
      "fair_odds": 2.34,
      "all_probabilities": {"1": 0.4267, "X": 0.1469, "2": 0.4263},
      "contributing_providers": ["Patterno", "AI FIFA Guru", "ParityAI", "FURY X1"],
      "effective_sample_size": 1.36,
      "disagreement_std": 0.0147,
      "confidence_interval": [0.01, 0.843],
      "expected_value": -3.99,
      "is_value_bet": false
    },
    {
      "family": "BTTS",
      "line": null,
      "status": "CONSENSUS_REACHED",
      "top_selection": "YES",
      "consensus_probability": 0.9421,
      "fair_odds": 1.06,
      "is_value_bet": false
    }
  ]
}
```

---

## 🔧 Fonction Helper pour Slugs

Si vous n'avez pas de système de slugs, ajoutez cette fonction :

```python
import re
import unicodedata

def generate_slug(name: str) -> str:
    """Génère un slug depuis un nom d'équipe"""
    normalized = unicodedata.normalize("NFKD", str(name or ""))
    plain = "".join(char for char in normalized if not unicodedata.combining(char))
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return slug
```

---

## 🎨 Affichage dans l'Interface

### Exemple HTML pour afficher les résultats

```html
<div class="oracxpred-results">
    <h3>Consensus ORACXPRED</h3>
    
    {% for market in consensus %}
    <div class="market-card">
        <h4>{{ market.family }} {% if market.line %}({{ market.line }}){% endif %}</h4>
        
        <div class="status {{ market.status }}">
            {{ market.status }}
        </div>
        
        {% if market.status == 'CONSENSUS_REACHED' %}
        <div class="prediction">
            <strong>Selection:</strong> {{ market.top_selection }}<br>
            <strong>Probabilité:</strong> {{ (market.consensus_probability * 100)|round(1) }}%<br>
            <strong>Cote Juste:</strong> {{ market.fair_odds }}<br>
            <strong>Intervalle:</strong> {{ (market.confidence_interval[0] * 100)|round(1) }}% - {{ (market.confidence_interval[1] * 100)|round(1) }}%<br>
            <strong>Providers:</strong> {{ market.contributing_providers|join(', ') }}<br>
            <strong>M_eff:</strong> {{ market.effective_sample_size }}
            
            {% if market.is_value_bet %}
            <div class="value-badge">VALUE BET (EV: {{ market.expected_value }}%)</div>
            {% endif %}
        </div>
        {% else %}
        <div class="abstention">
            <strong>Raison:</strong> {{ market.abstention_reason }}
        </div>
        {% endif %}
    </div>
    {% endfor %}
    
    <div class="metadata">
        <small>Traitement: {{ processing_time_ms }}ms | Prédictions: {{ total_normalized_predictions }}</small>
    </div>
</div>
```

---

## 🔄 Comparaison Système Actuel vs ORACXPRED

Vous pouvez créer un endpoint A/B test :

```python
@app.route("/admin/compare-predictions")
def compare_predictions():
    """Compare l'ancien et le nouveau système"""
    if not session.get('user_id'):
        return redirect(url_for('login'))
    
    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403
    
    match = request.args.get('match')
    
    # Ancien système
    old_result = analyze_match(match)
    
    # Nouveau système
    new_result = analyze_match_oracxpred(
        home=match['home'],
        away=match['away'],
        league=match['league'],
        home_slug=generate_slug(match['home']),
        away_slug=generate_slug(match['away']),
        bookmaker_odds=match.get('odds')
    )
    
    return jsonify({
        "old": old_result,
        "new": new_result,
        "differences": compare_results(old_result, new_result)
    })
```

---

## ⚙️ Configuration

### Variables d'environnement (optionnel)

Vous pouvez ajouter dans `.env` :

```bash
# Activer/désactiver le cache ORACXPRED
ORACXPRED_CACHE_ENABLED=true

# Timeout par défaut (secondes)
ORACXPRED_TIMEOUT=4.0

# Nombre de workers pour parallélisation
ORACXPRED_MAX_WORKERS=5
```

Puis modifier `oracxpred_engine.py` pour les lire.

---

## 🧪 Tests

### Test 1 : Healthcheck

```bash
curl http://localhost:5000/admin/oracxpred-health
```

### Test 2 : Analyse de match

```bash
curl http://localhost:5000/admin/test-oracxpred
```

### Test 3 : Comparaison

```bash
curl "http://localhost:5000/admin/compare-predictions?match=..."
```

---

## 📈 Monitoring

### Logs

Le moteur utilise Python logging. Configurez dans `fifa1.py` :

```python
import logging

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('oracxpred.log'),
        logging.StreamHandler()
    ]
)
```

### Métriques à surveiller

- Latence moyenne des APIs
- Taux de succès des requêtes
- Taille du cache (hits/misses)
- Temps de traitement total

---

## 🚨 Dépannage

### Problème : Score League IA échoue

**Cause** : Cache ne peut pas hasher une liste
**Solution** : Déjà corrigé dans la version actuelle

### Problème : Timeout fréquent

**Solution** : Augmenter le timeout dans `oracxpred_engine.py` :

```python
TIMEOUT = 6.0  # Au lieu de 4.0
```

### Problème : Trop de mémoire

**Solution** : Réduire la taille du cache :

```python
@lru_cache(maxsize=50)  # Au lieu de 100
```

---

## 🎯 Roadmap d'Intégration

### Phase 1 (Cette semaine)
- ✅ Moteur créé et testé
- ⏳ Ajouter endpoints de test
- ⏳ Tester sur quelques matchs

### Phase 2 (Semaine prochaine)
- ⏳ Intégrer dans les routes existantes
- ⏳ Tests A/B sur 50 matchs
- ⏳ Comparer les résultats

### Phase 3 (Semaine d'après)
- ⏳ Déploiement progressif (10% → 50% → 100%)
- ⏳ Monitoring des performances
- ⏳ Ajustements si nécessaire

---

## 📞 Support

Pour toute question sur l'intégration :
- Vérifiez les logs dans `oracxpred.log`
- Testez les endpoints de healthcheck
- Consultez les exemples de code ci-dessus

---

**Le moteur est prêt à être intégré ! Commencez par les endpoints de test pour valider le fonctionnement.**
