# ORACXPRED Android

Application Android native connectée au serveur de production `https://fifaoracxpredorizon.onrender.com`. L’écran, les formulaires, la liste de matchs, le générateur de coupons, l’historique et la galerie sont des vues Android natives. L’app utilise les routes JSON du serveur Flask pour les données et l’authentification.

## Fonctions

- Connexion au compte Flask et conservation chiffrée des cookies d’authentification dans le Keystore Android.
- Flux de matchs en direct, génération de coupons, confirmation explicite avant l’utilisation d’un essai ou de crédits, et historique des coupons.
- Création native d’une image PNG pour un coupon. Les images sont sauvegardées dans le stockage privé de l’application (`files/gallery`) et visibles dans l’onglet Galerie. Aucun accès au stockage public n’est demandé.

## Build

Installer JDK 17 et Android SDK Platform 35, puis lancer depuis ce dossier :

```powershell
./gradlew.bat assembleDebug
```

L’APK debug installable se trouve sous `app/build/outputs/apk/debug/app-debug.apk`. Pour le Play Store, configurer une clé de signature de release et construire un APK/AAB signé.
