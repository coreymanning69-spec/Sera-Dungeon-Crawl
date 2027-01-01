#!/usr/bin/env python3
"""
SERA: ENDLESS ENGAGEMENT — Interactive Game

Run this to play the game:
    python3 play.py

Survive 5 floors. Keep Sera interested. Don't be boring.
"""

from __future__ import annotations
import copy
import json
import random
import argparse
import time
from dataclasses import dataclass
from pathlib import Path

from sera.tags import DamageTag
from sera.weapon import Weapon, Affix
from sera.enemy import Enemy, AnnoyanceType, ANNOYANCE_COST, ANNOYANCE_FLAVOR, defense_key_for_attack
from sera.interest import InterestManager
from sera.status import StatusEffect
from sera.crafting import CraftingMaterial, apply_material, upgrade_weapon
from sera.crafting import CRAFTING_MATERIALS
from sera.consumables import ConsumableItem, CONSUMABLE_REGISTRY
from sera.loader import load_weapons, load_affixes, load_enemies, load_equipment_items
from sera.encounters import generate_encounter, generate_endless_encounter, generate_loot_material, generate_loot_shards
from sera.loot_framework import WeaponPoolManager
from sera import ui
from sera.damage_scale import apply_damage_policy, DEFAULT_DAMAGE_POLICY
from sera.stats import PlayerStats
from sera.equipment import EquipmentLoadout, roll_item, EquipmentItem, generate_revision_set, upgrade_equipment
from sera.randomization import RunRNG, select_weapon_choices
from sera.modes.endless import EndlessProgress
from sera.save import save_to_file, load_from_file, DEFAULT_SAVE_PATH
from sera.meta import (
    MetaProgression,
    META_UPGRADES,
    claim_idle_gold,
    deposit_run_gold,
    load_meta_progression,
    purchase_upgrade,
    save_meta_progression,
    upgrade_cost,
)
from sera.game_stats import (
    load_game_stats,
    merge_run_stats,
    stamp_run_summary,
)
from sera.analytics import (
    AnalyticsTracker,
    export_analytics,
    load_analytics_index,
    load_analytics_report,
    summarize_analytics_report,
)
from sera.training import (
    CombatRunSummary,
    TrainingBatchSummary,
    TrainingScenarioSpec,
    default_training_presets,
    execute_training_batch,
    execute_training_scenario,
)
from sera.unique_items import (
    UniqueCombatTracker,
    apply_unique_damage_modifiers,
    consume_immunity_void,
    consume_turn_surge,
    note_unique_dodge,
    roll_turn_surge,
    unique_effect_keys,
)
from sera.npc import NamedNPC, roll_npc_for_floor


def _build_defense_profile(state: "GameState", stats: PlayerStats | None = None) -> tuple[int, int, dict[str, int]]:
    """Pre-compute defenses used by annoyance-damage calculations."""
    final_stats = stats or state.final_stats
    loadout = state.equipment_loadout
    reduction = loadout.total_damage_reduction() + final_stats.annoyance_reduction()
    resistance = loadout.total_damage_resistance()
    resistances = loadout.total_resistances()
    return reduction, resistance, resistances


# ─────────────────────────────────────────────────────────
# Sera's voice — context-sensitive quips
# ─────────────────────────────────────────────────────────

ATTACK_QUIPS = [
    '"Die faster."',
    '"Next."',
    '"Try not to bore me."',
    '"Nice try. It wasn\'t."',
    '"You get one mercy. Did you think you\'d get two?"',
    '"I expected nothing. You still missed it."',
    '"Swing again. Maybe by accident you improve."',
    '"You call that resistance?"',
    '"Keep flailing. It helps me aim."',
    '"I end wars faster than this."',
    '"Even a goblin in Baldur\'s Gate puts up more of a fight."',
    '"I\'ve seen beholders blink harder than you hit."',
    '"Tiamat would be embarrassed for you."',
    '"You fight like a kobold with a head cold."',
    '"The Underdark called. They want their drama back."',
    '"Elminster wouldn\'t waste a cantrip on you."',
    '"Stand still. I\'m doing math on how little you matter."',
    '"Every swing is a statement. Yours says nothing."',
    '"You\'re not a threat. You\'re a warm-up."',
    '"I\'ve fought mimics with more personality."',
]

KILL_QUIPS = [
    '"Fixed."',
    '"Obviously."',
    '"One down."',
    '"Well. That\'s done."',
    '"Acceptable."',
    '"They fall so easily."',
    '"Another problem solved itself."',
    '"That one was beneath minimal effort."',
    '"Gone. Finally quiet."',
    '"I warned you. Briefly."',
    '"Filed under \'resolved.\'"',
    '"Scratch one from the census."',
    '"The Raven Queen can have that one."',
    '"That\'s one less thing standing between me and interesting."',
    '"You lasted longer than I expected. That\'s not a compliment."',
    '"Kelemvor will sort you out. I\'m done."',
    '"I didn\'t even need to try. That\'s the sad part."',
    '"Waterdeep loses another tourist."',
    '"Reduced to lore."',
    '"That was a creature. Now it\'s a lesson."',
]

OVERKILL_QUIPS = [
    '"NOW we\'re talking!"',
    '"THAT is how you kill something."',
    '"See? I fix everything!"',
    '"Excessive? Perfect."',
    '"Finally, a hit worth watching!"',
    '"Yes. More of that!"',
    '"Beautiful ruin!"',
    '"That wasn\'t a kill. That was a STATEMENT."',
    '"The Sword Coast felt that."',
    '"Somewhere in Sigil, a modron just felt a disturbance."',
    '"Violence as art. I approve."',
    '"Even the gods of Fury are taking notes."',
    '"That was worth the trip to this damp hole."',
    '"Deleted from the material plane."',
    '"Tyr would call that justice. I call it entertainment."',
    '"THAT is how you hold a goddess\'s attention."',
    '"Overkill implies there\'s such a thing as enough. There isn\'t."',
]

DODGE_QUIPS = [
    '"Stand still."',
    '"Stop moving. It is unbecoming."',
    '"Do that again and I\'m leaving."',
    '"You dodged. Congratulations. You\'ve delayed the inevitable."',
    '"A displacer beast would be embarrassed by that dodge."',
    '"I have patience. Less of it now."',
    '"Running counts as cowardice. I\'m keeping score."',
    '"That was luck. Luck runs out."',
    '"You flinched. I don\'t flinch."',
    '"Every dodge costs you the dignity of standing still."',
    '"An illithid couldn\'t dodge what I\'m about to do next."',
    '"You can\'t outrun divine contempt."',
    '"Stop squirming. This isn\'t Neverwinter."',
]

IMMUNE_QUIPS = [
    '"Wrong weapon. Think harder."',
    '"It\'s immune. Wonderful."',
    '"You brought the wrong toy."',
    '"Try the correct damage type before I lose interest."',
    '"No effect. Exactly like your planning."',
    '"Impressive. You found the one way to do nothing."',
    '"Even a sage in Candlekeep could tell you that won\'t work."',
    '"Conceptually, that was nothing. Literally, also nothing."',
    '"You\'re hitting it with the wrong idea. That\'s worse than missing."',
    '"I didn\'t come here to watch you bounce off things."',
    '"That\'s like casting fireball at a red dragon. Think."',
    '"A lich would laugh. I\'m not laughing. I\'m worse."',
    '"The weapon doesn\'t understand the enemy. Neither do you."',
    '"Permission denied. By physics, not by me."',
    '"It helps if your weapon can conceptually threaten the target."',
    '"Swing a torch at a fire elemental next. I dare you."',
]

INTERRUPT_QUIPS = [
    '"I said shut up."',
    '"Nobody asked for your monologue."',
    '"Nooooo, no. Only I get to talk that long."',
    '"Your speech ends here."',
    '"If you wanted to finish that sentence, you should have moved faster."',
    '"I interrupt. Therefore I am."',
    '"Talking phase revoked."',
    '"That was a concentration spell and I just broke it."',
    '"Silence is a virtue. I\'m gifting it to you."',
    '"You were mid-sentence. Now you\'re mid-nothing."',
    '"Even Szass Tam knows when to shut up."',
    '"Your verbal component has been denied."',
    '"I counterspell monologues."',
    '"That\'s five Patience well spent. Shut. Up."',
    '"You had words. I had better ones. Mine were \'stop.\'"',
    '"The Weave rejects your speech. I reject it harder."',
    '"Consider that a Silence spell. Cast at ninth level."',
]

LOW_PATIENCE_QUIPS = [
    '"This is getting tedious."',
    '"Entertain me or I leave. Simple."',
    '"One more disappointment. That\'s all you get."',
    '"I could be anywhere in the multiverse right now."',
    '"Even Avernus is more interesting than this."',
    '"My patience has a hit point. One."',
    '"The dungeon is boring. YOU are boring. Fix one of those."',
    '"I didn\'t descend from the celestial plane for this."',
    '"Do something spectacular or I fold reality behind me."',
    '"A gelatinous cube has more excitement in its diet."',
    '"Time is a resource. You\'re wasting mine."',
    '"I\'ve watched epochs pass. This is somehow slower."',
    '"Lolth spins webs faster than you kill things."',
]

FLOOR_INTRO_QUIPS = [
    '"Let\'s get this over with."',
    '"Well, what do we fix first?"',
    '"Show me something new."',
    '"Smells like... old apples and blood. Not bad blood. Just scared."',
    '"Another floor. Another chance for you to disappoint me."',
    '"The stonework is derivative. Like a Durlag\'s Tower knockoff."',
    '"Deeper. Always deeper. Like the conversation I\'m not having."',
    '"I can smell the ambush from here. At least they\'re trying."',
    '"This reminds me of Undermountain. Less interesting, somehow."',
    '"Torches, cobwebs, the faint musk of poor decisions. Classic."',
    '"Something down here thinks it\'s dangerous. How sweet."',
    '"New floor. Same contempt. Let\'s go."',
    '"The architecture suggests someone cared once. They were wrong."',
    '"I sense monsters ahead. They sense nothing. That\'s their problem."',
]

ROOM_CLEAR_QUIPS = [
    '"Done. What else?"',
    '"Well. My work here is done."',
    '"Is that all?"',
    '"Room cleared. Sera remains unimpressed."',
    '"That was a room. Now it\'s a memory."',
    '"Adequate violence. Proceed."',
    '"The mess is yours to clean up. I\'m moving on."',
    '"Cleared. Like a dungeon should be. Quickly and with contempt."',
    '"That encounter had potential. It wasted it."',
    '"Another room emptied. Another reason to keep going. Barely."',
    '"Mystra would approve of the efficiency. Not the style."',
    '"Nothing left standing. As intended."',
    '"A clean room. A bored goddess. Business as usual."',
]

DEFAULT_AUTO_BATTLE_TURNS = 15
SAVE_PATH = DEFAULT_SAVE_PATH
AUTO_ADVANCE_ENEMY_PHASE = True
SIMULATION_WAVES = 4
SIMULATION_SEED = 1337


@dataclass
class BalanceTweaks:
    # Encounter generation already scales endless enemy HP. Keep the extra
    # overlay at 0 so waves are not double-scaled. Player damage still ramps.
    endless_enemy_hp_bonus_per_wave: float = 0.0
    endless_player_damage_bonus_per_wave: int = 1



def _record_persistent_run(state: "GameState", *, won: bool, wave_reached: int | None = None):
    """Persist this run into game_stats.json and analytics storage."""
    base_summary = state.run_stats.to_dict(state)
    if wave_reached is not None:
        base_summary["wave_reached"] = wave_reached
    else:
        base_summary["wave_reached"] = state.floor
    run_summary = stamp_run_summary(base_summary, won=won, mode=state.mode, seed=state.rng_seed)
    payload = load_game_stats()
    merge_run_stats(payload, run_summary)
    if state.analytics.turn_snapshots or state.analytics.combat_events or state.analytics.issues:
        export_analytics(state.analytics)


def _record_session_event(reason: str):
    """Persist a non-run lifecycle event into game_stats.json."""
    base_summary = {
        "floors_cleared": 0,
        "wave_reached": 0,
        "total_kills": 0,
        "total_turns": 0,
        "total_damage": 0,
        "best_overkill": 0,
        "weapons_found": 0,
        "materials_used": 0,
        "gold_collected": 0,
        "gold_spent": 0,
        "gold": 0,
        "patience": 0,
        "max_patience": 0,
        "weapon_name": reason,
    }
    summary = stamp_run_summary(base_summary, won=False, mode="session", seed=0)
    payload = load_game_stats()
    merge_run_stats(payload, summary)


def sera_quip(pool: list[str]) -> str:
    return random.choice(pool)


# ─────────────────────────────────────────────────────────
# Run Stats — tracks cumulative stats across a run
# ─────────────────────────────────────────────────────────

class RunStats:
    """Tracks cumulative statistics for a single game run."""
    def __init__(self):
        self.total_damage: int = 0
        self.best_overkill: int = 0
        self.weapons_found: int = 0
        self.materials_used: int = 0
        self.gold_collected: int = 0
        self.gold_spent: int = 0

    def record_damage(self, amount: int):
        self.total_damage += amount

    def record_overkill(self, excess: int):
        if excess > self.best_overkill:
            self.best_overkill = excess

    def to_dict(self, state: GameState) -> dict:
        return {
            "floors_cleared": state.floors_cleared,
            "total_kills": state.interest.total_kills,
            "total_turns": state.interest.turn_number,
            "total_damage": self.total_damage,
            "best_overkill": self.best_overkill,
            "weapons_found": self.weapons_found,
            "materials_used": self.materials_used,
            "gold_collected": self.gold_collected,
            "gold_spent": self.gold_spent,
            "gold": state.gold,
            "patience": state.interest.current_patience,
            "max_patience": state.interest.max_patience,
            "weapon_name": state.equipped_weapon.display_name if state.weapons else "",
        }


@dataclass
class SimulationConfig:
    random_mode: bool
    base_weapon: Weapon
    prefix: Affix | None = None
    suffix: Affix | None = None


@dataclass
class SimulationWaveResult:
    wave: int
    turns: int
    kills: int
    patience: int
    damage: int
    game_over: bool
    weapon_name: str


@dataclass
class SimulationRunResult:
    mode_label: str
    waves: list[SimulationWaveResult]
    total_turns: int
    total_kills: int
    total_damage: int
    patience_remaining: int
    death_wave: int | None


SIMULATION_HISTORY: list[SimulationRunResult] = []
TRAINING_HISTORY: list[CombatRunSummary | TrainingBatchSummary] = []


@dataclass
class AutoRunSettings:
    enabled: bool = False
    auto_upgrade: bool = True
    auto_floor_advance: bool = True
    auto_summary: bool = True
    turn_delay_s: float = 0.2


@dataclass
class TowerDefenseRunState:
    wave: int = 1
    core_hp: int = 40
    max_core_hp: int = 40
    resources: int = 0
    gold_earned: int = 0
    enemies_stopped: int = 0
    auto_resolve: bool = False
    towers: dict[str, int] | None = None
    troops: dict[str, int] | None = None
    last_battlefield: str = ""
    last_actions: list[str] | None = None

    def __post_init__(self):
        if self.towers is None:
            self.towers = {
                "bolt": 1,
                "frost": 0,
                "rupture": 0,
            }
        if self.troops is None:
            self.troops = {
                "guard": 1,
                "ranger": 0,
                "engineer": 0,
            }
        if self.last_actions is None:
            self.last_actions = []


TOWER_SPECS = {
    "bolt": {
        "label": "Bolt Spire",
        "cost": 6,
        "description": "Reliable single-lane damage.",
    },
    "frost": {
        "label": "Frost Sigil",
        "cost": 8,
        "description": "Slows the lane and trims leaks.",
    },
    "rupture": {
        "label": "Rupture Glyph",
        "cost": 10,
        "description": "Bursts elites and packed waves.",
    },
}


