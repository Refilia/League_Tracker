# League_Tracker

Python **Tkinter desktop app** that analyzes the user's recent League of Legends
matches and shows, for each enemy (or just the lane opponent), their **first two
items** and whether each is **tanky**. Uses the public **Riot Developer API**
(free dev key, not account login) + **Data Dragon**. The user never wants to
enter account credentials.

## Persistent memory location (READ THIS FIRST)

My long-term memory for this project lives **outside** this folder, so it
survives even if this folder is moved or renamed:

```
C:\Users\CalmO\.claude\projects\D--Desktop-League-Tracker\memory\
```

Start by reading `MEMORY.md` in that directory (the index), then the linked
files — especially `league-tracker-project.md` and `user-league-account.md`.
They hold the design decisions, the user's Riot/GitHub details, and project
status that aren't obvious from the code.

> If this folder was moved and a new auto-created memory directory doesn't have
> these files, look at the path above (or search `~/.claude/projects/*/memory/`
> for `league-tracker-project.md`).

## Quick reference

- Run: `pip install -r requirements.txt` then `python main.py`
- Tests: `python -m unittest tests.test_analyzer -v`
- GitHub: https://github.com/Refilia/League_Tracker (branch `main`)
- Settings + API key persist to `~/.league_tracker/config.json` (gitignored — never commit secrets)

## Files

| File | Responsibility |
|------|----------------|
| `main.py` | Entry point — launches the GUI. |
| `gui.py` | Tkinter window; runs analysis on a background thread. |
| `riot_api.py` | Riot API client (Account-V1, Match-V5), region routing, rate limits. |
| `ddragon.py` | Data Dragon items + tank/starter/boots classifiers (tunable knobs at top). |
| `analyzer.py` | Pure logic: find enemies / lane opponent, parse timeline, pick first two items. |
| `config.py` | Local settings load/save. |
| `tests/test_analyzer.py` | Unit tests (no network). |
