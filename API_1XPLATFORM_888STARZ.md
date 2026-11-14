# API 1xPlatform / 888starz — relevé complet

Document de travail établi le 14 novembre 2026 après capture des requêtes XHR
sur 888starz.bet et vérification par requêtes directes (sans cookie).
Toutes les URL marquées « vérifié » ont été appelées depuis cette machine et
ont répondu 200 avec le contenu décrit.

---

## 1. Ce que couvre ce document

- Les flux de matchs du site 888starz : football réel, PES 21 virtuel,
  « 21 » en direct (TwentyOne), et l'annuaire cyber/esports.
- Les deux API de coupon 1xPlatform (`SaveCoupon`, `GetCoupon`), leur payload,
  leurs erreurs, et la contrainte de partenaire (codes « obsolètes »).
- Les flux équivalents de Coldbet et Paripesa : mêmes chemins et mêmes
  identifiants de match, hôte / `gr` / `ref` différents (§4.8).
- Ce qui existe pour 1xGames (page `/fr/games/...`) et ce qui n'existe pas.

Hors périmètre : comptes, paris réels avec mise, retraits, KYC. Rien de tout
cela n'a été exercé.

---

## 2. Résumé des flux

| Contenu | Flux | Identifiant de sélection |
|---|---|---|
| Football réel, direct | `main-live-feed/v3/games1x2` | `selectedMs=1.1,2.1,10.1` |
| Football réel, avant-match | `main-line-feed/v3/games1x2` | `selectedMs=1.1,2.1,10.1` |
| PES 21 (virtuel), page `/live/cyber-zone/pes` | `main-live-feed/v3/games1x2` | `selectedMs=28.144` |
| Tous les virtuels FIFA/PES (voie cyber) | `cyber-api/.../gamesBySportByChamp/virtual` | `sport=144` (PES), `sport=85` (FIFA) |
| « 21 » en direct, page `/live/twentyone` | `main-live-feed/v3/games1x2` | `selectedMs=10.146` |
| Annuaire esports/cyber | `gamesaggregator/web/v1/cybersports` | `type=0\|1\|2` |
| Coupon : création | `LiveBet/Open/SaveCoupon` | POST JSON |
| Coupon : relecture | `LiveBet/Open/GetCoupon` | POST JSON |

`selectedMs` suit toujours le motif `section.sportId` (ex. `10.146` = menu 10,
sport 146). C'est la clé qui isole un jeu dans le flux principal.

Les mêmes URLs fonctionnent à l'identique sur Coldbet et Paripesa : seul
l'hôte, `gr` et `ref` changent (§4.8).

---

## 3. Concepts 1xPlatform utiles

