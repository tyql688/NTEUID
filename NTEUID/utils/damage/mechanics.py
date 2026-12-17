from __future__ import annotations

import re
from dataclasses import replace, dataclass
from collections.abc import Sequence

from .hits import BLACK_BOOK_EFFECT, HitCurve, HitGroup, AbilityProfile
from .models import ScaleStat, PanelStats, BattleConditions, SituationalDamage


@dataclass(frozen=True, slots=True)
class ExtraHit:
    parent: str
    group: HitGroup
    level: int = 1
    replaces: bool = False


@dataclass(frozen=True, slots=True)
class ParsedBuff:
    kind: str
    value: float
    source: str
    text: str
    element: str = ""
    scope: str = ""
    applies_to_owner: bool = True
    is_team: bool = False
    peak_value: float | None = None
    conditional: bool = False
    stacked: bool = False
    stack_key: str = ""
    effect_key: str = ""
    replaces: bool = False
    panel_included: bool = False
    hit: ExtraHit | None = None
    cap: float | None = None


@dataclass(frozen=True, slots=True)
class EnemyDebuff:
    kind: str  # def_reduction / res_reduction
    value: float
    source: str
    text: str
    element: str = ""
    peak_value: float | None = None
    conditional: bool = False


@dataclass(frozen=True, slots=True)
class Resolution:
    buffs: tuple[ParsedBuff, ...] = ()
    enemy: tuple[EnemyDebuff, ...] = ()
    note: str = ""
    variable: str = ""
    keep_stats: bool = False


def panel_effect(buff: ParsedBuff, panel: PanelStats) -> ParsedBuff:
    if buff.kind == "base_atk_dmg" and buff.cap is not None:
        return replace(buff, kind="dmg_pct", value=min(buff.value * panel.base_atk, buff.cap))
    if buff.kind == "atk_pct" and buff.cap is not None and panel.base_atk > 0:
        return replace(buff, value=min(buff.value, buff.cap / panel.base_atk))
    return buff


def situational_damage(
    buffs: Sequence[ParsedBuff], panel: PanelStats, conditions: BattleConditions
) -> tuple[SituationalDamage, ...]:
    rows: list[SituationalDamage] = []
    for buff in buffs:
        if buff.kind == "mark":
            raw = conditions.mark_damage
            rows.append(
                SituationalDamage(
                    "覆纹·追加基础值", f"灵或咒属性实伤 × {buff.value:.0%}", None if raw is None else raw * buff.value
                )
            )
        if buff.kind == "shared" and buff.cap is not None:
            raw = conditions.shared_damage
            limit = panel.hpmax * buff.cap
            actual = None if raw is None else min(limit, raw * buff.value)
            rows.append(SituationalDamage("破灭体验·共享", f"待分摊伤害 × {buff.value:.0%}，上限 {limit:,.0f}", actual))
            rows.append(
                SituationalDamage(
                    "破灭体验·移除", "共享上限减去已承受的共享伤害", None if actual is None else limit - actual
                )
            )
        if buff.kind == "insight":
            raw = conditions.collapse_damage
            rate = buff.peak_value if buff.peak_value is not None else buff.value
            rows.append(
                SituationalDamage(
                    "洞察·每次额外倾陷", f"倾陷基础伤害 × {1 + rate:.0%}", None if raw is None else raw * (1 + rate)
                )
            )
        if buff.kind == "collapse":
            raw = conditions.collapse_damage
            rows.append(
                SituationalDamage(
                    "倾陷·增量", f"倾陷基础伤害 × {buff.value:.0%}", None if raw is None else raw * buff.value
                )
            )
        if buff.kind == "nova" and buff.cap is not None:
            cap = panel.base_atk * buff.cap
            amount = None if conditions.nova_damage is None else min(cap, conditions.nova_damage * buff.value)
            rows.append(SituationalDamage("黯星·心灵结算", f"有效累计伤害 × {buff.value:.0%}，上限 {cap:,.0f}", amount))
        if buff.kind in ("gold_held", "gold_spent"):
            held = buff.kind == "gold_held"
            units = conditions.gold_held if held else conditions.gold_spent
            extra = sum(b.value for b in buffs if b.kind == "gold_bonus")
            rate = buff.value * (1.0 + extra)
            name = "金谷·持有" if held else "金谷·半仓消耗"
            rows.append(
                SituationalDamage(
                    name, f"每个 × {rate:g}，不可暴击，未计敌方减免", None if units is None else rate * units
                )
            )
    return tuple(rows)


