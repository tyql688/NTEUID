from __future__ import annotations

import re
from functools import lru_cache
from dataclasses import replace
from collections.abc import Sequence

from .raw import RawCharData
from .hits import BATTLE_TYPES, HitGroup, load_ability_profiles
from .buffs import (
    ParsedBuff,
    EnemyDebuff,
    enemy_mods,
    bundle_from,
    segment_mult,
    skill_levels,
    bundle_for_segment,
    scan_character_buffs,
    segment_mult_override,
)
from .models import (
    NEUTRAL_BUNDLE,
    ScaleStat,
    BuffBundle,
    PanelStats,
    EnemyProfile,
    AbilityDamage,
    DamageContext,
    DamageEstimate,
    DamageScenario,
    CharacterDamage,
    BattleConditions,
)
from .formula import (
    compute_segment,
    crit_multipliers,
    defense_multiplier,
    effective_scale_value,
    resistance_multiplier,
    damage_bonus_multiplier,
    final_damage_multiplier,
)
from .constants import (
    PROP_ATK,
    PROP_DEF,
    PROP_CRIT,
    PROP_HPMAX,
    PROP_CRIT_DMG,
    PROP_DMG_GENERAL,
    element_dmg_prop,
)
from .mechanics import panel_effect, situational_damage
from ..sdk.tajiduo_model import CharElement, CharacterDetail
from ..resource.RESOURCE_PATH import STATIC_RESOURCE_PATH

_CHAR_DATA_PATH = STATIC_RESOURCE_PATH / "data" / "char"

_PANEL_VALUE_RE = re.compile(r"^-?\d+(?:\.\d+)?%?$")


_SCALE_RESOURCE_STAT = {
    ScaleStat.ATK: "AtkBase",
    ScaleStat.DEF: "DefBase",
    ScaleStat.HP: "HPMaxBase",
}
_SCALE_UP_PROP = {
    ScaleStat.ATK: "atkup",
    ScaleStat.DEF: "defup",
    ScaleStat.HP: "hpmaxup",
}
_SCALE_ADD_PROP = {
    ScaleStat.ATK: "atkadd",
    ScaleStat.DEF: "defadd",
    ScaleStat.HP: "hpmaxadd",
}
_SCALE_BUFF_KIND = {
    ScaleStat.ATK: "atk_pct",
    ScaleStat.DEF: "def_pct",
    ScaleStat.HP: "hp_pct",
}


@lru_cache(maxsize=192)
def _base_curve(char_id: str, scale: ScaleStat) -> tuple[float, ...]:
    """读取角色指定基础属性的等级曲线。"""
    path = _CHAR_DATA_PATH / f"{char_id}.json"
    if not path.exists():
        return ()
    data = RawCharData.model_validate_json(path.read_text(encoding="utf-8"))
    for stat in data.stats:
        if stat.id_stats == _SCALE_RESOURCE_STAT[scale]:
            return tuple(stat.values)
    return ()


def _structured_scale(
    character: CharacterDetail,
    scale: ScaleStat,
    panel_buffs: Sequence[ParsedBuff],
) -> tuple[float, float]:
    """汇总面板已包含的百分比与固定词条，供白值反解。"""
    pct = sum(buff.value for buff in panel_buffs if buff.panel_included and buff.kind == _SCALE_BUFF_KIND[scale])
    flat = 0.0
    up_prop = _SCALE_UP_PROP[scale]
    add_prop = _SCALE_ADD_PROP[scale]
    for prop in character.fork.properties:
        if prop.value and prop.id.lower() == up_prop:
            pct += _parse_value(prop.value)
    for item in (*character.suit.core, *character.suit.pie):
        for prop in (*item.main_properties, *item.properties):
            if not prop.value:
                continue
            key = prop.id.lower()
            if key == up_prop:
                pct += _parse_value(prop.value)
            elif key == add_prop:
                flat += _parse_value(prop.value)
    return pct, flat


