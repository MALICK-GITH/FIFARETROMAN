"""Adaptateur du moteur Solana PES (sport virtuel 144).

Le service publie une probabilité par sélection du flux cyber, avec les mêmes
identifiants de match que ceux de notre flux : une génération de coupon fait un
seul appel, puis chaque sélection cotée est retrouvée par son code de groupe
(`type`) et son paramètre (`P`). Deux règles évitent de lire un mauvais marché :

- le groupe « tirs » réutilise les codes 1, 4, 9, 7, 11, 13 pour les tirs : il
  ne décrit pas les marchés de buts et n'est jamais lu ;
- le score exact n'a pas de `param` numérique côté moteur mais un champ `score`
  (« 3-4 »), que l'on reconstruit depuis le `P` encodé du flux (3.004).

Aucune probabilité n'est inventée : une sélection absente du moteur reste sans
probabilité, et le coupon la traite comme une cote seuls.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any

import requests


API_BASE = os.getenv(
    "SOLANA_PES_API_BASE",
    "https://solana-prediction-pulse.lovable.app/api/public/v1",
).strip().rstrip("/")
TIMEOUT = (5, 30)
# Le service relit son propre flux à la demande ; une minute de cache suffit
# pour couvrir la génération d'un coupon sans figer une cote périmée.
LIVE_CACHE_SECONDS = 60
# Le flux du moteur est le même clone 1xBet que le nôtre : source=coldbet rend
# exactement les cotes que nous affichons.
SOURCE = "coldbet"
SCORE_TYPE = 731
IGNORED_GROUPS = {"tirs"}

_LOCK = threading.RLock()
_LIVE_CACHE: dict[str, Any] = {"at": 0.0, "value": None}


class SolanaPesError(RuntimeError):
    """Motif lisible et borné quand le moteur ne produit aucune prédiction."""


def _get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        response = requests.get(
            f"{API_BASE}/{path.lstrip('/')}", params=params,
            headers={"Accept": "application/json"}, timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        raise SolanaPesError("Le moteur Solana PES est injoignable pour le moment.") from exc
    if response.status_code >= 500:
        raise SolanaPesError("Le moteur Solana PES est momentanément indisponible.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise SolanaPesError("Le moteur Solana PES a renvoyé une réponse illisible.") from exc
    if not isinstance(payload, dict):
        raise SolanaPesError("Le moteur Solana PES a renvoyé une réponse illisible.")
    if response.status_code >= 400:
        raise SolanaPesError("Le moteur Solana PES a refusé la requête.")
    return payload


def _seed_parameter(parameter: Any) -> str | None:
    """Score exact : 3.004 -> « 3-4 » ; paramètre absent -> « 0-0 »."""
    if parameter is None:
        return "0-0"
    try:
        value = round(float(parameter), 3)
    except (TypeError, ValueError):
        return None
    if value < 0:
        return None
    home = int(value)
    away = round((value - home) * 1000)
    return f"{home}-{away}"


def selection_key(type_id: Any, parameter: Any) -> tuple | None:
    """Clé commune entre une cote du flux et une ligne du moteur."""
    try:
        type_id = int(type_id)
    except (TypeError, ValueError):
        return None
    if type_id == SCORE_TYPE:
        score = _seed_parameter(parameter)
        return (SCORE_TYPE, score) if score else None
    if parameter is None:
        return (type_id, None)
    try:
        return (type_id, round(float(parameter), 3))
    except (TypeError, ValueError):
        return None


def _price(value: Any) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    return price if price > 1 else None


def _index_prediction(prediction: dict[str, Any]) -> dict[tuple, dict[str, Any]]:
    """Toutes les sélections d'un match, indexées par (type, paramètre)."""
    index: dict[tuple, dict[str, Any]] = {}
    for row in prediction.get("markets") or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("group") or "").strip().lower() in IGNORED_GROUPS:
            continue
        try:
            type_id = int(row.get("type"))
        except (TypeError, ValueError):
            continue
        if type_id == SCORE_TYPE:
            score = str(row.get("score") or "").strip()
            key = (SCORE_TYPE, score) if score else None
        else:
            key = selection_key(type_id, row.get("param"))
        if key is None or key in index:
            continue
        try:
            probability = float(row.get("probability"))
        except (TypeError, ValueError):
            continue
        if not 0 < probability <= 1:
            continue
        index[key] = {
            "probability": probability,
            "fair_odds": _price(row.get("fairOdds")) or round(1 / probability, 3),
            "odds": _price(row.get("odds")),
            "ev": row.get("ev"),
            "value": bool(row.get("value")),
            "label": str(row.get("label") or ""),
        }
    return index


def live(source: str = SOURCE, *, force: bool = False) -> dict[str, Any]:
    """Prédictions de tous les matchs, indexées par identifiant de match."""
    now = time.monotonic()
    with _LOCK:
        cached = _LIVE_CACHE.get("value")
        if cached is not None and not force and now - _LIVE_CACHE["at"] < LIVE_CACHE_SECONDS:
            return cached
    payload = _get("live", {"source": source})
    games = payload.get("games")
    if not isinstance(games, list):
        raise SolanaPesError("Le moteur Solana PES n’a renvoyé aucune liste de matchs.")
    index: dict[str, dict[str, Any]] = {}
    for item in games:
        if not isinstance(item, dict):
            continue
        game = item.get("game") if isinstance(item.get("game"), dict) else {}
        prediction = item.get("prediction") if isinstance(item.get("prediction"), dict) else {}
        game_id = game.get("id")
        if game_id is None or str(game_id) in index:
            continue
        index[str(game_id)] = {
            "state": (prediction.get("state") or {}).get("status"),
            "markets": _index_prediction(prediction),
        }
    value = {
        "index": index,
        "engine": payload.get("engine") if isinstance(payload.get("engine"), dict) else {},
        "fetched_at": payload.get("fetchedAt"),
        "source": payload.get("source") or source,
    }
    with _LOCK:
        _LIVE_CACHE["at"] = now
        _LIVE_CACHE["value"] = value
    return value


def lookup(entry: dict[str, Any] | None, type_id: Any, parameter: Any) -> dict[str, Any] | None:
    """Probabilité d'une sélection cotée, ou None si le moteur ne la publie pas."""
    if not isinstance(entry, dict):
        return None
    key = selection_key(type_id, parameter)
    if key is None:
        return None
    return (entry.get("markets") or {}).get(key)
