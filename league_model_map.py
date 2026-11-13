"""Mapping between the 888Starz competition labels and each provider's catalog.

The feed labels a few FC 26 competitions in French (« FC 26. Championship
d'Angleterre ») while the providers publish them in English (« FC 26. England
Championship »). Sent with the raw label, those providers silently answer with a
league-agnostic fallback model. This module resolves, once per league, the label
each provider recognises and tells which providers can actually serve it.
"""

import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import requests


CATALOG_TTL_SECONDS = 6 * 60 * 60
CATALOG_FAILURE_TTL_SECONDS = 5 * 60
CATALOG_TIMEOUT_SECONDS = 8

SCORE_LEAGUES_URL = "https://score-league-api.lovable.app/api/public/leagues"
GURU_LEAGUES_URL = "https://ai-fifa-guru.lovable.app/api/public/leagues"
FURY_LEAGUES_URL = "https://fury-insight-api.lovable.app/api/public/v1/leagues"
PITCH_LEAGUES_URL = "https://pitch-oracle-match-lab.lovable.app/api/public/v1/leagues"

# Le flux conserve les noms français des saisons FC 25 et antérieures, alors que
# les saisons FC 26 sont nommées en anglais par tous les catalogues.
_TRANSLATIONS = (
    ("championnat d'angleterre", "England Championship"),
    ("championship d'angleterre", "England Championship"),
    ("championnat d'allemagne", "Germany Championship"),
    ("championship d'allemagne", "Germany Championship"),
    ("championnat d'espagne", "Spain Championship"),
    ("championship d'espagne", "Spain Championship"),
    ("championnat d'italie", "Italy Championship"),
    ("championship d'italie", "Italy Championship"),
    ("championnat du monde", "World Championship"),
    ("championship du monde", "World Championship"),
    ("ligue des champions", "Champions League"),
    ("ligue europa", "Europe League"),
    ("ligue europeenne", "Europa League"),
    ("ligue de conference", "Conference League"),
    ("superligue", "Superleague"),
)

# Certains modèles publient l'inverse des autres : Score League nomme la ligue
# en anglais là où Pitch Oracle la nomme en français. Sans relecture en sens
# inverse, une ligue entraînée passe pour absente du catalogue.
_EXTRA_ALIASES = (
    ("ligue européenne", "Europe League"),
    ("ligue européenne", "Europa League"),
    ("conference league", "Ligue de conférence"),
    ("superleague", "Superligue"),
    ("europe league", "Ligue européenne"),
    ("world championship", "Championnat du monde"),
)

# Seuls ces modèles publient un catalogue de ligues qui fait foi : les autres
# sont interrogés puis validés sur leur propre réponse.
# Pitch Oracle renvoie un 404 sur une ligue qu'il n'a pas entraînée : son
# catalogue est donc un filtre, pas une indication.
# Pour ces fournisseurs, le libellé envoyé doit venir de leur propre catalogue.
# FURY publie bien un catalogue : ne pas le traiter comme un fournisseur sans
# catalogue, car un libellé choisi chez un autre modèle peut déclencher son
# modèle global/fallback.
_GATED_PROVIDERS = ("Score League IA", "FIFA Guru", "FURY X1", "Pitch Oracle")

_CATALOG_LOCK = threading.Lock()
_CATALOGS = {}


def _key(value):
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    plain = "".join(char for char in normalized if not unicodedata.combining(char))
    # « FIFA23 » et « FIFA 23 » désignent la même ligue chez les modèles.
    plain = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", plain.lower())
    return re.sub(r"[^a-z0-9]+", " ", plain).strip()


_TRANSLATION_BY_KEY = {_key(french): english for french, english in _TRANSLATIONS}
# Les alias inverses ne servent qu'en dernier recours : un libellé anglais de la
# source ne doit pas évincer la forme française déjà publiée par un autre modèle.
_REVERSE_BY_KEY = {}
for _french, _english in tuple(_TRANSLATIONS) + tuple(_EXTRA_ALIASES):
    _REVERSE_BY_KEY.setdefault(_key(_english), _french)


def _translate(label):
    parts = [part.strip() for part in str(label or "").split(".") if part.strip()]
    translated = [_TRANSLATION_BY_KEY.get(_key(part), part) for part in parts]
    return ". ".join(translated)


def _untranslate(label):
    """Rewrite an English competition label in the French form some models use."""
    parts = [part.strip() for part in str(label or "").split(".") if part.strip()]
    translated = [_REVERSE_BY_KEY.get(_key(part), part) for part in parts]
    return ". ".join(translated)


def _score_names(payload):
    return [row.get("league") for row in payload.get("leagues") or []
            if isinstance(row, dict) and row.get("league")]


def _guru_names(payload):
    return [row.get("name") for row in payload.get("leagues") or []
            if isinstance(row, dict) and row.get("name")]


def _fury_names(payload):
    """Rebuild the competition strings the feed uses from FURY training profiles."""
    names = []
    for row in payload.get("leagues") or []:
        if not isinstance(row, dict):
            continue
        game, league, fmt = row.get("game"), row.get("league"), row.get("format")
        if not game or not league:
            continue
        names.append(f"{game}. {league}")
        if fmt and _key(fmt) not in {_key(league), "standard", "simulation"}:
            names.append(f"{game}. {fmt}. {league}")
    return names


def _pitch_names(payload):
    """Publish the Pitch Oracle labels, plus the reliability each league carries.

    The service answers 404 for a label it has not trained, so its catalog is
    the only safe gate. A league whose `available` flags are all false is left
    out: the model exists but has nothing to say about that competition.
    """
    names = []
    for row in payload.get("leagues") or []:
        if not isinstance(row, dict) or not row.get("league"):
            continue
        if not any((row.get("available") or {}).values()):
            continue
        names.append(str(row["league"]))
    return names


