"""Thin client for the public Riot Games API.

Only three endpoints are used, all read-only and all reachable with a free
developer API key (NOT your account login):

  * Account-V1   -> resolve a Riot ID ("Name#TAG") to a PUUID
  * Match-V5     -> list a player's recent match IDs + fetch match details
  * Match-V5     -> fetch a match timeline (per-event item purchases)

The free "personal" key expires every 24h; when that happens Riot returns 401/403
and we surface a clear message telling the user to regenerate it.
"""
from __future__ import annotations

import time
from typing import Dict, List, Optional
from urllib.parse import quote

import requests

# --- Region routing -------------------------------------------------------
# Account-V1 and Match-V5 are served from "regional routing" clusters, while the
# user thinks in terms of their platform (EUW, NA, KR, ...). Map one to the other.
PLATFORM_TO_REGION: Dict[str, str] = {
    # Americas
    "na1": "americas", "br1": "americas", "la1": "americas", "la2": "americas",
    # Asia
    "kr": "asia", "jp1": "asia",
    # Europe
    "euw1": "europe", "eun1": "europe", "tr1": "europe", "ru": "europe",
    # SEA
    "oc1": "sea", "ph2": "sea", "sg2": "sea", "th2": "sea", "tw2": "sea", "vn2": "sea",
}

# Human-friendly labels for the GUI dropdown -> platform code.
PLATFORM_LABELS: Dict[str, str] = {
    "EUW (euw1)": "euw1",
    "EUNE (eun1)": "eun1",
    "NA (na1)": "na1",
    "KR (kr)": "kr",
    "BR (br1)": "br1",
    "LAN (la1)": "la1",
    "LAS (la2)": "la2",
    "JP (jp1)": "jp1",
    "TR (tr1)": "tr1",
    "RU (ru)": "ru",
    "OCE (oc1)": "oc1",
}

# Queue id filter labels for the GUI -> Match-V5 `queue` param (None == all).
QUEUE_LABELS: Dict[str, Optional[int]] = {
    "All": None,
    "Ranked Solo/Duo": 420,
    "Ranked Flex": 440,
    "Normal Draft": 400,
    "Quickplay": 490,
    "ARAM": 450,
}


class RiotApiError(Exception):
    """Raised for any non-recoverable API problem, with a user-readable message."""


class RiotApiClient:
    def __init__(self, api_key: str, platform: str, timeout: float = 15.0):
        if not api_key or not api_key.strip():
            raise RiotApiError("No API key provided. Paste your Riot developer key first.")
        self.api_key = api_key.strip()
        self.platform = platform
        self.region = PLATFORM_TO_REGION.get(platform, "europe")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"X-Riot-Token": self.api_key})

    # -- low-level request with rate-limit / error handling ----------------
    def _get(self, url: str, params: Optional[dict] = None, _retries: int = 3) -> dict:
        for attempt in range(_retries):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                raise RiotApiError(f"Network error talking to Riot: {exc}") from exc

            if resp.status_code == 200:
                return resp.json()

            if resp.status_code == 429:
                # Rate limited -- respect Retry-After and try again.
                wait = int(resp.headers.get("Retry-After", "2"))
                time.sleep(min(wait, 10))
                continue

            if resp.status_code in (401, 403):
                raise RiotApiError(
                    "Riot rejected the API key (401/403). The free personal key "
                    "expires every 24h -- regenerate it at developer.riotgames.com "
                    "and paste the new one."
                )
            if resp.status_code == 404:
                raise RiotApiError("Not found (404). Check the Riot ID and region are correct.")
            if 500 <= resp.status_code < 600:
                time.sleep(1 + attempt)  # transient server error, back off
                continue

            raise RiotApiError(f"Riot API error {resp.status_code}: {resp.text[:200]}")

        raise RiotApiError("Riot API kept rate-limiting / failing after several retries.")

    # -- Account-V1 --------------------------------------------------------
    def get_puuid(self, game_name: str, tag_line: str) -> str:
        # Names may contain spaces / non-ASCII (e.g. Chinese), so encode them.
        url = (
            f"https://{self.region}.api.riotgames.com"
            f"/riot/account/v1/accounts/by-riot-id/"
            f"{quote(game_name, safe='')}/{quote(tag_line, safe='')}"
        )
        data = self._get(url)
        return data["puuid"]

    # -- Match-V5 ----------------------------------------------------------
    def get_match_ids(
        self, puuid: str, count: int = 10, queue: Optional[int] = None
    ) -> List[str]:
        url = (
            f"https://{self.region}.api.riotgames.com"
            f"/lol/match/v5/matches/by-puuid/{puuid}/ids"
        )
        params = {"start": 0, "count": max(1, min(count, 100))}
        if queue is not None:
            params["queue"] = queue
        return self._get(url, params=params)

    def get_match(self, match_id: str) -> dict:
        url = (
            f"https://{self.region}.api.riotgames.com"
            f"/lol/match/v5/matches/{match_id}"
        )
        return self._get(url)

    def get_timeline(self, match_id: str) -> dict:
        url = (
            f"https://{self.region}.api.riotgames.com"
            f"/lol/match/v5/matches/{match_id}/timeline"
        )
        return self._get(url)


def parse_riot_id(riot_id: str) -> tuple[str, str]:
    """Split 'GameName#TAG' into (game_name, tag_line). Raises on bad input."""
    if "#" not in riot_id:
        raise RiotApiError("Riot ID must look like 'Name#TAG' (e.g. Faker#KR1).")
    name, _, tag = riot_id.rpartition("#")
    name, tag = name.strip(), tag.strip()
    if not name or not tag:
        raise RiotApiError("Riot ID must look like 'Name#TAG' (e.g. Faker#KR1).")
    return name, tag
