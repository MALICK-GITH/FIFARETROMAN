# Fiche technique — fournisseurs de prédiction et algorithme de consensus

Document de travail à transmettre au développeur chargé d’évaluer et de choisir l’algorithme de consensus le mieux adapté à ORACXPRED.

## 1. Fournisseurs actuellement intégrés

Les appels sont effectués côté serveur. Les secrets, s’il y en a pour d’autres services, doivent rester dans les variables d’environnement et ne jamais être envoyés au navigateur.

### Patterno

- **Base URL :** `https://pattern-match-finder.lovable.app/api/public/v1`
- **Prédiction :** `GET /predict?home={slug_domicile}&away={slug_exterieur}`
- **Résolution des noms :** `GET /teams?limit=500`, puis correspondance vers les slugs canoniques.
- **Profil d’équipe :** `GET /teams/{slug}`
- **Confrontations directes :** `GET /h2h?home={slug_domicile}&away={slug_exterieur}`
- **Ligues :** `GET /leagues`, puis `GET /leagues?slug={slug_ligue}`
- **Explication :** `POST /explain` avec `{ "home": "...", "away": "...", "question": "..." }`.
- **Données consommées par l’analyse :** probabilités 1X2, totaux, BTTS, scores exacts, buts attendus (`lambdaHome`, `lambdaAway`), échantillon et confiance. Les historiques d’équipes, le H2H et les statistiques de ligue servent de contexte complémentaire.
- **Notes :** Patterno renvoie certaines probabilités en pourcentage ; le consommateur actuel les divise par 100. Vérifier les unités à chaque changement de schéma.

### Score League IA

- **Endpoint :** `POST https://score-league-api.lovable.app/api/public/predict`
- **Corps envoyé :** `{ "league": "...", "home": "...", "away": "...", "lines": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5] }`.
- **Données consommées :** gagnant 1X2, double chance, totaux Over/Under, pair/impair, BTTS, score exact, buts attendus, modèle/ligue et reconnaissance des équipes.
- **Validation actuelle :** réponse rejetée si `winner` ou `totalGoals` est absent ou invalide.

### AI FIFA Guru

- **Endpoint :** `POST https://ai-fifa-guru.lovable.app/api/public/predict`
- **Corps envoyé :** `{ "Id": 0, "Success": true, "Value": [match], "explain": false }`. Le match reprend les champs disponibles du flux : `I`, `S`, `O1`, `O2`, `L`, `E` et `AE`.
- **Données consommées :** `predictions[0].markets` : 1X2, double chance, BTTS, totaux, parité, scores exacts, totaux par équipe et handicaps. Sont aussi lus les buts attendus, le modèle, l’explication, le H2H, les facteurs de confiance et les value bets.
- **Notes :** le code tolère certains anciens noms de champs (`matchWinner`, `totals`) en plus des noms actuels.

### ParityAI

- **Endpoint :** `GET https://fifa-ai-trainer.lovable.app/api/public/predict`
- **Paramètres :** `league`, `home`, `away`.
- **Données consommées :** dans `prediction`, résultats 1X2 et double chance, BTTS, lignes de buts, parité, score exact, buts attendus, version et taille d’échantillon du modèle.
- **Validation actuelle :** vérifier `prediction.result` et les probabilités présentes avant de les agréger.

### FURY X1

- **Endpoint par défaut :** `POST https://fury-insight-api.lovable.app/api/public/v1/predict`
- **Authentification :** aucune clé requise. L’appel doit fonctionner sans header `x-api-key`.
- **Corps envoyé :** `{ "source": "external_platform", "match": { ...evenement... } }`. L’événement transmet les clés disponibles parmi `I`, `S`, `O1`, `O2`, les IDs/logos, `L`, `LI`, `CN`, `CE`, `E` et `AE`. Si `E` manque, le backend extrait les sélections de `AE[].ME`.
- **Données consommées :** `prediction.marketMetrics` ou `marketMetrics`, et les champs structurés de secours tels que `prediction.1x2`, `overUnder`/`totals`, `btts`, `parity`, `exactScore`/`correctScore`. Les buts attendus, le modèle, l’échantillon et la qualité des données sont aussi lus.
- **Normalisation :** accepte une probabilité sous forme fractionnaire (`0.62`), pourcentage numérique (`62`) ou texte (`"62%"`). La normalisation doit rester bornée à `[0,1]`.
- **Réponse observée :** objet JSON avec `success`, `recognition`, `model`, `ensemble`, `prediction`, `marketMetrics`, `playablePicks`, `bettingOdds`, `confidence` et `dataQuality`. Valider `success === true` avant de marquer le fournisseur actif.

## 2. Algorithme de consensus actuellement en place

Dans `match_prediction_consensus.py`, les marchés sont normalisés par famille, ligne et sélection. Les probabilités fractionnaires et en pourcentage sont converties vers `[0,1]`, les lignes sont canonicalisées, et les distributions complètes d’issues mutuellement exclusives sont renormalisées par fournisseur. Un fournisseur qui ne donne qu’une partie d’une distribution 1X2 ou binaire n’est pas utilisé pour cette distribution. Pour chaque sélection d’un marché, le système calcule une **moyenne arithmétique simple** des fournisseurs ayant renvoyé une distribution exploitable.

Ensuite, chaque fournisseur vote pour sa sélection la plus probable dans chaque marché. Le système retient la sélection avec la plus grande probabilité moyenne, puis compte les accords des fournisseurs et calcule la cote juste (`1 / probabilité`). Une recommandation de consensus exige au moins deux fournisseurs ; les estimations individuelles restent consultables séparément. Les recommandations sous une cote juste de `1.50` sont filtrées.

