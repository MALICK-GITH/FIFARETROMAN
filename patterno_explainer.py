"""On-demand explanations from the public Patterno API."""

import re
import threading
import time
import unicodedata

import requests


API_BASE = "https://pattern-match-finder.lovable.app/api/public/v1"
_TEAM_MAP = None
_TEAM_MAP_AT = 0.0
_TEAM_MAP_TTL = 6 * 60 * 60
_TEAM_MAP_LOCK = threading.Lock()


def _slug(value):
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    ascii_name = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def _team_map():
    global _TEAM_MAP, _TEAM_MAP_AT
    now = time.monotonic()
    with _TEAM_MAP_LOCK:
        if _TEAM_MAP is not None and now - _TEAM_MAP_AT < _TEAM_MAP_TTL:
            return _TEAM_MAP
    response = requests.get(f"{API_BASE}/teams", params={"limit": 500}, timeout=12)
    response.raise_for_status()
    teams = response.json().get("teams")
    if not isinstance(teams, list):
        raise RuntimeError("Liste des équipes Patterno invalide")
    mapping = {}
    for team in teams:
        if not isinstance(team, dict) or not team.get("slug"):
            continue
        mapping[_slug(team.get("name"))] = team["slug"]
        without_id = re.sub(r"^\d+-", "", _slug(team["slug"]))
        if without_id:
            mapping.setdefault(without_id, team["slug"])
    with _TEAM_MAP_LOCK:
        _TEAM_MAP, _TEAM_MAP_AT = mapping, now
    return mapping


def explain_patterno(home, away, question=""):
    """Return a French explanation for the requested Patterno team matchup."""
    question = str(question or "").strip()
    if len(question) > 600:
        raise ValueError("La question ne doit pas dépasser 600 caractères.")
    try:
        slugs = _team_map()
    except Exception:
        slugs = {}
    payload = {
        "home": slugs.get(_slug(home), _slug(home)),
        "away": slugs.get(_slug(away), _slug(away)),
        "question": question,
    }
    response = requests.post(
        f"{API_BASE}/explain",
        json=payload,
        headers={"Accept": "text/plain", "Content-Type": "application/json"},
        timeout=20,
    )
    if not response.ok:
        raise RuntimeError(f"Patterno ({response.status_code}) : {response.text.strip()[:240] or 'service indisponible'}")
    explanation = response.text.strip()
    if not explanation:
        raise RuntimeError("Patterno n’a renvoyé aucune explication.")
    return explanation
