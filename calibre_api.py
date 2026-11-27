"""Safe server-side adapter for the public CALIBRE football prediction API.

The feed and CALIBRE share league identifiers, but team labels may be in a
different alphabet. This module resolves both teams against the selected
league roster and refuses ambiguous or unrecognised matches instead of
letting CALIBRE silently fall back to a virtual league or league averages.
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
import math
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests


API_BASE = os.getenv(
    "CALIBRE_API_BASE", "https://realworld-market-oracle.lovable.app/api/public/v1"
).strip().rstrip("/")
API_KEY = os.getenv("CALIBRE_API_KEY", "").strip()
TIMEOUT = (5, 30)
# Les notes CALIBRE sont figées par conception (dernière mise à jour le
# 23/10/2026). Un seuil de 45 jours coupait tout le moteur réel au bout de six
# semaines ; 120 jours laissent le temps au fournisseur de rafraîchir ses données.
MAX_DATA_AGE_DAYS = max(1, int(os.getenv("CALIBRE_MAX_DATA_AGE_DAYS", "120")))
# Niveau minimal accepté : "", "faible", "moyenne" ou "elevee". Vide = aucune
# restriction, comportement historique conservé.
MIN_RELIABILITY = os.getenv("CALIBRE_MIN_RELIABILITY", "").strip().lower()
ROSTER_CACHE_SECONDS = 6 * 60 * 60
ROSTER_FAILURE_SECONDS = 10 * 60
HEALTH_CACHE_SECONDS = 5 * 60
PREDICTION_CACHE_SECONDS = 5 * 60
MIN_TEAM_MATCH_SCORE = 0.90
MIN_TEAM_MATCH_MARGIN = 0.08
_RELIABILITY_ORDER = {"faible": 0, "moyenne": 1, "elevee": 2}

_LOCK = threading.RLock()
_ROSTER_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_ROSTER_FAILURE_CACHE: dict[str, float] = {}
_LEAGUE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_HEALTH_CACHE: dict[str, Any] = {"at": 0.0, "value": None}
_PREDICTION_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_TEAM_LOOKUP_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any] | None]] = {}

_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e",
    "ё": "yo", "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k",
    "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "",
    "э": "e", "ю": "yu", "я": "ya",
}

# Explicit alternatives cover common transliterations whose spelling does not
# follow a reversible character-by-character rule (Chelsea/Челси, Bayern/Бавария).
_TEAM_ALIASES = {
    "chelsea": {"chelsi"},
    "bayern munich": {"bavariya", "bavariya myunkhen"},
    "manchester city": {"manchester siti"},
    "manchester united": {"manchester yunaited", "manchester yunayted"},
    "real madrid": {"real madrid"},
    "barcelona": {"barselona"},
    "atletico madrid": {"atletiko madrid"},
    "tottenham hotspur": {"tottenhem hotspur"},
    "paris saint germain": {"parizh saint zhermen", "pszh"},
    "sc bengaluru": {"sk bengaluru"},
    "chung ang university": {"universitet chunan"},
    "university ulsan": {"universitet ulsan"},
}

_NON_REAL_LEAGUE_MARKERS = (
    "fifa", "efootball", "e-football", "esoccer", "e-soccer", "esports",
    "e-sports", "cyber league", "virtual", "short football", "3x3", "4x4",
    "5x5", "budnesliga", "volta", "penalty shootout", "highscore",
    "student league", "team vs player", "statistics round", "duel of the players",
    "alternative",
)


class CalibreError(RuntimeError):
    """A safe, user-readable reason why a prediction could not be produced."""


def _norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _transliterate(value: Any) -> str:
    raw = str(value or "").casefold()
    text = "".join(_CYRILLIC.get(ch, ch) for ch in raw)
    return _norm(text)


def _variants(value: Any) -> set[str]:
    normal = _norm(value)
    transliterated = _transliterate(value)
    variants = {item for item in (normal, transliterated) if item}
    aliases = _TEAM_ALIASES.get(normal)
    if aliases:
        variants.update(aliases)
    # Common romanisation variants; these are still subjected to a strict,
    # unique-match threshold below.
    for item in tuple(variants):
        variants.add(item.replace("kh", "h"))
        variants.add(item.replace("zh", "j"))
        variants.add(item.replace("ts", "c"))
        variants.add(item.replace("y", "i"))
    return {item for item in variants if item}


def _request(method: str, path: str, *, params=None, payload=None) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if API_KEY:
        headers["X-API-Key"] = API_KEY
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            response = requests.request(
                method, f"{API_BASE}/{path.lstrip('/')}" , params=params,
                json=payload, headers=headers, timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(0.4)
                continue
            raise CalibreError("CALIBRE est momentanément indisponible.") from exc
        # Une erreur serveur passagère mérite un second essai ; une erreur de
        # paramètres (4xx) est définitive et ne doit pas être rejouée.
        if response.status_code >= 500 and attempt == 0:
            last_error = CalibreError(f"CALIBRE a renvoyé HTTP {response.status_code}.")
            time.sleep(0.6)
            continue
        break
    else:  # pragma: no cover - boucle toujours interrompue ci-dessus
        raise CalibreError("CALIBRE est momentanément indisponible.") from last_error
    try:
        data = response.json()
    except ValueError as exc:
        raise CalibreError("CALIBRE a renvoyé une réponse illisible.") from exc
    if not response.ok or not isinstance(data, dict) or data.get("ok") is False:
        error = data.get("erreur") if isinstance(data, dict) else None
        message = error.get("message") if isinstance(error, dict) else None
        raise CalibreError(str(message or "CALIBRE n’a pas accepté cette demande.")[:220])
    return data


def health(*, force: bool = False) -> dict[str, Any]:
    now = time.monotonic()
    with _LOCK:
        cached = _HEALTH_CACHE.get("value")
        if not force and cached and now - float(_HEALTH_CACHE.get("at") or 0) < HEALTH_CACHE_SECONDS:
            return dict(cached)
    data = _request("GET", "sante")
    model = data.get("modele") if isinstance(data.get("modele"), dict) else {}
    updated = model.get("derniere_mise_a_jour_donnees")
    try:
        stamp = dt.datetime.fromisoformat(str(updated).replace("Z", "+00:00"))
        age = max(0.0, (dt.datetime.now(dt.timezone.utc) - stamp).total_seconds() / 86400)
    except (TypeError, ValueError):
        stamp, age = None, None
    result = {
        "service": data.get("service", "Calibre API"),
        "model_version": str(model.get("version") or "inconnue"),
        "data_updated_at": updated,
        "data_age_days": round(age, 1) if age is not None else None,
        "data_stale": age is None or age > MAX_DATA_AGE_DAYS,
        "max_data_age_days": MAX_DATA_AGE_DAYS,
        "data_warning": None,
        "api_time": data.get("heure"),
    }
    if result["data_stale"]:
        # Les notes CALIBRE sont figées par conception : on continue à publier
        # en signalant la date réelle, au lieu de couper tout le moteur réel.
        result["data_warning"] = (
            "Données CALIBRE du "
            + (str(updated)[:10] if updated else "jour inconnu")
            + " ; la confiance est plafonnée."
        )
        # Garde-fou absolu : au-delà de trois fois le seuil, les données ne
        # décrivent plus la saison en cours et la prédiction est refusée.
        if age is not None and age > MAX_DATA_AGE_DAYS * 3:
            raise CalibreError("Les données CALIBRE sont trop anciennes pour publier une prédiction fiable.")
    with _LOCK:
        _HEALTH_CACHE.update(at=now, value=result)
    return result


def _league_roster(league_id: str) -> list[dict[str, Any]]:
    now = time.monotonic()
    with _LOCK:
        cached = _ROSTER_CACHE.get(league_id)
        if cached and now - cached[0] < ROSTER_CACHE_SECONDS:
            return [dict(row) for row in cached[1]]
        failed_at = _ROSTER_FAILURE_CACHE.get(league_id)
        if failed_at and now - failed_at < ROSTER_FAILURE_SECONDS:
            raise CalibreError("Effectif CALIBRE indisponible pour cette ligue.")
    try:
        return _load_league_roster(league_id, now)
    except CalibreError:
        # Mémoriser l'échec évite de retélécharger un effectif incomplet pour
        # chaque match d'un même lot ; le repli par équipe prend le relais.
        with _LOCK:
            _ROSTER_FAILURE_CACHE[league_id] = now
        raise


def _load_league_roster(league_id: str, now: float) -> list[dict[str, Any]]:
    data = _request("GET", "equipes", params={"ligue_id": league_id, "limite": 200})
    rows = data.get("equipes")
    if not isinstance(rows, list) or not rows:
        raise CalibreError("CALIBRE ne publie pas d’équipes pour la ligue de ce match.")
    if len(rows) < int(data.get("total") or len(rows)):
        raise CalibreError("La liste CALIBRE de cette ligue est incomplète ; aucun rapprochement sûr n’est possible.")
    roster = [dict(row) for row in rows if isinstance(row, dict) and row.get("nom")]
    if not roster or any(str(row.get("ligue_id")) != league_id for row in roster):
        raise CalibreError("La ligue retournée par CALIBRE ne correspond pas à celle du match.")
    with _LOCK:
        _ROSTER_CACHE[league_id] = (now, roster)
    return [dict(row) for row in roster]


def _lookup_team(source_name: Any, source_alt_name: Any,
                 league_id: str) -> dict[str, Any] | None:
    """Resolve one team directly when a league roster is too large to download.

    `/equipes` returns at most 200 rows, so a championship with more teams
    cannot be matched against a full roster. Querying by name inside the
    confirmed league keeps the strict uniqueness check without loading the
    whole competition.
    """
    query = str(source_name or source_alt_name or "").strip()
    if not query:
        return None
    key = (_norm(query), str(league_id))
    now = time.monotonic()
    with _LOCK:
        cached = _TEAM_LOOKUP_CACHE.get(key)
        if cached and now - cached[0] < ROSTER_CACHE_SECONDS:
            return dict(cached[1]) if cached[1] else None
    try:
        data = _request("GET", "equipes",
                        params={"q": query, "ligue_id": league_id, "limite": 200})
    except CalibreError:
        return None
    rows = [row for row in (data.get("equipes") or [])
            if isinstance(row, dict) and row.get("nom")
            and str(row.get("ligue_id")) == str(league_id)]
    resolved = None
    if rows:
        try:
            resolved = _resolve_team(source_name, source_alt_name, rows)
        except CalibreError:
            resolved = None
    with _LOCK:
        _TEAM_LOOKUP_CACHE[key] = (now, dict(resolved) if resolved else None)
    return dict(resolved) if resolved else None


def _confirm_real_league(league_id: str, source_label: str) -> dict[str, Any]:
    """Require CALIBRE itself to confirm the source competition and its ID."""
    now = time.monotonic()
    with _LOCK:
        cached = _LEAGUE_CACHE.get(league_id)
        if cached and now - cached[0] < ROSTER_CACHE_SECONDS:
            league = dict(cached[1])
        else:
            league = None
    if league is None:
        data = _request("GET", "ligues", params={"q": source_label, "limite": 200})
        rows = data.get("ligues")
        if not isinstance(rows, list):
            raise CalibreError("CALIBRE n’a pas confirmé la ligue de ce match.")
        league = next((dict(row) for row in rows
                       if isinstance(row, dict) and str(row.get("id")) == league_id), None)
        if league is None:
            raise CalibreError("Cette ligue réelle n’existe pas dans le catalogue CALIBRE.")
        with _LOCK:
            _LEAGUE_CACHE[league_id] = (now, dict(league))
    api_name = str(league.get("nom") or "").strip()
    if not api_name or any(marker in _norm(api_name) for marker in _NON_REAL_LEAGUE_MARKERS):
        raise CalibreError("CALIBRE associe ce numéro à une compétition virtuelle.")
    source_tokens, api_tokens = set(_norm(source_label).split()), set(_norm(api_name).split())
    overlap = len(source_tokens & api_tokens) / max(1, min(len(source_tokens), len(api_tokens)))
    similarity = difflib.SequenceMatcher(None, _norm(source_label), _norm(api_name)).ratio()
    if _norm(source_label) != _norm(api_name) and overlap < 0.70 and similarity < 0.72:
        raise CalibreError("Le nom de la ligue du flux ne correspond pas à CALIBRE.")
    return league


def _resolve_team(source_name: Any, source_alt_name: Any, roster: list[dict[str, Any]]) -> dict[str, Any]:
    source_variants = _variants(source_name) | _variants(source_alt_name)
    if not source_variants:
        raise CalibreError("Nom d’équipe absent du flux de match.")
    scored = []
    for team in roster:
        target_variants = _variants(team.get("nom"))
        # Team aliases above are keyed by their English spelling too.
        for english, aliases in _TEAM_ALIASES.items():
            if _norm(team.get("nom")) in aliases or _transliterate(team.get("nom")) in aliases:
                target_variants.add(english)
        if source_variants & target_variants:
            score = 1.0
        else:
            score = max((difflib.SequenceMatcher(None, left, right).ratio()
                         for left in source_variants for right in target_variants), default=0.0)
        scored.append((score, team))
    scored.sort(key=lambda row: row[0], reverse=True)
    best_score, best = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0
    if best_score < MIN_TEAM_MATCH_SCORE or best_score - second_score < MIN_TEAM_MATCH_MARGIN:
        raise CalibreError(f"Équipe non rapprochée sans ambiguïté dans CALIBRE : {source_name}.")
    return dict(best)


# Every market the real feed publishes, keyed by its Relay G/T identity.
# The third flag marks the CALIBRE keys that carry a signed line: handicap
# lines keep the bookmaker sign, totals are always quoted as positive lines.
_FEED_MARKETS: dict[tuple[int, int], tuple[str, bool, bool]] = {
    (1, 1): ("W1", False, False),
    (1, 2): ("X", False, False),
    (1, 3): ("W2", False, False),
    # Double chance is published as G=8/T=4-6; some feeds alias it on G=3.
    (8, 4): ("1X", False, False),
    (8, 5): ("12", False, False),
    (8, 6): ("X2", False, False),
    (3, 4): ("1X", False, False),
    (3, 5): ("12", False, False),
    (3, 6): ("X2", False, False),
    (19, 180): ("BTTS-OUI", False, False),
    (19, 181): ("BTTS-NON", False, False),
    (20, 180): ("BTTS-OUI", False, False),
    (20, 181): ("BTTS-NON", False, False),
    # Total goals: G=17 (line feed) / G=18 (alias), line in P.
    (17, 9): ("TO", True, False),
    (17, 10): ("TU", True, False),
    (18, 9): ("TO", True, False),
    (18, 10): ("TU", True, False),
    # Team totals: home on G=15/T=11-12, away on G=62/T=13-14.
    (15, 11): ("IT1O", True, False),
    (15, 12): ("IT1U", True, False),
    (62, 13): ("IT2O", True, False),
    (62, 14): ("IT2U", True, False),
    # Main Asian handicap (G=2) and its quarter-line twin (G=2854).
    (2, 7): ("H1", True, True),
    (2, 8): ("H2", True, True),
    (2854, 3829): ("H1", True, True),
    (2854, 3830): ("H2", True, True),
    # Alternate quarter/half total lines.
    (99, 3827): ("TO", True, False),
    (99, 3828): ("TU", True, False),
}


def _format_line(value: float, signed: bool) -> str:
    rounded = round(float(value), 2)
    if abs(rounded - round(rounded)) < 1e-9:
        text = str(int(round(rounded)))
    else:
        text = f"{rounded:g}"
    if signed and rounded > 0:
        text = f"+{text}"
    return text


def _book_odds(match: dict[str, Any]) -> dict[str, float]:
    """Map every published feed quote to the CALIBRE `cotes` key it prices.

    CALIBRE prices a market only when it receives that market's odds, so the
    adapter forwards the whole book (1X2, double chance, totals, team totals,
    BTTS, handicap and quarter lines) instead of the 1X2 trio alone. Parity
    and exact score are not published by the feed and stay model-priced.
    """
    odds: dict[str, float] = {}
    seen: set[tuple[str, float]] = set()
    for container in ("AE", "E"):
        rows = match.get(container)
        if not isinstance(rows, list):
            continue
        for item in rows:
            if not isinstance(item, dict):
                continue
            try:
                group = int(item.get("G", -1))
                type_id = int(item.get("T", -1))
                price = float(item.get("C"))
                line = float(item.get("P") or 0.0)
            except (TypeError, ValueError):
                continue
            key_info = _FEED_MARKETS.get((group, type_id))
            if not key_info or price <= 1 or not math.isfinite(price):
                continue
            prefix, carries_line, signed = key_info
            key = f"{prefix}({_format_line(line, signed)})" if carries_line else prefix
            # The first container and the first group win: AE precedes E and
            # G=8 precedes the legacy G=3 alias.
            marker = (key, round(line, 2) if carries_line else 0.0)
            if marker in seen:
                continue
            seen.add(marker)
            odds[key] = price
    return odds


def prepare_match(match: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(match, dict) or not match.get("O1") or not match.get("O2"):
        raise CalibreError("Données de match incomplètes.")
    league = str(match.get("LE") or match.get("L") or "").strip()
    league_key = _norm(league)
    if any(marker in league_key for marker in _NON_REAL_LEAGUE_MARKERS):
        raise CalibreError("Cette compétition est virtuelle ou simulée et n’est pas traitée comme football réel.")
    league_id = str(match.get("LI") or "").strip()
    if not league_id.isdigit():
        raise CalibreError("Identifiant de ligue absent : CALIBRE ne peut pas être aligné sûrement sur ce match.")
    league_info = _confirm_real_league(league_id, league)
    # Charger l'effectif une fois par ligue (cache 6 h). Si la ligue dépasse la
    # limite de 200 équipes publiée par CALIBRE, on retombe sur une recherche
    # ciblée par équipe afin de conserver le contrôle d'unicité.
    now = time.monotonic()
    with _LOCK:
        cached_roster = _ROSTER_CACHE.get(league_id)
        roster = ([dict(row) for row in cached_roster[1]]
                  if cached_roster and now - cached_roster[0] < ROSTER_CACHE_SECONDS else [])
    if not roster:
        try:
            roster = _league_roster(league_id)
        except CalibreError:
            roster = []
    if any(_norm(name) in {"home", "away", "a domicile", "a l exterieur", "unknown"}
           for name in (match.get("O1"), match.get("O2"))):
        raise CalibreError("Le flux n’a pas fourni les noms réels des deux équipes.")
    home = None
    away = None
    if roster:
        try:
            home = _resolve_team(match.get("O1"), match.get("O1E"), roster)
        except CalibreError:
            home = None
        try:
            away = _resolve_team(match.get("O2"), match.get("O2E"), roster)
        except CalibreError:
            away = None
    if home is None:
        home = _lookup_team(match.get("O1"), match.get("O1E"), league_id)
    if away is None:
        away = _lookup_team(match.get("O2"), match.get("O2E"), league_id)
    if home and away and str(home.get("id")) == str(away.get("id")):
        raise CalibreError("Les deux équipes correspondent à la même équipe CALIBRE.")
    # Le catalogue a confirmé l'identifiant et le nom du championnat. En cas
    # d'équipe absente, on demande la moyenne de cette ligue réelle; les équipes
    # inconnues seront signalées par CALIBRE et la fiabilité restera faible.
    home_name = str(home.get("nom") if home else (match.get("O1E") or match.get("O1")))
    away_name = str(away.get("nom") if away else (match.get("O2E") or match.get("O2")))
    return {
        "domicile": home_name,
        "exterieur": away_name,
        "ligue_id": league_id,
        "cotes": _book_odds(match),
        "marches": ["1x2", "double_chance", "total_buts", "total_equipe_domicile",
                    "total_equipe_exterieure", "les_deux_equipes_marquent", "handicap",
                    "pair_impair", "score_exact"],
        "nb_scores": 12,
        "_teams": {"home": home, "away": away},
        "_source_names": {
            "home": [str(name) for name in (match.get("O1"), match.get("O1E")) if name],
            "away": [str(name) for name in (match.get("O2"), match.get("O2E")) if name],
        },
        "_league": league_info,
    }


def _validate_response(raw: dict[str, Any], prepared: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    model_match = raw.get("match") if isinstance(raw.get("match"), dict) else {}
    home = model_match.get("domicile") if isinstance(model_match.get("domicile"), dict) else {}
    away = model_match.get("exterieur") if isinstance(model_match.get("exterieur"), dict) else {}
    league = model_match.get("ligue") if isinstance(model_match.get("ligue"), dict) else {}
    expected_home = prepared["_teams"]["home"]
    expected_away = prepared["_teams"]["away"]
    if str(league.get("id")) != prepared["ligue_id"]:
        raise CalibreError("CALIBRE a changé de ligue pour ce match ; prédiction refusée.")
    for side, result, expected in (("home", home, expected_home), ("away", away, expected_away)):
        if expected:
            if result.get("inconnue") or str(result.get("id")) != str(expected.get("id")):
                raise CalibreError("Les équipes renvoyées par CALIBRE ne correspondent pas à la ligue du flux.")
        elif not result.get("inconnue"):
            if str(result.get("ligue_id")) != prepared["ligue_id"]:
                raise CalibreError("CALIBRE a associé une équipe à une autre ligue.")
            source_variants = set().union(*(
                _variants(name) for name in prepared["_source_names"][side]))
            api_variants = _variants(result.get("nom"))
            score = max((difflib.SequenceMatcher(None, left, right).ratio()
                         for left in source_variants for right in api_variants), default=0.0)
            if not source_variants.intersection(api_variants) and score < MIN_TEAM_MATCH_SCORE:
                raise CalibreError("CALIBRE a rapproché un nom d’équipe ambigu.")
    reliability = raw.get("fiabilite") if isinstance(raw.get("fiabilite"), dict) else {}
    return {
        "ok": True,
        "model": meta,
        "match": model_match,
        "fiabilite": reliability,
        "buts_attendus": raw.get("buts_attendus") or {},
        "probabilites_principales": raw.get("probabilites_principales") or {},
        "auto": raw.get("auto") or {},
        "jouables": raw.get("jouables") if isinstance(raw.get("jouables"), list) else [],
        "marches": raw.get("marches") if isinstance(raw.get("marches"), dict) else {},
        "suggestions": raw.get("suggestions"),
        "cotes_envoyees": prepared.get("cotes") or {},
        "equipe_domicile_source": (expected_home.get("nom") if expected_home
                                    else prepared["_source_names"]["home"][0]),
        "equipe_exterieure_source": (expected_away.get("nom") if expected_away
                                     else prepared["_source_names"]["away"][0]),
        "profils_equipes": {
            "domicile": "moyenne_ligue" if home.get("inconnue") else "equipe_connue",
            "exterieur": "moyenne_ligue" if away.get("inconnue") else "equipe_connue",
        },
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }


def predict_match(match: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
    meta = health()
    prepared = prepare_match(match)
    cache_key = json.dumps({k: v for k, v in prepared.items() if k != "_teams"},
                           sort_keys=True, ensure_ascii=False)
    now = time.monotonic()
    with _LOCK:
        cached = _PREDICTION_CACHE.get(cache_key)
        if not force and cached and now - cached[0] < PREDICTION_CACHE_SECONDS:
            return dict(cached[1])
    payload = {k: v for k, v in prepared.items() if not k.startswith("_")}
    raw = _request("POST", "predire", payload=payload)
    result = _validate_response(raw, prepared, meta)
    with _LOCK:
        _PREDICTION_CACHE[cache_key] = (now, result)
        if len(_PREDICTION_CACHE) > 500:
            oldest = sorted(_PREDICTION_CACHE.items(), key=lambda row: row[1][0])[:100]
            for key, _ in oldest:
                _PREDICTION_CACHE.pop(key, None)
    return result


def predict_batch(matches: list[dict[str, Any]], *, common: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if not matches:
        return []
    if len(matches) > 50:
        raise CalibreError("CALIBRE accepte au maximum 50 matchs par lot.")
    meta = health()
    # Confirmer les ligues en parallèle : une demande couvrant plusieurs
    # championnats n'attend pas un aller-retour réseau séquentiel par ligue.
    league_ids = sorted({str(match.get("LI")) for match in matches
                         if isinstance(match, dict) and str(match.get("LI") or "").isdigit()})
    if league_ids:
        labels_by_id = {}
        for match in matches:
            if not isinstance(match, dict):
                continue
            league_id = str(match.get("LI") or "")
            label = str(match.get("LE") or match.get("L") or "").strip()
            if league_id in league_ids and label:
                labels_by_id.setdefault(league_id, label)
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(labels_by_id) * 2))) as pool:
            futures = []
            for league_id, label in labels_by_id.items():
                futures.append(pool.submit(_confirm_real_league, league_id, label))
                # Précharger l'effectif en parallèle : prepare_match le réutilise
                # ensuite depuis le cache au lieu d'attendre ligue par ligue.
                futures.append(pool.submit(_league_roster, league_id))
            for future in as_completed(futures):
                try:
                    future.result()
                except CalibreError:
                    # La préparation individuelle conserve le motif précis.
                    pass
        # Ligues trop grandes pour un effectif complet : résoudre les équipes
        # en parallèle, une seule fois par nom, pour ne pas enchaîner deux
        # appels réseau par match dans la génération d'un coupon.
        fallback_names: set[tuple[str, str, str]] = set()
        for match in matches:
            if not isinstance(match, dict):
                continue
            league_id = str(match.get("LI") or "")
            if league_id not in league_ids:
                continue
            cached = _ROSTER_CACHE.get(league_id)
            if cached and time.monotonic() - cached[0] < ROSTER_CACHE_SECONDS:
                continue
            for name_key, alt_key in (("O1", "O1E"), ("O2", "O2E")):
                name = str(match.get(name_key) or "").strip()
                alt = str(match.get(alt_key) or "").strip()
                if name or alt:
                    fallback_names.add((name, alt, league_id))
        if fallback_names:
            with ThreadPoolExecutor(max_workers=min(8, len(fallback_names))) as pool:
                futures = [pool.submit(_lookup_team, name, alt, league_id)
                           for name, alt, league_id in fallback_names]
                for future in as_completed(futures):
                    try:
                        future.result()
                    except CalibreError:
                        pass
    prepared = []
    errors: dict[int, str] = {}
    for index, match in enumerate(matches):
        try:
            prepared.append((index, prepare_match(match)))
        except CalibreError as exc:
            errors[index] = str(exc)
    results: dict[int, dict[str, Any]] = {
        index: {"ok": False, "error": message} for index, message in errors.items()
    }
    if prepared:
        payload = {
            "commun": dict(common or {}),
            "matchs": [{k: v for k, v in item.items() if not k.startswith("_")}
                       for _, item in prepared],
        }
        raw = _request("POST", "predire-lot", payload=payload)
        rows = raw.get("resultats")
        if not isinstance(rows, list):
            raise CalibreError("CALIBRE a renvoyé un lot illisible.")
        for position, (original_index, item) in enumerate(prepared):
            row = rows[position] if position < len(rows) and isinstance(rows[position], dict) else {}
            if not row.get("ok"):
                error = row.get("erreur") if isinstance(row.get("erreur"), dict) else {}
                results[original_index] = {"ok": False, "error": str(error.get("message") or "CALIBRE n’a pas analysé ce match.")}
                continue
            try:
                results[original_index] = _validate_response(row, item, meta)
            except CalibreError as exc:
                results[original_index] = {"ok": False, "error": str(exc)}
    return [results[index] for index in range(len(matches))]


def recommendations(prediction: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten every CALIBRE market into the application's tracked-pick shape."""
    if not prediction or not prediction.get("ok"):
        return []
    output = []
    market_families = {
        "1x2": "1X2", "double_chance": "Double chance", "total_buts": "Total de buts",
        "total_equipe_domicile": "Total équipe domicile",
        "total_equipe_exterieure": "Total équipe extérieur",
        "les_deux_equipes_marquent": "Les deux marquent", "handicap": "Handicap",
        "pair_impair": "Pair / impair", "score_exact": "Score exact",
    }
    reliability = prediction.get("fiabilite") or {}
    score = reliability.get("score")
    level_label = str(reliability.get("niveau") or "faible").strip().lower()
    level = "".join(ch for ch in unicodedata.normalize("NFKD", level_label)
                    if not unicodedata.combining(ch))
    # Seuil facultatif : si CALIBRE_MIN_RELIABILITY est défini, une prédiction
    # trop peu étayée n'est pas proposée au coupon.
    minimum_level = _RELIABILITY_ORDER.get(MIN_RELIABILITY)
    if minimum_level is not None and _RELIABILITY_ORDER.get(level, 0) < minimum_level:
        return []
    try:
        confidence = float(score) / 100 if score is not None else None
    except (TypeError, ValueError):
        confidence = None
    model_meta = prediction.get("model") if isinstance(prediction.get("model"), dict) else {}
    data_warning = model_meta.get("data_warning")
    if data_warning and confidence is not None:
        confidence = min(confidence, 0.5)
    auto = prediction.get("auto") if isinstance(prediction.get("auto"), dict) else {}
    auto_selection = auto.get("selection") if isinstance(auto.get("selection"), dict) else {}
    auto_key = str(auto_selection.get("cle") or "").strip().upper()
    auto_market = str(auto_selection.get("marche") or "").strip()
    auto_line = auto_selection.get("ligne")
    if auto_line is None and auto_key:
        auto_line_match = re.search(r"\(([-+]?\d+(?:\.\d+)?)\)", auto_key)
        if auto_line_match:
            try:
                auto_line = float(auto_line_match.group(1))
            except ValueError:
                auto_line = None
    if auto_line is not None:
        try:
            auto_line = float(auto_line)
        except (TypeError, ValueError):
            pass

    def _same_line(left: Any, right: Any) -> bool:
        if left is None and right is None:
            return True
        try:
            return abs(float(left) - float(right)) < 1e-9
        except (TypeError, ValueError):
            return False

    for market_id, block in (prediction.get("marches") or {}).items():
        family = market_families.get(market_id)
        rows = block.get("selections") if isinstance(block, dict) else None
        if not family or not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = str(row.get("cle") or "").strip().upper()
            probability = row.get("probabilite")
            try:
                probability = float(probability)
            except (TypeError, ValueError):
                continue
            if not 0 < probability <= 1:
                continue
            line = row.get("ligne")
            if line is None:
                line_match = re.search(r"\(([-+]?\d+(?:\.\d+)?)\)", key)
                if line_match:
                    try:
                        line = float(line_match.group(1))
                    except ValueError:
                        line = None
            if line is not None:
                try:
                    line = float(line)
                except (TypeError, ValueError):
                    pass
            raw_selection = ""
            if key == "W1": raw_selection = "home"
            elif key == "X": raw_selection = "draw"
            elif key == "W2": raw_selection = "away"
            elif key in {"1X", "12", "X2"}: raw_selection = key
            elif key.startswith("TO("): raw_selection = "over"
            elif key.startswith("TU("): raw_selection = "under"
            elif key.startswith("IT1O("): raw_selection = "over"
            elif key.startswith("IT1U("): raw_selection = "under"
            elif key.startswith("IT2O("): raw_selection = "over"
            elif key.startswith("IT2U("): raw_selection = "under"
            elif key == "BTTS-OUI": raw_selection = "yes"
            elif key == "BTTS-NON": raw_selection = "no"
            elif key.startswith("H1("): raw_selection = "home"
            elif key.startswith("H2("): raw_selection = "away"
            elif key == "PAIR": raw_selection = "even"
            elif key == "IMPAIR": raw_selection = "odd"
            elif key.startswith("CS("): raw_selection = key[3:-1].replace(":", "-")
            if not raw_selection:
                continue
            try:
                fair = float(row.get("cote_juste")) if row.get("cote_juste") is not None else None
                book = float(row.get("cote_bookmaker")) if row.get("cote_bookmaker") is not None else None
            except (TypeError, ValueError):
                fair, book = None, None
            # Une ligne entière (TO(3), H1(-1)) peut être remboursée : sans cette
            # probabilité, la valeur affichée serait trop optimiste.
            try:
                refund = float(row.get("probabilite_remboursement") or 0.0)
            except (TypeError, ValueError):
                refund = 0.0
            refund = min(max(refund, 0.0), max(0.0, 1.0 - probability))
            try:
                value = float(row.get("valeur")) if row.get("valeur") is not None else None
            except (TypeError, ValueError):
                value = None
            if value is None and book is not None:
                value = probability * (book - 1) - (1 - probability - refund)
            is_auto = (key == auto_key and market_id == auto_market
                       and _same_line(line, auto_line))
            output.append({
                "family": family, "market": family, "selection": raw_selection,
                "raw_selection": raw_selection, "line": line,
                "probability": probability, "fair_odds": fair, "book_odds": book,
                "refund_probability": refund,
                "calibre_key": key, "calibre_market": market_id,
                "calibre_choice": str(row.get("choix") or key),
                "calibre_value": value, "calibre_playable": bool(row.get("jouable")),
                "calibre_auto": is_auto,
                "provider_count": 1, "provider_total": 1,
                # CALIBRE est le moteur explicitement sélectionné et chaque
                # réponse a passé les contrôles de ligue. Les niveaux bas
                # restent proposés, mais sont signalés comme moyenne de ligue.
                "single_source_ok": True,
                "confidence": confidence, "providers": ["CALIBRE"],
                "evidence": {"source": "CALIBRE", "reliability": level,
                             "reliability_score": score,
                             "reliability_explanation": reliability.get("explication"),
                             "expected_goals_source": reliability.get("source_buts_attendus"),
                             "suggestions": prediction.get("suggestions"),
                             "team_profiles": prediction.get("profils_equipes") or {},
                             "refund_probability": refund,
                             "data_updated_at": model_meta.get("data_updated_at"),
                             "data_age_days": model_meta.get("data_age_days"),
                             "data_warning": data_warning},
            })
    return output

