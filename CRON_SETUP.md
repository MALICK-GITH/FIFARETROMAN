# 🕐 Configuration des Cron Jobs - Suivi Automatique des Matchs

Guide pour configurer les tâches planifiées qui permettront le suivi des matchs même quand personne n'est connecté.

---

## 🔐 Sécurité

Avant de configurer les cron jobs, vous devez définir une clé secrète :

### 1. Générer une clé secrète

```bash
# Sur Linux/Mac
openssl rand -hex 32

# Sur Windows (PowerShell)
[System.Web.Security.Membership]::GeneratePassword(32, 0)
```

### 2. Ajouter la clé au fichier .env

```bash
# .env
CRON_SECRET_KEY=votre_clé_secrète_générée_ici
```

### 3. Redémarrer l'application

```bash
# Arrêter l'application (Ctrl+C)
python fifa1.py
```

---

## 📡 Endpoints Cron Disponibles

### `/cron/health`
- **Fréquence**: Toutes les 5-10 minutes
- **But**: Vérifier que le système fonctionne
- **Méthode**: GET ou POST

### `/cron/sync-matches`
- **Fréquence**: Toutes les 5-10 minutes (pendant les heures de matchs)
- **But**: Synchroniser les matchs et générer des prédictions automatiques
- **Méthode**: GET ou POST

### `/cron/update-results`
- **Fréquence**: Toutes les 2-5 minutes (pendant les heures de matchs)
- **But**: Mettre à jour les résultats des matchs terminés
- **Méthode**: GET ou POST
- **Ordre des sources**: l'API résultats 888Starz d'abord (celle du bookmaker qui émet le coupon), puis FC Arena et la base externe en secours. Un match tranché par 888Starz n'est pas soumis aux secours dans le même passage.

### `/cron/fast-results`
- **Fréquence**: Toutes les 60 secondes (pendant les heures de matchs)
- **But**: Capturer plus finement la fin des matchs suivis (sélection ouverte ou watchlist)
- **Méthode**: GET ou POST
- **Note**: n'interroge le flux que si un match suivi approche de sa fin ; sinon la réponse est immédiate, sans appel réseau. L'heure ne choisit que la cadence — le score et la fin restent prouvés par le flux.
- **Ordre des sources**: identique à `/cron/update-results`, avec un budget plus court pour ne pas retarder le passage suivant.

### Ordre de règlement et retour arrière

Les deux crons de résultats appliquent la même préséance :

| Rang | Source | Rôle |
|---|---|---|
| 0 | API résultats 888Starz | source principale (bookmaker du coupon) |
| 1 | FC Arena | secours |
| 2 | base de résultats externe (`RESULTS_API_KEY`) | secours |

Une source de rang inférieur ne remplace jamais un score établi par une source
de rang supérieur : elle comble un trou, et tout désaccord part en revue. À rang
égal, le total le plus élevé reste la règle.

Le payload des deux crons porte `primary_source`, `settled_by_source` (compteur
par source) et `starz_results` (`status`, `open`, `proofs`, `budget_exceeded`,
`error`). `status` vaut `disabled` quand l'interrupteur est sur `legacy`.

Retour arrière, sans redéploiement : `SETTLEMENT_PRIMARY=legacy`. La valeur
`starz` (ou vide) est le défaut.


### `/cron/settle-pending`
- **Fréquence**: Toutes les 10-15 minutes
- **But**: Finaliser les prédictions en attente
- **Méthode**: GET ou POST

### `/cron/collect-matches`
- **Fréquence**: Toutes les 15-30 minutes
- **But**: Collecter les matchs depuis l'API externe
- **Méthode**: GET ou POST

### `/cron/cleanup`
- **Fréquence**: Une fois par jour (ex: 3h du matin)
- **But**: Nettoyer les données anciennes
- **Méthode**: GET ou POST

### `/cron/stats`
- **Fréquence**: Une fois par heure
- **But**: Statistiques de monitoring
- **Méthode**: GET

### `/cron/reconcile-engines`
- **Fréquence**: Toutes les 10-15 minutes
- **But**: Réconcilier automatiquement les prédictions des moteurs d'IA
- **Méthode**: GET ou POST
- **Note**: Met à jour le leaderboard et crée des duels entre moteurs

---

## 🌐 Configuration avec Services de Cron

### Option 1: cron-job.org (GRATUIT - Recommandé)

1. Allez sur https://cron-job.org/
2. Créez un compte gratuit
3. Cliquez sur "Create Cron Job"
4. Configurez chaque cron :

**Exemple pour /cron/sync-matches :**
```
Title: FIFA Sync Matches
URL: https://votre-domaine.com/cron/sync-matches?secret=VOTRE_SECRET_KEY
Execution times: Every 5 minutes
```

**Exemple pour /cron/update-results :**
```
Title: FIFA Update Results
URL: https://votre-domaine.com/cron/update-results?secret=VOTRE_SECRET_KEY
Execution times: Every 3 minutes
```

**Exemple pour /cron/fast-results :**
```
Title: FIFA Fast Results
URL: https://votre-domaine.com/cron/fast-results?secret=VOTRE_SECRET_KEY
Execution times: Every 1 minute
```

**Exemple pour /cron/cleanup :**
```
Title: FIFA Daily Cleanup
URL: https://votre-domaine.com/cron/cleanup?secret=VOTRE_SECRET_KEY
Execution times: Every day at 03:00
```

---

### Option 2: EasyCron

1. Allez sur https://www.easycron.com/
2. Créez un compte
3. Cliquez sur "Create Cron Job"
4. Configurez comme ci-dessus

---

### Option 3: SetCronJob

1. Allez sur https://www.setcronjob.com/
2. Créez un compte
3. Configurez les cron jobs