La confiance fournie par une API est conservée comme métadonnée ; elle ne pondère pas actuellement la probabilité moyenne. Les marchés différents ne doivent jamais être fusionnés simplement parce qu’ils ont une probabilité similaire : la famille et la ligne doivent correspondre.

## 3. Points que le développeur doit évaluer

1. **Qualité historique par fournisseur et par marché :** mesurer les résultats passés avec des métriques probabilistes (Brier score, log loss, calibration), pas uniquement le taux de réussite.
2. **Pondération justifiée :** si une pondération est retenue, l’apprendre sur des données hors échantillon, séparément par famille de marché, et la régulariser pour éviter qu’un faible volume donne un poids excessif.
3. **Calibration :** vérifier que les probabilités annoncées comme 60 % gagnent réellement près de 60 % sur un volume suffisant ; calibrer sans utiliser de matchs futurs.
4. **Dépendance entre modèles :** plusieurs fournisseurs peuvent partager des données ou des méthodes. Mesurer leurs erreurs corrélées afin de ne pas compter cinq réponses semblables comme cinq preuves indépendantes.
5. **Cotes de marché :** comparer au besoin les probabilités agrégées aux cotes 888Starz sans marge, si les cotes sont disponibles et le calcul documenté. Distinguer probabilité du modèle, probabilité implicite et value bet.
6. **Données manquantes :** ne pas fabriquer de probabilité. Afficher « indisponible » lorsqu’un marché n’est pas fourni ; ne pas traiter l’absence de prédiction comme un vote contre.
7. **Score exact :** comparer les distributions complètes quand elles existent, contrôler leur somme et leur calibration. Ne pas mélanger les scores exacts avec les marchés 1X2/totaux comme s’ils étaient des choix interchangeables.
8. **Seuil d’affichage :** décider sur données mesurées du nombre minimal de fournisseurs et de la confiance requise. Exposer le nombre de modèles actifs et en accord, sans promettre de certitude.
9. **Robustesse :** timeouts par fournisseur, cache contrôlé, validation de schéma, suivi des erreurs et possibilité pour un seul endpoint indisponible de ne pas faire échouer tout le consensus.
10. **Traçabilité :** conserver pour chaque prédiction le match et son instantané de données, la version des réponses, les probabilités brutes, la méthode d’agrégation et le résultat final, afin de pouvoir auditer rétrospectivement.

## 4. Prompt prêt à transmettre au développeur

```text
Tu es développeur senior spécialisé en probabilités, calibration de modèles et systèmes Python de prédiction sportive.

Contexte : ORACXPRED reçoit les prédictions de cinq fournisseurs : Patterno, Score League IA, AI FIFA Guru, ParityAI et FURY X1. Les endpoints, payloads, schémas actuellement consommés, unités et limites sont documentés dans FICHE_FOURNISSEURS_ET_PROMPT_CONSENSUS.md. Le code d’intégration est dans match_prediction_consensus.py, prediction_apis.py et patterno_api.py. FURY X1 fonctionne sans clé.

Ta mission est de déterminer puis proposer l’algorithme de consensus le mieux adapté à ces données. Ne choisis pas une pondération arbitraire et ne suppose pas que le champ « confidence » d’une API représente sa précision réelle.

Travail demandé :
1. Auditer le code existant et les réponses réelles des cinq APIs ; documenter les schémas, unités, marchés réellement disponibles, champs manquants et différences de représentation.
2. Définir une normalisation canonique par marché, ligne, sélection et probabilité. Séparer correctement 1X2, totaux, BTTS, pair/impair, handicap, double chance et score exact.
3. Proposer une méthode de consensus comparant au minimum la moyenne simple actuelle, une moyenne pondérée et une approche calibrée. Pour chaque méthode, préciser ses hypothèses, avantages, limites et données nécessaires.
4. Construire l’évaluation sans fuite temporelle : apprentissage/calibration sur matchs antérieurs, test sur une période ultérieure, puis résultats séparés par fournisseur et par famille de marché. Mesurer Brier score, log loss, calibration, couverture, taux de sélection et rendement seulement comme métrique secondaire avec limites explicites.
5. Évaluer la corrélation entre fournisseurs et la taille des échantillons. Si les historiques disponibles ne suffisent pas, recommander de conserver une méthode simple et prudente plutôt que d’inventer des poids.
6. Définir les règles d’abstention : données invalides ou périmées, trop peu de fournisseurs indépendants, désaccord fort, probabilité mal calibrée ou marché non pris en charge. L’absence d’une sélection ne vaut jamais un vote négatif.
7. Pour les cotes, retirer la marge du bookmaker avant comparaison et séparer clairement probabilité estimée, cote juste, cote proposée et value estimée.
8. Proposer une sortie explicable indiquant recommandation, probabilité agrégée, nombre de fournisseurs contributeurs, niveau d’accord, incertitude, fraîcheur des données et raisons d’abstention.
9. Proposer un plan d’implémentation compatible avec l’architecture actuelle, les caches et les timeouts ; préserver le fonctionnement si un fournisseur échoue. Ne pas envoyer d’appel API depuis le navigateur et ne jamais exposer de secret.
10. Fournir une liste de modifications de code et une stratégie de validation avant de modifier le système. Ne pas prétendre qu’un algorithme garantit un gain ou une prédiction certaine.

Commence par un audit factuel du code et des données disponibles. Présente ensuite les options et leurs résultats mesurés, puis recommande la méthode la plus prudente compte tenu des preuves réellement disponibles.
```

## 5. Avertissement d’interprétation

Une prédiction reste une estimation probabiliste. Une forte probabilité ou un accord entre fournisseurs ne garantit pas l’issue d’un match. Il faut suivre les résultats sur la durée et publier les limites de l’évaluation.
