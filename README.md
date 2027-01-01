# SERA: Endless Engagement

A text-based dungeon crawler. You do not manage Sera's hit points. You manage her **Patience**. Kill quickly, kill stylishly, and she stays. Bore her and she leaves.

This is a pure Python 3 game. No extra packages, no build step, no virtual environment.

## Play

From the project folder:

```bash
python3 play.py
```

Platform launchers:

```bash
./play.sh     # Linux / macOS
play.bat      # Windows
```

Optional deterministic seed:

```bash
python3 play.py --seed 105
```

Python 3.10 or newer is required.

## Title menu

| Key | Mode |
|-----|------|
| 1 | New Game — five-floor campaign |
| 2 | Endless Mode — waves keep scaling until Patience hits 0 |
| 3 | Combat Lab — scripted / configurable simulations |
| 4 | Game Statistics |
| 5 | Quit |
| 6 | Shrine Defense — idle-leaning defense loop |
| 7 | Meta Shop — spend banked gold between runs |
| 8 | Training Grounds — seeded combat drills |
| C | Continue a saved run, if `savegame.json` exists |

## Core mechanics

- **Patience** starts high and drains every turn, plus extra drain when enemies annoy Sera. Kills, overkill, and multi-kills restore it. At 0, the run ends.
- **Small numbers.** Weapons start at 1-3 damage. Affixes, stats, and unique effects build the hit. Final damage is clamped.
- **Permission tags.** Some enemies ignore the wrong damage type. Bring Divine, Silver, Heavy, Fire, and so on when the inspect screen asks for it.
- **Loot and crafting.** Floors drop weapons, materials, shards, gold, and gear. Crafting rewrites a weapon. Unique and artifact weapons can carry extra combat effects.
- **Unique effects** include first-hit Patience, extra strikes after a kill (`turn_surge`), every-third-hit bloom (`damage_bloom`), and bonus damage after a dodge (`duelist_stride`).
- **Endless scaling.** Later waves gain enemy HP and pressure. Sera also gains +1 damage per wave after the first.
- **Auto-battle.** During combat, `a` runs a burst of automatic turns. Empty Enter repeats the last action.
- **Saves.** Between floors you can write `savegame.json`. Base stats, gear, gold, and endless progress persist with the run.

Combat commands are shown on the combat screen. `0` opens the commands menu.

## Tests

Run the full suite:

```bash
python3 tools/run_tests.py
```

Scripted combat demos:

```bash
python3 main.py
```

`main.py` runs four scenarios: overkill setup, permission tags, boss fight, and elemental counterplay.

Text files can be normalized with:

```bash
python3 tools/sanitize_text_files.py
```

GitHub Actions runs the test suite, the scripted scenarios, and the sanitizer on pushes and pull requests.

## Project layout

- `play.py` — interactive game
- `main.py` — four scripted scenarios
- `sera/` — combat, loot, save, UI, and mode systems
- `data/` — weapons, enemies, affixes, equipment
- `tests/` — automated checks
- `docs/` — design notes

Developer notes live in `AGENTS.md` and `CLAUDE.md`.
