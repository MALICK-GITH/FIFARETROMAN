# ⚠️ ALERTE SÉCURITÉ CRITIQUE - Secrets Exposés

## 🔴 ACTIONS IMMÉDIATES REQUISES

### 1. Révoquez la clé API Bynara IMMÉDIATEMENT

**Clé exposée :** `[CLÉ RÉVOQUÉE À REMPLACER]`

**Action :**
1. Allez sur https://router.bynara.id/ ou votre dashboard Bynara
2. Révoquez cette clé immédiatement
3. Générez une nouvelle clé
4. Mettez à jour `production_config.json` avec la nouvelle clé

### 2. Changez le secret cron

**Secret actuel :** `MOON1234`

**Action :**
- Générez un secret long et complexe (32+ caractères)
- Mettez à jour dans `.env` : `TRACKING_CRON_SECRET=nouveau_secret`
- Mettez à jour dans `production_config.json`
- Mettez à jour vos cron jobs sur cron-job.org

### 3. Changez le secret Flask

**Secret actuel :** `oracxpred-secret-key-change-in-production-2024`

**Action :**
- Générez un nouveau secret : `python -c "import secrets; print(secrets.token_hex(32))"`
- Mettez à jour dans `.env` : `SECRET_KEY=nouveau_secret`
- Mettez à jour dans Render dashboard (Environment Variables)

### 4. Changez le mot de passe admin par défaut

**Identifiants par défaut :**
- Username: `admin`
- Password: `ADMIN_PASSWORD (variable d’environnement)`

**Action :**
- Connectez-vous en admin
- Changez immédiatement le mot de passe

---

## 📁 Fichiers Créés

### `production_config.json` (LOCAL SEULEMENT)
- Contient TOUTES les configurations et secrets
- **NE PAS COMMITTER** - déjà dans .gitignore
- À utiliser uniquement en local

### `production_config_example.json` (À COMMITTER)
- Contient les configurations SANS secrets
- Exemple pour référence
- Peut être commité sans risque

### `.gitignore` (MIS À JOUR)
- Ajouté : `production_config.json`
- Ajouté : `*config.json`
- Ajouté : `*_secrets.json`

---

## 🔐 Meilleures Pratiques

### 1. Secrets dans Environment Variables
Au lieu de stocker les secrets dans des fichiers JSON :

```bash
# .env (local)
DATABASE_URL=postgresql://user:password@host:5432/database
BYNARA_API_KEY=votre_clé
TRACKING_CRON_SECRET=votre_secret
SECRET_KEY=replace-with-a-random-secret-in-environment
```

### 2. Utiliser des services de secrets
- **Render** : Environment Variables
- **GitHub** : GitHub Secrets (pour CI/CD)
- **Local** : .env (jamais commité)

### 3. Rotation régulière des secrets
- Changez les clés API tous les 3-6 mois
- Changez les secrets après tout incident de sécurité
- Changez les mots de passe admin régulièrement

---

## 📊 Contenu de production_config.json

Le fichier contient :

✅ **Configurations publiques (OK à partager)**
- URLs des APIs
- Headers standards
- Timeout values
- Cache TTL
- Features list

❌ **Secrets (NE PAS PARTAGER)**
- Database password
- Bynara API key
- Cron secret
- Flask secret key

---

## 🚀 Actions à Faire Maintenant

1. ✅ Révoquer clé Bynara
2. ✅ Changer cron secret
3. ✅ Changer Flask secret
4. ✅ Changer mot de passe admin
5. ✅ Mettre à jour production_config.json avec nouveaux secrets
6. ✅ Mettre à jour .env
7. ✅ Mettre à jour Render Environment Variables
8. ✅ Mettre à jour cron-job.org avec nouveau secret

---

## 📞 Si vous avez besoin d'aide

Pour toute question sur la gestion des secrets :
- Consultez la documentation de chaque service
- Utilisez des générateurs de secrets forts
- Activez 2FA sur tous les comptes

---

**IMPORTANT : Ces actions sont critiques pour la sécurité de votre application.**