TROOP_SPECS = {
    "guard": {
        "label": "Guard Squad",
        "cost": 7,
        "glyph": "G",
        "damage": 2,
        "range": 5,
        "description": "Holds the gate and slows leaks.",
    },
    "ranger": {
        "label": "Ranger Team",
        "cost": 9,
        "glyph": "R",
        "damage": 3,
        "range": 11,
        "description": "Shoots before enemies reach the walls.",
    },
    "engineer": {
        "label": "Engineer Crew",
        "cost": 11,
        "glyph": "E",
        "damage": 1,
        "range": 3,
        "description": "Repairs the core and boosts turret output.",
    },
}

DEFENSE_LANE_WIDTH = 34


# ─────────────────────────────────────────────────────────
# Game State
# ─────────────────────────────────────────────────────────

class GameState:
    def __init__(self, seed: int | None = None):
        self.meta: MetaProgression = load_meta_progression()
        self.interest = InterestManager()
        self.interest.max_patience += self.meta.patience_bonus()
        self.interest.current_patience = self.interest.max_patience
        self.floor = 0
        self.max_floors = 5
        self.endless_floor_cap = 1000
        self.weapons: list[Weapon] = []
        self.materials: list[CraftingMaterial] = []
        self.consumables: list[ConsumableItem] = []
        self.upgrade_shards: int = 0
        self.gold: int = 0
        self.equipped_idx: int = 0
        self.all_enemies = load_enemies()
        self.all_weapons = load_weapons()
        self.all_affixes = load_affixes()
        self.floors_cleared: int = 0
        self.base_stats = PlayerStats()
        self.equipment_loadout = EquipmentLoadout()
        self.equipment_stash: list[EquipmentItem] = []
        self.all_equipment = load_equipment_items()
        self.next_revision_set: list[EquipmentItem] = generate_revision_set(self.all_equipment, floor=1)
        self.revision_set_claimed: bool = False
        self.run_stats: RunStats = RunStats()
        self.mode: str = "campaign"
        self.rng_seed: int = seed if seed is not None else random.randint(1, 99_999_999)
        random.seed(self.rng_seed)
        self.rng: RunRNG = RunRNG(self.rng_seed)
        self.endless: EndlessProgress = EndlessProgress(seed=self.rng_seed)
        self.material_pool: list[CraftingMaterial] = []
        self.weapon_pool_manager = WeaponPoolManager(self.all_weapons, self.all_affixes, self.rng)
        self.last_player_action: str = "1"
        self.auto_battle_enabled: bool = False
        self.auto_battle_turns: int = DEFAULT_AUTO_BATTLE_TURNS
        self.analytics: AnalyticsTracker = AnalyticsTracker()
        self.balance: BalanceTweaks = BalanceTweaks()
        self.simulation_history: list[SimulationRunResult] = []
        self.auto_run: AutoRunSettings = AutoRunSettings()
        self.tower_defense_history: list[dict] = []
        self.current_npc: NamedNPC | None = None
        self.starting_weapon_slots: int = self.meta.starting_weapon_slots()
        self.unique_combat: UniqueCombatTracker = UniqueCombatTracker()

    @property
    def healing_flasks(self) -> int:
        return self.consumable_count("healing_flask")

    @healing_flasks.setter
    def healing_flasks(self, count: int):
        target = max(0, count)
        non_flasks = [item for item in self.consumables if item.key != "healing_flask"]
        self.consumables = non_flasks
        self.add_consumable("healing_flask", target)

    @property
    def equipped_weapon(self) -> Weapon:
        return self.weapons[self.equipped_idx]

    def consumable_count(self, key: str) -> int:
        return sum(1 for item in self.consumables if item.key == key)

    def add_consumable(self, key: str, count: int = 1):
        if key not in CONSUMABLE_REGISTRY:
            return
        for _ in range(max(0, count)):
            self.consumables.append(CONSUMABLE_REGISTRY[key])

    @property
    def final_stats(self) -> PlayerStats:
        return self.equipment_loadout.build_final_stats(self.base_stats)


# ─────────────────────────────────────────────────────────
# Input helpers
# ─────────────────────────────────────────────────────────

def get_choice(prompt: str = "> ", valid: list[str] | None = None) -> str:
    while True:
        choice = ui.get_input(prompt).lower().strip()
        if is_quit_token(choice):
            return "quit"
        if valid is None or choice in valid:
            return choice
        print(f'  Invalid. Options: {", ".join(valid)}')


def is_quit_token(text: str) -> bool:
    return text in {"q", "quit", "exit", "escape"}


def pause(msg: str = "  [Press Enter]"):
    ui.get_input(msg)


def read_int_setting(prompt: str, current: int, minimum: int, maximum: int) -> int | None:
    raw = ui.get_input(prompt).lower().strip()
    if is_quit_token(raw):
        return None
    if raw == "":
        return current
    try:
        value = int(raw)
    except ValueError:
        print(f"  Invalid number. Keeping {current}.")
        pause()
        return current
    return max(minimum, min(maximum, value))


def _show_analytics_review_screen() -> None:
    exports = load_analytics_index()
    if not exports:
        ui.refresh()
        print(ui.render_analytics_frame("ANALYTICS REVIEW", ["No exports yet."]))
        pause()
        return

    index = len(exports) - 1
    while True:
        exports = load_analytics_index()
        if not exports:
            return
        index = max(0, min(index, len(exports) - 1))
        selected = exports[index]
        payload = load_analytics_report(selected.get("json_path", ""))
        summary_lines = [
            f"Export {index + 1}/{len(exports)}",
            f"UTC: {selected.get('timestamp_utc', 'unknown')}",
            f"JSON: {selected.get('json_path', '')}",
            f"CSV:  {selected.get('csv_path', '')}",
            "",
        ]
        summary_lines.extend(summarize_analytics_report(payload))
        ui.refresh()
        print(ui.render_analytics_frame("ANALYTICS REVIEW", summary_lines))
        choice = get_choice("  > ", ["n", "p", "r", "0"])
        if choice in ("quit", "0"):
            return
        if choice == "n":
            index = min(len(exports) - 1, index + 1)
        elif choice == "p":
            index = max(0, index - 1)


# ─────────────────────────────────────────────────────────
# Title screen
# ─────────────────────────────────────────────────────────

def title_screen() -> str:
    """Returns the selected title-menu route."""
    ui.refresh()
    meta = load_meta_progression()
    save_exists = SAVE_PATH.exists()
    print(ui.render_title_screen(meta.banked_gold, save_exists))
    valid = ["1", "2", "3", "4", "5", "6", "7", "8"]
    if save_exists:
        valid.insert(1, "c")
    choice = get_choice("> ", valid)
    if choice in ("quit", "5"):
        return "quit"
    if choice == "6":
        return "tower"
    if choice == "7":
        return "meta"
    if choice == "8":
        return "training"
    if choice == "4":
        return "statistics"
    if choice == "3":
        return "simulation"
    if choice == "2":
        return "endless"
    if choice == "c":
        return "continue"
    return "new_game"


def _report_runtime_error(context: str, err: Exception):
    """Show a recoverable runtime error and keep the run alive."""
    ui.refresh()
    print(ui.box_top())
    print(ui.box_line("░░ RUNTIME ERROR RECOVERED ░░", "center"))
    print(ui.box_divider())
    print(ui.box_line(f"Context: {context}"))
    print(ui.box_line(f"Error: {type(err).__name__}: {err}"))
    print(ui.box_line('Sera: "You broke tempo. Keep going."'))
    print(ui.box_bot())
    pause()


# ─────────────────────────────────────────────────────────
# Pre-run options
# ─────────────────────────────────────────────────────────

def pre_run_options_screen(state: GameState) -> str:
    """Returns 'continue', 'skip', or 'menu'."""
    while True:
        ui.refresh()
        print(ui.render_pre_run_options(state.auto_battle_enabled, state.auto_battle_turns))
        choice = get_choice("> ", ["1", "2", "3", "t", "b"])

        if choice in ("quit", "3"):
            return "menu"
        if choice == "1":
            return "continue"
        if choice == "2":
            return "skip"
        if choice == "t":
            state.auto_battle_enabled = not state.auto_battle_enabled
            continue
        if choice == "b":
            turns = read_int_setting(
                f"  Burst length [1-30, current {state.auto_battle_turns}] > ",
                state.auto_battle_turns,
                1,
                30,
            )
            if turns is None:
                continue
            state.auto_battle_turns = turns


# ─────────────────────────────────────────────────────────
# Weapon selection at game start
# ─────────────────────────────────────────────────────────

def choose_starting_weapon(state: GameState):
    ui.refresh()
    # Build guaranteed diverse starting options covering the 3 major vulnerability types:
    #   Slot 1: DIVINE or ETHEREAL (counters spirits/ghosts on floors 3-4)
    #   Slot 2: HEAVY (counters armored enemies) — biased toward high-dmg weapons
    #   Slot 3: ARCANE (counters constructs and bosses on floor 5)
    # This ensures the player always has a viable tool for every gate in the dungeon.
    divine_ethereal_pool = [w for w in state.all_weapons
                            if DamageTag.DIVINE in w.tags or DamageTag.ETHEREAL in w.tags]
    heavy_pool = [w for w in state.all_weapons
                  if w.base_damage >= 3 or DamageTag.HEAVY in w.tags]
    arcane_pool = [w for w in state.all_weapons if DamageTag.ARCANE in w.tags]

    options: list = []
    used_names: set[str] = set()

    def _pick(pool: list) -> bool:
        available = [w for w in pool if w.name not in used_names]
        if not available:
            return False
        pick = state.rng.choice(available)
        options.append(pick)
        used_names.add(pick.name)
        return True

    _pick(divine_ethereal_pool)  # slot 1: spirit-killer
    _pick(heavy_pool)            # slot 2: armor-breaker
    _pick(arcane_pool)           # slot 3: construct/boss counter

    # Fill to up to 6 so expanded armory starts have enough options.
    remaining = [w for w in state.all_weapons if w.name not in used_names]
    while len(options) < min(6, len(state.all_weapons)) and remaining:
        pick = state.rng.choice(remaining)
        options.append(pick)
        remaining = [w for w in remaining if w.name != pick.name]

    if not options:
        options = select_weapon_choices(state.all_weapons, min(6, len(state.all_weapons)), state.rng)
    state.rng.shuffle(options)
    slots_to_pick = max(1, min(state.starting_weapon_slots, len(options)))

    lines = [
        ui.box_top(),
        ui.box_line("░▒▓█ CHOOSE YOUR WEAPON █▓▒░", "center"),
        ui.box_divider(),
        ui.box_line('Sera: "Fine. What are we working with?"'),
        ui.box_line(f"Pick {slots_to_pick} starting weapon{'s' if slots_to_pick != 1 else ''}."),
        ui.box_blank(),
    ]
    for i, w in enumerate(options):
        tag_str = ", ".join(t.name for t in w.all_tags)
        lines.append(ui.box_line(f"  ▸ [{i+1}] {w.name} ({w.base_damage} dmg) [{tag_str}]"))
        lines.append(ui.box_line(f'        "{w.flavor}"'))
        lines.append(ui.box_blank())
    lines.append(ui.box_blank())
    lines.append(ui.box_bot())
    print("\n".join(lines))

    picked_weapons: list[Weapon] = []
    used_indices: set[int] = set()
    valid = [str(i+1) for i in range(len(options))]
    while len(picked_weapons) < slots_to_pick:
        choice = get_choice("> ", valid)
        if choice == "quit":
            return False
        pick_idx = int(choice) - 1
        if pick_idx in used_indices:
            print('  Sera: "I said a different number."')
            continue
        picked_weapons.append(copy.deepcopy(options[pick_idx]))
        used_indices.add(pick_idx)

    state.weapons.extend(picked_weapons)
    state.equipped_idx = 0
    picked = state.weapons[0]

    ui.refresh()
    print(ui.box_top())
    slot_word = "slots" if len(picked_weapons) != 1 else "slot"
    print(ui.box_line(f"Sera claims {len(picked_weapons)} weapon {slot_word}.", "center"))
    for sl in ui.sprites.get_weapon_sprite(picked.name).strip().split("\n"):
        print(ui.box_line(sl, "center"))
    print(ui.box_line(f"Tags: {', '.join(t.name for t in picked.all_tags)}", "center"))
    print(ui.box_line(f'"{picked.flavor}"', "center"))
    print(ui.box_bot())
    pause()
    return True


# ─────────────────────────────────────────────────────────
# Commands menu (debug/cheat commands)
# ─────────────────────────────────────────────────────────

def _show_commands_menu(state: GameState, enemies: list[Enemy]):
    """Show cheat/debug commands menu."""
    ui.refresh()
    print(ui.box_top())
    print(ui.box_line("░▒▓█ COMMANDS MENU █▓▒░", "center"))
    print(ui.box_line('Sera: "Cheating? How refreshingly honest."', "center"))
    print(ui.box_divider())
    print(ui.box_line("  ▸ [1] SpawnWeapon - Add weapon"))
    print(ui.box_line("  ▸ [2] SpawnEnemy - Add enemy"))
    print(ui.box_line("  ▸ [3] SpawnMaterial - Add material"))
    print(ui.box_line("  ▸ [4] SpawnConsumable - Add consumable"))
    print(ui.box_line("  ▸ [5] SetHP - Set Patience"))
    print(ui.box_line("  ▸ [6] SetDMG - Set weapon damage"))
    print(ui.box_line("  ▸ [7] SetSTR - Set STR stat"))
    print(ui.box_line("  ▸ [8] SetAP - Set AP stat"))
    print(ui.box_line("  ▸ [0] Back"))
    print(ui.box_blank())
    print(ui.box_bot())

    choice = get_choice("> ", ["1", "2", "3", "4", "5", "6", "7", "8", "0"])
    if choice in ("0", "quit"):
        return

    if choice == "1":
        _cmd_spawn_weapon(state)
    elif choice == "2":
        _cmd_spawn_enemy(state, enemies)
    elif choice == "3":
        _cmd_spawn_material(state)
    elif choice == "4":
        _cmd_spawn_consumable(state)
    elif choice == "5":
        _cmd_set_hp(state)
    elif choice == "6":
        _cmd_set_dmg(state)
    elif choice == "7":
        _cmd_set_str(state)
    elif choice == "8":
        _cmd_set_ap(state)

    pause()


def _cmd_spawn_weapon(state: GameState):
    """Cheat command: Add a weapon by index."""
    print("  Spawn weapon:")
    for idx, weapon in enumerate(state.all_weapons, start=1):
        tag_str = ", ".join(t.name for t in weapon.all_tags)
        print(f"    [{idx}] {weapon.display_name} ({weapon.base_damage} dmg) [{tag_str}]")
    valid = [str(i) for i in range(1, len(state.all_weapons) + 1)] + ["0"]
    choice = get_choice("  Weapon # (0 cancel) > ", valid)
    if choice in ("0", "quit"):
        return
    new_weapon = copy.deepcopy(state.all_weapons[int(choice) - 1])
    state.weapons.append(new_weapon)
    print(f'  Added {new_weapon.display_name}. Sera: "Nice."')


def _cmd_spawn_enemy(state: GameState, enemies: list[Enemy]):
    """Cheat command: Spawn an enemy by index."""
    print("  Spawn enemy:")
    for idx, enemy in enumerate(state.all_enemies, start=1):
        print(f"    [{idx}] {enemy.name} ({enemy.archetype}, HP {enemy.max_hp})")
    valid = [str(i) for i in range(1, len(state.all_enemies) + 1)] + ["0"]
    choice = get_choice("  Enemy # (0 cancel) > ", valid)
    if choice in ("0", "quit"):
        return
    new_enemy = copy.deepcopy(state.all_enemies[int(choice) - 1])
    enemies.append(new_enemy)
    print(f'  Spawned {new_enemy.name}. Sera: "More toys."')


