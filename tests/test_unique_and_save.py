from __future__ import annotations

from pathlib import Path

import contextlib
import io

from play import BalanceTweaks, GameState, _resolve_player_attack
from sera.enemy import Enemy
from sera.tags import DamageTag, EnemyVulnerability
from sera.weapon import Weapon
from sera.loot_framework import WeaponPoolManager
from sera.loader import load_affixes, load_weapons
from sera.randomization import RunRNG
from sera.save import deserialize_state, serialize_state
from sera.unique_items import (
    DAMAGE_BLOOM_MULTIPLIER,
    DUELIST_STRIDE_BONUS,
    UniqueCombatTracker,
    apply_unique_damage_modifiers,
    consume_immunity_void,
    consume_turn_surge,
    get_unique_effect_key,
    note_unique_dodge,
    roll_turn_surge,
    unique_effect_keys,
)


class _AlwaysSurge:
    def random(self) -> float:
        return 0.0


class _NeverSurge:
    def random(self) -> float:
        return 0.99


def test_unique_effect_keys_include_every_profile_effect() -> None:
    assert get_unique_effect_key("Rusty Shiv Prime") == "first_blood"
    assert unique_effect_keys("Rusty Shiv Prime") == {"first_blood", "turn_surge"}
    assert unique_effect_keys("War Maul Prime") == {"stagger_spike", "damage_bloom"}
    assert unique_effect_keys("Moonthread Needle Prime") == {"immunity_void", "duelist_stride"}
    assert unique_effect_keys("Vesper Bell of Last Rites") >= {"turn_surge", "damage_bloom"}


def test_damage_bloom_triggers_every_third_hit() -> None:
    tracker = UniqueCombatTracker()
    keys = {"damage_bloom"}
    first = apply_unique_damage_modifiers(8, [], tracker, keys)
    second = apply_unique_damage_modifiers(8, [], tracker, keys)
    steps: list[str] = []
    third = apply_unique_damage_modifiers(8, steps, tracker, keys)

    assert first == 8
    assert second == 8
    assert third == int(8 * DAMAGE_BLOOM_MULTIPLIER)
    assert any("Damage Bloom" in step for step in steps)


def test_duelist_stride_adds_flat_damage_after_dodge() -> None:
    tracker = UniqueCombatTracker()
    keys = {"duelist_stride"}
    note_unique_dodge(tracker, keys)
    steps: list[str] = []
    damage = apply_unique_damage_modifiers(5, steps, tracker, keys)

    assert damage == 5 + DUELIST_STRIDE_BONUS
    assert tracker.duelist_stride_primed is False
    assert apply_unique_damage_modifiers(5, [], tracker, keys) == 5


def test_turn_surge_can_ready_and_consume_extra_strike() -> None:
    tracker = UniqueCombatTracker()
    keys = {"turn_surge"}

    assert roll_turn_surge(tracker, keys, rng=_NeverSurge()) is False
    assert tracker.turn_surge_ready is False
    assert roll_turn_surge(tracker, keys, rng=_AlwaysSurge()) is True
    assert consume_turn_surge(tracker) is True
    assert consume_turn_surge(tracker) is False


def test_immunity_void_is_once_per_combat() -> None:
    tracker = UniqueCombatTracker()
    keys = {"immunity_void"}
    assert consume_immunity_void(tracker, keys) is True
    assert consume_immunity_void(tracker, keys) is False
    tracker.reset()
    assert consume_immunity_void(tracker, keys) is True


def test_legendary_pool_includes_named_prime_uniques() -> None:
    manager = WeaponPoolManager(load_weapons(), load_affixes(), RunRNG(7))
    names = {weapon.name for weapon in manager.legendary_pool}
    assert "Rusty Shiv Prime" in names
    assert "War Maul Prime" in names
    assert all(weapon.is_unique for weapon in manager.legendary_pool if weapon.name.endswith(" Prime"))


def test_base_stats_round_trip_through_save(tmp_path: Path) -> None:
    state = GameState(seed=42)
    state.base_stats.values["STR"] = 9
    state.base_stats.values["AP"] = 6
    payload = serialize_state(state)

    loaded = GameState(seed=42)
    deserialize_state(payload, loaded)

    assert loaded.base_stats.values["STR"] == 9
    assert loaded.base_stats.values["AP"] == 6
    assert payload["base_stats"]["STR"] == 9


def test_endless_player_damage_scales_by_default() -> None:
    tweaks = BalanceTweaks()
    assert tweaks.endless_player_damage_bonus_per_wave == 1
    assert tweaks.endless_enemy_hp_bonus_per_wave == 0.0

    state = GameState(seed=11)
    state.mode = "endless"
    state.endless.wave = 4
    bonus = state.balance.endless_player_damage_bonus_per_wave * max(0, state.endless.wave - 1)
    assert bonus == 3


def test_save_defaults_keep_current_endless_scaling() -> None:
    state = GameState(seed=3)
    payload = serialize_state(state)
    payload.pop("balance")
    payload.pop("base_stats")

    loaded = GameState(seed=3)
    deserialize_state(payload, loaded)
    assert loaded.balance.endless_player_damage_bonus_per_wave == 1
    assert loaded.base_stats.values["STR"] == state.base_stats.values["STR"]


def test_manual_attack_applies_damage_bloom_on_third_hit() -> None:
    state = GameState(seed=1)
    weapon = Weapon(
        name="War Maul Prime",
        base_damage=3,
        tags=[DamageTag.PHYSICAL, DamageTag.HEAVY],
        is_unique=True,
    )
    enemy = Enemy(
        name="Dummy",
        max_hp=80,
        archetype="trash",
        vulnerability=EnemyVulnerability.NONE,
        dodge_chance=0.0,
    )
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        for _ in range(3):
            _resolve_player_attack(state, weapon, enemy, state.interest, state.final_stats, state.run_stats)

    assert state.unique_combat.bloom_hits == 3
    assert "Damage Bloom" in buf.getvalue()
    assert enemy.current_hp < 80
