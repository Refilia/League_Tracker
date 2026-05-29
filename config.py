"""Local configuration storage.

Saves the API key and the last-used inputs to a JSON file in the user's home
directory so they don't have to be retyped every launch. Nothing here ever
touches your League account credentials -- only a Riot *developer* API key.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

# Everything the app persists lives under ~/.league_tracker/
APP_DIR = Path(os.path.expanduser("~")) / ".league_tracker"
CONFIG_PATH = APP_DIR / "config.json"
CACHE_DIR = APP_DIR / "cache"

_DEFAULTS: Dict[str, Any] = {
    "api_key": "",
    "riot_id": "",          # "GameName#TAG"
    "platform": "euw1",     # see riot_api.PLATFORM_TO_REGION
    "match_count": 10,
    "queue": "All",         # see analyzer/gui queue choices
    "lane_only": True,      # only show your direct lane opponent
}


def _ensure_dirs() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)


def load() -> Dict[str, Any]:
    """Return the saved config merged over defaults (never raises)."""
    cfg = dict(_DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            cfg.update(json.load(fh))
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg: Dict[str, Any]) -> None:
    """Persist the given config dict (best effort -- silently ignores errors)."""
    _ensure_dirs()
    # Only store known keys so the file stays clean.
    out = {k: cfg.get(k, _DEFAULTS[k]) for k in _DEFAULTS}
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=2)
    except OSError:
        pass