def _base_scale(
    character: CharacterDetail,
    scale: ScaleStat,
    panel_value: float,
    panel_buffs: Sequence[ParsedBuff],
) -> float:
    """从最终面板扣除可识别常驻词条，反解含突破加成的战斗白值。"""
    curve = _base_curve(character.id, scale)
    char_base = curve[min(max(character.alev - 1, 0), len(curve) - 1)] if curve else 0.0
    weapon_base = 0.0
    if scale is ScaleStat.ATK:
        fork_props = {prop.id.lower(): prop.value for prop in character.fork.properties}
        if "atkbase" in fork_props and fork_props["atkbase"]:
            weapon_base = _parse_value(fork_props["atkbase"])
    minimum = char_base + weapon_base
    pct, flat = _structured_scale(character, scale, panel_buffs)
    implied = (panel_value - flat) / (1.0 + pct)
    return max(minimum, implied)


def parse_panel(character: CharacterDetail, panel_buffs: Sequence[ParsedBuff] | None = None) -> PanelStats:
    """角色属性和心灵伤害分别读取面板对应增伤。"""
    props = {prop.id: prop.value for prop in character.properties}
    atk_value = _parse_value(props[PROP_ATK])
    def_value = _parse_value(props[PROP_DEF])
    hpmax_value = _parse_value(props[PROP_HPMAX])
    if panel_buffs is None:
        panel_buffs = scan_character_buffs(character).self_buffs
    psychic_dmg = None
    if "damageuppsychically" in props and _PANEL_VALUE_RE.fullmatch(props["damageuppsychically"].strip()):
        psychic_dmg = _parse_value(props["damageuppsychically"])
    return PanelStats(
        level=character.alev,
        atk=atk_value,
        defense=def_value,
        hpmax=hpmax_value,
        crit_rate=_parse_value(props[PROP_CRIT]),
        crit_dmg=_parse_value(props[PROP_CRIT_DMG]),
        general_dmg=_parse_value(props[PROP_DMG_GENERAL]),
        element_dmg=_parse_value(props[element_dmg_prop(character.element_type)]),
        psychic_dmg=psychic_dmg,
        base_atk=_base_scale(character, ScaleStat.ATK, atk_value, panel_buffs),
        base_defense=_base_scale(character, ScaleStat.DEF, def_value, panel_buffs),
        base_hpmax=_base_scale(character, ScaleStat.HP, hpmax_value, panel_buffs),
    )


def has_damage_panel(character: CharacterDetail) -> bool:
    """伤害所需面板项是否齐全且为可解析数字。"""
    props = {prop.id: prop.value.strip() for prop in character.properties}
    required = (
        PROP_ATK,
        PROP_DEF,
        PROP_HPMAX,
        PROP_CRIT,
        PROP_CRIT_DMG,
        PROP_DMG_GENERAL,
        element_dmg_prop(character.element_type),
    )
    return all(key in props and _PANEL_VALUE_RE.fullmatch(props[key]) is not None for key in required)


def _build_context(panel: PanelStats, enemy: EnemyProfile, bundle: BuffBundle) -> DamageContext:
    expected_crit, _ = crit_multipliers(panel.crit_rate + bundle.crit_rate, panel.crit_dmg + bundle.crit_dmg)
    return DamageContext(
        panel=panel,
        enemy=enemy,
        effective_atk=effective_scale_value(panel, bundle, ScaleStat.ATK),
        dmg_bonus_mult=damage_bonus_multiplier(panel, bundle),
        final_dmg_mult=final_damage_multiplier(bundle),
        crit_expected_mult=expected_crit,
        def_mult=defense_multiplier(panel.level, enemy, bundle.def_ignore),
        res_mult=resistance_multiplier(enemy, bundle.res_ignore),
    )


