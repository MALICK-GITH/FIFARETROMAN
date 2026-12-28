"""Génération et vérification des codes coupon 1xPlatform (888starz, 1xBet,
Coldbet, Paripesa, Betwinner).

Toutes les constantes de routage sont dans ce fichier. Le déploiement n'a
aucune variable d'environnement à renseigner pour créer un code :

* ``partner`` = identifiant du site qui émet le code : 233 pour 888starz,
  1 pour 1xBet, 421 pour Coldbet, 188 pour Paripesa, 152 pour Betwinner —
  exactement la valeur ``ref`` que leur propre site envoie. Un coupon n'est
  lisible que par le partenaire qui l'a créé : créer avec 233 puis coller le
  code dans l'application Coldbet donne « Code incorrect / obsolète » ;
* miroirs de chaque marque, avec ``1xbet.mobi`` en premier ;
* FIFA : flux ``Get1x2_VZip`` (sports=85) et ``Kind = 1`` ; football réel :
  flux ligne réel (sports=1), cote réactualisée, ``Kind = 3`` avant le coup d'envoi
  et ``Kind = 1`` si le match est déjà en direct ;
* ``Type = 2`` dès qu'il y a plusieurs sélections, sinon ``Type = 1`` ;
* relecture ``GetCoupon`` avant d'afficher le code.

Le module ne dépend ni de Flask ni de la base de données.
"""

from __future__ import annotations

import urllib.parse
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests

# Identifiants de routage 1xPlatform. Ils font partie du contrat d'API,
# pas d'un réglage de serveur.
# Partner = le ``ref`` du site qui émet le code, pas son numéro de projet.
# Valeurs relevées dans les XHR du 14 novembre 2026 : 888starz 233, 1xBet 1,
# Coldbet 421 (coldbet1f.com), Paripesa 188 (paripesa.ci). Betwinner 152
# (betwinner.ci) vérifié en direct le 13 décembre 2026 : SaveCoupon rend un
# code, GetCoupon le relit avec le même partner. Les projets
# 2178 / 2368 sont acceptés par SaveCoupon mais émettent des codes que leur
# propre application refuse (« obsolète ») : ne jamais les envoyer ici.
# Le partner lie le coupon : un code créé avec 233 est illisible par 421 et
# inversement (vérifié dans les deux sens sur six codes).
DEFAULT_PARTNERS = {
    "888starz": 233,
    "1xbet": 1,
    "coldbet": 421,
    "paripesa": 188,
    "betwinner": 152,
}

DEFAULT_HOSTS = {
    "888starz": [
        "https://888starz.bet",
        "https://888starz.com",
        "https://888starz.cc",
    ],
    "1xbet": [
        "https://1xbet.mobi",
        "https://1xbet.com",
    ],
    "coldbet": [
        "https://coldbet1f.com",
    ],
    # paripesa.com répond 301 vers un miroir tournant (rdrctpar24.lol, puis
    # paripesa.ci). paripesa.ci reste en tête : c'est l'hôte final observé.
    "paripesa": [
        "https://paripesa.ci",
        "https://paripesa.com",
    ],
    # Betwinner : seul betwinner.ci est vérifié. Le domaine .com est une autre
    # installation, avec son propre partner ; l'ajouter sans son ``ref``
    # produirait des codes illisibles sur les deux sites.
    "betwinner": [
        "https://betwinner.ci",
    ],
}

# Groupe de routage du flux Live propre à chaque marque. 888starz et 1xBet
# en publient un. Coldbet et Paripesa répondent 200 sans ``gr`` (partner =
# leur ``ref``) mais leur ``Get1x2_VZip`` ne contient pas les matchs suivis :
# la cote retenue reste celle du suivi ORACXPRED, exactement comme pour 1xBet.
# Betwinner refuse ``gr`` (406) mais sert le flux sans lui : même partenaire,
# aucun groupe à envoyer. Aucun groupe n'est inventé pour elles.
FEED_GROUPS = {"888starz": "789", "1xbet": "285"}

# Codes d'erreur observés sur 1xPlatform. L'API renvoie ses messages en russe ;
# sans table, ils remontent tels quels dans l'interface. Les codes non listés
# gardent le texte brut, ce qui préserve la détection « Price changed ».
API_ERRORS = {
    1: "Requête bookmaker incomplète",
    100849: "Code coupon inconnu du bookmaker",
    159271: "Matchs déjà terminés : le coupon n'est plus rechargeable",
}

