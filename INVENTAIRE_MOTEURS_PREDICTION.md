# Inventaire des moteurs de prédiction — 12 novembre 2026

Document de travail vérifié sur le code et sur les services en direct le 2026-11-12.
Chaque chiffre de couverture provient d'un appel réel ; chaque règle provient du code, pas d'une supposition.

---

## Verdict

Sept services de prédiction externes sont branchés quelque part dans le dépôt, mais **trois seulement travaillent en production** : le consensus maison (« Rapide »), le moteur ORACXPRED (« Précis ») et Pitch Oracle seul. Le MASTER n'est appelé que par un écran de test admin. Le moteur hybride et le Smart Market Selector sont des diagnostics. Les cinq modules de prédiction locaux, importés par personne, ont été **archivés le 2026-11-12** dans `archive/moteurs_inactifs_2026-11-12/`.

La vraie richesse n'est pas le nombre de modèles, c'est la **règle de reconnaissance** : chaque service répond toujours, même quand il ne connaît pas les équipes, avec une distribution générique identique d'un match à l'autre. Le code sait détecter cela et écarte le fournisseur du quorum. C'est la protection la plus précieuse de tout le dispositif.

---

## 1. Carte d'ensemble

| Moteur | Ce qu'il interroge | Où il sert | Statut |
|---|---|---|---|
| **Rapide · APIs** (`old`) | 6 fournisseurs en parallèle | page match, coupons, Auto (dernier recours) | **production** |
| **Précis** (`oracxpred`) | 5 fournisseurs + consensus pondéré | coupons, Auto (2ᵉ) | **production** |
| **Pitch Oracle** (`pitch`) | 1 service, 4 marchés | coupons, Auto (1ᵉʳ si preuve), bloc détaillé page match | **production** |
| **MASTER** (`master`) | oracle-api-forecasts | coupons (choix manuel), tests admin | branché, jamais automatique |
| **Hybride** | MASTER + moteur local | `/admin/test-hybrid-*` | diagnostic |
| **Smart Market Selector** | sélection de marché | `/admin/test-smart-selector` | diagnostic |
| **ORACXPRED/MASTER API** | 5 fournisseurs | via `master` et `hybride` | service externe |
| Moteurs locaux (7 modules) | heuristiques Python | nulle part | **archivés** |

---

## 2. Les sept services externes

### 2.1 Patterno — l'historique avant la statistique

- **URL** : `https://pattern-match-finder.lovable.app/api/public/v1` · GET `/predict?home={slug}&away={slug}`
- **Auth** : aucune · **Cache** : 300 s côté client, index équipes/ligues plus long
- **Ce qu'il donne** : issues 1X2, totaux 1,5 à 4,5, BTTS, scores exacts, lambdas (buts attendus), taille d'échantillon, confiance
- **Couverture mesurée** : 27 ligues publiées
- **Notre usage** : quorum 1X2, totaux, BTTS, score exact ; lambdas pour la moyenne des buts attendus ; bouton « demander une explication » (`POST /explain`)
- **Reconnaissance** : exige `prediction.sample > 0`, sinon « aucun historique pour ces équipes » et le fournisseur est retiré du quorum
- **Limite** : c'est un modèle de fréquence, pas de forme. Sans historique croisé, il ne dit rien — et le dit honnêtement.

### 2.2 Score League IA — le plus large

- **URL** : `https://score-league-api.lovable.app/api/public/predict` · POST
- **Payload utilisé** : `{league, home, away, lines:[1.5 … 9.5]}` ; le service accepte aussi un batch de 50 matchs (non utilisé)
- **Ce qu'il donne** : 1X2, double chance, totaux, parité, BTTS, score exact (top 12), buts attendus, modèle de ligue utilisé
- **Couverture mesurée** : 21 ligues ; 15 marchés valides sur un contrôle MASTER, latence ~507 ms
- **Notre usage** : quorum sur tous les marchés sauf handicap ; `leagueModelUsed` pour savoir si le modèle de ligue a servi ou si c'est le modèle global
- **Reconnaissance** : `knownTeams.home` **et** `knownTeams.away` obligatoires
- **À savoir** : avec un libellé de ligue inconnu, il bascule silencieusement sur son modèle global. Le mapping de ligues (`league_model_map.py`) existe pour éviter exactement cela.

