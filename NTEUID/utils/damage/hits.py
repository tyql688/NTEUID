from __future__ import annotations

from typing import Literal
from hashlib import sha256
from functools import lru_cache
from dataclasses import dataclass

from pydantic import Field, BaseModel, TypeAdapter

from gsuid_core.logger import logger

from .raw import RawAbility, RawCharData
from .models import ScaleStat
from ..resource.RESOURCE_PATH import SKILL_HITS_PATH, STATIC_RESOURCE_PATH

_CHAR_DATA_PATH = STATIC_RESOURCE_PATH / "data" / "char"
BATTLE_TYPES = ("melee", "skill", "ultraskill", "qte")
BLACK_BOOK_EFFECT = "GE_Fork_BlackBook_damage"
SOURCE_TYPES = {
    "A": "melee",
    "E": "skill",
    "Q": "ultraskill",
    "H": "qte",
    "X": "plunge",
    "Z": "counter",
    "P": "passive",
    "NULL": "equipment",
}


class HitCurve(BaseModel, frozen=True):
    effect_id: str
    rates: tuple[float, ...] = Field(min_length=1)
    repeat: int = Field(default=1, ge=1)


class HitGroup(BaseModel, frozen=True):
    name: str
    source: Literal["A", "E", "Q", "H", "X", "Z", "P", "NULL"]
    element: str
    scale: ScaleStat
    fixed_crit_rate: float | None = Field(default=None, gt=0, le=1)
    effects: tuple[HitCurve, ...] = Field(min_length=1)

    @property
    def source_type(self) -> str:
        return SOURCE_TYPES[self.source]


class SkillHits(BaseModel, frozen=True):
    signature: str
    groups: tuple[HitGroup, ...] = Field(min_length=1)
    percent_figures: dict[str, str] = Field(default_factory=dict)
    figures: dict[str, tuple[float, ...]] = Field(default_factory=dict)
    additional: tuple[HitGroup, ...] = ()


def stat_signature(ability: RawAbility) -> str:
    """校验技能条目、模板和展示曲线是否与生成索引时一致。"""
    return sha256(ability.model_dump_json(include={"type", "stats"}).encode()).hexdigest()


_INDEX = TypeAdapter(dict[str, SkillHits])


def _index_version() -> tuple[int, int] | None:
    if not SKILL_HITS_PATH.is_file():
        return None
    stat = SKILL_HITS_PATH.stat()
    return stat.st_ino, stat.st_mtime_ns


@lru_cache(maxsize=1)
def _index(version: tuple[int, int] | None) -> dict[str, SkillHits]:
    if version is None:
        logger.warning("[NTEUID] 缺少逐击索引 data/skill_hits.json，伤害估算暂不可用，请更新异环资源")
        return {}
    return _INDEX.validate_json(SKILL_HITS_PATH.read_bytes())


def load_hit_index() -> dict[str, SkillHits]:
    return _index(_index_version())


@dataclass(frozen=True, slots=True)
class AbilityProfile:
    ability_id: str
    type: str
    type_name: str
    name: str
    damage_stats: tuple[HitGroup, ...]
    figures: dict[str, tuple[float, ...]]
    additional: tuple[HitGroup, ...]


def load_ability_profiles(char_id: str) -> dict[str, AbilityProfile]:
    path = _CHAR_DATA_PATH / f"{char_id}.json"
    if not path.exists():
        return {}
    return _profiles(char_id, path.stat().st_mtime_ns, _index_version())


@lru_cache(maxsize=64)
def _profiles(char_id: str, _modified: int, version: tuple[int, int] | None) -> dict[str, AbilityProfile]:
    raw = RawCharData.model_validate_json((_CHAR_DATA_PATH / f"{char_id}.json").read_bytes())
    index = _index(version)
    profiles: dict[str, AbilityProfile] = {}
    for ability in raw.abilities:
        key = ability.id.lower()
        if ability.type not in BATTLE_TYPES or key not in index or stat_signature(ability) != index[key].signature:
            continue
        profiles[key] = AbilityProfile(
            ability_id=ability.id,
            type=ability.type,
            type_name=ability.type_name,
            name=ability.name,
            damage_stats=index[key].groups,
            figures=index[key].figures,
            additional=index[key].additional,
        )
    return profiles