| Notion | Valeur / sens |
|---|---|
| `gr` | projet du site : `2839` pour 888starz |
| `ref` | partenaire appelant : `233` pour 888starz |
| `p` (config) | même valeur que `gr` : `2839` |
| `fcountry` | pays de la requête : `96` (Côte d'Ivoire) |
| `cfView=3` | format des cotes renvoyées (`cf` numérique + `cfView` texte) |
| `Kind` | `1` = direct ; `3` = avant-match |
| `Type` | identifiant du marché (voir §7) |
| `Param` | ligne du marché (total, handicap…) |
| `partner` (coupon) | propriétaire du code ; 888starz = 233, 1xBet = 1 |

Types de marché utilisés par ORACXPRED :

| Marché | Types |
|---|---|
| 1X2 | 1 = domicile, 2 = nul, 3 = extérieur |
| Double chance | 4 = 1X, 5 = 12, 6 = X2 |
| Handicap | 7 = domicile, 8 = extérieur (Param signé) |
| Total de buts | 9 = plus, 10 = moins (Param = ligne) |
| Total équipe domicile | 11 = plus, 12 = moins |
| Total équipe extérieur | 13 = plus, 14 = moins |
| Les deux marquent | 180 = oui, 181 = non |

---

## 4. Flux sportifs

### 4.1 Football réel — direct

Vérifié le 14/11/2026 : HTTP 200, 217 660 octets, 40 matchs.

```
https://888starz.bet/service-api/main-live-feed/v3/games1x2?cfView=3&count=40&fcountry=96&gr=2839&grMode=4&lng=fr&ref=233&selectedMs=1.1,2.1,10.1
```

Exemple de match : Roumanie – Pologne, `id 770987084`, `kind 1`,
liga « Ligue des nations de l'UEFA ».

### 4.2 Football réel — avant-match

Vérifié le 14/11/2026 : HTTP 200, 222 113 octets, 40 matchs.

```
https://888starz.bet/service-api/main-line-feed/v3/games1x2?cfView=3&count=40&fcountry=96&gr=2839&grMode=4&lng=fr&ref=233&selectedMs=1.1,2.1,10.1
```

Exemple : Chypre – Monténégro, `id 770601758`, `kind 3`.

### 4.3 PES 21 — page `/fr/live/cyber-zone/pes`

C'est le flux réellement appelé par la page. Vérifié : HTTP 200, 82 438 octets,
23 matchs, tous `sport.id = 144`, `sport.isCyber = true`.

```
https://888starz.bet/service-api/main-live-feed/v3/games1x2?cfView=3&count=40&fcountry=96&gr=2839&grMode=4&lng=fr&ref=233&selectedMs=28.144
```

Exemples : Burnley – Chelsea `770987645` ; Team Messi – Team Neymar
`770987417` (PES 20. Penalty).

Pas de version avant-match : PES ne tourne qu'en direct (`kind 1`).

### 4.4 PES 21 — voie cyber (sport complet)

Variante utilisée par l'onglet Cybersport, plus lisible (ligues séparées).
Vérifié : HTTP 200, 148 Ko, 7 ligues, 23 matchs.

```
https://888starz.bet/cyber-api/mainfeedlive/web/cyber/v3/gamesBySportByChamp/virtual?cfView=3&fcountry=96&gr=2839&lng=fr&ref=233&sport=144
```

Structure : `{ sport: {id, name}, champs: [ { liga: {name}, gamesCount, games: [...] } ] }`.

Le pendant `mainfeedline` répond 404 sur le virtuel : il n'existe pas.

Même famille pour les autres simulateurs : `sport=85` = FIFA (FC 24/25/26),
`sport=144` = PES, etc.

### 4.5 « 21 » en direct — page `/fr/live/twentyone`

Jeu « 21 » diffusé (sport 146, `TwentyOne`). Vérifié : HTTP 200, 24 853 octets,
9 matchs.

```
https://888starz.bet/service-api/main-live-feed/v3/games1x2?cfView=3&count=40&fcountry=96&gr=2839&grMode=4&lng=fr&ref=233&selectedMs=10.146
```

Championnats observés : « 21 Dota. Jusqu'à 3 victoires », « 21 Classics »,
« Le 21 ». Exemples : Drow Ranger – Lune `770990544` ; Joueur – Croupier
`770990452`.

Marché principal : groupe `1`, `shortGroupId 1`, avec **type 1** et **type 3**
(deux issues : joueur / croupier), ex. cotes 2.26 et 1.64.

La version avant-match `main-line-feed` avec `selectedMs=10.146` répond 200 mais
vide : les parties sont toutes en direct.

### 4.6 Annuaire cyber / esports

Onglets du site : `/fr/esports/real`, `/fr/esports/virtual`, `/fr/esports/stream`.

Liste des disciplines :

```
https://888starz.bet/service-api/gamesaggregator/web/v1/cybersports?country=96&gr=2839&whence=55&lng=fr&ref=233&type=0
```

`type` : `0` = réel (esports), `1` = virtuel (simulateurs), `2` = onglet
« Cyber » (renvoie des sports réels streamés, ex. football 226 événements).

Menus :

```
https://888starz.bet/cyber-api/mainfeedlive/web/cyber/v3/leftmenu/real?fcountry=96&gr=2839&lng=fr&ref=233
https://888starz.bet/cyber-api/mainfeedlive/web/cyber/v3/leftmenu/virtual?fcountry=96&gr=2839&lng=fr&ref=233
```

Contenu par discipline :

```
https://888starz.bet/cyber-api/mainfeedlive/web/cyber/v3/gamesBySportByChamp/real?cfView=3&fcountry=96&gr=2839&lng=fr&ref=233&subSport=46
```

`subSport` = discipline esport observée : 46 = CS 2, 1 = Dota 2, 2 = LoL,
27 = Valorant, 36 = Mobile Legends, 15 = Rainbow Six, 11 = Overwatch,
28 = Arena of Valor, 31 = Quake Champions, 35 = Crossfire, 66 = GTA VI.

Comportement à connaître : une discipline sans match renvoie **204 sans corps**
(ex. `subSport=21`). Un paramètre manquant ou en double renvoie **400**
`InvalidQueryParametersException`.

### 4.7 Ancien flux `Get1x2_VZip` (utilisé par ORACXPRED)

```
https://888starz.bet/service-api/LiveFeed/Get1x2_VZip?sports=85&count=50&lng=fr&gr=789&mode=4&country=96&partner=233&getEmpty=true&virtualSports=true&noFilterBlockEvent=true
```

- `sports=85` = FIFA virtuel ; `gr=789` = groupe live historique 888starz.
- Réponse au format abrégé (`I`, `E`, `AE`, `T`, `C`, `P`), converti par
  `coupon_bookmaker._odds_map_from_payload`.
- Le relais public de l'application :
  `https://starz-relay-dash.lovable.app/api/888/live?sports=85&count=50&lng=fr&country=96`.
- Attention : ce flux ne contient **ni PES (144) ni TwentyOne (146)**. Pour ces
  deux-là, relire la cote dans le flux `main-live-feed` correspondant.

### 4.8 Coldbet et Paripesa — mêmes flux, autre projet

Vérifié le 14/11/2026. Aucune différence de contrat avec 888starz : mêmes
chemins, mêmes paramètres, seuls l'hôte, `gr` et `ref` changent.

Football réel — direct (HTTP 200, 40 matchs chacun) :

```
https://coldbet1f.com/service-api/main-live-feed/v3/games1x2?cfView=3&count=40&fcountry=96&gr=2178&grMode=4&lng=fr&ref=421&selectedMs=1.1,2.1,10.1
https://paripesa.ci/service-api/main-live-feed/v3/games1x2?cfView=3&count=40&fcountry=96&gr=2368&grMode=4&lng=fr&ref=188&selectedMs=1.1,2.1,10.1
```

Football réel — avant-match (HTTP 200, 40 matchs chacun) : mêmes URLs avec
`main-line-feed` au lieu de `main-live-feed`.

PES 21 et « 21 » en direct fonctionnent aussi sur les deux marques :

| Marque | PES `selectedMs=28.144` | TwentyOne `selectedMs=10.146` |
|---|---|---|
| Coldbet | 200, 85 667 octets, 23 matchs | 200, 24 967 octets, 9 matchs |
| Paripesa | 200, 85 732 octets, 23 matchs | 200, 27 952 octets, 10 matchs |

Les **identifiants de match sont communs aux trois marques** : Mirassol –
Clube Atlético Mineiro `770986552` (`kind 1`) et Chypre – Monténégro
`770601758` (`kind 3`) sortent à l'identique sur 888starz, Coldbet et
Paripesa. C'est le même back-end 1xPlatform ; la marque ne change que le
routage et le propriétaire du coupon.

Hôtes : `coldbet1f.com` (projet 2178) ; `paripesa.ci` (projet 2368).
`paripesa.com` répond en 301 vers un miroir : suivre la redirection et rejouer
les POST en conservant le corps.

Conséquence coupon : un code destiné à Coldbet se crée avec `partner: 421`
(celui du site) ou 2178, un code Paripesa avec `partner: 188` ou 2368. Le
numéro envoyé devient le propriétaire du code ; il faut le relire avec le même
(§5.4). Les `GameId` étant partagés, un match lu sur 888starz peut être mis
dans un coupon Coldbet — seul le partenaire du POST change.

---

## 5. Coupons

### 5.1 Endpoints

```
POST https://888starz.bet/service-api/LiveBet/Open/SaveCoupon
POST https://888starz.bet/service-api/LiveBet/Open/GetCoupon
```

Mêmes chemins sur 1xBet, Coldbet et Paripesa (seuls l'hôte et le partenaire
changent).

### 5.2 Payload `SaveCoupon`

```json
{
  "Events": [
    {
      "GameId": 770976375,
      "Kind": 1,
      "Type": 1,
      "Coef": 2.085,
      "Price": 2.085,
      "Param": 0.0,
      "PlayerId": 0,
      "Seconds": 0
    }
  ],
  "Summ": "0",
  "Lng": "fr",
  "Vid": 0,
  "Source": 0,
  "Type": 1,
  "CfView": 0,
  "notWait": false,
  "partner": 233
}
```

- `Summ: "0"` = coupon partageable, sans mise.
- `Type: 1` pour une sélection, `2` dès deux sélections.
- `partner` doit être celui de la marque, sinon le code est créé mais illisible
  dans l'application.

Réponse :

```json
{"Value": "XBTES", "Id": 0, "Success": true, "Error": "", "ErrorCode": 0}
```

### 5.3 Payload `GetCoupon`

```json
{"Guid": "XBTES", "Lng": "fr", "partner": 233}
```

La réponse contient `Value.Events[]` avec, pour chaque sélection : `GameId`,
`MainGameId`, `Kind`, `Type`, `Param`, `Coef`, `SportId`, `SportNameEng`,
`Liga`, `ChampNameEng`, `Opp1`, `Opp2`, `MarketName`, `GroupName`, `Start`,
`Expired`.

### 5.4 Contrainte de partenaire (cause des codes « obsolètes »)

Un code appartient au partenaire qui l'a créé. Vérifié le 14/11/2026 :

- code créé avec 233 (888starz) → lisible avec 233 seulement ;
- code créé avec 2178 → lisible avec 2178 seulement ;
- code créé avec 421 (le site Coldbet) → lisible avec 421 seulement ;
- code créé avec 188 (le site Paripesa) → lisible avec 188 seulement.

Point important : **le site n'utilise pas le projet (`gr`) comme partenaire,
mais le `ref`**. Le JavaScript de Coldbet et Paripesa envoie
`partner: this.siteConfig.ref_id`, soit 421 / 188. Les valeurs 2178 / 2368
sont aussi acceptées par `SaveCoupon`, mais elles créent des codes d'un autre
propriétaire : un code du site relu avec 2178 répond `Code incorrect`, et
inversement.

Valeurs :

| Marque | Partenaire du site | `ref` | Projet / `gr` (accepté aussi) |
|---|---|---|---|
| 888starz | 233 | 233 | 2839 |
| 1xBet | 1 | 1 | 285 (groupe live) |
| Coldbet | 421 | 421 | 2178 |
| Paripesa | 188 | 188 | 2368 |

**Choix d'ORACXPRED (14/11/2026)** : `DEFAULT_PARTNERS` envoie `421` et
`188`, c'est-à-dire la valeur du site, pour que le code s'ouvre dans
l'application de la marque. `2178` / `2368` ne conviendraient qu'à un code
relu par nos propres serveurs.

Hôtes : `coldbet1f.com` ; `paripesa.ci` (et `paripesa.com`, qui redirige en
301 vers un miroir — les POST doivent être rejoués sur la cible en conservant
le corps).

### 5.5 Preuves de création

| Date | Marque | Match | Code | Vérification |
|---|---|---|---|---|
| 14/11/2026 | 888starz | Chine – Oman, PES 21, `770976375`, Type 1, cote 2.085 | `XBTES` | `GetCoupon` OK, 1/1, `SportId 144`, `Expired 0` |
| 13/11/2026 | Coldbet | Portugal – Danemark, `770960050`, Type 1 | `P4QDS` | `GetCoupon` avec 2178 OK ; refus avec 233 |
| 14/11/2026 | Coldbet | Mirassol – Atlético Mineiro, `770986552`, Type 1, 2.93 | `MH8HS` | `GetCoupon` avec 2178 OK, 1/1, `Expired 0` ; refus avec 421 |
| 14/11/2026 | Coldbet | Mirassol – Atlético Mineiro, `770986552`, Type 2, 2.512 | `ZA9HS` | `GetCoupon` avec 421 OK, 1/1 ; refus avec 2178 |
| 14/11/2026 | Paripesa | Mirassol – Atlético Mineiro, `770986552`, Type 1, 2.93 | `FK8HS` | `GetCoupon` avec 2368 OK, 1/1, `Expired 0` ; refus avec 188 |
| 14/11/2026 | Paripesa | Mirassol – Atlético Mineiro, `770986552`, Type 3, 3.19 | `P59HS` | `GetCoupon` avec 188 OK, 1/1 ; refus avec 2368 |
| 14/11/2026 | Coldbet (site) | Combiné du jour, 5 jambes, mise 500 XOF | `FTVHS` | **Créé par l'interface** ; lisible avec 421 seulement, `Summ 500`, 5/5 |
| 14/11/2026 | Paripesa (site) | Combiné du jour, 5 jambes, mise 500 XOF | `TXAJS` | **Créé par l'interface** ; lisible avec 188 seulement, `Summ 500`, 5/5 |
| 14/11/2026 | Coldbet (**via `coupon_bookmaker.py`**) | Mirassol – Atlético Mineiro, `770986552`, Type 1, 3.056 | `8SA4S` | `partner 421` ; `success: true`, `GetCoupon` OK 1/1 |
| 14/11/2026 | Paripesa (**via `coupon_bookmaker.py`**) | Mirassol – Atlético Mineiro, `770986552`, Type 1, 3.056 | `DTA4S` | `partner 188` ; `success: true`, `GetCoupon` OK 1/1 |

### 5.6 Ce que le site envoie réellement (XHR)

Relevé le 14/11/2026 en cliquant « ENREGISTRER » sur Coldbet puis Paripesa.
Les deux sites servent le même bundle
(`/sys-static/sys-betting-app-static/Desktop/Other/entry-3f50c87549.js`) et
appellent :

```
POST https://coldbet1f.com/service-api/LiveBet/Open/SaveCoupon        [200]
POST https://paripesa.ci/service-api/LiveBet/Open/SaveCoupon          [200]
POST https://<hôte>/service-api/LiveBet/Open/GetCoupon                [200]
POST https://<hôte>/service-api/LiveBet-update/Open/UpdateCoupon      [200]
POST https://<hôte>/service-api/LiveBet-update/Open/ExpressHighlight  [200]
```

- `UpdateCoupon` est appelé à **chaque** modification du coupon (ajout,
  retrait, changement de mise) : c'est lui qui rafraîchit les cotes et
  détecte les jambes expirées.
- `SaveCoupon` n'est appelé qu'au clic sur « ENREGISTRER » ; c'est lui qui
  renvoie le code. `GetCoupon` sert à l'onglet « Charger ».
- Corps construit par le site (champs du bundle, dans
  `saveCoupon(t)`) :
  `events` (liste des jambes), `summ` (mise, 500 par défaut), `vid`,
  `partner: siteConfig.ref_id`, `antiExpressCoef`, `notWait: true`,
  `checkCf: 1`, `userId` (0 si invité), plus `withLobby` / `eventsIndexes` /
  `groupsSumms` pour les coupons système. Réponse lue comme
  `{code: Value, errorCode: ErrorCode}`.
- Le format `Events` / `Summ` / `partner` utilisé par ORACXPRED reste accepté
  par les deux hôtes (codes ci-dessus), donc aucune réécriture n'est
  nécessaire — seul le numéro de partenaire doit correspondre à qui relira le
  code.

Erreurs connues :

- `Code incorrect` = mauvais partenaire (ou code expiré).
- `Price changed` = la cote a bougé entre la lecture et l'envoi ; relire et
  renvoyer une fois.
- Coupon expiré = le match a commencé (fréquent sur PES/TwentyOne, qui
  démarrent toutes les 1 à 5 minutes).

---

## 6. Schéma des objets de flux

Match du flux principal (`main-live-feed` / `main-line-feed`) :

```json
{
  "id": 770987645,
  "mainGameId": 770987645,
  "kind": 1,
  "sport": {"id": 144, "name": "PES", "nameEng": "PES", "isCyber": true},
  "liga": {"id": 2210716, "name": "PES 21. Championnat d'Angleterre"},
  "opponent1": {"fullName": "Burnley", "nameEng": "Burnley", "opps": [{"id": 886377, "name": "Burnley"}]},
  "opponent2": {"fullName": "Chelsea", "nameEng": "Chelsea"},
  "startTs": 1794695100,
  "scores": {"info": "Paris d'avant-match", "fullScore": "0-0"},
  "eventGroups": [
    {
      "groupId": 1,
      "shortGroupId": 1,
      "events": [
        [{"type": 1, "cf": 2.55, "cfView": "2.55"}],
        [{"type": 2, "cf": 3.94, "cfView": "3.94"}],
        [{"type": 3, "cf": 2.33, "cfView": "2.33"}]
      ]
    }
  ],
  "subGamesForMainGame": [
    {"id": 770987644, "subGameName": "Tirs. Statistiques", "gameTypeId": 93}
  ]
}
```

Règles de lecture :

- `events` est une liste de lignes ; chaque ligne contient les cellules du
  marché (plusieurs lignes possibles pour un total).
- `parameter` porte la ligne (`2.5`, `-1.5`…) ; absent = 0.
- `subGamesForMainGame` = marchés annexes (statistiques) avec leur propre
  `id`, à ne pas confondre avec le `GameId` principal.

---

## 7. 1xGames (page `/fr/games/...`)

- Catalogue : `GET /service-api/gamespreview/GetGamesPreviewLight?whence=55&lng=fr&ref=233&gr=2839&fcountry=96&includeCategories=true`.
- Chaque entrée porte `GT` (identifiant de jeu) et `R` (slug d'URL).
- Le « 21 » de 1xGames est `GT 58` (blackjack), page `/fr/games/twenty-one`.
- Ces jeux tournent dans une frame (`gamscdn.com/web-v3`, `games-frame/
  service-api/...`) contre une session de compte : **il n'existe pas de flux
  public de résultats ni de cotes** comparable aux matchs. À ne pas confondre
  avec `/fr/live/twentyone`, qui est le jeu « 21 » diffusé et pariable
  (sport 146, §4.5).

---

## 8. Journal des vérifications

| Requête | Résultat |
|---|---|
| Football réel live, `selectedMs=1.1,2.1,10.1` | 200, 217 660 octets, 40 matchs |
| Football réel line, idem | 200, 222 113 octets, 40 matchs |
| PES, `selectedMs=28.144` | 200, 82 438 octets, 23 matchs |
| PES, `cyber-api ... virtual?sport=144` | 200, 148 Ko, 7 ligues, 23 matchs |
| PES line (`mainfeedline`) | 404 |
| TwentyOne, `selectedMs=10.146` | 200, 24 853 octets, 9 matchs |
| TwentyOne line, idem | 200, vide |
| `cybersports?type=2` | 200, sports réels (football 226 événements) |
| `gamesBySportByChamp/real?subSport=21` | 204 sans corps |
| `gamesBySportByChamp/real?sport=40&subSport=21` | 400 |
| `SaveCoupon` PES (`770976375`, T1, 2.085) | 200, code `XBTES` |
| `GetCoupon` `XBTES` partner 233 | 200, 1 événement, `Expired 0` |
| Coldbet live + line, `gr=2178&ref=421` | 200, 40 + 40 matchs, ids identiques à 888starz |
| Paripesa live + line, `gr=2368&ref=188` | 200, 40 + 40 matchs, ids identiques à 888starz |
| Coldbet PES / TwentyOne | 200, 23 / 9 matchs |
| Paripesa PES / TwentyOne | 200, 23 / 10 matchs |
| `SaveCoupon` Coldbet partner 2178 / 421 | 200, codes `MH8HS` / `ZA9HS`, relus OK avec le même partenaire |
| `SaveCoupon` Paripesa partner 2368 / 188 | 200, codes `FK8HS` / `P59HS`, relus OK avec le même partenaire |
| XHR Coldbet « ENREGISTRER » | `POST LiveBet/Open/SaveCoupon` 200, `UpdateCoupon` à chaque modification |
| XHR Paripesa « ENREGISTRER » | `POST LiveBet/Open/SaveCoupon` 200 (reqid 3346, 2511, 2587…) |
| Codes créés par l'interface | `FTVHS` (Coldbet, 5 jambes, `Summ 500`, lisible 421 seul) ; `TXAJS` (Paripesa, idem, lisible 188 seul) |

Les flux de matchs (football réel, PES, TwentyOne) et le coupon ont été
re-vérifiés **sans cookie ni compte**. Les sondes d'annuaire (204/400, types
`cybersports`) ont été faites depuis le navigateur connecté au site.

---

## 9. Conséquences pour ORACXPRED

1. `coupon_bookmaker.CouponManager.generate_coupon` fonctionne tel quel pour
   PES et TwentyOne : il envoie n'importe quel `GameId` avec `Kind 1`.
2. En revanche `fetch_live_odds` ne lit que l'ancien `Get1x2_VZip?sports=85`
   (FIFA). Pour PES (144) et TwentyOne (146), il faut relire la cote dans
   `main-live-feed` avec le bon `selectedMs`, sinon la cote fournie par
   l'appelant est utilisée à l'aveugle et le risque de `Price changed`
   augmente.
3. Les sélections « virtuel » expirent vite : un code PES/TwentyOne doit être
   généré au dernier moment, comme pour le FIFA virtuel.
4. Un code Coldbet doit être créé avec 421 (partenaire du site) ou 2178, et
   un code Paripesa avec 188 ou 2368 — jamais 233. Le numéro choisi devient
   le propriétaire : il faut relire le code avec exactement le même. Pour
   relire un code partagé par l'utilisateur depuis le site, utiliser 421 /
   188, pas le projet.
5. Les deux sites appellent aussi `LiveBet-update/Open/UpdateCoupon` à chaque
   changement de coupon : c'est l'appel à reproduire pour savoir si une jambe
   est encore valide avant de générer le code, plutôt que de se fier à la cote
   mémorisée.

---

## 10. Ce qui reste non prouvé

- PES réel (esport) : n'existe pas chez 888starz ; PES n'est proposé qu'en
  simulateur virtuel.
- Création de coupon sur TwentyOne : non testée (la mécanique est identique à
  PES, mais pas encore exécutée).
- Comportement des coupons 1xBet (partenaire 1) : non testé dans cette
  session.
- API de « 21 » 1xGames (partie jouée) : pas de flux public ; non explorée
  au-delà du constat.
- Coldbet / Paripesa : les flux (réel, PES, TwentyOne) et la création de
  coupon sont prouvés (codes `MH8HS`, `ZA9HS`, `FK8HS`, `P59HS`, `FTVHS` et
  `TXAJS` créés par l'interface, puis `8SA4S` / `DTA4S` émis par
  `coupon_bookmaker.py` avec 421 / 188). Restent non testés : un coupon PES
  ou TwentyOne sur ces deux marques.