def _cmd_spawn_material(state: GameState):
    """Cheat command: Add a crafting material by index."""
    material_options = list(CRAFTING_MATERIALS.values())
    print("  Spawn material:")
    for idx, material in enumerate(material_options, start=1):
        tag_name = material.grants_tag.name if material.grants_tag else "NONE"
        print(f"    [{idx}] {material.name} [{tag_name}]")
    valid = [str(i) for i in range(1, len(material_options) + 1)] + ["0"]
    choice = get_choice("  Material # (0 cancel) > ", valid)
    if choice in ("0", "quit"):
        return
    state.materials.append(copy.deepcopy(material_options[int(choice) - 1]))
    print('  Material added. Sera: "Useful."')


def _cmd_spawn_consumable(state: GameState):
    """Cheat command: Add a consumable by index."""
    consumable_options = list(CONSUMABLE_REGISTRY.values())
    print("  Spawn consumable:")
    for idx, item in enumerate(consumable_options, start=1):
        print(f"    [{idx}] {item.name} (+{item.potency} patience)")
    valid = [str(i) for i in range(1, len(consumable_options) + 1)] + ["0"]
    choice = get_choice("  Consumable # (0 cancel) > ", valid)
    if choice in ("0", "quit"):
        return
    state.consumables.append(consumable_options[int(choice) - 1])
    print('  Consumable added. Sera: "Keep moving."')


def _cmd_set_hp(state: GameState):
    """Cheat command: Set Patience."""
    amount_str = ui.get_input("  Set Patience to > ")
    try:
        amount = int(amount_str)
        state.interest.current_patience = max(0, min(amount, state.interest.max_patience))
        print(f'  Set to {state.interest.current_patience}.')
    except ValueError:
        print('  Invalid.')


def _cmd_set_dmg(state: GameState):
    """Cheat command: Set weapon base damage."""
    amount_str = ui.get_input("  Set damage to > ")
    try:
        amount = int(amount_str)
        state.equipped_weapon.base_damage = max(1, min(amount, 30))
        print(f'  Base damage set to {state.equipped_weapon.base_damage}. Sera: "Now we\'re talking."')
    except ValueError:
        print('  Invalid.')


def _cmd_set_str(state: GameState):
    """Cheat command: Set STR stat."""
    amount_str = ui.get_input("  Set STR to > ")
    try:
        amount = int(amount_str)
        state.base_stats.values["STR"] = max(0, amount)
        print(f'  STR set to {state.base_stats.values["STR"]}.')
    except ValueError:
        print('  Invalid.')


def _cmd_set_ap(state: GameState):
    """Cheat command: Set AP stat."""
    amount_str = ui.get_input("  Set AP to > ")
    try:
        amount = int(amount_str)
        state.base_stats.values["AP"] = max(0, amount)
        print(f'  AP set to {state.base_stats.values["AP"]}.')
    except ValueError:
        print('  Invalid.')


# ─────────────────────────────────────────────────────────
# Interactive combat
# ─────────────────────────────────────────────────────────

def run_combat(state: GameState, enemies: list[Enemy]) -> bool:
    """
    Interactive combat loop.
    Returns True if Sera survived, False if game over.
    """
    interest = state.interest
    combat_turn = 0
    consecutive_errors = 0
    combat_log: list[str] = ["Combat engaged."]
    immune_streak = 0
    if not hasattr(state, "combat_menu_collapsed"):
        state.combat_menu_collapsed = False
    if not hasattr(state, "unique_combat"):
        state.unique_combat = UniqueCombatTracker()
    state.unique_combat.reset()

    while True:
        try:
            alive = [e for e in enemies if e.current_hp > 0]
            if not alive:
                _show_room_clear(interest)
                return True

            if interest.game_over:
                return False

            combat_turn += 1
            interest.turn_number += 1
            interest._kills_this_turn = 0

            # Passive drain (starts after turn 1 so turn zero is free)
            if combat_turn > 1:
                interest._drain(interest.TICK_DRAIN, "Time passes.")
                if interest.game_over:
                    return False

            # --- PLAYER TURN ---
            alive = [e for e in enemies if e.current_hp > 0]
            weapon = state.equipped_weapon
            ui.refresh()
            print(ui.render_arcade_combat_frame(
                combat_turn,
                weapon,
                enemies,
                interest,
                state.final_stats,
                state.healing_flasks,
                state.auto_battle_turns,
                combat_log,
                state.combat_menu_collapsed,
            ))

            # Patience-based commentary
            if interest.current_patience <= 20:
                print(f"  Sera: {sera_quip(LOW_PATIENCE_QUIPS)}")
            else:
                print(f'  Sera: "{interest._time_quip()}"')
            if combat_turn > 1:
                print("  [-1 Patience] Time ticks.")
            print()

            # Get player action
            valid_actions = [str(i+1) for i in range(len(alive))] + ["i", "w", "e", "h", "a", "0", "m"]
            action = None
            last_action = getattr(state, "last_player_action", "1")
            while action is None:
                raw_choice = ui.get_input("  Your move > ").lower().strip()
                if raw_choice == "" and state.auto_battle_enabled:
                    choice = "a"
                else:
                    choice = last_action if raw_choice == "" else raw_choice

                # Fallback if the last action is no longer valid (e.g. target died)
                if choice not in valid_actions and not is_quit_token(choice):
                    if raw_choice == "" and "1" in valid_actions:
                        choice = "1"
                    else:
                        print(f'  Invalid. Options: {", ".join(valid_actions)}')
                        continue
                if is_quit_token(choice):
                    return False
                if choice == "0":
                    state.last_player_action = choice
                    _show_commands_menu(state, enemies)
                    combat_log.append("Opened commands menu.")
                    ui.refresh()
                    print(ui.render_arcade_combat_frame(combat_turn, state.equipped_weapon, enemies, interest, state.final_stats, state.healing_flasks, state.auto_battle_turns, combat_log, state.combat_menu_collapsed))
                    continue
                if choice == "m":
                    state.combat_menu_collapsed = not state.combat_menu_collapsed
                    combat_log.append("Corner menu collapsed." if state.combat_menu_collapsed else "Corner menu expanded.")
                    ui.refresh()
                    print(ui.render_arcade_combat_frame(combat_turn, state.equipped_weapon, enemies, interest, state.final_stats, state.healing_flasks, state.auto_battle_turns, combat_log, state.combat_menu_collapsed))
                    continue
                if choice == "i":
                    state.last_player_action = choice
                    _do_inspect(alive, combat_turn, enemies, interest, state)
                    combat_log.append("Inspected enemy details.")
                    continue
                if choice == "w":
                    state.last_player_action = choice
                    ui.refresh()
                    print(ui.render_weapon_detail(state.equipped_weapon))
                    pause()
                    ui.refresh()
                    print(ui.render_arcade_combat_frame(combat_turn, state.equipped_weapon, enemies, interest, state.final_stats, state.healing_flasks, state.auto_battle_turns, combat_log, state.combat_menu_collapsed))
                    continue
                if choice == "e":
                    state.last_player_action = choice
                    equip_screen(state)
                    combat_log.append(f"Equipped {state.equipped_weapon.display_name}.")
                    ui.refresh()
                    print(ui.render_arcade_combat_frame(combat_turn, state.equipped_weapon, enemies, interest, state.final_stats, state.healing_flasks, state.auto_battle_turns, combat_log, state.combat_menu_collapsed))
                    continue
                if choice == "h":
                    state.last_player_action = choice
                    _use_consumable(state)
                    combat_log.append("Used consumable.")
                    if interest.game_over:
                        return False
                    pause()
                    ui.refresh()
                    print(ui.render_arcade_combat_frame(combat_turn, state.equipped_weapon, enemies, interest, state.final_stats, state.healing_flasks, state.auto_battle_turns, combat_log, state.combat_menu_collapsed))
                    continue
                if choice == "a":
                    state.last_player_action = choice
                    turns_run, burst_immune = _run_auto_battle_burst(state, enemies, state.auto_battle_turns)
                    immune_streak = burst_immune
                    combat_turn += max(0, turns_run - 1)
                    if interest.game_over:
                        return False
                    if not any(e.current_hp > 0 for e in enemies):
                        _show_room_clear(interest)
                        return True
                    combat_log.append(f"Auto-battle burst executed ({turns_run} turns).")
                    pause()
                    action = None
                    continue
                state.last_player_action = choice
                action = int(choice) - 1

            target = alive[action]

            # --- RESOLVE ATTACK ---
            print()
            outcome = _resolve_player_attack(state, state.equipped_weapon, target, interest, state.final_stats, state.run_stats)
            if outcome["immune"]:
                immune_streak += 1
                missing = outcome.get("required_tag", "")
                combat_log.append(f"IMMUNE on {target.name}" + (f" (need {missing})" if missing else ""))
                if immune_streak >= 3:
                    target.interrupt_cast()
                    interest._restore(2)
                    print('  Sera: "Three dead swings. I cut their tempo. Leave for +3 Patience? [y/n]"')
                    leave_choice = get_choice("  > ", ["y", "n"])
                    if leave_choice == "y":
                        interest._restore(3)
                        combat_log.append("Retreated after triple immunity.")
                        return True
            else:
                immune_streak = 0
                combat_log.append(f"Attacked {target.name} with {state.equipped_weapon.display_name}.")
                if consume_turn_surge(state.unique_combat):
                    surge_alive = [enemy for enemy in enemies if enemy.current_hp > 0]
                    if surge_alive:
                        surge_target = surge_alive[0]
                        print(f'\n  TURN SURGE: Extra strike at {surge_target.name}!')
                        _resolve_player_attack(
                            state,
                            state.equipped_weapon,
                            surge_target,
                            interest,
                            state.final_stats,
                            state.run_stats,
                            allow_turn_surge=False,
                        )
                        combat_log.append(f"Turn Surge: bonus attack on {surge_target.name}.")
            pause()

            if interest.game_over:
                return False

            # --- ENEMY PHASE ---
            alive = [e for e in enemies if e.current_hp > 0]
            enemy_phase_had_output = False
            defense_profile = _build_defense_profile(state)
            for enemy in alive:
                if interest.game_over:
                    return False
                if enemy.is_frozen():
                    ui.refresh()
                    print(ui.box_top())
                    print(ui.box_line(f"░░ {enemy.name} is FROZEN! ░░", "center"))
                    print(ui.box_line('Sera: "Stay still. I like you better this way."', "center"))
                    print(ui.box_bot())
                    enemy_phase_had_output = True
                    if not AUTO_ADVANCE_ENEMY_PHASE:
                        pause()
                    continue
                resolved = _resolve_enemy_action(enemy, state, defense_profile, wait_for_input=not AUTO_ADVANCE_ENEMY_PHASE)
                enemy_phase_had_output = enemy_phase_had_output or resolved
                if resolved:
                    combat_log.append(f"{enemy.name} acted.")

                if interest.game_over:
                    return False

            # --- DOT PHASE ---
            for enemy in enemies:
                if enemy.current_hp > 0:
                    hp_before_dot = enemy.current_hp
                    dot_total, dot_log = enemy.tick_dot_damage()
                    if dot_log:
                        kill_name = enemy.name if enemy.current_hp <= 0 else None
                        ui.refresh()
                        print(ui.render_dot_tick(dot_log, kill_name))
                        enemy_phase_had_output = True
                        if kill_name:
                            kill_log = interest.register_kill(
                                enemy.name, dot_total, hp_before_dot)
                            print(ui.render_kill_report(enemy.name, kill_log))
                            state.run_stats.record_damage(dot_total)
                        if not AUTO_ADVANCE_ENEMY_PHASE:
                            pause()

            # --- CLEANUP PHASE ---
            for enemy in enemies:
                if enemy.current_hp > 0:
                    status_log, kill_events = enemy.tick_statuses()
                    if status_log:
                        # Show any detonations or expirations
                        for line in status_log:
                            if "DOOM" in line or "destroyed" in line:
                                ui.refresh()
                                print(ui.box_top())
                                print(ui.box_line("░░ DOOM DETONATES ░░", "center"))
                                print(ui.box_line(line.strip(), "center"))
                                print(ui.box_bot())
                                enemy_phase_had_output = True
                                if not AUTO_ADVANCE_ENEMY_PHASE:
                                    pause()
                    for event in kill_events:
                        kill_log = interest.register_kill(
                            event.enemy_name,
                            event.damage_dealt,
                            event.enemy_hp_was,
                        )
                        print(ui.render_kill_report(event.enemy_name, kill_log))
                        enemy_phase_had_output = True
                        if not AUTO_ADVANCE_ENEMY_PHASE:
                            pause()
                    draconic_turns = getattr(enemy, "_draconic_turns", 0)
                    if draconic_turns > 0:
                        setattr(enemy, "_draconic_turns", draconic_turns - 1)
                        if draconic_turns - 1 <= 0:
                            enemy.armor = max(0, enemy.armor - int(getattr(enemy, "_draconic_bonus_armor", 0)))
                            setattr(enemy, "_draconic_bonus_armor", 0)
                    enemy.tick_cooldowns()
                    healed = enemy.tick_regen()
                    if healed > 0:
                        ui.refresh()
                        print(ui.box_top())
                        print(ui.box_line(f"{enemy.name} regenerates {healed} HP!", "center"))
                        print(ui.box_line(f"HP: {ui.hp_bar(enemy.current_hp, enemy.max_hp, 15)}", "center"))
                        print(ui.box_line(f'Sera: "Stop healing. It\'s dragging on."', "center"))
                        print(ui.box_bot())
                        enemy_phase_had_output = True
                        if not AUTO_ADVANCE_ENEMY_PHASE:
                            pause()

            if AUTO_ADVANCE_ENEMY_PHASE and enemy_phase_had_output and any(e.current_hp > 0 for e in enemies):
                pause("  [Press Enter for next player turn]")

            state.analytics.capture_turn(
                mode=state.mode,
                floor_or_wave=state.floor,
                turn=interest.turn_number,
                patience=interest.current_patience,
                total_kills=interest.total_kills,
                total_damage=state.run_stats.total_damage,
                source="combat",
                immune_streak=immune_streak,
            )
            if interest.current_patience < 0 or interest.current_patience > interest.max_patience:
                state.analytics.record_issue(
                    kind="patience_bounds",
                    detail=f"Patience out of bounds: {interest.current_patience}/{interest.max_patience}",
                    floor_or_wave=state.floor,
                    turn=interest.turn_number,
                )
            consecutive_errors = 0
        except Exception as err:
            consecutive_errors += 1
            _report_runtime_error("combat turn", err)
            if consecutive_errors >= 3:
                print('  Sera: "Enough. We move on."')
                return False

def _show_room_clear(interest: InterestManager):
    ui.refresh()
    print(ui.box_top())
    print(ui.box_line("░▒▓█ ROOM CLEARED █▓▒░", "center"))
    print(ui.box_line(sera_quip(ROOM_CLEAR_QUIPS), "center"))
    print(ui.box_line(f"Patience: {ui.patience_bar(interest)}", "center"))
    print(ui.box_bot())
    pause()


def _do_inspect(alive, combat_turn, enemies, interest, state):
    if len(alive) == 1:
        inspect_idx = 0
    else:
        print(f"  Which enemy? [1-{len(alive)}]")
        ic = get_choice("  > ", [str(i+1) for i in range(len(alive))])
        if ic == "quit":
            return
        inspect_idx = int(ic) - 1
    ui.refresh()
    print(ui.render_inspect(alive[inspect_idx]))
    pause()
    ui.refresh()
    print(ui.render_combat_hud(combat_turn, state.equipped_weapon, enemies, interest, state.final_stats, state.healing_flasks, state.auto_battle_turns))