### 2.3 FIFA Guru — le plus explicite

- **URL** : `https://ai-fifa-guru.lovable.app/api/public/predict` · POST
- **Payload** : `{Id:0, Success:true, Value:[événement 888], explain:false}` — il reçoit l'événement du flux, pas seulement des noms
- **Ce qu'il donne** : 1X2, double chance, BTTS, totaux, parité, score exact, totaux par équipe, handicaps, buts attendus, H2H, facteurs de confiance, **value bets avec cotes**
- **Couverture mesurée** : 27 ligues ; 13 marchés valides, latence ~487 ms
- **Notre usage** : tout ce qui précède ; ses value bets sont les seuls, avec Pitch Oracle, à arriver déjà calculés
- **Reconnaissance** : `teams.home.matched` + `samples > 0` des deux côtés
- **À savoir** : c'est le fournisseur dont le contrat est le plus riche — et le plus fragile, puisqu'il dépend de la forme exacte de l'événement transmis.

### 2.4 ParityAI — le seul qui publie du live

- **URL** : `https://fifa-ai-trainer.lovable.app/api/public/predict` · **GET** avec `?league&home&away`
- **Endpoint annexe non utilisé** : `/api/public/live?minMargin=0.05` — value bets en direct
- **Ce qu'il donne** : 11 marchés valides, latence ~489 ms ; 1X2, double chance, BTTS, totaux, parité, score exact, buts attendus
- **Couverture** : pas de catalogue public — il est validé sur sa propre réponse
- **Reconnaissance** : `matched.home`, `matched.away` **et** `matched.league`
- **Limite** : son endpoint live est une capacité inexploitée (voir §11).

### 2.5 FURY X1 — distinct de « FURY X ONE »

- **URL** : `https://fury-insight-api.lovable.app/api/public/v1/predict` · POST `{source:"external_platform", match:{…}}`
- **Ce qu'il donne** : 15 marchés valides, latence ~377 ms, scores, totaux par équipe, handicaps, `dataQuality.formatMatch`
- **Couverture mesurée** : 27 profils de ligue
- **Reconnaissance** : refus si `formatMatch ≠ exact` — un modèle standard à la place du modèle de ligue ne décrit pas le match
- **Piège de nommage** : la documentation reçue le 2026-11-12 s'intitule « FURY X ONE » mais décrit `pitch-oracle-match-lab`. Ce sont deux services différents ; ne jamais fusionner les deux.

### 2.6 Pitch Oracle — le seul qui publie sa propre preuve

- **URL** : `https://pitch-oracle-match-lab.lovable.app/api/public/v1` · GET `/health`, `/leagues`, `/metrics` ; POST `/predict`
- **Auth** : aucune · **Limite** : 120 requêtes/min/IP · **CORS** : ouvert
- **Payload** : `{league, home_team, away_team, odds:{1x2, over_under, pair_impair, exact_scores}}`
- **Ce qu'il donne** : 1X2, total, pair/impair, score exact ; `available`, `reliable`, `source` par marché ; backtest (p-value, précision modèle vs référence, MAE pour le total) ; `edge` et `value` pour chaque cote fournie
- **Couverture mesurée** : **38 ligues**, la plus large du lot
- **Notre cache** : santé 5 min, catalogues 6 h, prédiction 120 s — largement sous la limite
- **Reconnaissance** : `status = ok` **et** `history.home_matches > 0` et `away_matches > 0`
- **Preuve** : `reliable` n'est vrai que si le backtest est significatif (p < 0,05 en classification, borne basse de l'intervalle > 0 pour le total). Le routeur coupon exige cette preuve, pas seulement la déclaration.
- **Vérifié le 2026-11-12** : `odds.over_under` et `odds.pair_impair` sont acceptés et renvoient `over_pick`/`under_pick` avec edge et value. Une seule cote ≤ 1 ou ≥ 10 000 fait répondre **400 sur toute la requête**.

