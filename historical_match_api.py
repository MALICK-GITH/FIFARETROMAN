"""Read-only client for the FC Matchday Atlas historical match API."""

from concurrent.futures import ThreadPoolExecutor
import re
import threading
import time
import unicodedata
from urllib.parse import quote

import requests


API_BASE = "https://fc-matchday-atlas.lovable.app/api/public"
REQUEST_TIMEOUT = 8
CACHE_TTL = 180
# Une panne ne doit pas se payer à chaque ouverture de page : le même échec
# est renvoyé tel quel pendant une minute au lieu de relancer un appel de 8 s.
FAILURE_TTL = 60
_CACHE = {}
_FAILURES = {}
_CACHE_LOCK = threading.Lock()


def _key(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _get_json(path, params=None):
    params = params or {}
    cache_key = (path, tuple(sorted((str(key), str(value)) for key, value in params.items())))
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if cached and now - cached[0] < CACHE_TTL:
            return cached[1]
        failed = _FAILURES.get(cache_key)
        if failed and now - failed[0] < FAILURE_TTL:
            # Le 404 du repli de slug doit rester un HTTPError : on relance
            # l'exception d'origine, pas une erreur générique.
            raise failed[1]
    try:
        response = requests.get(f"{API_BASE}/{path.lstrip('/')}", params=params,
                                headers={"Accept": "application/json"}, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise RuntimeError("Réponse historique invalide")
    except Exception as exc:
        with _CACHE_LOCK:
            _FAILURES[cache_key] = (time.monotonic(), exc)
        raise
    with _CACHE_LOCK:
        _CACHE[cache_key] = (now, payload)
        _FAILURES.pop(cache_key, None)
    return payload


def _team_slug(name):
    fallback = _key(name).replace(" ", "-")
    try:
        rows = _get_json("teams", {"limit": 500}).get("data") or []
        wanted = _key(name)
        for row in rows:
            if not isinstance(row, dict) or not row.get("slug"):
                continue
            if wanted in (_key(row.get("team")), _key(row.get("slug"))):
                return str(row["slug"])
    except Exception:
        pass
    return fallback


def _team_profile(name):
    direct_slug = _key(name).replace(" ", "-")
    try:
        return _get_json(f"teams/{quote(direct_slug, safe='')}")
    except requests.HTTPError as exc:
        if not exc.response or exc.response.status_code != 404:
            raise
    resolved_slug = _team_slug(name)
    if resolved_slug == direct_slug:
        raise RuntimeError("Équipe absente de l’API historique")
    return _get_json(f"teams/{quote(resolved_slug, safe='')}")


def _valid_matches(data, team_name, team_slug, league):
    rows = data.get("data") if isinstance(data, dict) else []
    wanted = _key(league)
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or _key(row.get("league")) != wanted:
            continue
        if _key(row.get("home_slug")) == _key(team_slug) or _key(row.get("team_home")) == _key(team_name):
            is_home = True
        elif _key(row.get("away_slug")) == _key(team_slug) or _key(row.get("team_away")) == _key(team_name):
            is_home = False
        else:
            continue
        try:
            home_goals, away_goals = float(row.get("score_home")), float(row.get("score_away"))
        except (TypeError, ValueError):
            continue
        scored, conceded = (home_goals, away_goals) if is_home else (away_goals, home_goals)
        result_code = "V" if scored > conceded else "D" if scored < conceded else "N"
        result.append({
            "match_id": str(row.get("match_id") or ""),
            "scored": scored,
            "conceded": conceded,
            "result": result_code,
            "date": str(row.get("start_at") or ""),
            "source": str(row.get("final_source") or ""),
            "home_goals": int(home_goals),
            "away_goals": int(away_goals),
            "opponent": str(row.get("team_away" if is_home else "team_home") or ""),
            "opponent_slug": str(row.get("away_slug" if is_home else "home_slug") or ""),
            "is_home": is_home,
        })
    # The endpoint returns most recent first; charts read left to right.
    # La liste complète est conservée : les confrontations directes doivent
    # chercher au-delà des dix derniers matchs, seules les courbes tronquent.
    result.sort(key=lambda row: row["date"])
    return result


def _league_stats(data, league):
    wanted = _key(league)
    rows = data.get("leagues") if isinstance(data, dict) else []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and _key(row.get("league")) == wanted:
            return row
    return None


def _rivalry(profile, opponent_slug, opponent_name, from_home):
    """Bilan toutes compétitions contre un adversaire, remis dans l'ordre A–B.

    La fiche équipe porte déjà, pour chaque adversaire rencontré, le nombre de
    confrontations et le partage victoires/nuls/défaites sur tout l'historique
    enregistré. C'est la seule source qui donne le total exact : les listes de
    matchs sont bornées à 500 lignes et filtrées sur la compétition.
    """
    wanted_slug, wanted_name = _key(opponent_slug), _key(opponent_name)
    if not wanted_slug and not wanted_name:
        return None
    for row in (profile or {}).get("head_to_head") or []:
        if not isinstance(row, dict):
            continue
        if (_key(row.get("opponent_slug")) != wanted_slug
                and _key(row.get("opponent")) != wanted_name):
            continue
        try:
            played = int(row.get("played") or 0)
            wins, draws = int(row.get("wins") or 0), int(row.get("draws") or 0)
            losses = int(row.get("losses") or 0)
            goals_for = int(row.get("goals_for") or 0)
            goals_against = int(row.get("goals_against") or 0)
        except (TypeError, ValueError):
            return None
        if played <= 0:
            return None
        return {
            "played": played,
            "home_wins": wins if from_home else losses,
            "draws": draws,
            "away_wins": losses if from_home else wins,
            "home_goals": goals_for if from_home else goals_against,
            "away_goals": goals_against if from_home else goals_for,
        }
    return None


def match_history_context(home, away, league):
    """Return league-matched team trends and recent H2H; partial outages are tolerated."""
    if not _key(home) or not _key(away) or not _key(league):
        return None
    jobs = {
        "home": lambda: _team_profile(home),
        "away": lambda: _team_profile(away),
        "home_matches": lambda: _get_json("matches", {"team": home, "league": league,
                                                          "limit": 500, "order": "desc"}),
        "away_matches": lambda: _get_json("matches", {"team": away, "league": league,
                                                          "limit": 500, "order": "desc"}),
    }
    raw = {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(call): name for name, call in jobs.items()}
        for future, name in ((future, name) for future, name in futures.items()):
            try:
                raw[name] = future.result()
            except Exception:
                raw[name] = None

    home_data, away_data = raw.get("home"), raw.get("away")
    if not isinstance(home_data, dict) and not isinstance(away_data, dict):
        return None

    home_data, away_data = home_data or {}, away_data or {}
    home_slug = str(home_data.get("slug") or _key(home).replace(" ", "-"))
    away_slug = str(away_data.get("slug") or _key(away).replace(" ", "-"))
    # Le bilan « toutes compétitions » vient de la fiche équipe déjà chargée :
    # aucun appel supplémentaire. Le profil à domicile suffit ; le profil
    # extérieur sert de repli avec l'orientation inversée.
    rivalry = (_rivalry(home_data, away_slug, away, True)
               or _rivalry(away_data, home_slug, home, False))
    home_rows = _valid_matches(raw.get("home_matches"), home, home_slug, league)
    away_rows = _valid_matches(raw.get("away_matches"), away, away_slug, league)
    teams = {}
    for side, data, name in (("home", home_data, home), ("away", away_data, away)):
        match_rows = home_rows if side == "home" else away_rows
        teams[side] = {
            "name": str(data.get("team") or name) if isinstance(data, dict) else name,
            "stats": _league_stats(data, league),
            "matches": match_rows[-10:],
        }

    # Les duels sont cherchés dans l'historique complet des deux équipes, pas
    # seulement dans les dix derniers matchs. Chaque rencontre est remise dans
    # l'ordre demandé (équipe A–équipe B) et dédoublonnée par identifiant.
    duels = {}
    for rows, from_home in ((home_rows, True), (away_rows, False)):
        opponent_name = away if from_home else home
        opponent_slug = away_slug if from_home else home_slug
        for row in rows:
            if (_key(row.get("opponent_slug")) != _key(opponent_slug)
                    and _key(row.get("opponent")) != _key(opponent_name)):
                continue
            home_goals = int(row["scored"]) if from_home else int(row["conceded"])
            away_goals = int(row["conceded"]) if from_home else int(row["scored"])
            duel_key = row["match_id"] or (row["date"], home_goals, away_goals)
            duels.setdefault(duel_key, {
                "match_id": row["match_id"],
                "home_goals": home_goals,
                "away_goals": away_goals,
                "result": "V" if home_goals > away_goals else "D" if home_goals < away_goals else "N",
                "date": row["date"],
                "source": row["source"],
            })
    duels = sorted(duels.values(), key=lambda row: row["date"])
    observations = [row for team in teams.values() for row in team.get("matches") or []] + duels
    observations = list({row.get("match_id") or (row.get("date"), row.get("scored"), row.get("conceded")): row
                         for row in observations}.values())
    latest = max((row.get("date") or "" for row in observations), default="")
    snapshot_count = sum(row.get("source") == "last_live_snapshot" for row in observations)

    return {
        "league": league,
        "teams": teams,
        "head_to_head": duels,
        "rivalry": rivalry,
        "latest_match_at": latest,
        "snapshot_count": snapshot_count,
        "data_available": any(team.get("matches") or team.get("stats") for team in teams.values()),
    }