# Le relais déjà utilisé par l'application renvoie le même JSON que
# Get1x2_VZip. Il sert de première source de cotes 888starz, sans réglage.
STARZ_RELAY_ODDS_URL = (
    "https://starz-relay-dash.lovable.app/api/888/live"
    "?sports=85&count=50&lng=fr&country=96"
)

COUPON_TIMEOUT = 7.0

UA_MOBILE = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36"
)

HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/plain, */*",
    "User-Agent": UA_MOBILE,
    "Accept-Language": "fr,fr-FR;q=0.9,en;q=0.8",
}

BOOKMAKER_ALIASES = {
    "888": "888starz",
    "888starz": "888starz",
    "888starz.bet": "888starz",
    "1x": "1xbet",
    "1xbet": "1xbet",
    "1xbet.mobi": "1xbet",
    "coldbet": "coldbet",
    "coldbet1f": "coldbet",
    "coldbet1f.com": "coldbet",
    "paripesa": "paripesa",
    "paripesa.com": "paripesa",
    "paripesa.ci": "paripesa",
    "betwinner": "betwinner",
    "betwinner.ci": "betwinner",
}

# Types 1xPlatform utilisés par les marchés que l'application sait produire.
# Les types de handicap reprennent la nomenclature observée dans le flux
# Starz Relay : T=7 pour le domicile, T=8 pour l'extérieur, P = ligne signée.
SIDE_ALIASES = {
    "1": "HOME",
    "HOME": "HOME",
    "DOMICILE": "HOME",
    "2": "AWAY",
    "AWAY": "AWAY",
    "EXTERIEUR": "AWAY",
    "EXTÉRIEUR": "AWAY",
    "X": "DRAW",
    "DRAW": "DRAW",
    "NUL": "DRAW",
    "MATCH NUL": "DRAW",
    "PLUS": "OVER",
    "OVER": "OVER",
    "MOINS": "UNDER",
    "UNDER": "UNDER",
    "OUI": "YES",
    "YES": "YES",
    "NON": "NO",
    "NO": "NO",
    "1X": "1X",
    "12": "12",
    "X2": "X2",
    "PAIR": "PAIR",
    "EVEN": "PAIR",
    "IMPAIR": "IMPAIR",
    "ODD": "IMPAIR",
}

UNSUPPORTED_MARKETS = {
    "parity": "Pair / Impair",
    "cs": "Score exact",
    "tt_ambiguous": "Total équipe sans côté (domicile ou extérieur)",
}

# Totaux par équipe : la plateforme 1xPlatform publie le domicile en T=11
# (plus) / T=12 (moins) et l'extérieur en T=13 / T=14 dans les groupes G=15 et
# G=62 du flux. Le flux et SaveCoupon partagent ces identifiants ; la relecture
# des cotes avant envoi retrouve exactement le couple (Type, Param) choisi.
TEAM_TOTAL_TYPES = {
    ("tt_home", "OVER"): 11,
    ("tt_home", "UNDER"): 12,
    ("tt_away", "OVER"): 13,
    ("tt_away", "UNDER"): 14,
}

# Lignes quart du pré-match réel : la plateforme les publie avec leur propre
# identifiant (total G=99 T=3827/3828, handicap G=2854 T=3829/3830) et non
# comme une ligne décimale des types standard. SaveCoupon attend cet
# identifiant : sans lui, la cote existe dans le flux mais reste introuvable.
QUARTER_LINE_TYPES = {9: 3827, 10: 3828, 7: 3829, 8: 3830}


class CouponBuildError(ValueError):
    """Erreur de construction d'un coupon à partir des sélections locales."""


def normalize_bookmaker(value: Any) -> str:
    key = str(value or "888starz").strip().lower()
    if key not in BOOKMAKER_ALIASES:
        raise CouponBuildError(
            "Bookmaker non pris en charge. Choisissez 888starz, 1xBet, "
            "Coldbet, Paripesa ou Betwinner.")
    return BOOKMAKER_ALIASES[key]


def _as_float(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _api_reason(data: Any, fallback: str = "Erreur inconnue renvoyée par le bookmaker") -> str:
    """Message d'erreur exploitable, sans exposer le russe de l'API."""
    if not isinstance(data, dict):
        return fallback
    known = API_ERRORS.get(_as_int(data.get("ErrorCode")))
    if known:
        return known
    text = str(data.get("Error") or "").strip()
    return text or fallback


def _pick_value(pick: Any, key: str, default: Any = None) -> Any:
    if isinstance(pick, dict):
        return pick.get(key, default)
    return getattr(pick, key, default)


def _side(value: Any) -> str:
    return SIDE_ALIASES.get(str(value or "").strip().upper(), "")


def _is_pes_pick(pick: Any) -> bool:
    """La ligne vient-elle du monde PES (moteur Solana PES) ?

    En base la ligne porte ``engine`` ; les sélections fraîches du flux portent
    ``prediction_engine`` (et ``is_pes``). Les deux chemins doivent être
    reconnus, sinon le coupon PES retomberait sur le refus des autres mondes.
    """
    engine = str(_pick_value(pick, "engine", "")
                 or _pick_value(pick, "prediction_engine", "") or "").strip().upper()
    if engine.startswith("PES") or "SOLANA PES" in engine:
        return True
    return bool(_pick_value(pick, "is_pes"))


def _is_virtual_feed_pick(pick: Any) -> bool:
    """PES et SEGA exposent réellement les marchés pair/score exact."""
    engine = str(_pick_value(pick, "engine", "")
                 or _pick_value(pick, "prediction_engine", "") or "").strip().upper()
    return (_is_pes_pick(pick) or bool(_pick_value(pick, "is_sega"))
            or "SEGA" in engine)


# Clés de famille telles que le suivi et le flux PES les stockent.
FAMILY_KEY_ALIASES = {
    "team1_total": "tt_home",
    "team2_total": "tt_away",
    "double_chance": "dc",
    "correct_score": "cs",
}


def _market_key(family: Any, explicit: Any = None) -> str:
    key = str(explicit or "").strip().lower()
    key = FAMILY_KEY_ALIASES.get(key, key)
    text = str(family or "").strip().casefold()
    # Le libellé reste prioritaire sur la clé stockée : un « Remboursé si nul »
    # historique peut avoir été classé « 1x2 » par l'ancien suivi.
    if "rembours" in text or "draw no bet" in text or text == "dnb":
        return "handicap"
    if "double" in text:
        return "dc"
    if "marquent" in text or "btts" in text or "both teams" in text:
        return "btts"
    if "handicap" in text:
        return "handicap"
    if "pair" in text or "impair" in text or "parity" in text:
        return "parity"
    if "score" in text:
        return "cs"
    if ("individuel" in text or "team total" in text or "équipe" in text
            or "equipe" in text):
        # Le libellé canonique peut arriver accentué ou non, avec des
        # soulignés (« team_total_home ») : on normalise avant de choisir.
        flat = text.replace("_", " ").replace("é", "e").replace("è", "e")
        if "domicile" in flat or "home" in flat:
            return "tt_home"
        if "exterieur" in flat or "away" in flat:
            return "tt_away"
        # Libellé générique : seule la clé stockée peut lever l'ambiguïté.
        # Sans côté, choisir à sa place produirait un pari sur la mauvaise
        # équipe : la sélection est refusée avec un motif explicite.
        return key if key in ("tt_home", "tt_away") else "tt_ambiguous"
    if "total" in text:
        # Libellé PES « Total Burnley » : le nom d'équipe ne dit pas la famille,
        # la clé stockée le fait. Sans elle, la jambe partait comme total du
        # match et le bookmaker rendait un coupon d'un autre marché.
        if key in ("tt_home", "tt_away"):
            return key
        return "total"
    if key:
        return key
    return "1x2"


def selection_to_leg(pick: Any) -> Tuple[Optional[Dict[str, float]], Optional[str]]:
    """Convertit une sélection locale en couple ``Type`` / ``Param`` 1xPlatform.

    Retourne ``(leg, None)`` si le marché est pris en charge, sinon
    ``(None, motif)``. Aucun marché n'est deviné : les marchés absents du
    dictionnaire officiel sont refusés explicitement.
    """
    market_key = _market_key(_pick_value(pick, "market"), _pick_value(pick, "market_key"))
    side = _side(_pick_value(pick, "side")) or _side(_pick_value(pick, "raw_selection"))
    line = _as_float(_pick_value(pick, "line"))

    if market_key == "1x2":
        type_id = {"HOME": 1, "DRAW": 2, "AWAY": 3}.get(side)
        if not type_id:
            return None, "issue 1X2 inconnue"
        return {"type": float(type_id), "param": 0.0}, None

    if market_key == "dc":
        type_id = {"1X": 4, "12": 5, "X2": 6}.get(side)
        if not type_id:
            return None, "double chance inconnue (attendu : 1X, 12 ou X2)"
        return {"type": float(type_id), "param": 0.0}, None

    if market_key == "total":
        type_id = {"OVER": 9, "UNDER": 10}.get(side)
        if not type_id:
            return None, "sens du total inconnu (attendu : plus ou moins)"
        if line is None:
            return None, "ligne de total absente"
        return {"type": float(type_id), "param": float(line)}, None

    if market_key == "btts":
        type_id = {"YES": 180, "NO": 181}.get(side)
        if not type_id:
            return None, "réponse « les deux marquent » inconnue (attendu : oui ou non)"
        return {"type": float(type_id), "param": 0.0}, None

    if market_key == "handicap":
        type_id = {"HOME": 7, "AWAY": 8}.get(side)
        if not type_id:
            return None, "côté du handicap inconnu (attendu : domicile ou extérieur)"
        return {"type": float(type_id), "param": float(line or 0.0)}, None

    if market_key in ("tt_home", "tt_away"):
        type_id = TEAM_TOTAL_TYPES.get((market_key, side))
        if not type_id:
            return None, "sens du total équipe inconnu (attendu : plus ou moins)"
        if line is None:
            return None, "ligne de total équipe absente"
        return {"type": float(type_id), "param": float(line)}, None

    if market_key in ("parity", "cs"):
        # Pair/Impair et Score exact ne sont cotés que par le flux PES (groupe
        # 14 et 136). Les autres mondes ne les publient pas : leur demander ce
        # couple (Type, Param) ferait refuser le coupon par le bookmaker.
        if not _is_virtual_feed_pick(pick):
            label = UNSUPPORTED_MARKETS[market_key]
            return None, f"marché non compatible avec un code bookmaker ({label})"
        if market_key == "parity":
            type_id = {"PAIR": 182, "IMPAIR": 183}.get(side)
            if not type_id:
                return None, "parité inconnue (attendu : pair ou impair)"
            return {"type": float(type_id), "param": 0.0}, None
        if line is None:
            return None, "score exact absent"
        # Le flux encode le score en P (3.004 = 3-4) : SaveCoupon attend
        # exactement ce paramètre, pas le libellé « 3-4 ».
        return {"type": 731.0, "param": float(line)}, None

    label = UNSUPPORTED_MARKETS.get(market_key, str(_pick_value(pick, "market") or "marché"))
    return None, f"marché non compatible avec un code bookmaker ({label})"


def can_build_code(pick: Any) -> bool:
    """La sélection peut-elle devenir une jambe de code bookmaker ?

    Même porte que la génération réelle : un marché non convertible ou une
    jambe sans prix ne doit jamais entrer dans un coupon, sinon le code est
    impossible à créer une fois le coupon confirmé.
    """
    leg, _ = selection_to_leg(pick)
    if leg is None:
        return False
    coef = _as_float(_pick_value(pick, "book_odds")) or _as_float(
        _pick_value(pick, "coef"))
    return coef is not None and coef > 1


def selections_from_picks(picks: Iterable[Any]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Construit les sélections 1xPlatform à partir des lignes suivies en base."""
    selections: List[Dict[str, Any]] = []
    errors: List[str] = []
    for pick in picks:
        home = str(_pick_value(pick, "home", "") or "?")
        away = str(_pick_value(pick, "away", "") or "?")
        game_id = _as_int(_pick_value(pick, "match_id")) or _as_int(_pick_value(pick, "game_id"))
        if not game_id or game_id <= 0:
            errors.append(f"{home} – {away} : identifiant de match invalide")
            continue
        leg, reason = selection_to_leg(pick)
        if leg is None:
            errors.append(f"{home} – {away} : {reason}")
            continue
        coef = _as_float(_pick_value(pick, "book_odds")) or _as_float(
            _pick_value(pick, "coef"))
        selections.append({
            "game_id": game_id,
            "type": int(leg["type"]),
            "param": float(leg["param"]),
            "coef": coef,
            # Les noms servent au monde réel : un match qui commence change
            # d'identifiant dans le flux, pas de nom (voir _ladder_quote).
            "home": home,
            "away": away,
        })
    return selections, errors


def _odds_map_from_payload(data: Any) -> Dict[int, Dict[Tuple[int, float], float]]:
    """Extrait ``{GameId: {(Type, Param): Cote}}`` du flux Get1x2_VZip."""
    if not isinstance(data, dict):
        return {}
    matches = data.get("Value")
    if not isinstance(matches, list):
        return {}
    odds_map: Dict[int, Dict[Tuple[int, float], float]] = {}
    for match in matches:
        if not isinstance(match, dict):
            continue
        game_id = _as_int(match.get("I"))
        if not game_id:
            continue
        prices: Dict[Tuple[int, float], float] = {}
        for container in (match.get("E"), match.get("AE")):
            if not isinstance(container, list):
                continue
            for event in container:
                if not isinstance(event, dict):
                    continue
                rows = [event] if "C" in event else event.get("ME") or []
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    type_id = _as_int(row.get("T", event.get("T")))
                    price = _as_float(row.get("C"))
                    param = _as_float(row.get("P", event.get("P", 0)))
                    if type_id is None or price is None or price <= 0:
                        continue
                    prices[(type_id, float(param or 0.0))] = price
        odds_map[game_id] = prices
    return odds_map


def _failure(message: str, *, bookmaker: str = "", partner: int = 0,
             extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    result = {
        "success": False,
        "code": None,
        "bookmaker": bookmaker or None,
        "host_used": None,
        "partner": partner or None,
        "matches_count": 0,
        "error": message,
    }
    if extra:
        result.update(extra)
    return result


class CouponManager:
    """Génère et vérifie un code coupon partageable pour une marque donnée."""

    def __init__(self, bookmaker: str = "888starz",
                 timeout: Optional[float] = None, session: Optional[requests.Session] = None,
                 *, is_real: bool = False):
        self.bookmaker = normalize_bookmaker(bookmaker)
        self.is_real = bool(is_real)
        self.real_match_kinds: Dict[int, int] = {}
        self.partner = DEFAULT_PARTNERS[self.bookmaker]
        self.hosts = list(DEFAULT_HOSTS[self.bookmaker])
        self.timeout = COUPON_TIMEOUT if timeout is None else timeout
        self.session = session or requests.Session()
        self.session.headers.update(HEADERS)
        # 888starz seulement : le relais public de l'application. Les autres
        # marques restent sur leur propre flux, puis sur la cote du suivi
        # ORACXPRED, pour ne jamais mélanger les cotes de deux marques.
        self.odds_fallback_url = STARZ_RELAY_ODDS_URL if self.bookmaker == "888starz" else ""
        self.last_feed_error: Optional[str] = None

    def feed_url(self, host: str) -> str:
        params = {
            "sports": "85",
            "count": "50",
            "lng": "fr",
            "mode": "4",
            "country": "96",
            "partner": str(self.partner),
            "getEmpty": "true",
            "virtualSports": "true",
            "noFilterBlockEvent": "true",
        }
        group = FEED_GROUPS.get(self.bookmaker)
        if group:
            params["gr"] = group
        return f"{host}/service-api/LiveFeed/Get1x2_VZip?" + urllib.parse.urlencode(params)

    def fetch_live_odds(self) -> Dict[int, Dict[Tuple[int, float], float]]:
        """Récupère les cotes instantanées pour éviter ``Price changed``."""
        if self.is_real:
            try:
                # Les matchs CALIBRE viennent du flux ligne réel (sport 1).
                # Le flux virtuel sports=85 ne contient pas ces identifiants.
                import sport_reel
                matches, stale, _, _ = sport_reel.fetch_real_matches(with_metadata=True)
                # Le sens pré-match / direct reste vrai même quand le flux est
                # marqué ancien : sans lui, un match déjà lancé partirait avec
                # Kind=3 et SaveCoupon refuserait la jambe.
                self.real_match_kinds = {
                    int(row["I"]): int(row.get("kind") or 3)
                    for row in matches if isinstance(row, dict)
                    and str(row.get("I") or "").isdigit()
                }
                if stale:
                    self.last_feed_error = "flux réel ancien"
                    return {}
                self.last_feed_error = None
                return _odds_map_from_payload({"Value": matches})
            except Exception as exc:
                self.last_feed_error = f"flux réel indisponible ({type(exc).__name__})"
                return {}

        urls: List[str] = []
        if self.odds_fallback_url:
            urls.append(self.odds_fallback_url)
        urls.extend(self.feed_url(host) for host in self.hosts)

        seen = set()
        for url in urls:
            if url in seen:
                continue
            seen.add(url)
            try:
                response = self.session.get(url, timeout=self.timeout)
                if response.status_code != 200:
                    self.last_feed_error = f"HTTP {response.status_code}"
                    continue
                odds = _odds_map_from_payload(response.json())
                if odds:
                    self.last_feed_error = None
                    return odds
                self.last_feed_error = "aucune cote dans le flux"
            except (requests.RequestException, ValueError):
                self.last_feed_error = "flux injoignable"
        return {}

    def _apply_live_odds(
        self,
        selections: List[Dict[str, Any]],
        odds_map: Dict[int, Dict[Tuple[int, float], float]],
        require_live_price: bool = False,
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        prepared: List[Dict[str, Any]] = []
        missing: List[str] = []
        for selection in selections:
            game_id = int(selection["game_id"])
            type_id = int(selection["type"])
            param = float(selection["param"])
            live_price = odds_map.get(game_id, {}).get((type_id, param))
            if live_price is None and self.is_real:
                # Une jambe quart (2.25, 2.75, 3.25…) est rangée dans le flux
                # sous son propre type : on reprend ce type pour que le code
                # porte le marché réellement proposé par le bookmaker.
                twin = QUARTER_LINE_TYPES.get(type_id)
                twin_price = (odds_map.get(game_id, {}).get((twin, param))
                              if twin is not None else None)
                if twin_price is not None and twin_price > 1:
                    type_id, live_price = twin, twin_price
            if (live_price is None or live_price <= 1) and self.is_real:
                # Le flux ne publie qu'une ligne par marché et retire le match
                # avant le coup d'envoi : la fiche complète du match donne la
                # ligne exacte, y compris après le passage en direct.
                live_price, type_id, game_id = self._ladder_quote(
                    game_id, type_id, param, selection)
            label = self._leg_label(selection, game_id)
            live_ok = live_price is not None and live_price > 1
            # Une jambe dont la ligne a bougé ou disparu du flux garde le prix
            # relevé au moment de la sélection. Le bookmaker reste juge : s'il
            # a changé, SaveCoupon répond « Price changed » et la seconde
            # tentative relit les cotes. Refuser d'emblée rendait le coupon
            # définitivement inutilisable, ce qui est pire.
            coef = live_price if live_ok else _as_float(selection.get("coef"))
            if coef is None or float(coef) <= 1:
                missing.append(f"{label} (T{type_id}/P{param:+g})")
                continue
            prepared.append({
                "game_id": game_id,
                "type": type_id,
                "param": param,
                "coef": float(coef),
                "price_source": "live" if live_ok else "stored",
            })
        return prepared, missing

    @staticmethod
    def _leg_label(selection: Dict[str, Any], game_id: int) -> str:
        """Nom lisible d'une jambe, pour un message qui parle au parieur."""
        home = str(selection.get("home") or "").strip()
        away = str(selection.get("away") or "").strip()
        if home and away:
            return f"{home} – {away} [{game_id}]"
        return str(game_id)

    def _ladder_quote(
        self,
        game_id: int,
        type_id: int,
        param: float,
        selection: Dict[str, Any],
    ) -> Tuple[Optional[float], int, int]:
        """Cote d'une ligne absente du flux, lue dans la fiche complète du match.

        Le flux ``games1x2`` n'expose qu'une ligne par marché et cesse de
        publier le match une vingtaine de minutes avant le coup d'envoi. La
        fiche ``gameEvents`` garde toutes les lignes ; une fois le match lancé,
        la plateforme lui donne un identifiant de direct différent, retrouvé
        par les noms d'équipes (le seul repère stable du suivi).
        """
        try:
            import sport_reel
        except Exception:  # pragma: no cover - dépendance locale du site
            return None, type_id, game_id

        candidates: List[Tuple[int, Optional[bool]]] = [(game_id, None)]
        try:
            live_id = sport_reel.find_live_match(
                selection.get("home"), selection.get("away"))
        except Exception:  # pragma: no cover - réseau
            live_id = None
        if live_id is not None and int(live_id) != int(game_id):
            candidates.append((int(live_id), True))

        twins = (type_id, QUARTER_LINE_TYPES.get(type_id))
        for candidate_id, live in candidates:
            try:
                rows = sport_reel.fetch_real_ladder(candidate_id, live=live)
            except Exception:  # pragma: no cover - réseau
                rows = {}
            for twin in twins:
                if twin is None:
                    continue
                price = rows.get((twin, param))
                if price is not None and price > 1:
                    if live is True:
                        # Le code porte l'identifiant du direct : le Kind suit.
                        self.real_match_kinds[candidate_id] = 1
                    elif live is False:
                        self.real_match_kinds[candidate_id] = 3
                    return price, twin, candidate_id
        return None, type_id, game_id

    @staticmethod
    def _is_price_error(message: str) -> bool:
        text = str(message or "").casefold()
        return any(token in text for token in (
            "price", "cote", "blocked", "bloqu", "changed", "suspendu", "suspended"))

    def _post(self, url: str, payload: Dict[str, Any]) -> Any:
        """POST qui suit une redirection sans perdre le corps JSON.

        ``requests`` transforme un POST en GET sur une 301/302, et l'API
        1xPlatform ne répond alors plus. Paripesa renvoie justement une 301
        vers un miroir tournant : le même POST est donc rejoué sur l'adresse
        indiquée, au plus trois sauts.
        """
        response = None
        for _ in range(4):
            response = self.session.post(url, json=payload, timeout=self.timeout,
                                         allow_redirects=False)
            if response.status_code not in (301, 302, 303, 307, 308):
                return response
            location = getattr(response, "headers", {}) or {}
            location = location.get("Location") or location.get("location")
            if not location:
                return response
            url = urllib.parse.urljoin(url, location)
        return response

    def _save_coupon(self, host: str, payload: Dict[str, Any]) -> Tuple[Optional[str], str]:
        url = f"{host}/service-api/LiveBet/Open/SaveCoupon"
        response = self._post(url, payload)
        if response.status_code != 200:
            return None, f"HTTP {response.status_code} sur {host}"
        try:
            data = response.json()
        except ValueError:
            return None, f"Réponse illisible sur {host}"
        if not isinstance(data, dict):
            return None, f"Réponse inattendue sur {host}"
        if not data.get("Success"):
            return None, _api_reason(data)
        value = data.get("Value")
        if isinstance(value, dict):
            value = value.get("Guid") or value.get("Code") or value.get("Coupon")
        code = str(value).strip() if value is not None else ""
        if not code:
            return None, "Le bookmaker n'a renvoyé aucun code"
        return code, ""

    def verify_code(self, host: str, code: str,
                    expected_events: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Relit le coupon pour certifier que tous les matchs sont présents."""
        url = f"{host}/service-api/LiveBet/Open/GetCoupon"
        payload = {"Guid": code, "Lng": "fr", "partner": self.partner}
        expected = len(expected_events)
        try:
            response = self._post(url, payload)
            data = response.json()
        except (requests.RequestException, ValueError) as exc:
            # A verification outage is not a proof of validity. The caller must
            # never treat an unreachable control as a certified coupon.
            return {"valid": False, "verified": False, "found": None,
                    "expected": expected,
                    "reason": f"Vérification indisponible ({type(exc).__name__})"}
        status_code = getattr(response, "status_code", 200)
        if status_code != 200:
            return {"valid": False, "verified": False, "found": None,
                    "expected": expected,
                    "reason": f"Vérification indisponible (HTTP {status_code})"}
        if not isinstance(data, dict) or not data.get("Success"):
            return {"valid": False, "verified": True, "found": 0,
                    "expected": expected,
                    "reason": _api_reason(data, "Coupon introuvable")}
        value = data.get("Value")
        events = value.get("Events") if isinstance(value, dict) else value
        found = len(events) if isinstance(events, list) else 0
        if found < expected:
            return {"valid": False, "verified": True, "found": found,
                    "expected": expected,
                    "reason": f"Matchs expirés ({found}/{expected} valides)"}
        return {"valid": True, "verified": True, "found": found,
                "expected": expected, "reason": "OK"}

    def generate_coupon(self, selections: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Crée le code, avec un nouvel essai si la cote a changé entre-temps."""
        if not selections:
            return _failure("Aucune sélection fournie.", bookmaker=self.bookmaker,
                            partner=self.partner)

        base: List[Dict[str, Any]] = []
        errors: List[str] = []
        for index, selection in enumerate(selections, start=1):
            game_id = _as_int(selection.get("game_id"))
            type_id = _as_int(selection.get("type"))
            param = _as_float(selection.get("param", 0))
            coef = _as_float(selection.get("coef"))
            if game_id is None or game_id <= 0:
                errors.append(f"sélection {index} : identifiant de match invalide")
            elif type_id is None or type_id <= 0:
                errors.append(f"sélection {index} : type de marché invalide")
            elif param is None:
                errors.append(f"sélection {index} : paramètre de marché invalide")
            elif coef is not None and coef <= 1:
                errors.append(f"sélection {index} : cote invalide")
            else:
                base.append({"game_id": game_id, "type": type_id,
                             "param": float(param), "coef": coef,
                             "home": selection.get("home"),
                             "away": selection.get("away")})
        if errors:
            return _failure("Sélections invalides : " + " ; ".join(errors),
                            bookmaker=self.bookmaker, partner=self.partner)

        last_error = "Serveurs injoignables"
        for attempt in range(2):
            prepared, missing = self._apply_live_odds(
                base, self.fetch_live_odds(), require_live_price=self.is_real)
            if missing:
                if self.is_real:
                    return _failure(
                        "Aucun prix disponible, ni en direct ni au moment de la sélection, pour : "
                        + ", ".join(missing)
                        + ". Ce match n'est plus coté par le bookmaker : remplacez-le "
                          "ou relancez la création une fois le match lancé.",
                        bookmaker=self.bookmaker, partner=self.partner)
                return _failure(
                    "Cote indisponible pour : " + ", ".join(missing)
                    + ". Relancez la génération du coupon.",
                    bookmaker=self.bookmaker, partner=self.partner)
            coupon_type = 2 if len(prepared) > 1 else 1
            payload = {
                "Events": [
                    {
                        "GameId": selection["game_id"],
                        "Kind": (self.real_match_kinds.get(selection["game_id"], 3)
                                 if self.is_real else 1),  # Réel : 1 live / 3 pré-match; FIFA : 1.
                        "Type": selection["type"],
                        "Coef": selection["coef"],
                        "Price": selection["coef"],
                        "Param": selection["param"],
                        "PlayerId": 0,
                        "Seconds": 0,
                    }
                    for selection in prepared
                ],
                "Summ": "0",  # 0 = code partageable, sans mise
                "Lng": "fr",
                "Vid": 0,
                "Source": 0,
                "Type": coupon_type,
                "CfView": 0,
                "notWait": False,
                "partner": self.partner,
            }

            price_changed = False
            for host in self.hosts:
                try:
                    code, error = self._save_coupon(host, payload)
                except requests.RequestException:
                    last_error = f"Erreur réseau sur {host}"
                    continue
                if not code:
                    last_error = error or f"Création refusée sur {host}"
                    if self._is_price_error(last_error):
                        price_changed = True
                    continue
                verification = self.verify_code(host, code, prepared)
                if verification["valid"]:
                    stored_prices = sum(
                        1 for item in prepared if item.get("price_source") == "stored")
                    return {
                        "success": True,
                        "code": code,
                        "bookmaker": self.bookmaker,
                        "host_used": host,
                        "partner": self.partner,
                        "matches_count": len(prepared),
                        "error": None,
                        "price_source": "stored" if stored_prices else "live",
                        "price_warning": (
                            f"{stored_prices} cote(s) reprises du moment de la sélection : "
                            "le bookmaker peut les avoir ajustées depuis." if stored_prices else None),
                        "verification": verification,
                    }
                if verification.get("verified", True):
                    last_error = f"Code {code} rejeté : {verification['reason']}"
                else:
                    # The code exists but could not be certified. It is not a
                    # rejection: keep trying the other mirrors, but never
                    # report it as valid.
                    last_error = f"Code {code} non vérifié : {verification['reason']}"

            # Une seule seconde tentative : on relit les cotes immédiatement
            # après un refus de type « Price changed ».
            if price_changed and attempt == 0:
                continue
            break

        return _failure(last_error, bookmaker=self.bookmaker,
                        partner=self.partner)


def generate_coupon_from_picks(picks: Iterable[Any], bookmaker: str = "888starz") -> Dict[str, Any]:
    """Point d'entrée utilisé par l'application à partir des sélections en base."""
    picks = list(picks)
    real_flags = [str(_pick_value(pick, "engine", "") or "").strip().upper().startswith("CALIBRE")
                  for pick in picks]
    if any(real_flags) and not all(real_flags):
        return _failure("Un code bookmaker ne peut pas mélanger matchs réels et FIFA.")
    try:
        normalized = normalize_bookmaker(bookmaker)
    except CouponBuildError as exc:
        return _failure(str(exc))
    selections, errors = selections_from_picks(picks)
    if errors:
        return _failure(
            "Impossible de convertir ce coupon en code bookmaker : " + " ; ".join(errors)
            + ". Marchés compatibles : 1X2, Double chance, Total de buts, "
              "Totaux par équipe, Les deux marquent, Handicap ; en PES et SEGA aussi "
              "Pair / Impair et Score exact.",
            bookmaker=normalized, extra={"unsupported": errors})
    if not selections:
        return _failure("Ce coupon ne contient aucune sélection exploitable.",
                        bookmaker=normalized)
    return CouponManager(normalized, is_real=bool(real_flags and all(real_flags))).generate_coupon(selections)