### 2.7 ORACXPRED/MASTER — un consensus de consensus

- **URL** : `https://oracle-api-forecasts.lovable.app/api/public/v1` · POST `/predict`
- **Payload** : `{league, home, away, odds1x2}` ; réponse : `markets[]`, `providers[]`, `correlation`, `recommendations`, `correctScores`
- **Mesuré le 2026-11-12** : version `ORACX-RANK 2.0`, 9/9 contrôles en ligne, 15 marchés sur un contrôle, 47 ms
- **Pondération observée** : Score League 0,214 · FURY 0,208 · Parity 0,199 · Guru 0,198 · Patterno 0,180 (proportionnelle à leur fiabilité déclarée, 0,84 à 0,95)
- **Corrélation observée** : ρ̄ = 0,83, fournisseurs effectifs 1,16 — cinq modèles très corrélés valent à peine plus d'un
- **Notre usage** : choix manuel du moteur coupon ; jamais retenu par Auto (« un fournisseur rapide, pas un second avis »)
- **À savoir** : MASTER n'inclut pas Pitch Oracle. Ses cinq sources sont les cinq autres.

---

## 3. Le consensus maison — « Rapide · APIs »

`analyze_match()` dans `match_prediction_consensus.py`.

- **Six fournisseurs** interrogés en parallèle (thread pool de 8), timeout 12 s chacun.
- Chaque fournisseur est **filtré par reconnaissance** avant d'entrer dans le quorum ; ses lignes sont retirées sinon.
- Les probabilités sont **moyennées** par marché et par sélection (pas de pondération par fiabilité).
- Une sélection n'est retenue que si : **au moins 2 fournisseurs** la choisissent comme meilleure issue **et** cote juste ≥ **1,50**.
- Cache mémoire **180 s**, clé = identifiant + équipes + ligue + cotes du flux.
- Sorties : recommandations, probabilités par marché, buts attendus par fournisseur, picks par fournisseur (4 max), bloc Pitch Oracle détaillé, provenance horodatée.

**Point précieux** : le consensus ne fusionne que ce qui est comparable. `_market_key()` ramène « Total », « Over/Under », « Total de buts » sur la même clé et normalise « 1/X/2 », « home/draw/away », « pair/impair », « 2:1/2-1 ». Sans cette normalisation, chaque fournisseur voterait dans son propre silo.

---

## 4. Le moteur ORACXPRED — « Précis »

`oracxpred_engine.py`.

- **Cinq clients** : Patterno, Score League, Guru, Parity, FURY (Pitch Oracle absent).
- **Formule** : moyenne simple des probabilités par marché, puis normalisation (somme = 1).
- **Quorum** : minimum 2 fournisseurs, sinon `INSUFFICIENT_QUORUM`.
- **Abstention** : écart-type moyen > **15 %** → `HIGH_DISAGREEMENT`, aucune sélection.
- **Corrélation supposée** : ρ = 0,65 (constante du code ; MASTER mesure 0,83 en réel).
- **Fournit** : cote juste, intervalle de confiance à 95 %, taille effective d'échantillon, value bet si EV ≥ 3 %.
- **Cache** : `lru_cache` par signature d'appel (100 entrées), timeout 4 s par service.

**À savoir** : ce moteur n'utilise pas les mêmes poids que MASTER. Deux « consensus » coexistent donc avec deux mathématiques différentes ; leurs probabilités ne sont pas comparables ligne à ligne.

---

## 5. MASTER et l'hybride

- `analyze_for_coupon(engine="master")` appelle `OracxpredMasterClient.predict()` et ne garde que les marchés `CONSENSUS`.
- `hybrid_prediction_engine.py` combine MASTER et le moteur ORACXPRED local, avec un sélecteur de marché. **Il n'est appelé que par `/admin/test-hybrid-master`, `/admin/test-hybrid-full` et `/admin/hybrid-health`.**
- Le Smart Market Selector (`smart_market_selector.py`, 399 lignes) n'est appelé que par `/admin/test-smart-selector`.
- Conclusion : ces deux briques sont des **outils de diagnostic**, pas des moteurs de production. Les présenter comme actifs serait faux.