class Mechanics:
    """仅用已解锁的说明触发规则，倍率与效果值按所属技能的实际等级读取。"""

    def __init__(
        self,
        char_id: str,
        profiles: dict[str, AbilityProfile],
        levels: dict[str, int],
        sources: Sequence[tuple[str, str]],
        conditions: BattleConditions,
    ) -> None:
        self.char_id = char_id
        self.conditions = conditions
        self.levels = levels
        self.values: dict[str, float] = {}
        self.hits: dict[str, ExtraHit] = {}
        for key, profile in profiles.items():
            if key not in levels:
                continue
            level = levels[key]
            for name, rates in profile.figures.items():
                if len(rates) == 1 or level <= len(rates):
                    self.values[name] = rates[0] if len(rates) == 1 else rates[level - 1]
            for group in profile.additional:
                self.hits[group.name] = ExtraHit(key, group, level)
        self.awaken = "".join(re.sub(r"<[^>]+>", "", raw) for source, raw in sources if source == "觉醒")
        self.suit = "".join(re.sub(r"<[^>]+>", "", raw) for source, raw in sources if source == "套装4件")
        self.names = tuple(
            group.name for key, profile in profiles.items() if key in levels for group in profile.damage_stats
        )

    def resolve(self, source: str, text: str) -> Resolution | None:
        cid, v = self.char_id, self.values
        stat = source == "技能数值"
        skill = source == "技能"
        awaken = source == "觉醒"
        resonance = source == "共鸣"

        def buff(
            kind: str,
            value: float,
            scope: str = "",
            *,
            element: str = "",
            condition: bool = True,
            layers: int = 1,
            team: bool = False,
            cap: float | None = None,
        ) -> ParsedBuff:
            return ParsedBuff(
                kind,
                value,
                source,
                text,
                scope=scope,
                element=element,
                conditional=condition,
                peak_value=value * layers if layers > 1 else None,
                stacked=layers > 1,
                is_team=team,
                cap=cap,
            )

        def proc(name: str, factor: float = 1.0, *, upgrade: bool = False, parent: str = "") -> ParsedBuff:
            hit = replace(self.hits[name], replaces=upgrade, parent=parent or self.hits[name].parent)
            return ParsedBuff("hit", factor, source, text, hit=hit, effect_key="hit:" + name, conditional=not upgrade)

        def applied(*items: ParsedBuff, keep: bool = False) -> Resolution:
            return Resolution(buffs=items, keep_stats=keep)

        if source == "套装4件" and "伤害提升效果变为" in text:
            base = re.search(r"造成的伤害提升\s*(\d+(?:\.\d+)?)%", self.suit)
            target = re.search(r"伤害提升效果变为\s*(\d+(?:\.\d+)?)%", text)
            if base and target:
                return applied(buff("dmg_pct", (float(target[1]) - float(base[1])) / 100))
        if source == "武器" and "黑之书对其造成" in text:
            weapon = re.search(r"装备者\s*(\d+(?:\.\d+)?)%攻击力的暗属性", text)
            if weapon:
                group = HitGroup(
                    name="黑之书·指定目标",
                    source="NULL",
                    scale=ScaleStat.ATK,
                    element="暗",
                    effects=(HitCurve(effect_id=BLACK_BOOK_EFFECT, rates=(float(weapon[1]) / 100,)),),
                )
                return applied(ParsedBuff("hit", 1.0, source, text, hit=ExtraHit("equipment", group), conditional=True))
        if source == "武器" and "附着物伤害提升效果变为" in text:
            rates = re.search(r"附着物伤害提升(\d+(?:\.\d+)?)%.*?效果变为(\d+(?:\.\d+)?)%", text)
            targets = {"1055": "segment:致命玫约|segment:致约清算|segment:追加清算", "1008": "segment:兽牙影刺"}
            if rates and cid in targets:
                scope = targets[cid]
                return applied(
                    buff("dmg_pct", float(rates[1]) / 100, scope, condition=False),
                    buff("dmg_pct", (float(rates[2]) - float(rates[1])) / 100, scope),
                )

        if skill and "黯星" in text and "累计伤害" in text:
            nova = re.search(r"累计伤害(\d+)%的心灵伤害.*?基础攻击力的(\d+)倍", text)
            if nova:
                return Resolution(
                    (buff("nova", float(nova[1]) / 100, cap=float(nova[2])),), variable="需输入符合条件的累计伤害"
                )
        if cid == "1003":
            if awaken and "额外伤害量随目标质量提升" in text and "浮空·质量上限" in self.hits:
                group = self.hits["浮空·质量上限"].group
                return applied(proc("浮空·质量上限", 6.0 / group.effects[0].rates[0]))
            if "不包括早雾" in text and "基础攻击力" in text and "Sagiri_QDamUp_AtkAdd" in v:
                return Resolution(note=f"仅队友获得早雾白值的 {v['Sagiri_QDamUp_AtkAdd']:.0%}，早雾自身不加攻")
            if "浊燃" in text and "受到的持续伤害提升" in text:
                return Resolution(note="只放大目标的持续伤害，早雾当前没有持续伤害条目")
        if cid == "1004":
            if awaken and "「噩梦」的伤害倍率提升" in text and "「噩梦」伤害倍率" in self.hits:
                return applied(proc("「噩梦」伤害倍率", upgrade=True))
            if skill and "失谐" in text and "额外造成400%" in text and "失谐·倾陷追加" in self.hits:
                return applied(proc("失谐·倾陷追加"))
        if cid == "1008":
            if awaken and "附着伤害提高" in text:
                return applied(buff("dmg_pct", 0.02, "segment:兽牙影刺", layers=20))
            if stat and "「兽牙影刺」伤害提升 " in text and "Skia_UltraSkillBuffDamage" in v:
                return applied(buff("dmg_pct", v["Skia_UltraSkillBuffDamage"], "segment:兽牙影刺"))
            if skill and "「兽牙影刺」造成的伤害" in text and "提升10%" in text and "Skia_UltraSkillBuffDamage" in v:
                return Resolution(note="与群犬吠形的兽牙影刺增伤是同一效果")
        if cid == "1010":
            if "追加攻击" in text and "倍率跟随普通攻击" in text:
                name = "权柄·觉醒追加" if awaken else "权柄·环合追加"
                if name in self.hits:
                    return applied(proc(name))
            if stat and "暴击伤害提升" in text and "Nanally_CritDamageUp" in v:
                return applied(buff("crit_dmg", v["Nanally_CritDamageUp"]))
        if cid == "1020" and skill and "全队角色获得基于哈尼娅基础攻击力" in text:
            label = "Haniel_Skill_AtkAdd" if "咕咕子" in text else "Haniel_UltraSkill_AtkAdd"
            if label in v:
                return applied(buff("atk_pct", v[label], team=True))
        if cid == "1020" and skill and "全队角色获得哈尼娅8%基础攻击力" in text:
            return applied(buff("atk_pct", 0.08, team=True, layers=2))
        if cid == "1025" and skill:
            if "技能期间自身防御力提升" in text:
                return Resolution(note="轮转打击按攻击力结算，防御提升不进入直伤")
            if "根据「闪送之力」层数" in text and "Buff_HathorAngerActive_AtkUp" in v:
                return applied(buff("atk_pct", v["Buff_HathorAngerActive_AtkUp"], layers=6))
        if cid == "1036":
            upgraded = "「狩」使残虹自身造成的伤害提升至" in self.awaken
            if stat and "ZankouRealDamUp" in v:
                if "「狩」伤害提升" in text:
                    return applied(
                        buff(
                            "dmg_pct",
                            v["ZankouRealDamUpLv1" if upgraded else "ZankouRealDamUp"],
                            condition=not upgraded,
                        )
                    )
                if "「惑」持续伤害暴击伤害提升" in text:
                    return applied(
                        buff(
                            "crit_dmg",
                            v["ZankouMagicCritDamageUpLv1" if upgraded else "ZankouMagicCritDamageUp"],
                            "segment:蚀心|segment:鸩火",
                            condition=not upgraded,
                            team=True,
                        )
                    )
            if awaken and "「狩」使残虹自身造成的伤害提升至" in text and "ZankouRealDamUp" in v:
                return Resolution(note="替换狩与惑的基础值并转为常驻")
            if awaken and "共享「蓄焰」" in text:
                if "最终伤害提升150%" in self.awaken:
                    return applied(buff("final_dmg_pct", 1.5, "segment:血宴入梦时"))
                return Resolution(note="没有启用提供蓄焰的觉醒")
            if awaken and "全队造成的倾陷伤害提升" in text:
                return Resolution((buff("collapse", 3.0),), variable="需要本次倾陷的基础伤害")
        if cid == "1039":
            if stat and "痛苦让位于狂喜：伤害提升" in text and "FadiaHighQDamUp" in v:
                return applied(buff("dmg_pct", v["FadiaHighQDamUp"], "type:ultraskill"))
            if skill and "全队角色各获得法帝娅10%固有生命上限" in text:
                return applied(buff("hp_pct", 0.10, team=True, layers=5))
            if awaken and "FadiaESkillMaxHPRatioLv2" in v:
                if "承受的伤害比例提升至600%" in text:
                    return Resolution(
                        (buff("shared", v["FadiaESkillTransRatioLv2"], cap=v["FadiaESkillMaxHPRatioLv2"]),),
                        variable="需要单个目标累计待分摊的伤害",
                    )
                if "当「破灭体验」被移除时" in text:
                    return Resolution(note="按共享上限和目标已承受的伤害之差另算移除伤害")
        if cid == "1042":
            if skill and "「浸染」的基础增伤效果提升至30%" in text:
                return applied(buff("dmg_pct", 0.30, element="魂"))
            if (
                skill
                and "发动「极轨终结：恳请众魂安息」后提升全队角色的攻击力" in text
                and "Buff_BlackBird042_Evolve_UltraSkill_AtkUP" in v
            ):
                return applied(buff("atk_pct", v["Buff_BlackBird042_Evolve_UltraSkill_AtkUP"], team=True))
            if stat and "每点「恶意」提升伤害倍率" in text and "Calc_BlackBird_Evolve_ExtraCofe" in v:
                boost = 1.0
                if "消耗「恶意」造成伤害的倍率提升" in self.awaken:
                    boost += v["Calc_BlackBird_Evolve_ExtraCofe_Level3"] / v["Calc_BlackBird_Evolve_ExtraCofe"]
                costs = (
                    ("予尔等之恩泽", "Branch"),
                    ("赐众生之福音", "Branch"),
                    ("灼痕", "AirAttack"),
                    ("生于灾厄", "PerfectEvade"),
                )
                extra = [
                    proc("恶意·祭火每点", boost),
                    *(
                        proc("恶意·" + name, boost * v[f"BlackBird_Evolve_{action}_Malice_Show"])
                        for name, action in costs
                    ),
                ]
                for name, action in (("渡世死焰", "Skill"), ("唯余慈悲", "QTE")):
                    parent = "ga_blackbird_" + action.lower()
                    if parent in self.levels:
                        extra.append(
                            proc("恶意·" + name, boost * v[f"BlackBird_Evolve_{action}_Malice_Show"], parent=parent)
                        )
                if "万火归一」后可消耗所有「恶意」" in self.awaken and "ga_blackbird_ultraskill" in self.levels:
                    extra.append(
                        proc("恶意·万火归一", boost * v["BlackBird042_MaxPotentail"], parent="ga_blackbird_ultraskill")
                    )
                return applied(*extra)
            if awaken and "消耗「恶意」造成伤害的倍率提升" in text and "恶意·祭火每点" in self.hits:
                return Resolution(note="提升恶意的每点倍率，计入恶意追加行")
        if cid == "1044":
            if "「高光时刻」存续期间，持有者伤害增加" in text:
                return applied(buff("dmg_pct", 0.2))
            if "提供25%的召唤物伤害提升" in text:
                return Resolution(note="当前技能没有可绑定的召唤物命中")
            if "护盾" in text and "免疫本次伤害" in text:
                return Resolution(note="致死保护和护盾不产生输出")
        if cid in ("1046", "1051") and awaken and "每1点基础攻击力" in text and "奇零除尽" in text:
            return applied(buff("base_atk_dmg", 0.001, "type:ultraskill", condition=False, cap=0.25))
        if cid == "1054":
            if awaken and "额外造成的倾陷伤害提升15%" in text:
                layers = 2 if "「洞察」后不再移除" in self.awaken else 1
                return Resolution((buff("insight", 0.15, layers=layers),), variable="需要本次洞察触发的倾陷基础伤害")
            if "Daffodill_SkilllDamageUp" in v:
                if stat and "同振：每层伤害值提升" in text:
                    name = (
                        "Daffodill_SkilllDamageUpLv1"
                        if "提升的伤害值变为100%" in self.awaken
                        else "Daffodill_SkilllDamageUp"
                    )
                    return applied(buff("dmg_pct", v[name], "exact:技能倍率|exact:强化技能倍率", layers=2))
                if skill and "每释放一次援护技" in text or awaken and "提升的伤害值变为100%" in text:
                    return Resolution(note="按同振数值表计算两层，觉醒替换每层伤害值")
            if "Daffodill_UltraInsightDamUp" in v:
                if stat and "见此终幕：伤害提升" in text:
                    return applied(buff("dmg_pct", v["Daffodill_UltraInsightDamUp"]))
                if skill and "在此期间自身造成的伤害提高" in text:
                    return Resolution(note="增伤已计入见此终幕的数值条目")
        if cid == "1055":
            if skill and "触发追加清算" in text and "追加清算" in self.hits:
                return applied(proc("追加清算"))
            if awaken and "每次释放技能时受到" in text and "玫约·敌方施法" in self.hits:
                return applied(proc("玫约·敌方施法"))
            if stat and "「致约清算」伤害提升至" in text and "Kuhara_BudBoom_CoefAddUltraSkill" in v:
                return applied(
                    buff("mult_pct", v["Kuhara_BudBoom_CoefAddUltraSkill"] - 1, "exact:「致约清算」伤害倍率")
                )
        if cid == "1057" and stat and "「音域」传导伤害提升" in text and "Skill_Long_DamageUp" in v:
            return applied(buff("dmg_pct", v["Skill_Long_DamageUp"], "segment:弦刃|segment:极限反击"))
        if cid == "1070" and skill and "将受到3次来自海月50%" in text and "黯星结束" in self.hits:
            return applied(proc("黯星结束"))
        if cid == "1071" and skill and "额外持续1秒" in text and "延滞解除" in self.hits:
            bonus = min(3.0, max(0, int(self.conditions.delay_seconds) - 5) * 0.45)
            return applied(proc("延滞解除", 1 + bonus))
        if cid == "1072":
            if skill and "消耗此前积攒的「谐频」" in text and "LinkoSkill_Min_DamageUpGeneralBase" in v:
                return applied(
                    buff(
                        "dmg_pct",
                        v["LinkoSkill_Min_DamageUpGeneralBase"] + 100 * v["LinkoSkill_DamageUpGeneralBase"],
                        "segment:同频合击",
                    )
                )
            if skill and "每额外有一个小贞" in text and "LinkoSkill_Xiaozhen_DamageUpGeneralBase" in v:
                return applied(
                    buff(
                        "dmg_pct",
                        v["LinkoSkill_Xiaozhen_DamageUpGeneralBase"] * self.conditions.extra_partners,
                        "segment:小贞「同频合击」",
                    )
                )
            if skill and "「覆纹」的额外追加攻击伤害基础值提升至30%" in text:
                return Resolution((buff("mark", 0.30),), variable="需要触发覆纹的单次灵或咒属性实伤")
            if skill and "队伍造成的追加攻击伤害提高10%" in text:
                return applied(buff("dmg_pct", 0.10, "segment:同频合击", team=True))
            if stat and "每种负面伤害增伤" in text and "LinkoUltraSkill3_DamageUpGeneralBase" in v:
                return applied(
                    buff("dmg_pct", v["LinkoUltraSkill3_DamageUpGeneralBase"], "exact:爆发伤害倍率", layers=5)
                )
            if awaken and "每次触发「同频合击」时额外造成" in text and "共鸣领域·合击追加" in self.hits:
                return applied(proc("共鸣领域·合击追加"))
        if cid == "1073" and "Chiichan_Coin_DmgUP" in v:
            if awaken and "「金谷」造成的额外光属性异能伤害提高" in text:
                return applied(buff("gold_bonus", v["Chiichan_Coin_DmgUP"]))
            if stat and "每个「金谷」额外伤害值" in text:
                if "消耗每个" in text:
                    return Resolution((buff("gold_spent", v["Chiichan_Loopdmg_Coef"]),), variable="需要半仓本段消耗量")
                return Resolution((buff("gold_held", v["Chiichan_Exdmg_Coef"]),), variable="需要本段持有的金谷数量")
        if cid == "1075" and awaken and "协助攻击1次造成共计200%" in text and "ga_oneiroi_skill" in self.levels:
            sheep = {"gun": "莫尔甫斯", "syringe": "伊刻洛斯", "trumpet": "方塔苏斯"}
            return applied(proc("随机协攻·" + sheep[self.conditions.sheep]))
        if cid == "1075" and skill and "基于伊洛伊基础攻击力" in text and "Oneiroi_Skill_AtkAdd" in v:
            return applied(buff("atk_pct", v["Oneiroi_Skill_AtkAdd"], cap=v["Oneiroi_Skill_AtkAddMax"], team=True))
        if (
            cid == "1075"
            and awaken
            and "「交感性神经系统」效果追加" in text
            and "Calc_Oneiroi_Passive2_AtkAdd_LV4" in v
        ):
            return applied(
                buff(
                    "atk_pct",
                    v["Calc_Oneiroi_Passive2_AtkAdd_LV4"],
                    cap=v["Calc_Oneiroi_Passive2_AtkAddMax_LV4"],
                    team=True,
                )
            )
        if cid == "1076":
            if awaken and "20%「即瞬猛袭」" in text and "即瞬猛袭·追加" in self.hits:
                return applied(proc("即瞬猛袭·追加"))
            if skill and "每次触发都会造成 400%" in text and "盈蓄·范围伤害" in self.hits:
                return applied(proc("盈蓄·范围伤害"), keep=True)
            rage = "segment:惊骇急袭|segment:升腾之赤|segment:天降赤锋|segment:赤红的处决|segment:处决的龙炎|segment:不容喘息"
            if stat and "「升腾之赤」状态伤害提升" in text and "Shinku_Rage_DmgUp" in v:
                return applied(buff("dmg_pct", v["Shinku_Rage_DmgUp"], rage))
            if resonance and "「升腾之赤」持续期间，真红造成的伤害额外提升30%" in text:
                return applied(buff("dmg_pct", 0.30, rage))
        if cid == "1078":
            if awaken and "降低命中目标4%" in text:
                elements = [e for e in ("心灵", "魂") if f"降低命中目标4%{e}" in text]
                return Resolution(
                    enemy=tuple(
                        EnemyDebuff("res_reduction", 0.04, source, text, element=e, peak_value=0.12, conditional=True)
                        for e in elements
                    )
                )
            if awaken and "中每层「凝实情感」造成的伤害倍率提升50%" in text:
                return applied(
                    buff("mult_pct", 0.50, "exact:将军·凝实情感|segment:凝实情感额外伤害倍率", condition=False)
                )
            if awaken and "如果只命中了1个目标" in text and "将军·单目标追加" in self.hits:
                return applied(proc("将军·单目标追加"), proc("心灵的破绽·单目标追加"))
            if awaken and "妮夏伤害提升4%" in text and "Nitsa_Star4_DamageUp" in v:
                return applied(buff("dmg_pct", v["Nitsa_Star4_DamageUp"], layers=5))
            if resonance and "基础伤害倍率" in text:
                return applied(
                    buff(
                        "mult_pct",
                        0.4,
                        "segment:极轨终结：心渊的囚兽|exact:重塑的自我|exact:焕然的决心",
                        condition=False,
                    )
                )
            if skill and "招式开始时获得增益状态根据" in text and "Nitsa_GSkill_AtkUp" in v:
                return applied(buff("atk_pct", v["Nitsa_GSkill_AtkUp"]))
            if skill and "根据当前拥有的所有" in text and "Nitsa_UltraSkill_PsychicallyUp" in v:
                return applied(
                    buff(
                        "res_ignore", v["Nitsa_UltraSkill_PsychicallyUp"], "type:ultraskill", element="心灵", layers=5
                    ),
                    buff("res_ignore", v["Nitsa_UltraSkill_PsycheUp"], "type:ultraskill", element="魂", layers=5),
                )
            if skill and "各对目标怪物额外造成2次600%" in text and "闪将·自身追加" in self.hits:
                return applied(proc("闪将·自身追加"), keep=True)
            if stat and "Nitsa_GSkill_AtkUp" in v:
                if "每层凝实情感额外伤害倍率" in text:
                    return applied(proc("将军·凝实情感", 3))
                if "「将军」：暴击伤害提升" in text:
                    return applied(buff("crit_dmg", v["Nitsa_GSkill_CritDamage"]))
                if "「将军」：心灵伤害提升" in text:
                    return applied(buff("dmg_pct", v["Nitsa_GSkill_DamageUpPsychicallyUp"], element="心灵"))
                if "「心灵的破绽」：魂属性伤害提升" in text:
                    return applied(buff("dmg_pct", v["Nitsa_Hun_PsycheUp"], element="魂", layers=3))
            if stat and "Nitsa_UltraSkill_PsychicallyUp" in v:
                for name in ("焕然的决心", "重塑的自我"):
                    if f"「{name}」每层额外伤害倍率" in text:
                        return applied(proc(name, 5))
        if cid == "1090":
            if skill and "基于曳尔沐自身基础攻击力" in text and "ElymsQAtkUp" in v:
                return applied(
                    buff("atk_pct", v["ElymsQAtkUp"], team=True),
                    buff("dmg_pct", v["ElymsQZhuijiUp"], "segment:追忆", team=True),
                )
            if "ElymsPowerE2CoefModify" in v:
                layers = int(v["Elyms_Buff_Elyms_PowerE2DamUpCnt"]) if "「错视幻觉」可叠加" in self.awaken else 1
                if stat and "每层「错视幻觉」提升" in text:
                    return applied(
                        buff("mult_pct", v["ElymsPowerE2CoefModify"], "exact:「对你说再见」伤害倍率", layers=layers)
                    )
                if resonance and "额外造成1次光属性异能伤害" in text:
                    return applied(proc("对你说再见·共鸣追加", layers))
                if awaken and "本次技能造成的伤害无视目标5%防御" in text:
                    return applied(buff("def_ignore", 0.05, "segment:对你说再见", layers=layers))
            if awaken and "使曳尔沐造成的追加攻击伤害提升25%" in text:
                return applied(buff("dmg_pct", 0.25, "segment:追忆"))
            if stat and "ElymsQAtkUp" in v:
                signal = re.search(r"(中等|强)信号(对群|对单)(终结|追忆)倍率提升", text)
                if signal:
                    strong = signal[1] == "强"
                    memory = signal[3] == "追忆"
                    index = 1 + 4 * memory + 2 * strong + (signal[2] == "对单")
                    name = "追忆" if memory else "一如昨日光景"
                    value = v[f"ElymsXieTongCoefModify{index}"]
                    if self.conditions.signal != (3 if strong else 2):
                        return Resolution(note=f"{signal[1]}信号倍率 +{value:.0%}，与当前档位互斥")
                    return applied(buff("mult_pct", value, f"exact:「{name}」{signal[2]}基础伤害倍率"))
        return None
