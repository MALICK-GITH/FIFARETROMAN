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
MAX_DATA_AGE_DAYS = max(1, int(os.getenv("CALIBRE_MAX_DATA_AGE_DAYS", "45")))
ROSTER_CACHE_SECONDS = 6 * 60 * 60
HEALTH_CACHE_SECONDS = 5 * 60
PREDICTION_CACHE_SECONDS = 5 * 60
MIN_TEAM_MATCH_SCORE = 0.90
MIN_TEAM_MATCH_MARGIN = 0.08

_LOCK = threading.RLock()
_ROSTER_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_HEALTH_CACHE: dict[str, Any] = {"at": 0.0, "value": None}
_PREDICTION_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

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
    try:
        response = requests.request(
            method, f"{API_BASE}/{path.lstrip('/')}" , params=params,
            json=payload, headers=headers, timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        raise CalibreError("CALIBRE est momentanément indisponible.") from exc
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
        "api_time": data.get("heure"),
    }
    if result["data_stale"]:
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


def _decimal_odds(match: dict[str, Any]) -> dict[str, float]:
    odds = {}
    for entry in match.get("E") or []:
        if not isinstance(entry, dict) or entry.get("G") != 1:
            continue
        key = {"1": "W1", "2": "X", "3": "W2"}.get(str(entry.get("T")))
        try:
            value = float(entry.get("C"))
        except (TypeError, ValueError):
            continue
        if key and value > 1:
            odds[key] = value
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
    roster = _league_roster(league_id)
    home = _resolve_team(match.get("O1"), match.get("O1E"), roster)
    away = _resolve_team(match.get("O2"), match.get("O2E"), roster)
    if str(home.get("id")) == str(away.get("id")):
        raise CalibreError("Les deux équipes correspondent à la même équipe CALIBRE.")
    return {
        "domicile": str(home["nom"]),
        "exterieur": str(away["nom"]),
        "ligue_id": league_id,
        "cotes": _decimal_odds(match),
        "marches": ["1x2", "double_chance", "total_buts", "total_equipe_domicile",
                    "total_equipe_exterieure", "les_deux_equipes_marquent", "handicap",
                    "pair_impair", "score_exact"],
        "nb_scores": 12,
        "_teams": {"home": home, "away": away},
    }


def _validate_response(raw: dict[str, Any], prepared: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    model_match = raw.get("match") if isinstance(raw.get("match"), dict) else {}
    home = model_match.get("domicile") if isinstance(model_match.get("domicile"), dict) else {}
    away = model_match.get("exterieur") if isinstance(model_match.get("exterieur"), dict) else {}
    league = model_match.get("ligue") if isinstance(model_match.get("ligue"), dict) else {}
    expected_home = prepared["_teams"]["home"]
    expected_away = prepared["_teams"]["away"]
    if home.get("inconnue") or away.get("inconnue") or not home.get("id") or not away.get("id"):
        raise CalibreError("CALIBRE ne connaît pas les deux équipes ; la moyenne de ligue est refusée.")
    if str(league.get("id")) != prepared["ligue_id"]:
        raise CalibreError("CALIBRE a changé de ligue pour ce match ; prédiction refusée.")
    if str(home.get("id")) != str(expected_home.get("id")) or str(away.get("id")) != str(expected_away.get("id")):
        raise CalibreError("Les équipes renvoyées par CALIBRE ne correspondent pas à la ligue du flux.")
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
        "equipe_domicile_source": expected_home.get("nom"),
        "equipe_exterieure_source": expected_away.get("nom"),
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
    # Préchauffer les effectifs en parallèle : une demande portant sur des
    # championnats différents ne doit pas attendre un aller-retour réseau par
    # affiche avant de pouvoir appeler l'endpoint de prédiction par lot.
    league_ids = sorted({str(match.get("LI")) for match in matches
                         if isinstance(match, dict) and str(match.get("LI") or "").isdigit()})
    if league_ids:
        with ThreadPoolExecutor(max_workers=min(8, len(league_ids))) as pool:
            futures = {pool.submit(_league_roster, league_id): league_id for league_id in league_ids}
            for future in as_completed(futures):
                try:
                    future.result()
                except CalibreError:
                    # prepare_match associera l'erreur à chaque match concerné.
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
    try:
        confidence = float(score) / 100 if score is not None else None
    except (TypeError, ValueError):
        confidence = None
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
            output.append({
                "family": family, "market": family, "selection": raw_selection,
                "raw_selection": raw_selection, "line": line,
                "probability": probability, "fair_odds": fair, "book_odds": book,
                "calibre_key": key, "calibre_market": market_id,
                "calibre_choice": str(row.get("choix") or key),
                "calibre_value": row.get("valeur"), "calibre_playable": bool(row.get("jouable")),
                "provider_count": 1, "provider_total": 1,
                "single_source_ok": level in {"elevee", "haute", "high", "high reliability"},
                "confidence": confidence, "providers": ["CALIBRE"],
                "evidence": {"source": "CALIBRE", "reliability": level,
                             "reliability_score": score,
                             "data_updated_at": (prediction.get("model") or {}).get("data_updated_at")},
            })
    return output