def _resolve_player_attack(
    state: "GameState",
    weapon: Weapon,
    target: Enemy,
    interest: InterestManager,
    stats: PlayerStats,
    run_stats: RunStats | None = None,
    *,
    allow_turn_surge: bool = True,
) -> dict[str, object]:
    """Full attack resolution with dodge, permission, interrupt, damage."""

    unique_keys = unique_effect_keys(weapon.name)
    tracker = getattr(state, "unique_combat", None)
    if tracker is None:
        tracker = UniqueCombatTracker()
        state.unique_combat = tracker

    # --- Permission Check ---
    if not target.check_permission(weapon.all_tags):
        if consume_immunity_void(tracker, unique_keys):
            print(f'  {weapon.display_name} ignores the immunity. Once.')
        else:
            missing_tag = target.missing_tag_hint()
            print(f'  Sera attacks {target.name} with {weapon.display_name}...')
            if missing_tag:
                print(f'  IMMUNE. Missing tag: [{missing_tag}]')
            else:
                print('  IMMUNE. Weapon lacks required tag.')
            print(f'  Sera: {sera_quip(IMMUNE_QUIPS)}')
            ann_log = interest.take_annoyance(5, f"{target.name} is immune")
            for line in ann_log:
                print(f"  {line.strip()}")
            state.analytics.record_combat_event(
                kind="player_attack",
                floor_or_wave=state.floor,
                turn=interest.turn_number,
                enemy_name=target.name,
                weapon_name=weapon.display_name,
                attempted_damage=0,
                actual_damage=0,
                outcome="immune",
                required_tag=missing_tag,
            )
            return {"immune": True, "required_tag": missing_tag}

    # --- Miss Chance (based on low Patience) ---
    patience_ratio = interest.current_patience / interest.max_patience
    miss_chance = max(0, (1.0 - patience_ratio) * 0.10)
    if random.random() < miss_chance:
        ui.refresh()
        print(ui.box_top())
        print(ui.box_line("░░ MISS! ░░", "center"))
        print(ui.box_divider())
        print(ui.box_line(f"  Sera swings at {target.name}... misses!"))
        print(ui.box_line(f'  Sera: "I don\'t even care anymore."'))
        print(ui.box_line("  [-1 Patience]"))
        print(ui.box_bot())
        interest._drain(1, "Miss")
        state.analytics.record_combat_event(
            kind="player_attack",
            floor_or_wave=state.floor,
            turn=interest.turn_number,
            enemy_name=target.name,
            weapon_name=weapon.display_name,
            attempted_damage=0,
            actual_damage=0,
            outcome="miss",
        )
        return {"immune": False}

    if target.try_dodge():
        ui.refresh()
        print(ui.render_dodge(target.name))
        interest._drain(2, "Dodge")
        note_unique_dodge(tracker, unique_keys)
        state.analytics.record_combat_event(
            kind="player_attack",
            floor_or_wave=state.floor,
            turn=interest.turn_number,
            enemy_name=target.name,
            weapon_name=weapon.display_name,
            attempted_damage=0,
            actual_damage=0,
            outcome="dodged",
        )
        return {"immune": False}

    interrupted = target.interrupt_cast()
    if interrupted:
        ui.refresh()
        print(ui.render_interrupt(target.name, interrupted))
        interest._restore(5)
        print(f"  Sera: {sera_quip(INTERRUPT_QUIPS)}")
        pause()

    if "first_blood" in unique_keys and target.times_hit == 0:
        interest._restore(1)

    damage, steps = weapon.calculate_damage(target)
    raw_damage = damage
    stat_bonus = stats.attack_bonus() + (state.balance.endless_player_damage_bonus_per_wave * max(0, state.endless.wave - 1))
    if stat_bonus > 0:
        pre_stat = damage
        damage = apply_damage_policy(damage + stat_bonus, DEFAULT_DAMAGE_POLICY, state.endless.wave)
        steps.append(f"  + {stat_bonus} (stats: STR/AP) = {pre_stat + stat_bonus}")
    else:
        damage = apply_damage_policy(damage, DEFAULT_DAMAGE_POLICY, state.endless.wave)
    damage = apply_unique_damage_modifiers(damage, steps, tracker, unique_keys)
    steps.append(f"Final: {damage}")
    hp_before = target.current_hp
    actual, dead = target.take_damage(damage)
    armor_absorbed = damage - actual if damage > actual else 0

    if run_stats:
        run_stats.record_damage(actual)

    print(ui.render_damage_report(steps, target.name, actual, armor_absorbed))
    _handle_boss_mutators_on_hit(state, target, weapon, damage)

    if not dead:
        print(f"  Sera: {sera_quip(ATTACK_QUIPS)}")

    for affix in [weapon.prefix, weapon.suffix, weapon.set_bonus]:
        if affix and affix.inflicts_status:
            effect = StatusEffect[affix.inflicts_status]
            target.apply_status(effect, affix.status_duration, affix.status_potency)
            print(f'  Applied {effect.name}!')

    print(f"  {target.name}: {ui.hp_bar(target.current_hp, target.max_hp, 15)}")

    if dead:
        kill_log = interest.register_kill(target.name, damage, hp_before)
        print()
        excess = max(0, damage - hp_before)
        if excess > 0:
            if run_stats:
                run_stats.record_overkill(excess)
            if "stagger_spike" in unique_keys:
                interest._restore(1)
        print(ui.render_kill_report(target.name, kill_log))
        if allow_turn_surge and roll_turn_surge(tracker, unique_keys):
            print('  Sera: "Again. Immediately."')
            interest._restore(1)

    state.analytics.record_combat_event(
        kind="player_attack",
        floor_or_wave=state.floor,
        turn=interest.turn_number,
        enemy_name=target.name,
        weapon_name=weapon.display_name,
        attempted_damage=raw_damage + max(0, stat_bonus),
        actual_damage=actual,
        outcome="kill" if dead else "hit",
    )
    return {"immune": False}




def _handle_boss_mutators_on_hit(state: GameState, target: Enemy, weapon: Weapon, damage: int):
    mutators = getattr(target, "boss_mutators", [])
    if not mutators:
        return

    is_melee = DamageTag.PHYSICAL in weapon.tag_set() or DamageTag.HEAVY in weapon.tag_set()
    is_crit = is_melee and damage >= max(2, weapon.effective_base_damage * 2)

    for mutator in mutators:
        effect = mutator.get("effect")
        if effect == "cleanse_and_fortify" and not getattr(target, "_draconic_triggered", False):
            if target.current_hp <= int(target.max_hp * float(mutator.get("trigger_threshold", 0.5))):
                target.statuses.clear()
                bonus = max(1, target.armor)
                target.armor += bonus
                setattr(target, "_draconic_triggered", True)
                setattr(target, "_draconic_bonus_armor", bonus)
                setattr(target, "_draconic_turns", 2)
                print(f"  {target.name} mutates: Draconic Resilience. Debuffs cleansed. Armor surges.")
        if effect == "acid_splash_damage" and is_crit:
            splash = 2
            state.interest._drain(splash, "Acidic Blood")
            print(f"  {target.name} splashes acid blood for {splash} Patience.")

def _run_auto_battle_burst(state: GameState, enemies: list[Enemy], max_turns: int) -> tuple[int, int]:
    """Run an auto-battle burst with live turn telemetry and active sprite frames."""
    interest = state.interest
    stats = state.final_stats
    turns_run = 0
    total_damage_dealt = 0
    total_kills = 0
    turn_results: list[dict] = []
    immune_streak = 0

    for _ in range(max_turns):
        try:
            alive = [e for e in enemies if e.current_hp > 0]
            if not alive or interest.game_over:
                break

            turns_run += 1
            interest.turn_number += 1
            interest._kills_this_turn = 0
            interest._drain(interest.TICK_DRAIN, "Time passes.")
            if interest.game_over:
                break

            target = alive[0]
            animator = ui.sprites.build_enemy_animator(target.archetype, target.name)
            sprite_frame = animator.next_frame()

            weapon = state.equipped_weapon
            unique_keys = unique_effect_keys(weapon.name)
            if not hasattr(state, "unique_combat"):
                state.unique_combat = UniqueCombatTracker()
            tracker = state.unique_combat
            event_text = ""
            hp_before = target.current_hp
            surge_kill = False
            if not target.check_permission(weapon.all_tags) and not consume_immunity_void(tracker, unique_keys):
                immune_streak += 1
                missing = target.missing_tag_hint()
                state.analytics.record_combat_event(
                    kind="auto_attack",
                    floor_or_wave=state.floor,
                    turn=interest.turn_number,
                    enemy_name=target.name,
                    weapon_name=weapon.display_name,
                    attempted_damage=0,
                    actual_damage=0,
                    outcome="immune",
                    required_tag=missing,
                )
                event_text = f"IMMUNE vs {target.name}" + (f" (need {missing})" if missing else "")
                if immune_streak >= 3:
                    interrupted = target.interrupt_cast()
                    if interrupted:
                        event_text += f" | interrupted {interrupted}"
                actual = 0
                dead = False
                damage = 0
            elif target.try_dodge():
                immune_streak = 0
                note_unique_dodge(tracker, unique_keys)
                interest._drain(2, "Dodge")
                actual = 0
                dead = False
                damage = 0
                event_text = f"{target.name} dodged."
            else:
                immune_streak = 0
                if "first_blood" in unique_keys and target.times_hit == 0:
                    interest._restore(1)
                damage, steps = weapon.calculate_damage(target)
                endless_bonus = state.balance.endless_player_damage_bonus_per_wave * max(0, state.endless.wave - 1)
                damage = apply_damage_policy(
                    damage + stats.attack_bonus() + endless_bonus,
                    DEFAULT_DAMAGE_POLICY,
                    state.endless.wave,
                )
                damage = apply_unique_damage_modifiers(damage, steps, tracker, unique_keys)
                hp_before = target.current_hp
                actual, dead = target.take_damage(damage)
                total_damage_dealt += actual
                state.run_stats.record_damage(actual)
                if dead and roll_turn_surge(tracker, unique_keys):
                    interest._restore(1)
                    consume_turn_surge(tracker)
                    surge_alive = [enemy for enemy in enemies if enemy.current_hp > 0]
                    if surge_alive:
                        surge_target = surge_alive[0]
                        surge_damage, surge_steps = weapon.calculate_damage(surge_target)
                        surge_damage = apply_damage_policy(
                            surge_damage + stats.attack_bonus() + endless_bonus,
                            DEFAULT_DAMAGE_POLICY,
                            state.endless.wave,
                        )
                        surge_damage = apply_unique_damage_modifiers(surge_damage, surge_steps, tracker, unique_keys)
                        surge_hp_before = surge_target.current_hp
                        surge_actual, surge_dead = surge_target.take_damage(surge_damage)
                        total_damage_dealt += surge_actual
                        state.run_stats.record_damage(surge_actual)
                        actual += surge_actual
                        if surge_dead:
                            interest.register_kill(surge_target.name, surge_damage, surge_hp_before)
                            surge_kill = True
                            event_text = f"Turn Surge removed {surge_target.name}."
                        else:
                            event_text = f"Turn Surge hit {surge_target.name}."

            for affix in [weapon.prefix, weapon.suffix, weapon.set_bonus]:
                if affix and affix.inflicts_status:
                    effect = StatusEffect[affix.inflicts_status]
                    target.apply_status(effect, affix.status_duration, affix.status_potency)

            turn_kills = 0
            if dead:
                interest.register_kill(target.name, damage, hp_before)
                turn_kills += 1
                total_kills += 1
                excess = max(0, damage - hp_before)
                if excess > 0 and "stagger_spike" in unique_keys:
                    interest._restore(1)
                if not event_text:
                    event_text = f"{target.name} removed from play."
            if surge_kill:
                turn_kills += 1
                total_kills += 1

            reduction, resistance, resistances = _build_defense_profile(state, stats)
            for enemy in [e for e in enemies if e.current_hp > 0]:
                if enemy.is_frozen():
                    continue
                ability = enemy.choose_action()
                if ability is None:
                    continue

                base_cost = ANNOYANCE_COST[ability.annoyance]
                mult = enemy.get_annoyance_multiplier()
                pre_mitigation = max(1, int(base_cost * mult))
                attack_type = defense_key_for_attack(ability.attack_type)
                elem_res = resistances.get(attack_type, 0)
                mitigated = max(1, pre_mitigation - reduction)
                resist_pct = min(0.75, (resistance + elem_res) / 100)
                cost = max(1, int(round(mitigated * (1 - resist_pct))))
                interest.take_annoyance(cost, ability.name)
                if interest.game_over:
                    event_text = "Patience collapsed."
                    break

            for enemy in enemies:
                if enemy.current_hp <= 0:
                    continue
                hp_before_dot = enemy.current_hp
                dot_total, _ = enemy.tick_dot_damage()
                if enemy.current_hp <= 0:
                    interest.register_kill(enemy.name, dot_total, hp_before_dot)
                _status_log, kill_events = enemy.tick_statuses()
                for kill_event in kill_events:
                    interest.register_kill(kill_event.enemy_name, kill_event.damage_dealt, kill_event.enemy_hp_was)
                enemy.tick_cooldowns()
                enemy.tick_regen()

            turn_results.append({
                "turn": interest.turn_number,
                "target": target.name,
                "damage": actual,
                "target_hp": f"{target.current_hp}/{target.max_hp}",
                "kills": turn_kills,
                "patience": interest.current_patience,
                "event": event_text,
            })
            state.analytics.capture_turn(
                mode=state.mode,
                floor_or_wave=state.floor,
                turn=interest.turn_number,
                patience=interest.current_patience,
                total_kills=interest.total_kills,
                total_damage=state.run_stats.total_damage,
                source="auto_battle",
                immune_streak=immune_streak,
            )

            ui.refresh()
            print(ui.render_auto_battle_screen(
                turn_results,
                total_damage_dealt,
                total_kills,
                interest.current_patience,
                interest.max_patience,
                sprite_frame=sprite_frame,
            ))
            if state.auto_run.turn_delay_s > 0:
                time.sleep(state.auto_run.turn_delay_s)

            if interest.game_over:
                break
        except Exception as err:
            _report_runtime_error("auto-battle turn", err)
            continue

    return turns_run, immune_streak


def _resolve_enemy_action(
    enemy: Enemy,
    state: GameState,
    defense_profile: tuple[int, int, dict[str, int]] | None = None,
    wait_for_input: bool = True,
) -> bool:
    """Resolve one enemy's turn with defensive bonuses from equipment/stats."""
    interest = state.interest
    ability = enemy.choose_action()

    if ability is None:
        if enemy.is_casting and enemy.pending_ability:
            remaining = enemy.cast_turns_remaining
            ui.refresh()
            print(ui.box_top())
            print(ui.box_line(f"{enemy.name} is charging...", "center"))
            print(ui.box_line(
                f"{enemy.pending_ability.name} "
                f"({remaining} turn{'s' if remaining != 1 else ''} left)",
                "center"))
            print(ui.box_line('Sera: "Hurry up or I\'m leaving."', "center"))
            print(ui.box_bot())
            if wait_for_input:
                pause()
            return True
        return False

    base_cost = ANNOYANCE_COST[ability.annoyance]
    mult = enemy.get_annoyance_multiplier()
    pre_mitigation = max(1, int(base_cost * mult))

    reduction, resistance, resistances = defense_profile or _build_defense_profile(state)
    attack_type = defense_key_for_attack(ability.attack_type)
    elem_res = resistances.get(attack_type, 0)

    mitigated = max(1, pre_mitigation - reduction)
    resist_pct = min(0.75, (resistance + elem_res) / 100)
    cost = max(1, int(round(mitigated * (1 - resist_pct))))

    flavor = ability.flavor or ANNOYANCE_FLAVOR[ability.annoyance]

    ui.refresh()
    print(ui.render_enemy_action(enemy, f"{ability.name} [{attack_type}]", flavor, cost))
    if mult < 1.0:
        print(f"  (WEAKENED: {base_cost} -> {pre_mitigation} patience drain)")
    if reduction > 0 or resistance > 0 or elem_res > 0:
        print(f"  Defensive bonuses: -{reduction} flat, -{resistance}% general, -{elem_res}% {attack_type.title()}.")
    interest.take_annoyance(cost, f"{ability.name}")

    # HEAL_SELF abilities actually heal the enemy
    if ability.annoyance == AnnoyanceType.HEAL_SELF:
        heal_amount = min(5, enemy.max_hp - enemy.current_hp)
        if heal_amount > 0:
            enemy.current_hp += heal_amount
            print(ui.box_top())
            print(ui.box_line(f"{enemy.name} heals {heal_amount} HP!", "center"))
            print(ui.box_line(f"HP: {ui.hp_bar(enemy.current_hp, enemy.max_hp, 15)}", "center"))
            print(ui.box_line('Sera: "Stop healing. It\'s dragging on."', "center"))
            print(ui.box_bot())

    print(f"  Patience: {ui.patience_bar(interest)}")
    if wait_for_input:
        pause()
    return True