---

## 6. Le routeur de coupon et le mode Auto

`coupon_engine_router.py`.

- **Quatre moteurs nommés** : Rapide · APIs, ORACXPRED, ORACXPRED/MASTER, Pitch Oracle.
- **Ordre Auto** : Pitch Oracle **si** une preuve backtest existe sur le marché demandé → ORACXPRED → Rapide. MASTER est exclu par construction.
- **Admissibilité** : quorum (2 fournisseurs ou 1 source prouvée) + seuil de probabilité + marché du filtre + pas de doublon de total dans la même ligue.
- **Doublon de total** : « Plus de 13,5 » répété sur trois matchs d'une même ligue n'est pas trois informations, c'est une seule affirmation déguisée. Le routeur le refuse — précieux pour ne pas multiplier un risque unique dans un combiné.
- **Classement** : quand la source apporte sa propre preuve, la jambe est jugée sur l'edge réel (probabilité − 1/cote), pas sur la probabilité brute.
- **Explication** : chaque analyse porte ce qui a été essayé (`auto_attempts`) et pourquoi (`auto_reason`) ; un refus est donc justifiable sans deviner.

---

## 7. Moteurs locaux archivés

Vérifié par recherche d'imports le 2026-11-12 : aucun fichier de production ne les importait, seuls leurs propres tests les référençaient. Les modules **et leurs tests** ont été déplacés dans `archive/moteurs_inactifs_2026-11-12/`, avec un README de restauration.

| Module | Contenu |
|---|---|
| `systeme_prediction_simple.py` (1 143 l.) | classe `SystemePredictionQuantique`, heuristiques |
| `systeme_prediction_quantique.py` (838 l.) | même classe, variante |
| `systeme_alternatifs_avance.py` (309 l.) | paris alternatifs |
| `maitre_pronostics.py` (302 l.) | « Maître des pronostics » |
| `bots_alternatifs.py` (308 l.) | cinq systèmes alternatifs |
| `prediction_apis.py` (506 l.) | ancienne façade des 4 APIs |
| `ai_models_manager.py` (194 l.) | sauvegarde/chargement de modèles, jamais utilisée |

`fifa1.py` gardait `PREDICTION_APIS_AVAILABLE = False` : le chemin de l'ancienne façade était déjà fermé. Ses deux messages de repli « INSTALLER prediction_apis.py » ont été corrigés en « MOTEUR HISTORIQUE RETIRÉ » pour ne pas renvoyer vers un fichier absent.

Ce n'est pas neutre : ces fichiers totalisaient ~3 600 lignes qui ressemblaient à des moteurs et faussaient toute lecture du système.

---

## 8. Sources de données et de résultats (hors prédiction, mais critiques)

| Source | URL | Rôle | Auth |
|---|---|---|---|
| Flux 888Starz | `starz-relay-dash.lovable.app/api/888/live` | matchs, scores, cotes réelles (G/T/P), logos | aucune |
| Résultats Patterno | `matchscore-pattern-finder.lovable.app/api/public/v1/matches` | preuve de fin de match (VERITAS) | **clé API** (embarquée, remplaçable par `RESULTS_API_KEY`) |
| FC Arena | `fc-matchday-atlas.lovable.app/api/public` | 2ᵉ preuve de fin + historique/forme | aucune |
| Logos | `logo-shield-buddy.lovable.app/api/logo` | écussons | aucune |

**Point précieux** : les cotes sont lues dans le flux (identifiant de groupe, type T, ligne P, cote C). Aucune cote n'est inventée : sans prix réel, il n'y a ni edge ni value, et le code l'assume dans chaque module.

---

## 9. Informations précieuses vérifiées

