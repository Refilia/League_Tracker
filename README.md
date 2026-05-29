# League Enemy Item Tracker

A small Python **desktop app** that looks at your recent League of Legends
matches and, for every enemy, shows their **first two items** and whether each
one is **tanky** — so you can see at a glance how often you're up against tank
openers.

It never asks for your League account login. It uses:

- the **Riot Games Developer API** (a free developer key — *not* your account
  password) to read public match data, and
- **Data Dragon**, Riot's public static-data CDN, for item names and the
  tank / not-tank classification (no key needed).

![what it does](https://developer.riotgames.com) <!-- screenshot placeholder -->

## What counts as a "first item"

For each enemy the app walks their purchase history in order and takes the
**first two items that matter**:

- ✅ counts **completed (legendary) items** and **tier-2+ boots**
- ❌ skips starter items (Doran's, jungle/support starters), potions, wards,
  trinkets, and cheap components
- ❌ purchases that were immediately **undone** in the shop are ignored

An item is flagged **tanky** (🛡) if it grants Armor, Magic Resist, or Health.
A few ambiguous bruiser items are hand-tuned — see `TANK_OVERRIDES` in
`ddragon.py` if you want to reclassify anything.

## Setup

1. Install Python 3.10+ (this was tested on 3.13).
2. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
   (`requests` is required; `Pillow` is optional.)
3. Get a **free developer API key**:
   - Sign in at <https://developer.riotgames.com> with your Riot account.
   - Copy the **Development API Key** from the dashboard.
   - ⚠️ The free personal key **expires every 24 hours** — when the app says the
     key was rejected, just regenerate it on that page and paste the new one.

## Run

```
python main.py
```

In the window:

1. Enter your **Riot ID** as `Name#TAG` (e.g. `Faker#KR1`).
2. Pick your **region**.
3. Paste your **API key**.
4. Choose how many recent **matches** to analyze and (optionally) a **queue**.
5. Leave **Lane opponent only** checked to track just your direct lane opponent
   (the enemy in your position), or uncheck it to see all five enemies.
6. Click **Analyze**.

> Lane matching uses each player's role from the match data. In modes without
> lanes (e.g. ARAM) or the rare game where roles can't be determined, it falls
> back to showing all enemies.

The table fills in one match at a time. Rows where the enemy opened with at
least one tank item are highlighted, and the status bar shows an overall summary
(e.g. *"62% opened with a tank item"*). Your inputs (including the key) are saved
locally to `~/.league_tracker/config.json` so you don't have to retype them.

## Project layout

| File | Responsibility |
|------|----------------|
| `main.py` | Entry point — launches the GUI. |
| `gui.py` | Tkinter window; runs the analysis on a background thread. |
| `riot_api.py` | Riot API client (Account-V1, Match-V5) + region routing + rate-limit handling. |
| `ddragon.py` | Data Dragon item data, caching, and the tank/starter/boots classifiers. |
| `analyzer.py` | Pure logic: find enemies, parse the timeline, pick the first two items. |
| `config.py` | Saves/loads local settings. |
| `tests/test_analyzer.py` | Unit tests for the analysis logic (no network needed). |

## Tests

```
python -m unittest tests.test_analyzer -v
```

## Notes & limitations

- The free personal key is rate-limited (~20 req/s, 100 req/2min). Analyzing
  more matches makes more requests (2 per match); the app backs off automatically
  if it gets rate-limited.
- Only **completed** matches are analyzed (not live games).
- This tool reads public data through Riot's official API and does not automate
  or interact with the game client, in line with Riot's API terms.