def _use_consumable(state: GameState):
    interest = state.interest
    flask_index = next((idx for idx, item in enumerate(state.consumables) if item.key == "healing_flask"), None)
    if flask_index is None:
        print('  No healing flasks left. "Try not to disappoint me instead."')
        return
    if interest.current_patience >= interest.max_patience:
        print('  Patience already full. "I am already perfectly entertained."')
        return

    flask = state.consumables.pop(flask_index)
    heal = flask.potency + state.final_stats.healing_power()
    for item in state.equipment_loadout.equipped.values():
        if item and "Second Wind" in (item.ability or ""):
            heal += 2

    before = interest.current_patience
    interest._restore(heal)
    gained = interest.current_patience - before
    print(f"  Used {flask.name}: +{gained} Patience ({interest.current_patience}/{interest.max_patience})")
    print(f"  Sera: {flask.flavor}")


# ─────────────────────────────────────────────────────────
# Loot phase
# ─────────────────────────────────────────────────────────

def loot_phase(state: GameState, *, boss_cleared: bool = False):
    """Offer loot after clearing a room."""
    weapon_drop = state.weapon_pool_manager.generate_drop(state.floor)
    material_drop = generate_loot_material()
    shard_drop = generate_loot_shards(state.floor)
    equipment_chance = 0.55 + (0.25 if boss_cleared else 0.0)
    equipment_drop = roll_item(random.choice(state.all_equipment)) if state.all_equipment and random.random() < equipment_chance else None
    bonus_boss_drop = roll_item(random.choice(state.all_equipment)) if state.all_equipment and boss_cleared and random.random() < 0.4 else None
    gold_drop = int(round((random.randint(8, 18) + state.floor * 2) * 1.25))
    if boss_cleared:
        gold_drop += int(round(random.randint(15, 35) * 1.25))

    ui.refresh()
    screen, choices = ui.render_loot_screen(
        weapon_drop, material_drop, state.interest, shard_drop)
    print(screen)

    if gold_drop > 0:
        state.gold += gold_drop
        state.run_stats.gold_collected += gold_drop
        print(f"  Collected {gold_drop} gold.")
        print(f"  Total gold: {state.gold}")
        print('  Sera: "Coin talks. Keep collecting."')
        print()

    # Auto-collect shards
    if shard_drop > 0:
        state.upgrade_shards += shard_drop
        print(f'  Collected {shard_drop} Upgrade Shard{"s" if shard_drop != 1 else ""}!')
        print(f'  Total shards: {state.upgrade_shards}')
        print(f'  Sera: "Shiny. Useful."')
        print()

    equipment_drops = [item for item in [equipment_drop, bonus_boss_drop] if item]
    for drop_idx, picked_item in enumerate(equipment_drops, start=1):
        ui.refresh()
        print(screen)
        label = "[E]" if drop_idx == 1 else f"[E{drop_idx}]"
        print(f"  {label} Found equipment: {picked_item.name} Lv {picked_item.level}/{picked_item.max_level} ({picked_item.slot}) {picked_item.ascii_art}")
        print(f"      Bonuses: {picked_item.stat_bonuses} | DR {picked_item.damage_reduction} | RES {picked_item.damage_resistance}%")
        if picked_item.resistances:
            print(f"      Elemental: {picked_item.resistances}")
        if picked_item.set_name:
            print(f"      Set: {picked_item.set_name}")
        print(f"      Ability: {picked_item.ability}")
        c = get_choice("  Take equipment? [y/n] > ", ["y", "n"])
        if c == "y":
            state.equipment_stash.append(picked_item)
            print('  Sera: "Finally, something wearable."')
        else:
            print('  Sera: "Then leave it to rust."')

    if not choices:
        pause()
        return

    for kind, idx in choices:
        if kind == "weapon":
            ui.refresh()
            print(screen)
            print(f"  [{idx}] Take {weapon_drop.display_name}?  [y/n]")
            c = get_choice("  > ", ["y", "n"])
            if c == "y":
                state.weapons.append(weapon_drop)
                state.run_stats.weapons_found += 1
                print(f'  Sera: "This might be useful."')
            else:
                print(f'  Sera: "Trash."')

        elif kind == "material":
            ui.refresh()
            print(screen)
            print(f"  [{idx}] Take {material_drop.name}?  [y/n]")
            c = get_choice("  > ", ["y", "n"])
            if c == "y":
                state.materials.append(material_drop)
                print(f'  Sera: "I\'ll hold onto this."')
            else:
                print(f'  Sera: "I have standards."')

    pause()



def run_auto_floor_framework(state: GameState):
    """Framework pass for automatic upgrades, floor transitions, and summaries."""
    logs: list[str] = []
    if state.auto_run.auto_upgrade and state.upgrade_shards > 0 and state.weapons:
        weapon = state.equipped_weapon
        upgrade_log, shards_used = upgrade_weapon(weapon, state.upgrade_shards)
        state.upgrade_shards -= shards_used
        if shards_used > 0:
            logs.append(f"Auto-upgraded {weapon.display_name} (-{shards_used} shards).")
        if upgrade_log:
            logs.append(upgrade_log[-1].strip())

    if state.auto_run.auto_upgrade and state.next_revision_set and not state.revision_set_claimed:
        for item in state.next_revision_set:
            state.equipment_stash.append(copy.deepcopy(item))
        state.revision_set_claimed = True
        logs.append(f"Auto-claimed revision kit ({len(state.next_revision_set)} items).")

    if state.auto_run.auto_summary:
        summary = state.run_stats.to_dict(state)
        logs.append(
            f"Summary: Floors {summary['floors_cleared']} | Kills {summary['total_kills']} | Damage {summary['total_damage']} | Patience {summary['patience']}/{summary['max_patience']}"
        )

    ui.refresh()
    print(ui.box_top())
    print(ui.box_line("░▒▓█ AUTO FLOOR DIRECTOR █▓▒░", "center"))
    print(ui.box_divider())
    for line in logs or ["Auto-director had nothing to process."]:
        print(ui.box_line(f"  {line}"))
    print(ui.box_line('  Sera: "Efficiency is less embarrassing."'))
    print(ui.box_bot())
    pause()


# ─────────────────────────────────────────────────────────
# Between-floor menu
# ─────────────────────────────────────────────────────────

def auto_director_settings_screen(state: GameState):
    while True:
        ui.refresh()
        print(ui.box_top())
        print(ui.box_line("AUTO DIRECTOR SETTINGS", "center"))
        print(ui.box_divider())
        print(ui.box_line(f"  [1] Enabled: {'ON' if state.auto_run.enabled else 'OFF'}"))
        print(ui.box_line(f"  [2] Auto-upgrade gear: {'ON' if state.auto_run.auto_upgrade else 'OFF'}"))
        print(ui.box_line(f"  [3] Auto-advance floor: {'ON' if state.auto_run.auto_floor_advance else 'OFF'}"))
        print(ui.box_line(f"  [4] Summary after action: {'ON' if state.auto_run.auto_summary else 'OFF'}"))
        print(ui.box_line(f"  [5] Turn delay: {state.auto_run.turn_delay_s:.2f}s"))
        print(ui.box_line("  [0] Back"))
        print(ui.box_bot())

        choice = get_choice("> ", ["1", "2", "3", "4", "5", "0"])
        if choice in ("quit", "0"):
            return
        if choice == "1":
            state.auto_run.enabled = not state.auto_run.enabled
        elif choice == "2":
            state.auto_run.auto_upgrade = not state.auto_run.auto_upgrade
        elif choice == "3":
            state.auto_run.auto_floor_advance = not state.auto_run.auto_floor_advance
        elif choice == "4":
            state.auto_run.auto_summary = not state.auto_run.auto_summary
        elif choice == "5":
            ms = read_int_setting(
                f"  Delay milliseconds [0-2000, current {int(state.auto_run.turn_delay_s * 1000)}] > ",
                int(state.auto_run.turn_delay_s * 1000),
                0,
                2000,
            )
            if ms is not None:
                state.auto_run.turn_delay_s = ms / 1000


def between_floors(state: GameState) -> bool:
    """
    Between-floor menu: equip, craft, upgrade, view inventory, or continue.
    Returns False if player quits.
    """
    while True:
        ui.refresh()
        print(ui.render_between_floors(
            state.floor,
            state.interest,
            state.upgrade_shards,
            state.consumable_count("healing_flask"),
            state.next_revision_set,
            state.revision_set_claimed,
            state.auto_run.enabled,
            state.gold,
            state.current_npc.name if state.current_npc else "",
        ))

        valid = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "r"]
        if state.current_npc:
            valid.extend(["13", "14"])
        else:
            valid.append("13")
        choice = get_choice("> ", valid)
        quit_choice = "14" if state.current_npc else "13"
        if choice in ("quit", quit_choice):
            return False

        if choice == "1":
            return True

        if choice == "2":
            equip_screen(state)

        if choice == "3":
            craft_screen(state)

        if choice == "4":
            upgrade_screen(state)

        if choice == "5":
            ui.refresh()
            print(ui.render_inventory(
                state.weapons, state.materials, state.consumables, state.equipped_idx,
                state.upgrade_shards, state.equipment_stash, state.final_stats))
            pause()

        if choice == "6":
            equipment_screen(state)

        if choice == "7":
            claim_revision_set(state)

        if choice == "8":
            ui.refresh()
            print(ui.render_run_stats(state.run_stats.to_dict(state)))
            pause()

        if choice == "9":
            save_to_file(SAVE_PATH, state)
            print("  Run saved.")
            pause()

        if choice == "10":
            json_path, csv_path = export_analytics(state.analytics)
            print(f"  Analytics exported: {json_path}")
            print(f"  Analytics exported: {csv_path}")
            pause()

        if choice == "r":
            _show_analytics_review_screen()

        if choice == "11":
            auto_director_settings_screen(state)

        if choice == "12":
            run_auto_floor_framework(state)
            if state.auto_run.auto_floor_advance:
                return True

        if choice == "13" and state.current_npc:
            npc_screen(state)

def npc_screen(state: GameState):
    npc = state.current_npc
    if not npc:
        print('  No one is here.')
        pause()
        return

    while True:
        ui.refresh()
        print(ui.box_top())
        print(ui.box_line(f"{npc.name} [{npc.role.upper()}]", "center"))
        print(ui.box_divider())
        print(ui.box_line(f'  "{npc.intro}"'))
        print(ui.box_line(f"  Gold: {state.gold}"))
        for idx, offer in enumerate(npc.offers, start=1):
            print(ui.box_line(f"  [{idx}] {offer.label} ({offer.cost_gold}g)"))
            print(ui.box_line(f"      {offer.description}"))
        print(ui.box_line("  [0] Leave"))
        print(ui.box_bot())

        valid = [str(i) for i in range(len(npc.offers) + 1)]
        choice = get_choice("> ", valid)
        if choice in ("0", "quit"):
            return

        offer = npc.offers[int(choice) - 1]
        if state.gold < offer.cost_gold:
            print('  Sera: "Come back with coin."')
            pause()
            continue

        state.gold -= offer.cost_gold
        state.run_stats.gold_spent += offer.cost_gold

        if offer.key == "buy_shards":
            state.upgrade_shards += 3
            print('  Bought 3 Upgrade Shards.')
        elif offer.key == "buy_flask":
            state.add_consumable("healing_flask", 1)
            print('  Bought 1 Healing Flask.')
        elif offer.key == "buy_random_equipment":
            if state.all_equipment:
                bought = roll_item(random.choice(state.all_equipment))
                state.equipment_stash.append(bought)
                print(f"  Bought equipment: {bought.name}.")
            else:
                print('  Nothing to buy right now.')
        elif offer.key == "enchant_weapon":
            if state.weapons:
                weapon = state.equipped_weapon
                weapon.upgrade_level = min(weapon.max_upgrade_level, weapon.upgrade_level + 1)
                print(f"  {weapon.display_name} gains +1 upgrade level.")
            else:
                print('  No weapon to enchant.')
        elif offer.key == "infuse_armor":
            if state.equipment_stash:
                target = random.choice(state.equipment_stash)
                stat = random.choice(["STR", "DEX", "CON", "WIS", "AC", "AP"])
                target.stat_bonuses[stat] = target.stat_bonuses.get(stat, 0) + 1
                print(f"  {target.name} gains +1 {stat}.")
            else:
                print('  No armor in stash.')

        print('  Sera: "...Acceptable."')
        pause()


def equip_screen(state: GameState):
    if len(state.weapons) < 2:
        ui.refresh()
        print(ui.box_top())
        print(ui.box_line("Only one weapon.", "center"))
        print(ui.box_line('"It\'s not like I have options."', "center"))
        print(ui.box_bot())
        pause()
        return

    ui.refresh()
    print(ui.render_equip_screen(state.weapons, state.equipped_idx))
    valid = [str(i+1) for i in range(len(state.weapons))] + ["0"]
    choice = get_choice("> ", valid)
    if choice in ("0", "quit"):
        return
    idx = int(choice) - 1
    state.equipped_idx = idx
    w = state.weapons[idx]
    print(f'  Equipped: {w.display_name}')
    print(f'  Sera: "This will do."')
    pause()


def equipment_screen(state: GameState):
    while True:
        ui.refresh()
        print(ui.render_equipment_menu(state.equipment_loadout, state.equipment_stash, state.final_stats))
        if not state.equipment_stash:
            pause()
            return

        valid = [str(i+1) for i in range(len(state.equipment_stash))] + ["0", "u"]
        choice = get_choice("  Equip item #, [u] upgrade equipped, or 0 to leave > ", valid)
        if choice in ("0", "quit"):
            return

        if choice == "u":
            equipped = [item for item in state.equipment_loadout.equipped.values() if item]
            if not equipped:
                print("  Nothing equipped to upgrade.")
                pause()
                continue
            target = equipped[0]
            log, spent = upgrade_equipment(target, state.upgrade_shards)
            state.upgrade_shards -= spent
            for line in log:
                print(line)
            print(f"  Shards remaining: {state.upgrade_shards}")
            pause()
            continue

        idx = int(choice) - 1
        item = state.equipment_stash.pop(idx)
        old = state.equipment_loadout.equip(item)
        if old:
            state.equipment_stash.append(old)
            print(f"  Replaced {old.name} with {item.name} in [{item.slot}].")
        else:
            print(f"  Equipped {item.name} in [{item.slot}].")
        print('  Sera: "That had better look good in motion."')
        pause()




def _material_upgrade_cost(material: CraftingMaterial) -> tuple[int, int]:
    elemental_tags = {DamageTag.FIRE, DamageTag.AIR, DamageTag.WATER, DamageTag.ICE, DamageTag.EARTH, DamageTag.ARCANE}
    if material.grants_tag in elemental_tags:
        return 1, 18
    return 0, 8