def _segment_bundle(
    bundle: BuffBundle,
    scoped_buffs: Sequence[ParsedBuff],
    element: str,
    ability_type: str,
    ability_name: str,
    segment_name: str,
    scenario: DamageScenario,
) -> BuffBundle:
    """全局 bundle + 命中本段的来源限定增益。"""
    if not scoped_buffs:
        return bundle
    extra = bundle_for_segment(scoped_buffs, element, ability_type, ability_name, segment_name, scenario)
    if not (
        extra.dmg_pct
        or extra.final_dmg_pct
        or extra.crit_rate
        or extra.crit_dmg
        or extra.def_ignore
        or extra.res_ignore
    ):
        return bundle
    return replace(
        bundle,
        dmg_pct=bundle.dmg_pct + extra.dmg_pct,
        final_dmg_pct=bundle.final_dmg_pct + extra.final_dmg_pct,
        crit_rate=bundle.crit_rate + extra.crit_rate,
        crit_dmg=bundle.crit_dmg + extra.crit_dmg,
        def_ignore=bundle.def_ignore + extra.def_ignore,
        res_ignore=bundle.res_ignore + extra.res_ignore,
    )


def _apply_debuffs(
    enemy: EnemyProfile, debuffs: Sequence[EnemyDebuff], scenario: DamageScenario, element: str
) -> EnemyProfile:
    defense, resist = enemy_mods(debuffs, scenario, element)
    return replace(enemy, def_reduction=enemy.def_reduction + defense, res_reduction=enemy.res_reduction + resist)


def build_character_damage(
    character: CharacterDetail,
    enemy: EnemyProfile,
    bundle: BuffBundle = NEUTRAL_BUNDLE,
    scoped_buffs: Sequence[ParsedBuff] = (),
    scenario: DamageScenario = DamageScenario.FULL_TRIGGER,
    *,
    panel: PanelStats | None = None,
    psychic_bundle: BuffBundle | None = None,
    enemy_debuffs: Sequence[EnemyDebuff] = (),
) -> CharacterDamage:
    """按说明技能取等级，按伤害效果取来源、属性、倍率和命中次数。"""
    if panel is None:
        panel = parse_panel(character)
    profiles = load_ability_profiles(character.id)
    element = character.element_type.label
    levels = skill_levels(character, profiles)
    primary_enemy = _apply_debuffs(enemy, enemy_debuffs, scenario, element)
    inputs = {element: (panel, primary_enemy, bundle)}
    if panel.psychic_dmg is not None:
        inputs["心灵"] = (
            replace(panel, element_dmg=panel.psychic_dmg),
            _apply_debuffs(enemy, enemy_debuffs, scenario, "心灵"),
            psychic_bundle if psychic_bundle is not None else bundle,
        )

    abilities: list[AbilityDamage] = []
    missing: list[str] = []
    entries: list[tuple[AbilityDamage, tuple[HitGroup, ...]]] = []
    for skill in character.skills:
        if skill.type == "Passive" or not skill.id:
            continue
        key = skill.id.lower()
        if key not in profiles:
            missing.append(key)
            continue
        profile = profiles[key]
        ability = AbilityDamage(
            ability_id=profile.ability_id,
            type=profile.type,
            type_name=profile.type_name,
            name=profile.name or skill.name,
            level=levels[key],
            segments=(),
        )
        entries.append((ability, profile.damage_stats))
    if any(b.hit is not None and b.hit.parent == "equipment" for b in scoped_buffs):
        equipment = AbilityDamage(
            ability_id="equipment", type="equipment", type_name="武器", name=character.fork.name, level=1, segments=()
        )
        entries.append((equipment, ()))
        for prop in character.properties:
            if (
                prop.id == element_dmg_prop(CharElement.CHAOS)
                and "暗" not in inputs
                and _PANEL_VALUE_RE.fullmatch(prop.value.strip())
            ):
                inputs["暗"] = (
                    replace(panel, element_dmg=_parse_value(prop.value)),
                    _apply_debuffs(enemy, enemy_debuffs, scenario, "暗"),
                    bundle_from(scoped_buffs, "暗", scenario),
                )
    for ability, stats in entries:
        key = ability.ability_id.lower()
        level = ability.level
        segments = []
        groups = {group.name: (group, 1.0, level) for group in stats}
        for buff in scoped_buffs:
            hit = buff.hit
            if hit is None or hit.parent != key:
                continue
            if hit.replaces and hit.group.name not in groups:
                missing.append(key)
                continue
            active = not buff.conditional or scenario is DamageScenario.FULL_TRIGGER
            groups[hit.group.name] = (hit.group, buff.value if active else 0.0, hit.level)
        for group, factor, curve_level in groups.values():
            if group.element not in inputs or any(1 < len(effect.rates) < curve_level for effect in group.effects):
                if key not in missing:
                    missing.append(key)
                continue
            hit_panel, hit_enemy, global_buffs = inputs[group.element]
            seg_bundle = _segment_bundle(
                global_buffs, scoped_buffs, group.element, group.source_type, ability.name, group.name, scenario
            )
            segments.append(
                compute_segment(
                    group=group,
                    level=curve_level,
                    multiplier=factor * (1.0 + segment_mult(scoped_buffs, group.name, scenario)),
                    override_pct=segment_mult_override(scoped_buffs, group.name, scenario),
                    panel=hit_panel,
                    enemy=hit_enemy,
                    bundle=seg_bundle,
                )
            )
        if segments:
            abilities.append(replace(ability, segments=tuple(segments)))

    abilities.sort(key=lambda ability: (*BATTLE_TYPES, "equipment").index(ability.type))
    return CharacterDamage(
        character_id=character.id,
        abilities=tuple(abilities),
        context=_build_context(panel, primary_enemy, bundle),
        scenario=scenario,
        missing_skills=tuple(missing),
    )


