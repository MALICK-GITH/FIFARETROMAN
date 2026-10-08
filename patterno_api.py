"""Cached server-side client for the public Patterno historical-data API."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import threading
import time
import unicodedata
from urllib.parse import quote

import requests


API_BASE = "https://pattern-match-finder.lovable.app/api/public/v1"
REQUEST_TIMEOUT = 12
_CACHE = {}
_CACHE_LOCK = threading.Lock()


def _key(value):
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    plain = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def _get_json(path, params=None, ttl=300):
    params = params or {}
    cache_key = (path, tuple(sorted((str(key), str(value)) for key, value in params.items())))
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if cached and now - cached[0] < ttl:
            return cached[1]
    response = requests.get(f"{API_BASE}/{path.lstrip('/')}", params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise RuntimeError("Réponse JSON Patterno invalide")
    with _CACHE_LOCK:
        _CACHE[cache_key] = (now, data)
    return data


def _team_index():
    data = _get_json("teams", {"limit": 500}, ttl=6 * 60 * 60)
    teams = data.get("teams")
    if not isinstance(teams, list):
        raise RuntimeError("Liste des équipes Patterno invalide")
    index = {}
    for team in teams:
        if not isinstance(team, dict) or not team.get("slug"):
            continue
        slug = str(team["slug"])
        index[_key(team.get("name"))] = slug
        index.setdefault(_key(slug), slug)
        index.setdefault(re.sub(r"^\d+-", "", _key(slug)), slug)
    return index


def team_slug(name):
    key = _key(name)
    try:
        return _team_index().get(key, key)
    except Exception:
        return key


def _league_index():
    data = _get_json("leagues", ttl=30 * 60)
    leagues = data.get("leagues")
    if not isinstance(leagues, list):
        return data, {}
    index = {}
    for league in leagues:
        if isinstance(league, dict) and league.get("slug"):
            index[_key(league.get("name"))] = str(league["slug"])
            index.setdefault(_key(league["slug"]), str(league["slug"]))
    return data, index


def predict_match(home, away):
    return _get_json("predict", {"home": team_slug(home), "away": team_slug(away)}, ttl=180)


def explain_match(home, away, question=""):
    question = str(question or "").strip()
    if len(question) > 600:
        raise ValueError("La question ne doit pas dépasser 600 caractères.")
    response = requests.post(
        f"{API_BASE}/explain",
        json={"home": team_slug(home), "away": team_slug(away), "question": question},
        headers={"Accept": "text/plain", "Content-Type": "application/json"},
        timeout=20,
    )
    if not response.ok:
        raise RuntimeError(f"Patterno ({response.status_code}) : {response.text.strip()[:240] or 'service indisponible'}")
    explanation = response.text.strip()
    if not explanation:
        raise RuntimeError("Patterno n’a renvoyé aucune explication.")
    return explanation


def match_context(home, away, league):
    """Fetch historical team, H2H and league context, tolerating partial outages."""
    home_slug, away_slug = team_slug(home), team_slug(away)
    league_listing, league_slugs = {}, {}
    try:
        league_listing, league_slugs = _league_index()
    except Exception:
        pass
    league_slug = league_slugs.get(_key(league))
    tasks = {
        "home_team": lambda: _get_json(f"teams/{quote(home_slug, safe='')}", ttl=300).get("team"),
        "away_team": lambda: _get_json(f"teams/{quote(away_slug, safe='')}", ttl=300).get("team"),
        "h2h": lambda: _get_json("h2h", {"home": home_slug, "away": away_slug}, ttl=300).get("h2h"),
    }
    if league_slug:
        tasks["league"] = lambda: _get_json("leagues", {"slug": league_slug}, ttl=30 * 60).get("league")
    else:
        tasks["league"] = lambda: league_listing.get("global")
    results = {"meta": league_listing.get("meta"), "league_name": league or "",
               "league_is_global_fallback": not bool(league_slug)}
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(call): name for name, call in tasks.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                results[name] = future.result()
            except Exception:
                results[name] = None
    if not results.get("league") and league_listing.get("global"):
        results["league"] = league_listing["global"]
        results["league_is_global_fallback"] = True
    return results