def _weapon_upgrade_gold_cost(weapon: Weapon) -> int:
    if weapon.upgrade_level <= 0:
        return 0
    return weapon.upgrade_level * 12


def craft_screen(state: GameState):
    if not state.materials:
        ui.refresh()
        print(ui.box_top())
        print(ui.box_line("No materials.", "center"))
        print(ui.box_line('"Find me something to work with."', "center"))
        print(ui.box_bot())
        pause()
        return

    ui.refresh()
    print(ui.render_craft_screen(state.weapons, state.materials, state.equipped_idx))

    print("  Apply material to which weapon?")
    valid_w = [str(i+1) for i in range(len(state.weapons))] + ["0"]
    wc = get_choice("  Weapon > ", valid_w)
    if wc in ("0", "quit"):
        return
    w_idx = int(wc) - 1

    print("  Which material?")
    valid_m = [str(i+1) for i in range(len(state.materials))] + ["0"]
    mc = get_choice("  Material > ", valid_m)
    if mc in ("0", "quit"):
        return
    m_idx = int(mc) - 1

    weapon = state.weapons[w_idx]
    material = state.materials[m_idx]
    shard_cost, gold_cost = _material_upgrade_cost(material)
    if state.upgrade_shards < shard_cost or state.gold < gold_cost:
        print(f"  Need {shard_cost} shards and {gold_cost} gold for this infusion.")
        print('  Sera: "I count costs. You pay them."')
        pause()
        return

    craft_log = apply_material(weapon, material)
    state.materials.pop(m_idx)
    state.upgrade_shards -= shard_cost
    state.gold -= gold_cost
    state.run_stats.gold_spent += gold_cost
    state.run_stats.materials_used += 1

    ui.refresh()
    print(ui.box_top())
    print(ui.box_line("░▒▓█ CRAFTING █▓▒░", "center"))
    print(ui.box_divider())
    for line in craft_log:
        print(ui.box_line(line.strip()))
    print(ui.box_line(f"  Cost paid: {shard_cost} shards, {gold_cost} gold"))
    print(ui.box_line(f"  Remaining: {state.upgrade_shards} shards, {state.gold} gold"))
    print(ui.box_divider_pixel())
    print(ui.box_bot())
    pause()


def upgrade_screen(state: GameState):
    if state.upgrade_shards <= 0:
        print('  No upgrade shards. "Kill things and find some."')
        pause()
        return

    ui.refresh()
    print(ui.render_upgrade_screen(state.weapons, state.equipped_idx, state.upgrade_shards))

    print("  Upgrade which weapon?")
    valid = [str(i+1) for i in range(len(state.weapons))] + ["0"]
    choice = get_choice("  > ", valid)
    if choice in ("0", "quit"):
        return

    w_idx = int(choice) - 1
    weapon = state.weapons[w_idx]

    gold_cost = _weapon_upgrade_gold_cost(weapon)
    if state.gold < gold_cost:
        ui.refresh()
        print(ui.box_top())
        print(ui.box_line("░▒▓█ UPGRADE FAILED █▓▒░", "center"))
        print(ui.box_divider())
        print(ui.box_line(f"  Need {gold_cost} gold for this rank, have {state.gold}."))
        print(ui.box_line('  Sera: "I only listen when you bring coin."'))
        print(ui.box_bot())
        pause()
        return

    upgrade_log, shards_used = upgrade_weapon(weapon, state.upgrade_shards)
    state.upgrade_shards -= shards_used
    if shards_used > 0 and gold_cost > 0:
        state.gold -= gold_cost
        state.run_stats.gold_spent += gold_cost
        upgrade_log.append(f"  Gold used: {gold_cost}")

    ui.refresh()
    print(ui.box_top())
    if shards_used > 0:
        print(ui.box_line("░▒▓█ UPGRADE COMPLETE █▓▒░", "center"))
    else:
        print(ui.box_line("░▒▓█ UPGRADE FAILED █▓▒░", "center"))
    print(ui.box_divider())
    for line in upgrade_log:
        print(ui.box_line(line.strip()))
    print(ui.box_line(f"  Shards remaining: {state.upgrade_shards}"))
    print(ui.box_line(f"  Gold remaining: {state.gold}"))
    print(ui.box_divider_pixel())
    print(ui.box_bot())
    pause()


def claim_revision_set(state: GameState):
    if state.revision_set_claimed:
        print('  Revision set already claimed this floor.')
        pause()
        return
    if not state.next_revision_set:
        print('  No revision set prepared yet.')
        pause()
        return

    for item in state.next_revision_set:
        state.equipment_stash.append(copy.deepcopy(item))

    state.revision_set_claimed = True
    print(f"  Claimed next-revision set: {len(state.next_revision_set)} items added to stash.")
    print('  Sera: "Good. Now we\'re actually planning ahead."')
    pause()



# ─────────────────────────────────────────────────────────
# Simulation mode — summary UI with drill-down
# ─────────────────────────────────────────────────────────

def configure_simulation(state: GameState) -> SimulationConfig | None:
    """Configure simulator loadout. Returns None when cancelled."""
    base_weapons = sorted(
        [copy.deepcopy(w) for w in state.weapon_pool_manager.base_pool],
        key=lambda weapon: weapon.name,
    )
    affixes = load_affixes()
    state.weapon_pool_manager.affix_pool = affixes
    prefixes = sorted(
        [copy.deepcopy(affix) for affix in affixes if affix.affix_type == "prefix"],
        key=lambda affix: affix.name,
    )
    suffixes = sorted(
        [copy.deepcopy(affix) for affix in affixes if affix.affix_type == "suffix"],
        key=lambda affix: affix.name,
    )

    random_mode = True
    base_weapon = copy.deepcopy(base_weapons[0]) if base_weapons else state.weapon_pool_manager.generate_starting_weapon()
    prefix: Affix | None = None
    suffix: Affix | None = None

    while True:
        ui.refresh()
        print(ui.render_simulation_setup(base_weapon, prefix, suffix, random_mode))
        choice = get_choice("  > ", ["1", "2", "3", "4", "5", "0"])
        if choice in ("quit", "0"):
            return None
        if choice == "1":
            random_mode = not random_mode
            continue
        if choice == "2":
            print("  Select base weapon:")
            for idx, weapon in enumerate(base_weapons, 1):
                print(f"    [{idx}] {weapon.name} ({weapon.base_damage} dmg)")
            pick = get_choice("  > ", [str(i) for i in range(1, len(base_weapons) + 1)])
            if pick != "quit":
                base_weapon = copy.deepcopy(base_weapons[int(pick) - 1])
            continue
        if choice == "3":
            print("  Select prefix (0 clears):")
            for idx, affix in enumerate(prefixes, 1):
                print(f"    [{idx}] {affix.name}")
            valid = [str(i) for i in range(1, len(prefixes) + 1)] + ["0"]
            pick = get_choice("  > ", valid)
            if pick == "0":
                prefix = None
            elif pick != "quit":
                prefix = copy.deepcopy(prefixes[int(pick) - 1])
            continue
        if choice == "4":
            print("  Select suffix (0 clears):")
            for idx, affix in enumerate(suffixes, 1):
                print(f"    [{idx}] {affix.name}")
            valid = [str(i) for i in range(1, len(suffixes) + 1)] + ["0"]
            pick = get_choice("  > ", valid)
            if pick == "0":
                suffix = None
            elif pick != "quit":
                suffix = copy.deepcopy(suffixes[int(pick) - 1])
            continue
        if choice == "5":
            return SimulationConfig(
                random_mode=random_mode,
                base_weapon=copy.deepcopy(base_weapon),
                prefix=copy.deepcopy(prefix) if prefix else None,
                suffix=copy.deepcopy(suffix) if suffix else None,
            )


def execute_simulation(config: SimulationConfig) -> SimulationRunResult:
    """Execute simulation waves and capture structured results."""
    from sera.combat import resolve_combat

    sim_state = GameState(seed=SIMULATION_SEED)
    mode_label = "Randomized" if config.random_mode else "Deterministic"
    wave_results: list[SimulationWaveResult] = []
    death_wave: int | None = None
    total_kills = 0
    total_turns = 0
    total_damage = 0

    for wave in range(1, SIMULATION_WAVES + 1):
        if config.random_mode:
            sim_weapon = copy.deepcopy(sim_state.weapon_pool_manager.generate_drop(wave + 1))
        else:
            sim_weapon = copy.deepcopy(config.base_weapon)
            sim_weapon.prefix = copy.deepcopy(config.prefix) if config.prefix else None
            sim_weapon.suffix = copy.deepcopy(config.suffix) if config.suffix else None

        encounter = generate_endless_encounter(wave, sim_state.all_enemies, rng=sim_state.rng)
        start_hp = sum(enemy.current_hp for enemy in encounter)
        interest = InterestManager(current_patience=80, max_patience=80)
        result = resolve_combat(sim_weapon, encounter, interest, max_turns=8)

        end_hp = sum(max(0, enemy.current_hp) for enemy in result.final_enemies)
        damage = max(0, start_hp - end_hp)
        total_kills += result.enemies_killed
        total_turns += result.turns_taken
        total_damage += damage

        wave_results.append(
            SimulationWaveResult(
                wave=wave,
                turns=result.turns_taken,
                kills=result.enemies_killed,
                patience=result.patience_remaining,
                damage=damage,
                game_over=result.game_over,
                weapon_name=sim_weapon.display_name,
            )
        )

        if result.game_over:
            death_wave = wave
            break

    patience_remaining = wave_results[-1].patience if wave_results else 80
    return SimulationRunResult(
        mode_label=mode_label,
        waves=wave_results,
        total_turns=total_turns,
        total_kills=total_kills,
        total_damage=total_damage,
        patience_remaining=patience_remaining,
        death_wave=death_wave,
    )


def run_simulation() -> dict:
    """Run configurable simulation mode and allow reviewing/exporting wave data."""
    state = GameState(seed=SIMULATION_SEED)
    config = configure_simulation(state)
    if config is None:
        return {
            "floors_cleared": 0,
            "wave_reached": 0,
            "total_kills": 0,
            "total_turns": 0,
            "total_damage": 0,
            "best_overkill": 0,
            "weapons_found": 0,
            "materials_used": 0,
            "patience": 0,
            "max_patience": 80,
            "weapon_name": "Simulation Cancelled",
            "won": False,
            "mode": "simulation",
            "seed": state.rng_seed,
        }

    run_result = execute_simulation(config)
    SIMULATION_HISTORY.append(run_result)
    for wave in run_result.waves:
        state.analytics.capture_turn(
            mode="simulation",
            floor_or_wave=wave.wave,
            turn=wave.turns,
            patience=wave.patience,
            total_kills=wave.kills,
            total_damage=wave.damage,
            source=wave.weapon_name,
        )

    selected: int | None = len(SIMULATION_HISTORY) - 1
    while True:
        ui.refresh()
        print(ui.render_simulation_results(SIMULATION_HISTORY, selected))
        prompt = "  Select run #, [e]xport, or [0] back > "
        valid = [str(i) for i in range(1, len(SIMULATION_HISTORY) + 1)] + ["0", "e"]
        choice = get_choice(prompt, valid)
        if choice in ("quit", "0"):
            break
        if choice == "e":
            json_path, csv_path = export_analytics(state.analytics)
            print(f"  Exported analytics: {json_path}")
            print(f"  Exported analytics: {csv_path}")
            pause()
            continue
        selected = int(choice) - 1

    reached = len(run_result.waves)
    return {
        "floors_cleared": reached,
        "wave_reached": reached,
        "total_kills": run_result.total_kills,
        "total_turns": run_result.total_turns,
        "total_damage": run_result.total_damage,
        "best_overkill": 0,
        "weapons_found": 0,
        "materials_used": 0,
        "patience": run_result.patience_remaining,
        "max_patience": 80,
        "weapon_name": run_result.waves[-1].weapon_name if run_result.waves else "Simulation Loadout",
        "won": run_result.death_wave is None,
        "mode": "simulation",
        "seed": state.rng_seed,
    }


TRAINING_EXPORT_DIR = Path("training_exports")


def _training_reward_total(result: CombatRunSummary | TrainingBatchSummary) -> int:
    if isinstance(result, TrainingBatchSummary):
        return sum(run.reward_gold for run in result.runs)
    return result.reward_gold


def _record_training_result(result: CombatRunSummary | TrainingBatchSummary) -> None:
    if isinstance(result, TrainingBatchSummary):
        runs = result.runs
        total_kills = sum(run.total_kills for run in runs)
        total_turns = sum(run.total_turns for run in runs)
        total_damage = sum(run.total_damage for run in runs)
        reward_gold = _training_reward_total(result)
        wave_reached = max((len(run.waves) for run in runs), default=0)
        won = result.win_rate >= 0.5
        weapon_name = f"{result.spec.label} Batch"
        patience = int(sum(run.patience_remaining for run in runs) / len(runs)) if runs else 0
    else:
        total_kills = result.total_kills
        total_turns = result.total_turns
        total_damage = result.total_damage
        reward_gold = result.reward_gold
        wave_reached = len(result.waves)
        won = result.won
        weapon_name = result.spec.label
        patience = result.patience_remaining

    summary = {
        "floors_cleared": 0,
        "wave_reached": wave_reached,
        "total_kills": total_kills,
        "total_turns": total_turns,
        "total_damage": total_damage,
        "best_overkill": 0,
        "weapons_found": 0,
        "materials_used": 0,
        "gold_collected": reward_gold,
        "gold_spent": 0,
        "gold": reward_gold,
        "patience": patience,
        "max_patience": 80,
        "weapon_name": weapon_name,
    }
    stamped = stamp_run_summary(summary, won=won, mode="training", seed=result.spec.seed)
    merge_run_stats(load_game_stats(), stamped)


def _bank_training_reward(result: CombatRunSummary | TrainingBatchSummary) -> int:
    reward = _training_reward_total(result)
    if reward <= 0:
        return 0
    meta = load_meta_progression()
    meta.banked_gold += reward
    save_meta_progression(meta)
    return reward


def _export_training_result(result: CombatRunSummary | TrainingBatchSummary) -> Path:
    TRAINING_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time())
    label = result.spec.key.replace(" ", "_")
    target = TRAINING_EXPORT_DIR / f"{label}_{stamp}.json"
    target.write_text(json.dumps(result.to_dict(), indent=2) + "\n")
    return target


def _read_training_int(prompt: str, default: int, minimum: int, maximum: int) -> int:
    value = read_int_setting(prompt, default, minimum, maximum)
    return default if value is None else value


def _configure_custom_training(seed: int | None = None) -> TrainingScenarioSpec | None:
    ui.refresh()
    print(ui.box_top())
    print(ui.box_line("CUSTOM TRAINING", "center"))
    print(ui.box_divider())
    print(ui.box_line("  Enemy focus: [1] mixed  [2] trash  [3] elite  [4] boss  [5] tag drill"))
    print(ui.box_line("  Build rule:  [1] random [2] fixed  [3] tag   [4] legendary"))
    print(ui.box_divider())
    focus_choice = get_choice("  Focus > ", ["1", "2", "3", "4", "5", "0"])
    if focus_choice in {"0", "quit"}:
        return None
    build_choice = get_choice("  Build > ", ["1", "2", "3", "4", "0"])
    if build_choice in {"0", "quit"}:
        return None

    focus_map = {
        "1": "mixed",
        "2": "trash",
        "3": "elite",
        "4": "boss",
        "5": "tag_drill",
    }
    build_map = {
        "1": "random_drop",
        "2": "fixed_starter",
        "3": "tag_drill",
        "4": "legendary_trial",
    }
    level_start = _read_training_int("  Starting level [1-20, default 1] > ", 1, 1, 20)
    wave_count = _read_training_int("  Waves [1-12, default 4] > ", 4, 1, 12)
    max_turns = _read_training_int("  Max turns/wave [4-30, default 12] > ", 12, 4, 30)
    difficulty_step = _read_training_int("  Difficulty % [75-175, default 100] > ", 100, 75, 175)
    run_seed = _read_training_int("  Seed [default current] > ", seed or SIMULATION_SEED, 1, 99_999_999)

    return TrainingScenarioSpec(
        key=f"custom_{run_seed}",
        label="Custom Doctrine",
        description="Player-built training scenario.",
        level_start=level_start,
        wave_count=wave_count,
        enemy_focus=focus_map[focus_choice],
        build_rule=build_map[build_choice],
        max_turns=max_turns,
        seed=run_seed,
        difficulty=difficulty_step / 100,
        reward_gold=max(8, int(wave_count * level_start * difficulty_step / 100)),
    )