_CATALOG_SOURCES = {
    "Score League IA": (SCORE_LEAGUES_URL, _score_names),
    "FIFA Guru": (GURU_LEAGUES_URL, _guru_names),
    "FURY X1": (FURY_LEAGUES_URL, _fury_names),
    "Pitch Oracle": (PITCH_LEAGUES_URL, _pitch_names),
}


def _fetch_catalog(url, extractor):
    response = requests.get(url, timeout=CATALOG_TIMEOUT_SECONDS)
    response.raise_for_status()
    return extractor(response.json())


def _catalogs():
    """Return (provider -> {normalized label: published label}, unavailable providers).

    Catalogs are refreshed every 6 h; a failed fetch is retried after 5 min.
    """
    now = time.monotonic()
    with _CATALOG_LOCK:
        cached = _CATALOGS.get("value")
        if cached and now - cached[0] < cached[1]:
            return cached[2], cached[3]
        catalogs, unavailable = {}, set()
        ttl = CATALOG_TTL_SECONDS
        with ThreadPoolExecutor(max_workers=len(_CATALOG_SOURCES)) as pool:
            futures = {provider: pool.submit(_fetch_catalog, url, extractor)
                       for provider, (url, extractor) in _CATALOG_SOURCES.items()}
            for provider, future in futures.items():
                try:
                    names = future.result()
                except Exception:
                    names = []
                labels = {_key(name): name for name in names if name}
                if labels:
                    catalogs[provider] = labels
                else:
                    unavailable.add(provider)
                    # Un catalogue indisponible ne doit pas bloquer l'analyse :
                    # il est retenté plus tôt et le fournisseur est interrogé
                    # avec le libellé canonique, la reconnaissance tranchant.
                    ttl = CATALOG_FAILURE_TTL_SECONDS
        _CATALOGS["value"] = (now, ttl, catalogs, unavailable)
        return catalogs, unavailable


def canonical_league(feed_league):
    """Return the label published by the providers' catalogs for a feed label."""
    catalogs, _unavailable = _catalogs()
    published = {}
    for labels in catalogs.values():
        published.update(labels)
    for candidate in _candidates(feed_league):
        label = published.get(_key(candidate))
        if label:
            return label
    return str(feed_league or "").strip()


def _candidates(feed_league):
    """Feed label, its translation, and the same for an already mapped label."""
    feed_league = str(feed_league or "").strip()
    seen, candidates = set(), []
    for label in (feed_league, _translate(feed_league)):
        if label and label not in seen:
            seen.add(label)
            candidates.append(label)
    for label in list(candidates):
        translated = _translate(label)
        if translated and translated not in seen:
            seen.add(translated)
            candidates.append(translated)
    # En dernier recours, la forme inverse : un modèle qui nomme en anglais une
    # ligue que Pitch publie en français doit quand même être reconnu.
    for label in list(candidates):
        mirrored = _untranslate(label)
        if mirrored and mirrored not in seen:
            seen.add(mirrored)
            candidates.append(mirrored)
    return candidates


def _published_labels(feed_league, catalog, canonical=None):
    """Every catalog label able to serve this feed league, in candidate order.

    Un même championnat peut être publié deux fois, en français et en anglais,
    avec des modèles différents. Garder les deux permet de choisir celui qui
    porte la preuve du marché demandé au lieu du premier libellé trouvé.
    """
    labels, seen = [], set()
    candidates = _candidates(feed_league) + ([canonical] if canonical else [])
    for candidate in candidates:
        label = catalog.get(_key(candidate)) if catalog else None
        if label and label not in seen:
            seen.add(label)
            labels.append(label)
    return labels


def pitch_labels(feed_league):
    """Pitch Oracle labels that can serve this league, primary label first."""
    catalogs, _unavailable = _catalogs()
    return _published_labels(feed_league, catalogs.get("Pitch Oracle") or {},
                             canonical_league(feed_league))


def league_plan(feed_league):
    """Describe which providers can serve this league and with which label."""
    feed_league = str(feed_league or "").strip()
    catalogs, unavailable = _catalogs()
    canonical = canonical_league(feed_league)
    providers = {}
    skipped = {}
    pitch_labels_found = []
    for provider in _GATED_PROVIDERS:
        if provider in unavailable:
            providers[provider] = canonical
            continue
        catalog = catalogs.get(provider) or {}
        if provider == "Pitch Oracle":
            pitch_labels_found = _published_labels(feed_league, catalog, canonical)
            label = pitch_labels_found[0] if pitch_labels_found else None
        else:
            label = next((catalog[_key(candidate)] for candidate in _candidates(feed_league)
                          if _key(candidate) in catalog), None)
        providers[provider] = label
        if not label:
            skipped[provider] = f"Ligue absente du catalogue {provider}"
    # Patterno ne reçoit pas de ligue : il résout les équipes en slugs dans son
    # propre catalogue. ParityAI n'a pas de catalogue de ligues documenté ici ;
    # lui transmettre le nom original du flux évite de lui imposer le libellé
    # sélectionné dans le catalogue d'un fournisseur tiers.
    providers["Patterno"] = feed_league
    providers["ParityAI"] = feed_league
    return {
        "league": feed_league,
        "canonical": canonical,
        "known": any(providers.get(provider) for provider in _GATED_PROVIDERS),
        "providers": providers,
        "pitch_labels": pitch_labels_found,
        "skipped": skipped,
    }
