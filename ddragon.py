"""Data Dragon item data + item classification.

Data Dragon (ddragon) is Riot's fully public static-data CDN -- no API key
needed. We use it to turn numeric item IDs from the match timeline into names,
and to decide for each item whether it is:

  * a starter / consumable / trinket  -> ignored
  * a real "first item" (completed item or tier-2+ boots) -> counted
  * "tanky" or not                    -> the thing the user actually cares about

All classification thresholds and the tank override list live at the top so
they're easy to tweak.
"""
from __future__ import annotations

import json
import time
from typing import Dict, Optional

import requests

import config

VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json"
ITEMS_URL = "https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/item.json"
ICON_URL = "https://ddragon.leagueoflegends.com/cdn/{version}/img/item/{image}"

# --- Classification knobs (tweak here) -----------------------------------
# Gold thresholds separate cheap components/starters from "real" items.
LEGENDARY_MIN_GOLD = 1100   # a non-boot purchase counts only if it costs >= this
BOOTS_MIN_GOLD = 1000       # tier-2+ boots; excludes the 300g basic Boots

# An item is "tanky" if it carries any of these defensive tags...
DEFENSIVE_TAGS = {"Armor", "SpellBlock", "Health"}

# ...unless an explicit override says otherwise. Use this to fix the handful of
# items the simple tag rule gets wrong (e.g. damage items that also give health).
# Map: item name -> True (force tank) / False (force non-tank).
TANK_OVERRIDES: Dict[str, bool] = {
    "Stridebreaker": False,
    "Sundered Sky": False,
    "Hullbreaker": False,
    "Black Cleaver": False,     # health + armor shred, but built as a damage item
    "Riftmaker": False,         # AP bruiser, mostly damage
    "Liandry's Torment": False,
    "Rylai's Crystal Scepter": False,
    "Heartsteel": True,         # pure tank scaling
    "Warmog's Armor": True,
}

# Cache freshness: re-check the latest patch at most once a day.
_VERSION_TTL_SECONDS = 24 * 3600


class DataDragon:
    """Loads (and disk-caches) item.json for the latest patch."""

    def __init__(self) -> None:
        self.version: Optional[str] = None
        self.items: Dict[str, dict] = {}   # item id (str) -> item data

    # -- loading -----------------------------------------------------------
    def load(self) -> None:
        """Populate self.version / self.items, using the on-disk cache if fresh."""
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file = config.CACHE_DIR / "items_cache.json"

        cached = self._read_cache(cache_file)
        if cached and (time.time() - cached.get("_fetched_at", 0)) < _VERSION_TTL_SECONDS:
            self.version = cached["version"]
            self.items = cached["items"]
            return

        # Cache missing or stale -> fetch fresh, fall back to stale on failure.
        try:
            self.version = self._fetch_latest_version()
            self.items = self._fetch_items(self.version)
            self._write_cache(cache_file)
        except requests.RequestException:
            if cached:
                self.version = cached["version"]
                self.items = cached["items"]
            else:
                raise

    def _read_cache(self, path) -> Optional[dict]:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def _write_cache(self, path) -> None:
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "version": self.version,
                        "items": self.items,
                        "_fetched_at": time.time(),
                    },
                    fh,
                )
        except OSError:
            pass

    def _fetch_latest_version(self) -> str:
        resp = requests.get(VERSIONS_URL, timeout=15)
        resp.raise_for_status()
        return resp.json()[0]

    def _fetch_items(self, version: str) -> Dict[str, dict]:
        resp = requests.get(ITEMS_URL.format(version=version), timeout=15)
        resp.raise_for_status()
        return resp.json()["data"]

    # -- lookups -----------------------------------------------------------
    def get(self, item_id: int | str) -> Optional[dict]:
        return self.items.get(str(item_id))

    def name(self, item_id: int | str) -> str:
        item = self.get(item_id)
        return item["name"] if item else f"Item {item_id}"

    def icon_url(self, item_id: int | str) -> Optional[str]:
        item = self.get(item_id)
        if not item or not self.version:
            return None
        return ICON_URL.format(version=self.version, image=item["image"]["full"])

    # -- classification ----------------------------------------------------
    @staticmethod
    def _tags(item: dict) -> set:
        return set(item.get("tags", []))

    @staticmethod
    def _gold_total(item: dict) -> int:
        return int(item.get("gold", {}).get("total", 0))

    def is_consumable(self, item: dict) -> bool:
        return "Consumable" in self._tags(item)

    def is_trinket(self, item: dict) -> bool:
        return "Trinket" in self._tags(item)

    def is_boots(self, item: dict) -> bool:
        return "Boots" in self._tags(item)

    def is_completed(self, item: dict) -> bool:
        """A 'finished' item builds into nothing further (empty/absent `into`)."""
        return not item.get("into")

    def is_qualifying(self, item_id: int | str) -> bool:
        """True if this purchase counts as one of the enemy's 'first two items'.

        Counts tier-2+ boots and completed (legendary) items. Skips consumables,
        trinkets/wards, starter items, and cheap components.
        """
        item = self.get(item_id)
        if not item:
            return False
        if not item.get("gold", {}).get("purchasable", True):
            return False
        if self.is_consumable(item) or self.is_trinket(item):
            return False
        if self.is_boots(item):
            return self._gold_total(item) >= BOOTS_MIN_GOLD
        # Non-boot: must be a completed item above the legendary cost threshold.
        # This naturally drops Doran's items / starters (~450g) and components.
        return self.is_completed(item) and self._gold_total(item) >= LEGENDARY_MIN_GOLD

    def is_tank(self, item_id: int | str) -> bool:
        item = self.get(item_id)
        if not item:
            return False
        override = TANK_OVERRIDES.get(item["name"])
        if override is not None:
            return override
        return bool(self._tags(item) & DEFENSIVE_TAGS)