def _run_training_spec(spec: TrainingScenarioSpec, *, batch: bool = False) -> CombatRunSummary | TrainingBatchSummary:
    all_weapons = load_weapons()
    all_affixes = load_affixes()
    all_enemies = load_enemies()
    if batch:
        return execute_training_batch(spec, all_weapons, all_affixes, all_enemies, runs=5)
    return execute_training_scenario(spec, all_weapons, all_affixes, all_enemies)


def _show_training_result(result: CombatRunSummary | TrainingBatchSummary) -> None:
    ui.refresh()
    if isinstance(result, TrainingBatchSummary):
        print(ui.render_training_batch_result(result))
    else:
        print(ui.render_training_run_result(result))
    pause()


def run_training_grounds(seed: int | None = None) -> str:
    presets = default_training_presets()
    message = ""

    while True:
        ui.refresh()
        print(ui.render_training_menu(presets, TRAINING_HISTORY))
        if message:
            print(f"  {message}")
            message = ""
        valid = [str(i) for i in range(1, len(presets) + 1)] + ["b", "c", "r", "e", "0"]
        choice = get_choice("> ", valid)
        if choice in {"0", "quit"}:
            return "menu"
        if choice == "r":
            if TRAINING_HISTORY:
                _show_training_result(TRAINING_HISTORY[-1])
            else:
                message = "No training results yet."
            continue
        if choice == "e":
            if TRAINING_HISTORY:
                path = _export_training_result(TRAINING_HISTORY[-1])
                message = f"Exported latest training result to {path}."
            else:
                message = "No training result to export."
            continue
        if choice == "c":
            custom = _configure_custom_training(seed)
            if custom is None:
                continue
            result = _run_training_spec(custom)
        elif choice == "b":
            batch_pick = get_choice("  Batch preset # > ", [str(i) for i in range(1, len(presets) + 1)] + ["0"])
            if batch_pick in {"0", "quit"}:
                continue
            result = _run_training_spec(presets[int(batch_pick) - 1], batch=True)
        else:
            result = _run_training_spec(presets[int(choice) - 1])

        TRAINING_HISTORY.append(result)
        reward = _bank_training_reward(result)
        _record_training_result(result)
        _show_training_result(result)
        message = f"Banked {reward}g from training."



def _show_closing_menu(title: str, quote: str, *, simulator: bool = False) -> str:
    """Show a restart/title/menu after a mode ends."""
    ui.refresh()
    print(ui.box_top())
    print(ui.box_line(title, "center"))
    print(ui.box_divider())
    print(ui.box_line(quote, "center"))
    print(ui.box_blank())
    print(ui.box_line("[1] Restart", "center"))
    print(ui.box_line("[2] Back to title", "center"))
    print(ui.box_line("[3] Quit run", "center"))
    if simulator:
        print(ui.box_line("[4] Display Results", "center"))
    print(ui.box_bot())

    valid = ["1", "2", "3"]
    if simulator:
        valid.append("4")
    choice = get_choice("> ", valid)
    if choice in ("quit", "3"):
        return "menu"
    if choice == "4":
        return "results"
    if choice == "1":
        return "restart"
    return "menu"


def run_new_game(seed: int | None = None) -> str:
    state = GameState(seed=seed)
    print(f"  Run seed: {state.rng_seed}")

    options_result = pre_run_options_screen(state)
    if options_result == "menu":
        return "menu"

    state.upgrade_shards += state.meta.starting_shards_bonus()
    if state.meta.starting_flasks_bonus() > 0:
        state.add_consumable("healing_flask", state.meta.starting_flasks_bonus())
    if state.consumable_count("healing_flask") > 3:
        state.healing_flasks = 3

    if not choose_starting_weapon(state):
        return "menu"
    return run_new_game_from_state(state)




def execute_combat(state: GameState, enemies: list[Enemy], mode_label: str = "combat") -> str:
    """Guard combat resolution and always return a valid flow-state string."""
    try:
        survived = run_combat(state, enemies)
    except Exception as err:
        _report_runtime_error(f"{mode_label} loop", err)
        ui.refresh()
        print(ui.render_runtime_error("Combat recovered. Returning to hub.", err))
        pause()
        return "BETWEEN_FLOORS"
    return ui.normalize_combat_return_state("BETWEEN_FLOORS" if survived else "MENU")

def run_endless_mode(seed: int | None = None) -> str:
    state = GameState(seed=seed)
    state.mode = "endless"
    state.floor = 1
    state.endless.wave = 1
    print(f"  Endless seed: {state.rng_seed}")

    if not choose_starting_weapon(state):
        return "menu"

    while not state.interest.game_over:
        wave = state.endless.wave
        state.floor = wave
        enemies = generate_endless_encounter(wave, state.all_enemies, rng=state.rng)
        if state.balance.endless_enemy_hp_bonus_per_wave > 0:
            multiplier = 1.0 + (state.balance.endless_enemy_hp_bonus_per_wave * max(0, wave - 1))
            for enemy in enemies:
                enemy.max_hp = max(1, int(enemy.max_hp * multiplier))
                enemy.current_hp = enemy.max_hp

        ui.refresh()
        print(ui.render_floor_intro(wave, enemies, state.interest))
        print(f"  Sera: {sera_quip(FLOOR_INTRO_QUIPS)}")
        pause()

        kills_before = state.interest.total_kills
        combat_state = execute_combat(state, enemies, mode_label="endless combat")
        if combat_state == "MENU":
            break

        kills_this_wave = state.interest.total_kills - kills_before
        state.floors_cleared = wave
        state.endless.advance_wave(kills_this_wave)
        state.analytics.capture_turn(
            mode="endless",
            floor_or_wave=wave,
            turn=state.interest.turn_number,
            patience=state.interest.current_patience,
            total_kills=state.interest.total_kills,
            total_damage=state.run_stats.total_damage,
            source="endless_wave_complete",
        )

        loot_phase(state, boss_cleared=any(enemy.archetype == "boss" for enemy in enemies))
        state.current_npc = roll_npc_for_floor(state.floor, state.rng)
        state.healing_flasks = min(state.healing_flasks + 1, 3)
        state.next_revision_set = generate_revision_set(state.all_equipment, wave + 1)
        state.revision_set_claimed = False

        if not between_floors(state):
            _bank_run_gold(state)
            _record_persistent_run(state, won=False, wave_reached=wave)
            return "menu"

    ui.refresh()
    print(ui.render_endless_summary(
        waves_cleared=state.endless.total_waves_cleared,
        kills=state.interest.total_kills,
        best_wave=max(1, state.endless.wave - 1),
        interest=state.interest,
    ))
    pause()
    _bank_run_gold(state)
    _record_persistent_run(state, won=False, wave_reached=max(1, state.endless.wave - 1))
    return _show_closing_menu("░▒▓█ ENDLESS OVER █▓▒░", 'Sera: "Enough. For now."')


def run_new_game_from_state(state: GameState) -> str:
    floor_num = max(1, state.floor or 1)
    while floor_num <= state.endless_floor_cap:
        state.floor = floor_num

        enemies = generate_encounter(floor_num, state.all_enemies, rng=state.rng)

        ui.refresh()
        print(ui.render_floor_intro(floor_num, enemies, state.interest))
        print(f"  Sera: {sera_quip(FLOOR_INTRO_QUIPS)}")
        pause()

        combat_state = execute_combat(state, enemies, mode_label="campaign combat")
        if combat_state == "MENU":
            ui.refresh()
            print(ui.render_game_over(state.interest, state.floor))
            pause()
            ui.refresh()
            print(ui.render_run_stats(state.run_stats.to_dict(state)))
            pause()
            _bank_run_gold(state)
            _record_persistent_run(state, won=False)
            return _show_closing_menu("░▒▓█ RUN OVER █▓▒░", 'Sera: "You can do better. Try again."')

        state.floors_cleared = floor_num
        save_to_file(SAVE_PATH, state)

        loot_phase(state, boss_cleared=any(enemy.archetype == "boss" for enemy in enemies))
        state.current_npc = roll_npc_for_floor(state.floor, state.rng)
        if state.consumable_count("healing_flask") < 3:
            state.add_consumable("healing_flask", 1)
        state.next_revision_set = generate_revision_set(state.all_equipment, floor_num + 1)
        state.revision_set_claimed = False
        save_to_file(SAVE_PATH, state)

        if floor_num == state.max_floors:
            ui.refresh()
            print(ui.render_victory(state.max_floors, state.interest))
            print(ui.box_line("Run complete. [1] Continue Endless  [2] Title  [3] Quit", "center"))
            print(ui.box_bot())
            next_step = get_choice("> ", ["1", "2", "3", "7"])
            if next_step in ("3", "7", "quit"):
                _bank_run_gold(state)
                _record_persistent_run(state, won=True)
                return "quit"
            if next_step == "2":
                _bank_run_gold(state)
                _record_persistent_run(state, won=True)
                return "menu"
            state.max_floors += 50

        if not between_floors(state):
            print('  Sera: "Fine. I was getting bored anyway."')
            _bank_run_gold(state)
            _record_persistent_run(state, won=False)
            return "menu"

        floor_num += 1

    return "menu"


def meta_shop_screen() -> None:
    meta = load_meta_progression()
    idle_claim, _elapsed = claim_idle_gold(meta)
    if idle_claim > 0:
        save_meta_progression(meta)
    while True:
        ui.refresh()
        print(ui.box_top())
        print(ui.box_line("░▒▓█ META SHOP █▓▒░", "center"))
        print(ui.box_divider())
        print(ui.box_line(f"  Banked Gold: {meta.banked_gold}"))
        if idle_claim > 0:
            print(ui.box_line(f"  Idle tithe collected: {idle_claim}g"))
            idle_claim = 0
        print(ui.box_line('  Sera: "I keep these between runs. Finally useful."'))
        print(ui.box_divider_thin())
        upgrade_keys = list(META_UPGRADES.keys())
        for idx, key in enumerate(upgrade_keys, start=1):
            spec = META_UPGRADES[key]
            level = getattr(meta, spec["field"])
            max_level = spec["max_level"]
            cost = upgrade_cost(meta, key)
            cost_label = "MAX" if cost is None else f"{cost}g"
            lines = f"  [{idx}] {spec['label']} Lv {level}/{max_level} ({cost_label})"
            print(ui.box_line(lines))
            print(ui.box_line(f"      {spec['description']}"))
        print(ui.box_divider())
        print(ui.box_line("  [0] Back to title"))
        print(ui.box_bot())

        valid = [str(i) for i in range(len(upgrade_keys) + 1)]
        choice = get_choice("> ", valid)
        if choice in ("0", "quit"):
            save_meta_progression(meta)
            return

        key = upgrade_keys[int(choice) - 1]
        ok, message = purchase_upgrade(meta, key)
        print(f"  {message}.")
        print('  Sera: "...Acceptable."' if ok else '  Sera: "I do not discount."')
        save_meta_progression(meta)
        pause()


def _bank_run_gold(state: GameState):
    if state.gold <= 0:
        return
    deposited = deposit_run_gold(state.meta, state.gold)
    save_meta_progression(state.meta)
    state.gold = 0
    if deposited > 0:
        print(f"  Banked {deposited} gold for meta upgrades.")



def _build_tower_defense_state(meta: MetaProgression) -> TowerDefenseRunState:
    max_core_hp = 40 + meta.ward_core_bonus()
    td_state = TowerDefenseRunState(core_hp=max_core_hp, max_core_hp=max_core_hp, resources=4 + meta.idle_level)
    td_state.troops["guard"] += meta.idle_level
    td_state.troops["ranger"] += meta.idle_level // 2
    td_state.troops["engineer"] += meta.idle_level // 3
    td_state.towers["bolt"] += meta.ward_level // 2
    td_state.last_battlefield = _render_defense_lane(td_state, [])
    return td_state


def _tower_build_cost(td_state: TowerDefenseRunState, tower_key: str) -> int:
    spec = TOWER_SPECS[tower_key]
    current_level = td_state.towers.get(tower_key, 0)
    return spec["cost"] + (current_level * 3)


def _build_tower(td_state: TowerDefenseRunState, tower_key: str) -> tuple[bool, str]:
    if tower_key not in TOWER_SPECS:
        return False, "Unknown tower"
    cost = _tower_build_cost(td_state, tower_key)
    if td_state.resources < cost:
        return False, f"Need {cost} essence"
    td_state.resources -= cost
    td_state.towers[tower_key] = td_state.towers.get(tower_key, 0) + 1
    return True, f"{TOWER_SPECS[tower_key]['label']} raised"


def _troop_build_cost(td_state: TowerDefenseRunState, troop_key: str) -> int:
    spec = TROOP_SPECS[troop_key]
    current_level = td_state.troops.get(troop_key, 0)
    return spec["cost"] + (current_level * 2)


def _recruit_troop(td_state: TowerDefenseRunState, troop_key: str) -> tuple[bool, str]:
    if troop_key not in TROOP_SPECS:
        return False, "Unknown troop"
    cost = _troop_build_cost(td_state, troop_key)
    if td_state.resources < cost:
        return False, f"Need {cost} essence"
    td_state.resources -= cost
    td_state.troops[troop_key] = td_state.troops.get(troop_key, 0) + 1
    return True, f"{TROOP_SPECS[troop_key]['label']} recruited"