def build_member_damage(
    character: CharacterDetail,
    enemy: EnemyProfile,
    member_buffs: Sequence[ParsedBuff],
    scenario: DamageScenario = DamageScenario.FULL_TRIGGER,
    *,
    panel: PanelStats | None = None,
    enemy_debuffs: Sequence[EnemyDebuff] = (),
) -> tuple[CharacterDamage, BuffBundle]:
    """从成员的效果列表分别聚合本属性、心灵和限定来源增益。"""
    bundle = bundle_from(member_buffs, character.element_type.label, scenario)
    damage = build_character_damage(
        character,
        enemy,
        bundle,
        member_buffs,
        scenario,
        panel=panel,
        psychic_bundle=bundle_from(member_buffs, "心灵", scenario),
        enemy_debuffs=enemy_debuffs,
    )
    return damage, bundle


def estimate_character_damage(
    character: CharacterDetail, enemy: EnemyProfile, *, conditions: BattleConditions = BattleConditions()
) -> DamageEstimate | None:
    """卡片和审计共用同一份面板、增益扫描和两种场景。"""
    if not has_damage_panel(character):
        return None
    scan = scan_character_buffs(character, conditions)
    panel = parse_panel(character, scan.self_buffs)
    owner_buffs = [panel_effect(buff, panel) for buff in (*scan.team_buffs, *scan.self_buffs) if buff.applies_to_owner]

    def evaluate(scenario: DamageScenario) -> CharacterDamage:
        return build_member_damage(
            character, enemy, owner_buffs, scenario, panel=panel, enemy_debuffs=scan.enemy_debuffs
        )[0]

    baseline = evaluate(DamageScenario.BASELINE)
    if not baseline.abilities:
        return None
    return DamageEstimate(
        baseline=baseline,
        full_trigger=evaluate(DamageScenario.FULL_TRIGGER),
        conditional_effects=sum(buff.conditional for buff in owner_buffs)
        + sum(debuff.conditional for debuff in scan.enemy_debuffs),
        single_proc_effects=sum(buff.conditional and buff.stacked and buff.peak_value is None for buff in owner_buffs),
        unparsed_effects=len(scan.unparsed),
        orphan_effects=len(scan.orphans),
        situational=situational_damage(owner_buffs, panel, conditions),
    )


def _parse_value(value: str) -> float:
    raw = value.strip()
    if raw.endswith("%"):
        return float(raw[:-1]) / 100.0
    return float(raw)
