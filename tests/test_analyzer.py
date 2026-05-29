"""Unit tests for analyzer.py using a synthetic match + timeline.

No network and no real ddragon needed: a tiny fake classifier stands in for
DataDragon so the item-filtering / tank logic is tested in isolation.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import analyzer  # noqa: E402

# --- fake item data -------------------------------------------------------
# id -> (name, qualifying?, tank?)
_ITEMS = {
    2003: ("Health Potion", False, False),   # consumable
    1054: ("Doran's Shield", False, True),    # starter (skipped despite being tanky)
    1031: ("Chain Vest", False, True),        # component (skipped)
    3068: ("Sunfire Aegis", True, True),      # completed tank item
    3047: ("Plated Steelcaps", True, True),   # tier-2 boots (tank)
    6692: ("Eclipse", True, False),           # completed damage item
    3157: ("Zhonya's Hourglass", True, True), # completed, has Armor tag
}


class FakeClassifier:
    def is_qualifying(self, item_id):
        return _ITEMS.get(int(item_id), ("", False, False))[1]

    def is_tank(self, item_id):
        return _ITEMS.get(int(item_id), ("", False, False))[2]

    def name(self, item_id):
        return _ITEMS.get(int(item_id), (f"Item {item_id}", False, False))[0]


def _participant(pid, team, champ, position="", puuid=""):
    return {
        "participantId": pid, "teamId": team, "championName": champ,
        "puuid": puuid or f"puuid-{pid}", "win": team == 100,
        "teamPosition": position,
        "riotIdGameName": champ + "Player", "riotIdTagline": "EUW",
    }


def _make_match():
    parts = [
        _participant(1, 100, "Ahri", position="MIDDLE", puuid="ME"),
        _participant(6, 200, "Malphite", position="TOP"),
        _participant(7, 200, "Garen", position="MIDDLE"),  # my lane opponent
    ]
    return {
        "metadata": {"matchId": "EUW1_123"},
        "info": {"gameId": 123, "queueId": 420, "gameDuration": 1800, "participants": parts},
    }


def _make_timeline():
    # Enemy 6 (Malphite): pot, doran, chainvest, sunfire, steelcaps  (tanky opener)
    # plus an undo of a misclicked Eclipse before sunfire.
    # Enemy 7 (Garen): doran, eclipse, zhonya  -> first two qualifying = eclipse, zhonya
    return {
        "info": {
            "frames": [
                {"events": [
                    {"type": "ITEM_PURCHASED", "participantId": 6, "itemId": 2003},
                    {"type": "ITEM_PURCHASED", "participantId": 6, "itemId": 1054},
                    {"type": "ITEM_PURCHASED", "participantId": 7, "itemId": 1054},
                ]},
                {"events": [
                    {"type": "ITEM_PURCHASED", "participantId": 6, "itemId": 6692},
                    {"type": "ITEM_UNDO", "participantId": 6, "beforeId": 6692, "afterId": 0},
                    {"type": "ITEM_PURCHASED", "participantId": 6, "itemId": 1031},
                    {"type": "ITEM_PURCHASED", "participantId": 6, "itemId": 3068},
                    {"type": "ITEM_PURCHASED", "participantId": 7, "itemId": 6692},
                ]},
                {"events": [
                    {"type": "ITEM_PURCHASED", "participantId": 6, "itemId": 3047},
                    {"type": "ITEM_PURCHASED", "participantId": 7, "itemId": 3157},
                ]},
            ]
        }
    }


class AnalyzerTests(unittest.TestCase):
    def setUp(self):
        self.clf = FakeClassifier()
        self.match = _make_match()
        self.timeline = _make_timeline()

    def test_undo_removes_purchase(self):
        purchases = analyzer.extract_purchases(self.timeline)
        # The undone Eclipse (6692) must not be in Malphite's purchases.
        self.assertNotIn(6692, purchases[6])
        # Order preserved for the rest.
        self.assertEqual(purchases[6], [2003, 1054, 1031, 3068, 3047])

    def test_first_two_qualifying_skips_junk(self):
        purchases = analyzer.extract_purchases(self.timeline)
        items = analyzer.first_qualifying_items(purchases[6], self.clf)
        self.assertEqual([it.name for it in items], ["Sunfire Aegis", "Plated Steelcaps"])
        self.assertTrue(all(it.is_tank for it in items))

    def test_analyze_match_identifies_enemies(self):
        result = analyzer.analyze_match(self.match, self.timeline, "ME", self.clf)
        self.assertEqual(result.my_champion, "Ahri")
        self.assertTrue(result.my_win)
        champs = sorted(e.champion for e in result.enemies)
        self.assertEqual(champs, ["Garen", "Malphite"])  # only team 200

        malph = next(e for e in result.enemies if e.champion == "Malphite")
        self.assertEqual(malph.tank_count, 2)
        self.assertTrue(malph.is_tanky_start)

        garen = next(e for e in result.enemies if e.champion == "Garen")
        self.assertEqual([it.name for it in garen.items], ["Eclipse", "Zhonya's Hourglass"])
        self.assertEqual(garen.tank_count, 1)  # only Zhonya's is tanky

    def test_lane_only_keeps_just_the_opponent(self):
        result = analyzer.analyze_match(
            self.match, self.timeline, "ME", self.clf, lane_only=True
        )
        self.assertEqual(result.my_position, "MIDDLE")
        self.assertEqual(len(result.enemies), 1)
        self.assertEqual(result.enemies[0].champion, "Garen")  # the other MIDDLE

    def test_summary(self):
        result = analyzer.analyze_match(self.match, self.timeline, "ME", self.clf)
        s = analyzer.summarize([result])
        self.assertEqual(s.total_enemies, 2)
        self.assertEqual(s.enemies_with_tank_item, 2)  # both opened with >=1 tank item
        self.assertEqual(s.total_tank_items, 3)         # Malph 2 + Garen 1
        self.assertEqual(s.total_items_seen, 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