def _wave_enemy_lineup(wave: int, enemies: list[Enemy], rng: random.Random) -> list[Enemy]:
    if not enemies:
        return []
    count = min(6, 2 + (wave // 2))
    non_bosses = [enemy for enemy in enemies if enemy.archetype != "boss"]
    lineup: list[Enemy] = []
    for _ in range(count):
        template = rng.choice(enemies)
        if wave < 4 and template.archetype == "boss":
            template = rng.choice(non_bosses or enemies)
        lineup.append(template)
    if wave % 5 == 0:
        bosses = [enemy for enemy in enemies if enemy.archetype == "boss"]
        if bosses:
            lineup.append(rng.choice(bosses))
    return lineup


def _enemy_pressure(enemy: Enemy, wave: int) -> int:
    archetype_bonus = {"trash": 1, "elite": 4, "boss": 9}.get(enemy.archetype, 2)
    return max(1, (enemy.max_hp // 3) + archetype_bonus + (wave // 2))


def _defense_breakdown(td_state: TowerDefenseRunState, incoming: int, boss_present: bool) -> dict[str, int | list[str]]:
    engineers = td_state.troops.get("engineer", 0)
    guards = td_state.troops.get("guard", 0)
    rangers = td_state.troops.get("ranger", 0)
    bolt_count = td_state.towers.get("bolt", 0)
    frost_count = td_state.towers.get("frost", 0)
    rupture_count = td_state.towers.get("rupture", 0)

    engineer_boost = min(4, engineers)
    bolt = bolt_count * (5 + engineer_boost)
    frost = frost_count * (3 + min(4, td_state.wave // 3) + (guards // 2))
    rupture = rupture_count * ((7 if boss_present else 5) + (engineers // 2))
    tower_synergy = min(frost_count, rupture_count) * 2

    guard_hold = guards * (2 + min(2, frost_count))
    ranger_fire = rangers * (3 + min(3, bolt_count))
    field_repair = engineers * 2
    troop_synergy = min(incoming // 2, (guards * rangers) + (engineers * max(1, bolt_count + rupture_count)))
    mitigated = min(incoming, bolt + frost + rupture + tower_synergy + guard_hold + ranger_fire + troop_synergy)

    actions: list[str] = []
    if bolt:
        actions.append(f"Bolt spires arc for {bolt}.")
    if frost:
        actions.append(f"Frost sigils slow the lane for {frost}.")
    if rupture:
        actions.append(f"Rupture glyphs burst for {rupture}.")
    if guard_hold:
        actions.append(f"Guards hold the gate for {guard_hold}.")
    if ranger_fire:
        actions.append(f"Rangers thin the horde for {ranger_fire}.")
    if troop_synergy:
        actions.append(f"Troop teamwork adds {troop_synergy}.")
    if field_repair:
        actions.append(f"Engineers repair {field_repair} core HP after the wave.")

    return {
        "mitigated": mitigated,
        "tower_power": bolt + frost + rupture + tower_synergy,
        "troop_power": guard_hold + ranger_fire,
        "teamwork": troop_synergy,
        "repair": field_repair,
        "actions": actions[:5],
    }


def _tower_mitigation(td_state: TowerDefenseRunState, incoming: int, boss_present: bool) -> int:
    return int(_defense_breakdown(td_state, incoming, boss_present)["mitigated"])


def _enemy_glyph(enemy: Enemy) -> str:
    if enemy.archetype == "boss":
        return "X"
    if enemy.archetype == "elite":
        return "L"
    return "m"


def _render_defense_lane(td_state: TowerDefenseRunState, lineup: list[Enemy], leaks: int = 0) -> str:
    lane = ["."] * DEFENSE_LANE_WIDTH
    lane[0] = "#"
    lane[1] = "#"

    tower_positions = [3, 6, 9]
    tower_glyphs = {"bolt": "^", "frost": "*", "rupture": "+"}
    for idx, key in enumerate(("bolt", "frost", "rupture")):
        if td_state.towers.get(key, 0) > 0:
            lane[tower_positions[idx]] = tower_glyphs[key]

    troop_positions = [4, 7, 10]
    for idx, key in enumerate(("guard", "ranger", "engineer")):
        if td_state.troops.get(key, 0) > 0:
            lane[troop_positions[idx]] = TROOP_SPECS[key]["glyph"]

    pressure_shift = min(9, leaks // 3)
    for idx, enemy in enumerate(lineup[:8]):
        pos = max(12, DEFENSE_LANE_WIDTH - 2 - (idx * 2) - pressure_shift)
        lane[pos] = _enemy_glyph(enemy)

    if leaks > 0:
        lane[2] = "!"
    return "|" + "".join(lane) + "|"


def _simulate_tower_wave(
    td_state: TowerDefenseRunState,
    rng: random.Random,
    enemies: list[Enemy] | None = None,
) -> dict:
    """Resolve one shrine-defense wave without player input."""
    lineup = _wave_enemy_lineup(td_state.wave, enemies or [], rng)
    if lineup:
        incoming = sum(_enemy_pressure(enemy, td_state.wave) for enemy in lineup)
        enemy_names = [enemy.name for enemy in lineup[:4]]
    else:
        incoming = 8 + (td_state.wave * 3)
        enemy_names = ["nameless things"]

    boss_present = any(enemy.archetype == "boss" for enemy in lineup)
    defense = _defense_breakdown(td_state, incoming, boss_present)
    mitigated = int(defense["mitigated"])
    leaks = max(0, incoming - mitigated)
    stopped = max(0, len(lineup) - leaks // 6) if lineup else max(0, mitigated // 5)
    td_state.core_hp = max(0, td_state.core_hp - leaks)
    if td_state.core_hp > 0 and int(defense["repair"]) > 0:
        td_state.core_hp = min(td_state.max_core_hp, td_state.core_hp + int(defense["repair"]))

    essence = 4 + td_state.wave + max(0, mitigated // 6) + rng.randint(0, 2)
    gold = 2 + (td_state.wave // 2) + max(0, stopped // 2)
    if leaks == 0:
        essence += 2
        gold += 2

    td_state.resources += essence
    td_state.gold_earned += gold
    td_state.enemies_stopped += stopped
    td_state.last_battlefield = _render_defense_lane(td_state, lineup, leaks)
    td_state.last_actions = list(defense["actions"])

    result = {
        "wave": td_state.wave,
        "incoming": incoming,
        "mitigated": mitigated,
        "tower_power": int(defense["tower_power"]),
        "troop_power": int(defense["troop_power"]),
        "teamwork": int(defense["teamwork"]),
        "repair": int(defense["repair"]),
        "leaks": leaks,
        "core_hp": td_state.core_hp,
        "resources": td_state.resources,
        "essence": essence,
        "gold": gold,
        "stopped": stopped,
        "enemy_names": enemy_names,
        "towers": dict(td_state.towers),
        "troops": dict(td_state.troops),
        "battlefield": td_state.last_battlefield,
        "actions": list(td_state.last_actions),
    }
    td_state.wave += 1
    return result


def _auto_build_tower(td_state: TowerDefenseRunState) -> str:
    if td_state.wave >= 7:
        priority = [("tower", "rupture"), ("troop", "engineer"), ("troop", "ranger"), ("tower", "frost"), ("tower", "bolt"), ("troop", "guard")]
    elif td_state.wave >= 4:
        priority = [("troop", "ranger"), ("tower", "frost"), ("tower", "rupture"), ("troop", "guard"), ("tower", "bolt"), ("troop", "engineer")]
    else:
        priority = [("troop", "guard"), ("tower", "bolt"), ("troop", "ranger"), ("tower", "frost"), ("troop", "engineer"), ("tower", "rupture")]
    for kind, key in priority:
        ok, message = _build_tower(td_state, key) if kind == "tower" else _recruit_troop(td_state, key)
        if ok:
            return message
    return "No defenses built"


def _render_tower_defense_screen(
    td_state: TowerDefenseRunState,
    *,
    last_wave: dict | None = None,
    message: str = "",
    idle_claim: int = 0,
) -> str:
    lines = [
        ui.box_top(),
        ui.box_line("SHRINE DEFENSE", "center"),
        ui.box_divider(),
        ui.box_line(f"  Wave {td_state.wave} | Core {td_state.core_hp}/{td_state.max_core_hp} | Essence {td_state.resources} | Gold {td_state.gold_earned}"),
        ui.box_line(f"  Towers: Bolt {td_state.towers['bolt']} | Frost {td_state.towers['frost']} | Rupture {td_state.towers['rupture']}"),
        ui.box_line(f"  Troops: Guard {td_state.troops['guard']} | Ranger {td_state.troops['ranger']} | Engineer {td_state.troops['engineer']}"),
        ui.box_line(f"  {td_state.last_battlefield or _render_defense_lane(td_state, [])}", "center"),
        ui.box_line("  Legend: ## base | G guard | R ranger | E engineer | ^/*/+ turrets | m/L/X horde"),
    ]
    if idle_claim > 0:
        lines.append(ui.box_line(f"  Idle tithe claimed: {idle_claim}g"))
    if last_wave:
        names = ", ".join(last_wave["enemy_names"])
        if len(names) > 70:
            names = names[:67] + "..."
        lines.extend([
            ui.box_divider_thin(),
            ui.box_line(f"  Last wave: pressure {last_wave['incoming']} | stopped {last_wave['mitigated']} | leaks {last_wave['leaks']} | teamwork {last_wave['teamwork']}"),
            ui.box_line(f"  Power: towers {last_wave['tower_power']} | troops {last_wave['troop_power']} | repair {last_wave['repair']}"),
            ui.box_line(f"  Enemies: {names}"),
            ui.box_line(f"  Earned: +{last_wave['essence']} essence, +{last_wave['gold']}g"),
        ])
        for action in last_wave.get("actions", [])[:3]:
            lines.append(ui.box_line(f"    - {action}"))
    if message:
        lines.append(ui.box_line(f"  {message}"))
    lines.extend([
        ui.box_divider(),
        ui.box_line(f"  [1] Start wave"),
        ui.box_line(f"  [2] Build Bolt Spire ({_tower_build_cost(td_state, 'bolt')} essence)"),
        ui.box_line(f"  [3] Build Frost Sigil ({_tower_build_cost(td_state, 'frost')} essence)"),
        ui.box_line(f"  [4] Build Rupture Glyph ({_tower_build_cost(td_state, 'rupture')} essence)"),
        ui.box_line(f"  [5] Recruit Guard Squad ({_troop_build_cost(td_state, 'guard')} essence)"),
        ui.box_line(f"  [6] Recruit Ranger Team ({_troop_build_cost(td_state, 'ranger')} essence)"),
        ui.box_line(f"  [7] Recruit Engineer Crew ({_troop_build_cost(td_state, 'engineer')} essence)"),
        ui.box_line(f"  [8] Auto-build once"),
        ui.box_line(f"  [9] Toggle auto-resolve burst ({'ON' if td_state.auto_resolve else 'OFF'})"),
        ui.box_line("  [0] Bank gold and return to title"),
        ui.box_line('  Sera: "Defend the shrine. Try to make it look intentional."'),
        ui.box_bot(),
    ])
    return "\n".join(lines)


def _record_tower_defense_run(td_state: TowerDefenseRunState, seed: int) -> None:
    summary = {
        "floors_cleared": 0,
        "wave_reached": max(0, td_state.wave - 1),
        "total_kills": td_state.enemies_stopped,
        "total_turns": max(0, td_state.wave - 1),
        "total_damage": 0,
        "best_overkill": 0,
        "weapons_found": 0,
        "materials_used": 0,
        "gold_collected": td_state.gold_earned,
        "gold_spent": 0,
        "gold": td_state.gold_earned,
        "patience": td_state.core_hp,
        "max_patience": td_state.max_core_hp,
        "weapon_name": "Shrine Defense",
    }
    stamped = stamp_run_summary(summary, won=td_state.core_hp > 0 and td_state.wave > 1, mode="tower_defense", seed=seed)
    merge_run_stats(load_game_stats(), stamped)


def run_tower_defense_mode(seed: int | None = None) -> str:
    """Interactive shrine-defense side mode with idle/meta progression."""
    run_seed = seed or 404
    rng = random.Random(run_seed)
    meta = load_meta_progression()
    idle_claim, _elapsed = claim_idle_gold(meta)
    td_state = _build_tower_defense_state(meta)
    enemies = load_enemies()
    last_wave: dict | None = None
    message = ""

    while td_state.core_hp > 0:
        ui.refresh()
        print(_render_tower_defense_screen(td_state, last_wave=last_wave, message=message, idle_claim=idle_claim))
        idle_claim = 0

        if td_state.auto_resolve:
            build_message = _auto_build_tower(td_state)
            last_wave = _simulate_tower_wave(td_state, rng, enemies)
            message = build_message
            if (td_state.wave - 1) % 5 == 0:
                td_state.auto_resolve = False
                message = f"{message}. Auto paused after five waves."
            time.sleep(0.15)
            continue

        choice = get_choice("> ", ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"])
        if choice in ("quit", "0"):
            break
        if choice == "1":
            last_wave = _simulate_tower_wave(td_state, rng, enemies)
            message = ""
        elif choice in {"2", "3", "4"}:
            tower_key = {"2": "bolt", "3": "frost", "4": "rupture"}[choice]
            ok, message = _build_tower(td_state, tower_key)
            if ok:
                message = f"{message}. Sera permits it."
        elif choice in {"5", "6", "7"}:
            troop_key = {"5": "guard", "6": "ranger", "7": "engineer"}[choice]
            ok, message = _recruit_troop(td_state, troop_key)
            if ok:
                message = f"{message}. Keep them alive long enough to matter."
        elif choice == "8":
            message = _auto_build_tower(td_state)
        elif choice == "9":
            td_state.auto_resolve = not td_state.auto_resolve
            message = f"Auto-resolve {'enabled' if td_state.auto_resolve else 'disabled'}"

    meta.banked_gold += td_state.gold_earned
    save_meta_progression(meta)
    _record_tower_defense_run(td_state, run_seed)

    ui.refresh()
    print(ui.box_top())
    print(ui.box_line("SHRINE DEFENSE SUMMARY", "center"))
    print(ui.box_divider())
    print(ui.box_line(f"  Waves held: {max(0, td_state.wave - 1)}"))
    print(ui.box_line(f"  Final core HP: {td_state.core_hp}/{td_state.max_core_hp}"))
    print(ui.box_line(f"  Enemies stopped: {td_state.enemies_stopped}"))
    print(ui.box_line(f"  Banked gold: {td_state.gold_earned}"))
    print(ui.box_line(f"  Final towers: Bolt {td_state.towers['bolt']} | Frost {td_state.towers['frost']} | Rupture {td_state.towers['rupture']}"))
    print(ui.box_line(f"  Final troops: Guard {td_state.troops['guard']} | Ranger {td_state.troops['ranger']} | Engineer {td_state.troops['engineer']}"))
    print(ui.box_line('  Sera: "The shrine remains. I suppose that counts."'))
    print(ui.box_bot())
    pause()
    return "menu"


def main():
    parser = argparse.ArgumentParser(description="SERA: ENDLESS ENGAGEMENT")
    parser.add_argument("--seed", type=int, default=None, help="Deterministic run seed")
    args = parser.parse_args()

    while True:
        try:
            choice = title_screen()
            if choice == "quit":
                _record_session_event("title_quit")
                return
            if choice == "statistics":
                payload = load_game_stats()
                ui.refresh()
                print(ui.render_game_statistics(payload.get("last_run"), payload.get("overall", {})))
                pause()
                continue
            if choice == "simulation":
                while True:
                    sim_summary = run_simulation()
                    sim_summary = stamp_run_summary(sim_summary, won=sim_summary.get("won", False), mode="simulation", seed=sim_summary.get("seed", 0))
                    merge_run_stats(load_game_stats(), sim_summary)
                    next_step = _show_closing_menu("░▒▓█ SIMULATION COMPLETE █▓▒░", 'Sera: "Run it again if you need proof."', simulator=True)
                    if next_step == "restart":
                        continue
                    if next_step == "results":
                        continue
                    break
                continue
            if choice == "endless":
                result = run_endless_mode(seed=args.seed)
                while result == "restart":
                    result = run_endless_mode(seed=args.seed)
                continue
            if choice == "tower":
                run_tower_defense_mode(seed=args.seed)
                continue
            if choice == "meta":
                meta_shop_screen()
                continue
            if choice == "training":
                run_training_grounds(seed=args.seed)
                continue

            if choice == "continue":
                state = GameState(seed=args.seed)
                if not load_from_file(SAVE_PATH, state):
                    print("  No save found.")
                    continue
                print(f"  Loaded seed: {state.rng_seed}")
                result = run_new_game_from_state(state)
            else:
                result = run_new_game(seed=args.seed)
            if result == "quit":
                return
            while result == "restart":
                result = run_new_game(seed=args.seed)
                if result == "quit":
                    return
            # result == "menu" loops back to title
        except KeyboardInterrupt:
            _record_session_event("keyboard_interrupt_recovered")
            ui.refresh()
            print(ui.box_top())
            print(ui.box_line("░░ INTERRUPT RECOVERED ░░", "center"))
            print(ui.box_divider())
            print(ui.box_line('Sera: "No. We are not done."', "center"))
            print(ui.box_bot())
            pause()
            continue
        except Exception as err:
            _record_session_event(f"runtime_recovered:{type(err).__name__}")
            _report_runtime_error("main loop", err)
            continue


if __name__ == "__main__":
    main()