---

### Option 4: Cron de votre serveur (Linux crontab)

Si vous avez un serveur VPS ou dédié :

```bash
# Éditer le crontab
crontab -e

# Ajouter ces lignes (remplacez l'URL et la clé secrète)

# Synchroniser les matchs toutes les 5 minutes
*/5 * * * * curl "https://votre-domaine.com/cron/sync-matches?secret=VOTRE_SECRET_KEY"

# Mettre à jour les résultats toutes les 3 minutes
*/3 * * * * curl "https://votre-domaine.com/cron/update-results?secret=VOTRE_SECRET_KEY"

# Finaliser les prédictions toutes les 10 minutes
*/10 * * * * curl "https://votre-domaine.com/cron/settle-pending?secret=VOTRE_SECRET_KEY"

# Réconcilier les moteurs d'IA toutes les 15 minutes
*/15 * * * * curl "https://votre-domaine.com/cron/reconcile-engines?secret=VOTRE_SECRET_KEY"

# Collecter les matchs toutes les 15 minutes
*/15 * * * * curl "https://votre-domaine.com/cron/collect-matches?secret=VOTRE_SECRET_KEY"

# Nettoyage quotidien à 3h du matin
0 3 * * * curl "https://votre-domaine.com/cron/cleanup?secret=VOTRE_SECRET_KEY"

# Statistiques toutes les heures
0 * * * * curl "https://votre-domaine.com/cron/stats?secret=VOTRE_SECRET_KEY"
```

---

### Option 5: Cron sur Windows (Task Scheduler)

1. Ouvrir "Planificateur de tâches"
2. Créer une tâche de base
3. Action : Démarrer un programme
4. Programme : `curl`
5. Arguments : `"https://votre-domaine.com/cron/sync-matches?secret=VOTRE_SECRET_KEY"`
6. Déclencheur : Toutes les 5 minutes

---

## 📋 Configuration Recommandée

### Pendant les heures de matchs (week-end, soirées) :

| Endpoint | Fréquence | Heures |
|----------|-----------|--------|
| /cron/sync-matches | 5 min | 14h-00h |
| /cron/update-results | 3 min | 14h-00h |
| /cron/fast-results | 1 min | 14h-00h |
| /cron/settle-pending | 10 min | 14h-00h |
| /cron/collect-matches | 15 min | 14h-00h |

### En dehors des heures de matchs :

| Endpoint | Fréquence | Heures |
|----------|-----------|--------|
| /cron/sync-matches | 30 min | 00h-14h |
| /cron/update-results | 15 min | 00h-14h |
| /cron/settle-pending | 30 min | 00h-14h |
| /cron/collect-matches | 1 heure | 00h-14h |

### Tâches quotidiennes :

| Endpoint | Fréquence | Heure |
|----------|-----------|-------|
| /cron/cleanup | 1x/jour | 03:00 |
| /cron/stats | 1x/heure | Toute la journée |
| /cron/health | 1x/10 min | Toute la journée |

---

## ✅ Tester les Cron Jobs

Avant de configurer les cron jobs automatiques, testez manuellement :

```bash
# Test de santé
curl "https://votre-domaine.com/cron/health?secret=VOTRE_SECRET_KEY"

# Test de synchronisation
curl "https://votre-domaine.com/cron/sync-matches?secret=VOTRE_SECRET_KEY"

# Test de mise à jour des résultats
curl "https://votre-domaine.com/cron/update-results?secret=VOTRE_SECRET_KEY"
```

Réponse attendue :
```json
{
  "success": true,
  "timestamp": "2026-10-07T12:34:56.789",
  "matches_processed": 10,
  "predictions_saved": 3
}
```

---

## 🔍 Monitoring

### Vérifier les logs

Les cron jobs retournent des réponses JSON que vous pouvez logger :

```bash
# Avec cron-job.org, activez "Email on failure"
# Avec EasyCron, activez "Log Output"
```

### Endpoint de statistiques

```bash
curl "https://votre-domaine.com/cron/stats?secret=VOTRE_SECRET_KEY"
```

Réponse :
```json
{
  "success": true,
  "timestamp": "2026-10-07T12:34:56.789",
  "predictions": {
    "pending": 15,
    "won": 45,
    "lost": 20,
    "unknown": 5,
    "total": 85
  },
  "coupons": {
    "active": 8
  }
}
```

---

## ⚠️ Points Importants

1. **Ne partagez jamais votre clé secrète**
2. **Utilisez HTTPS** pour toutes les requêtes cron
3. **Surveillez les logs** pour détecter les erreurs
4. **Ajustez les fréquences** selon votre trafic
5. **Testez d'abord manuellement** avant d'automatiser

---

## 🐛 Dépannage

### Erreur "Unauthorized"

- Vérifiez que `CRON_SECRET_KEY` est défini dans `.env`
- Vérifiez que la clé dans l'URL correspond à celle dans `.env`
- Redémarrez l'application après avoir modifié `.env`

### Erreur "Failed to fetch matches"

- Vérifiez que `MATCH_API_URL` est correctement configuré
- Vérifiez que l'API externe est accessible
- Vérifiez les logs de l'application

### Les prédictions ne se mettent pas à jour

- Vérifiez que `/cron/update-results` s'exécute
- Vérifiez que les matchs sont bien terminés dans l'API
- Vérifiez les logs dans TrackingMatchResult

---

## 📞 Support

Pour toute question sur la configuration des cron jobs :
- Vérifiez les logs de l'application
- Testez les endpoints manuellement
- Consultez la documentation du service de cron choisi

---

**🎯 Une fois configuré, votre application suivra automatiquement les matchs 24/7, même quand personne n'est connecté !**
