"""Version publiée de l'application Android ORACXPRED.

La version est définie une seule fois dans ``android-app/version.properties``
afin que le build Gradle, la page de téléchargement et l'API de mise à jour
ne puissent plus annoncer des versions différentes.
"""

from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_VERSION_FILE = _ROOT / 'android-app' / 'version.properties'
_NOTES_FILE = _ROOT / 'android-app' / 'release_notes.json'


def _load_properties(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        for raw_line in path.read_text(encoding='utf-8').splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    except OSError:
        pass
    return values


_PROPERTIES = _load_properties(_VERSION_FILE)

ANDROID_APP_VERSION = _PROPERTIES.get('versionName', '1.5.7')
try:
    ANDROID_APP_VERSION_CODE = int(_PROPERTIES.get('versionCode', '17'))
except ValueError:
    ANDROID_APP_VERSION_CODE = 17

ANDROID_APP_PACKAGE = 'com.oracxpred.android'
ANDROID_APK_FILENAME = 'oracxpred-android.apk'
ANDROID_APK_DOWNLOAD_PATH = '/telecharger/oracxpred.apk'


def _load_release_notes(path: Path) -> dict[str, list[str]]:
    """Nouveautés par version, écrites à la main au moment de publier."""
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    notes: dict[str, list[str]] = {}
    for version, lines in raw.items():
        if isinstance(lines, list):
            cleaned = [str(line).strip() for line in lines if str(line).strip()]
            if cleaned:
                notes[str(version)] = cleaned
    return notes


ANDROID_RELEASE_NOTES = _load_release_notes(_NOTES_FILE)


def android_release_notes(version: str | None = None) -> list[str]:
    return list(ANDROID_RELEASE_NOTES.get(version or ANDROID_APP_VERSION, []))


def android_apk_path(static_folder: str) -> str:
    """Chemin du binaire APK servi par la page de téléchargement."""
    return os.path.join(static_folder, 'downloads', ANDROID_APK_FILENAME)


def android_apk_metadata(static_folder: str) -> dict[str, object]:
    """Taille et empreinte SHA-256 de l'APK publié.

    L'empreinte est recalculée uniquement quand le fichier change : le serveur
    peut donc l'exposer à chaque appel de /api/app/config sans relire 7 Mo.
    """
    path = android_apk_path(static_folder)
    try:
        stat = os.stat(path)
    except OSError:
        return {'available': False, 'size_bytes': 0, 'sha256': None}
    return {
        'available': True,
        'size_bytes': stat.st_size,
        'sha256': _sha256_cached(path, stat.st_size, stat.st_mtime_ns),
    }


@lru_cache(maxsize=4)
def _sha256_cached(path: str, size: int, mtime_ns: int) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()
