"""Reusable labels and bilingual summaries. Project vocabulary lives in profiles."""
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TERMS = {
    "has_ports": "拥有港口", "has_owner": "有所有者", "has_variable": "存在变量",
    "has_global_variable": "存在全局变量", "is_human": "玩家国家", "capital": "首都",
    "religion": "宗教", "religion.group": "宗教组", "government_type": "政体",
    "num_locations": "地点数", "continent": "大洲", "region": "地区", "is_land": "陆地",
    "market": "市场", "any_country": "存在国家", "any_owned_location": "存在自有地点",
    "any_location_in_region": "区域内地点", "any_location_in_sub_continent": "次大陆内地点",
    "any_neighbor_location": "存在相邻地点", "any_market_with_merchants": "有商人的市场",
    "is_produced_in_market": "市场生产", "is_traded_in_market": "市场交易",
    "raw_material": "原料", "is_market_center": "市场中心", "is_subject": "附属国",
    "is_colonial_subject": "殖民附属国", "owner": "所有者", "overlord": "宗主国",
    "current_age_or_later": "所处时代不早于", "age": "时代", "at_war": "处于战争",
    "has_or_had_tag": "当前或曾用国标", "has_estate_privilege": "拥有特权",
    "dynamic_historical_event_fired": "历史事件已发生", "count": "数量", "exists": "存在",
    "location_rank": "地点等级", "is_at_war_with": "交战对象",
    "is_rival_of": "宿敌", "this": "当前对象", "root": "本国", "location": "地点",
    "random_country": "随机国家", "random_owned_location": "随机自有地点",
    "hidden_effect": "隐藏效果", "else": "否则", "if": "若", "else_if": "否则若",
    "save_scope_as": "保存目标", "set_variable": "设置变量", "remove_variable": "移除变量",
    "add_prestige": "威望", "add_stability": "稳定度", "add_legitimacy": "正统性",
    "add_government_power": "政府力量", "add_estate_satisfaction": "阶层满意度",
    "add_casus_belli": "获得宣战理由", "add_gold": "金钱", "change_gold_effect": "金钱倍率",
    "change_societal_value": "社会价值观", "event_illustration_estate_effect": "阶层插画",
    "add_temporary_demand": "临时市场需求", "trigger_event_silently": "静默触发",
    "trigger_event_non_silently": "触发事件", "grant_estate_privilege": "授予特权",
    "revoke_estate_privilege": "撤销特权", "lock_estate_privilege_effect": "锁定特权",
    "add_policy": "实施政策", "clergy_estate": "教士", "burghers_estate": "市民",
    "nobles_estate": "贵族", "peasants_estate": "农民",
    "traditionalist_vs_innovative": "守旧 ↔ 创新", "absolutism_vs_liberalism": "专制 ↔ 自由",
    "individualism_vs_communalism": "个人 ↔ 集体", "outward_vs_inward": "外向 ↔ 内向",
    "mercantilism_vs_free_trade": "重商 ↔ 自由贸易", "spiritualist_vs_humanist": "宗教 ↔ 人文",
    "capital_economy_vs_traditional_economy": "资本经济 ↔ 传统经济",
    "catholic": "天主教", "orthodox": "东正教", "christian": "基督教", "muslim": "伊斯兰教",
    "monarchy": "君主制", "rome": "罗马", "europe": "欧洲", "asia": "亚洲",
    "age_3_discovery": "地理大发现时代", "age_4_reformation": "宗教改革时代",
    "age_5_absolutism": "专制主义时代", "city": "城市", "town": "城镇", "megalopolis": "大都市",
    "rural_settlement": "乡村聚落", "africa": "非洲", "oceania": "大洋洲", "america": "美洲",
    "north_america": "北美洲", "south_america": "南美洲", "sunni": "逊尼派", "shia": "什叶派",
    "age_1_traditions": "传统时代", "age_2_renaissance": "文艺复兴时代", "age_6_revolutions": "革命时代",
    "trigger_event": "触发事件", "change_variable": "更改变量", "construct_building": "建造建筑",
    "add_law": "颁布法律", "add_advance": "获得革新", "add_government_reform": "推行政府改革",
    "yes": "是", "no": "否",
}

def bilingual(fn):
    return {lang: fn(lang) for lang in ("zh", "en")}


class Vocabulary:
    def __init__(self, profile):
        self.labels = {**TERMS, **profile.get("terms", {}), **profile.get("variable_labels", {})}
        self.rules = [(re.compile(r.get("pattern") or r["match"]), r.get("label", r))
                      for r in profile.get("metric_rules", [])]

    def label(self, token, lang):
        key = token.split(":")[-1]
        entry = self.labels.get(token, self.labels.get(key))
        if isinstance(entry, dict):
            entry = entry.get(lang)
        elif lang == "en":
            entry = None
        if entry:
            return str(entry)
        for pattern, labels in self.rules:
            match = pattern.fullmatch(key)
            if match and lang in labels:
                return match.expand(labels[lang]).format(*match.groups(), **match.groupdict())
        return token.replace("_", " ") if lang == "en" else token

    def condition(self, n, lang):
        zh = lang == "zh"
        name = self.label(n.key, lang)
        if n.key in ("NOT", "AND", "OR", "NOR", "limit", "trigger"):
            negative = n.key in ("NOT", "NOR")
            prefix = ("非" if zh else "not ") if negative else ""
            sep = (" 或 " if zh else " or ") if n.key in ("OR", "NOR", "NOT") else (" 且 " if zh else " and ")
            return prefix + "(" + sep.join(self.condition(c, lang) for c in n.children) + ")"
        if n.children:
            return name + " (" + " · ".join(self.condition(c, lang) for c in n.children) + ")"
        if n.value == "yes" and n.op == "=":
            return name
        return f"{name} {n.op} {self.label(n.value, lang)}".strip()

    def conditions(self, node):
        return [bilingual(lambda lang: self.condition(c, lang)) for c in node.children]