1. **La reconnaissance de match est le filtre le plus important.** Les six services répondent toujours ; sans `fixture_recognition()`, un modèle générique pourrait gagner un quorum à lui seul.
2. **Les catalogues ne sont pas interchangeables** : 21 ligues (Score League), 27 (Guru, FURY, Patterno), 38 (Pitch Oracle). Envoyer un libellé choisi ailleurs déclenche un modèle global silencieux. `league_model_map.py` traduit français ↔ anglais et ne laisse passer que les libellés publiés.
3. **Pitch Oracle est le seul à publier sa preuve** et le seul dont le refus est explicite (404 sur ligue non entraînée).
4. **`odds.over_under` et `odds.pair_impair` fonctionnent** chez Pitch Oracle (test du 2026-11-12) ; nous n'envoyons aujourd'hui que 1X2 et scores exacts.
5. **Une seule cote invalide** (≤ 1 ou ≥ 10 000) fait tomber **toute** la prédiction Pitch Oracle en 400. `odds_payload()` écarte désormais les deux bornes.
6. **Formats de score** : `2:1` et `2-1` sont équivalents chez Pitch Oracle.
7. **Cinq modèles très corrélés** : MASTER mesure ρ̄ = 0,83, soit 1,16 fournisseur effectif pour 5 actifs. Le consensus maison, lui, traite les six votes comme indépendants — la confiance affichée est donc optimiste par construction.
8. **MASTER n'est jamais automatique** : un seul fournisseur rapide n'est pas un second avis.
9. **Délais** : 4 s (ORACXPRED), 10–12 s (MASTER, Pitch, consensus), 8 s (catalogues). Un service lent ne bloque pas les autres (thread pool), mais il fait attendre la réponse complète.
10. **Caches** : 180 s (consensus), 120 s (Pitch), 5–6 h (catalogues, santé). C'est ce qui garde Pitch Oracle sous les 120 req/min malgré six analyses concurrentes.
11. **Deux « consensus » différents** coexistent (moyenne simple vs pondération par fiabilité) : ne pas comparer leurs probabilités sans le dire.
12. **`API_INVENTORY.md` est périmé** : il annonce cinq fournisseurs, des précisions (93,86 %, 78,41 %) et des contrats qui ne correspondent plus au code. Il ne faut pas s'y fier.
13. **Mesure réelle du 2026-11-12, six matchs du flux (un par ligue), chemin de production** : 5,67 fournisseurs exploitables sur 6 en moyenne, en 4 secondes au total. Patterno, Score League, Guru, FURY et Pitch Oracle ont répondu 6/6 ; **ParityAI seulement 4/6** — écarté sur « FC 26. Championship d'Angleterre » et « FC 26. Ligue des champions » pour équipes ou ligue non reconnues. C'est exactement le cas que `fixture_recognition()` est censé intercepter.

---

## 10. Ce qui reste inexploité

- **Edge pair/impair chez Pitch Oracle** : les cotes existent dans le flux, le service sait calculer l'edge, on n'envoie rien.
- **Edge total par le service** : testé et fonctionnel ; nous le recalculons localement avec la même formule, parce que les lignes affichées sont choisies après la réponse du modèle. Le commentaire de code qui prétendait le contraire est corrigé.
- **`/api/public/live` de ParityAI** : value bets en direct, jamais appelé.
- **Batch Score League (50 matchs)** : jamais utilisé — pourtant le moyen le plus propre de précharger un coupon entier en un appel.
- **MASTER comme second avis** : aujourd'hui un choix manuel ; rien n'exploite ses recommandations enrichies (`correctScores`, `leaguePrior`).
- **`/embed` de Pitch Oracle** : iframe prête, inutile tant que la page match fait mieux.
- **Modèles locaux** : aucun fichier sérialisé sur disque ; la brique `ai_models_manager` n'a jamais servi et est archivée.

---

## Toi / moi

**Moi** : les deux erreurs factuelles sont corrigées — le commentaire de `total_edges()` dit désormais la vérité, et `odds_payload()` écarte les cotes ≥ 10 000 pour qu'une seule valeur aberrante ne fasse plus tomber tout Pitch Oracle en 400. Les sept modules morts et leurs six tests sont archivés avec un README de restauration.

**Toi** : tu décides si on exploite pair/impair et le live de ParityAI, ou si l'on reste sur les trois moteurs réellement utilisés. Et tu me dis si je remplace `API_INVENTORY.md` par ce document daté.
