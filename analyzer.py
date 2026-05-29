"""Core analysis logic -- pure, no network or GUI.

Given a Match-V5 match + its timeline + your PUUID, work out, for every enemy,
their first two "real" items (completed items / tier-2 boots, skipping starters
and consumables) and whether each is tanky.

Kept free of `requests`/`tkinter` so it can be unit-tested with saved JSON.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Protocol


class ItemClassifier(Protocol):
    """The subset of ddragon.DataDragon that analyzer needs (eases testing)."""

    def is_qualifying(self, item_id) -> bool: ...
    def is_tank(self, item_id) -> bool: ...
    def name(self, item_id) -> str: ...


@dataclass
class ItemInfo:
    item_id: int
    name: str
    is_tank: bool


@dataclass
class EnemyResult:
    champion: str
    riot_id: str
    position: str = ""  # TOP / JUNGLE / MIDDLE / BOTTOM / UTILITY (may be "")
    items: List[ItemInfo] = field(default_factory=list)  # first two qualifying

    @property
    def tank_count(self) -> int:
        return sum(1 for it in self.items if it.is_tank)

    @property
    def is_tanky_start(self) -> bool:
        """True if at least one of the first two items is a tank item."""
        return self.tank_count >= 1


@dataclass
class MatchResult:
    match_id: str
    queue_id: int
    duration_secs: int
    my_champion: str
    my_win: bool
    my_position: str = ""
    enemies: List[EnemyResult] = field(default_factory=list)


# --- helpers --------------------------------------------------------------
def _participant_index(match: dict) -> Dict[int, dict]:
    """participantId -> participant dict from the match detail."""
    info = match.get("info", match)  # tolerate either full payload or info-only
    return {p["participantId"]: p for p in info["participants"]}


def _position_of(p: dict) -> str:
    """Best-effort lane/role for a participant ("" if it can't be determined)."""
    pos = p.get("teamPosition") or ""
    if not pos or pos == "Invalid":
        ip = p.get("individualPosition") or ""
        pos = ip if ip and ip != "Invalid" else ""
    return pos


def _riot_id_of(p: dict) -> str:
    name = p.get("riotIdGameName") or p.get("summonerName") or "Unknown"
    tag = p.get("riotIdTagline")
    return f"{name}#{tag}" if tag else name


def find_my_participant(match: dict, puuid: str) -> dict:
    info = match.get("info", match)
    for p in info["participants"]:
        if p.get("puuid") == puuid:
            return p
    raise ValueError("Your PUUID was not found among this match's participants.")


def extract_purchases(timeline: dict) -> Dict[int, List[int]]:
    """Ordered list of purchased item IDs per participant, honoring ITEM_UNDO.

    Returns {participantId: [itemId, itemId, ...]} in the order items were bought.
    """
    info = timeline.get("info", timeline)
    purchases: Dict[int, List[int]] = {}

    for frame in info.get("frames", []):
        for event in frame.get("events", []):
            etype = event.get("type")
            pid = event.get("participantId")
            if pid is None:
                continue

            if etype == "ITEM_PURCHASED":
                purchases.setdefault(pid, []).append(event["itemId"])

            elif etype == "ITEM_UNDO":
                # An undo refunds `beforeId`; drop its most recent purchase.
                before = event.get("beforeId")
                bucket = purchases.get(pid)
                if bucket and before:
                    for i in range(len(bucket) - 1, -1, -1):
                        if bucket[i] == before:
                            del bucket[i]
                            break
    return purchases


def first_qualifying_items(
    item_ids: List[int], classifier: ItemClassifier, limit: int = 2
) -> List[ItemInfo]:
    """First `limit` purchases that count as real items, in purchase order."""
    out: List[ItemInfo] = []
    for iid in item_ids:
        if classifier.is_qualifying(iid):
            out.append(ItemInfo(iid, classifier.name(iid), classifier.is_tank(iid)))
            if len(out) >= limit:
                break
    return out


def analyze_match(
    match: dict,
    timeline: dict,
    puuid: str,
    classifier: ItemClassifier,
    lane_only: bool = False,
) -> MatchResult:
    """Build a MatchResult describing enemy first-two items.

    If ``lane_only`` is True, keep only the enemy in the same position as you
    (your direct lane opponent). When positions can't be determined (e.g. ARAM
    or a remake), it falls back to listing all enemies so you still see data.
    """
    info = match.get("info", match)
    me = find_my_participant(match, puuid)
    my_team = me["teamId"]
    my_position = _position_of(me)

    purchases = extract_purchases(timeline)
    by_pid = _participant_index(match)

    enemies: List[EnemyResult] = []
    for pid, p in by_pid.items():
        if p["teamId"] == my_team:
            continue
        items = first_qualifying_items(purchases.get(pid, []), classifier)
        enemies.append(
            EnemyResult(
                champion=p.get("championName", "?"),
                riot_id=_riot_id_of(p),
                position=_position_of(p),
                items=items,
            )
        )

    if lane_only and my_position:
        laned = [e for e in enemies if e.position == my_position]
        if laned:  # keep all enemies as a fallback if no position matched
            enemies = laned

    return MatchResult(
        match_id=info.get("gameId", match.get("metadata", {}).get("matchId", "?")),
        queue_id=info.get("queueId", 0),
        duration_secs=info.get("gameDuration", 0),
        my_champion=me.get("championName", "?"),
        my_win=bool(me.get("win", False)),
        my_position=my_position,
        enemies=enemies,
    )


# --- aggregate stats across many matches ----------------------------------
@dataclass
class Summary:
    total_enemies: int = 0
    enemies_with_tank_item: int = 0   # >=1 tank item in first two
    total_tank_items: int = 0
    total_items_seen: int = 0

    @property
    def pct_enemies_going_tank(self) -> float:
        if not self.total_enemies:
            return 0.0
        return 100.0 * self.enemies_with_tank_item / self.total_enemies

    @property
    def pct_items_tank(self) -> float:
        if not self.total_items_seen:
            return 0.0
        return 100.0 * self.total_tank_items / self.total_items_seen


def summarize(results: List[MatchResult]) -> Summary:
    s = Summary()
    for match in results:
        for enemy in match.enemies:
            s.total_enemies += 1
            if enemy.is_tanky_start:
                s.enemies_with_tank_item += 1
            s.total_tank_items += enemy.tank_count
            s.total_items_seen += len(enemy.items)
    return s
