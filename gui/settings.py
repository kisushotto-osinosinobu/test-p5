"""Persist and validate desktop task settings."""

import json
import re
from decimal import Decimal, InvalidOperation

from gui.material_inventory import (
    ADVANCED_MATERIAL_NAMES,
    MATERIAL_CONVERSIONS,
    MATERIAL_NAMES,
)
from gui.paths import BUILTIN_RESOURCE, CONFIG
from gui.stamina import PERSONA_CARDS_BY_TIER, STAMINA_CARDS
from gui.stamina_plan import (
    LEVEL_80_MATERIAL_TARGETS,
    MATERIAL_TARGET_MAX,
    validate_stamina_task_entries,
)


def default_settings():
    city_priority = ["crystal", "affinity", "work", "stats", "club", "divination"]
    personality = {
        name: 1 for name in ("knowledge", "courage", "dexterity", "kindness", "charm")
    }
    return {
        "adb": "",
        "address": "",
        "resource": str(BUILTIN_RESOURCE),
        "custom_tasks": [],
        "selected": ["wakeup"],
        "daily_use_refresh_coupon": False,
        "palace_affinity_count": 4,
        "city_high_reward_multiplier": 1,
        "city_priority": city_priority,
        "city_blacklist": ["movie", "divination"],
        "city_personality_values": personality,
        "city_claim_personality_overflow": True,
        "stamina_category": "materials",
        "stamina_persona_tier": "I",
        "stamina_card": STAMINA_CARDS["materials"][0],
        "stamina_plan_mode": "inventory_keep",
        "stamina_task_entries": [],
        "stamina_task_loop": False,
        "stamina_auto_material_priority": True,
        "material_advanced_mode": True,
        "stamina_advanced_mode": True,
        "stamina_show_material_icons": True,
        "stamina_target_preset_enabled": False,
        "stamina_target_preset": "single_character_80_skill_8",
        "stamina_team_name": "",
        "stamina_claim_runs": 1,
        "stamina_min_remaining": 20,
        "stamina_material_order": list(MATERIAL_NAMES),
        "stamina_material_targets": {name: 0 for name in MATERIAL_NAMES},
        "stamina_advanced_order": list(LEVEL_80_MATERIAL_TARGETS),
        "stamina_advanced_targets": dict(LEVEL_80_MATERIAL_TARGETS),
        "task_error_action": "skip",
        "debug_recognition_overlay": False,
    }


def load_settings(path=CONFIG):
    defaults = default_settings()
    city_priority = defaults["city_priority"]
    personality = defaults["city_personality_values"]
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("设置文件必须为 JSON 对象")
        data["stamina_card"] = {
            "橘施香调": "旖旎香调",
            "装配冶艺": "装配治艺",
            "曜之宝库": "耀之宝库",
            "器械求索": "辎械求索",
            "懒惰之语（忧思 / 和解）": "懈怠之语（忧思 / 和解）",
            "茶吉尼": "荼吉尼",
        }.get(data.get("stamina_card"), data.get("stamina_card"))
        legacy_card = data.get("stamina_card")
        if legacy_card == "满瓶香调":
            data["stamina_card"] = "旖旎香调"
        elif isinstance(legacy_card, str):
            matched = re.fullmatch(r"(I|II|III|IV|V|VI|VII)阶\s*·\s*(.+)", legacy_card)
            if matched:
                data["stamina_persona_tier"] = matched.group(1)
                data["stamina_card"] = matched.group(2)
        for key in ("adb", "address", "resource"):
            if key in data and not isinstance(data[key], str):
                raise ValueError(f"设置字段 {key} 必须为文本")
        for key in ("custom_tasks", "selected"):
            if key in data and (
                not isinstance(data[key], list)
                or not all(isinstance(x, str) for x in data[key])
            ):
                raise ValueError(f"设置字段 {key} 必须为文本列表")
        if "daily_use_refresh_coupon" in data and not isinstance(
            data["daily_use_refresh_coupon"], bool
        ):
            raise ValueError("设置字段 daily_use_refresh_coupon 必须为布尔值")
        if "palace_affinity_count" in data and (
            isinstance(data["palace_affinity_count"], bool)
            or not isinstance(data["palace_affinity_count"], int)
            or not 0 <= data["palace_affinity_count"] <= 4
        ):
            raise ValueError("设置字段 palace_affinity_count 必须为 0 到 4 的整数")
        if "city_high_reward_multiplier" in data and (
            isinstance(data["city_high_reward_multiplier"], bool)
            or data["city_high_reward_multiplier"] not in (1, 3)
        ):
            raise ValueError("设置字段 city_high_reward_multiplier 必须为 1 或 3")
        if "city_priority" in data and (
            not isinstance(data["city_priority"], list)
            or len(data["city_priority"]) != len(city_priority)
            or set(data["city_priority"]) != set(city_priority)
        ):
            raise ValueError(
                "设置字段 city_priority 必须包含全部都市日程分类且不能重复"
            )
        if "city_blacklist" in data and (
            not isinstance(data["city_blacklist"], list)
            or not all(
                item in ("movie", "divination") for item in data["city_blacklist"]
            )
        ):
            raise ValueError("设置字段 city_blacklist 包含未知日程分类")
        if "city_personality_values" in data:
            values = data["city_personality_values"]
            if (
                not isinstance(values, dict)
                or set(values) != set(personality)
                or any(
                    isinstance(value, bool)
                    or not isinstance(value, int)
                    or not 1 <= value <= 20
                    for value in values.values()
                )
            ):
                raise ValueError(
                    "设置字段 city_personality_values 必须包含五项 1 到 20 的整数"
                )
        if "city_claim_personality_overflow" in data and not isinstance(
            data["city_claim_personality_overflow"], bool
        ):
            raise ValueError("设置字段 city_claim_personality_overflow 必须为布尔值")
        if "stamina_category" in data and data["stamina_category"] not in STAMINA_CARDS:
            raise ValueError("设置字段 stamina_category 包含未知体力消耗分类")
        if (
            "stamina_persona_tier" in data
            and data["stamina_persona_tier"] not in PERSONA_CARDS_BY_TIER
        ):
            raise ValueError("设置字段 stamina_persona_tier 必须为 I 到 VII 阶")
        stamina_category = data.get("stamina_category", defaults["stamina_category"])
        stamina_tier = data.get(
            "stamina_persona_tier", defaults["stamina_persona_tier"]
        )
        allowed_stamina_cards = (
            PERSONA_CARDS_BY_TIER[stamina_tier]
            if stamina_category == "personas"
            else STAMINA_CARDS[stamina_category]
        )
        if "stamina_card" in data and data["stamina_card"] not in allowed_stamina_cards:
            raise ValueError("设置字段 stamina_card 不属于所选体力消耗分类")
        if data.get("stamina_plan_mode", "inventory_keep") not in (
            "inventory_keep",
            "task_list",
        ):
            raise ValueError("设置字段 stamina_plan_mode 必须为库存保持或任务模式")
        if "stamina_task_entries" in data:
            validate_stamina_task_entries(data["stamina_task_entries"])
        if "stamina_task_loop" in data and not isinstance(
            data["stamina_task_loop"], bool
        ):
            raise ValueError("设置字段 stamina_task_loop 必须为布尔值")
        if "stamina_auto_material_priority" in data and not isinstance(
            data["stamina_auto_material_priority"], bool
        ):
            raise ValueError("设置字段 stamina_auto_material_priority 必须为布尔值")
        for key in (
            "material_advanced_mode",
            "stamina_advanced_mode",
            "stamina_show_material_icons",
            "stamina_target_preset_enabled",
        ):
            if key in data and not isinstance(data[key], bool):
                raise ValueError(f"设置字段 {key} 必须为布尔值")
        if data.get("stamina_target_preset", "single_character_80_skill_8") != (
            "single_character_80_skill_8"
        ):
            raise ValueError("未知库存保持目标预设")
        if "stamina_team_name" in data and (
            not isinstance(data["stamina_team_name"], str)
            or len(data["stamina_team_name"]) > 40
        ):
            raise ValueError("设置字段 stamina_team_name 必须为 40 字以内文本")
        for key, lower, upper in (
            ("stamina_claim_runs", 1, 99),
            ("stamina_min_remaining", 0, 240),
        ):
            if key in data and (
                isinstance(data[key], bool)
                or not isinstance(data[key], int)
                or not lower <= data[key] <= upper
            ):
                raise ValueError(f"设置字段 {key} 必须为 {lower} 到 {upper} 的整数")
        if "stamina_material_order" in data:
            order = data["stamina_material_order"]
            if (
                not isinstance(order, list)
                or len(order) != len(MATERIAL_NAMES)
                or not all(isinstance(name, str) for name in order)
                or set(order) != set(MATERIAL_NAMES)
            ):
                raise ValueError("材料优先级列表必须包含全部物品且不能重复")
        if "stamina_material_targets" in data:
            targets = data["stamina_material_targets"]
            if (
                not isinstance(targets, dict)
                or set(targets) != set(MATERIAL_NAMES)
                or any(
                    isinstance(value, bool)
                    or not isinstance(value, int)
                    or not 0 <= value <= MATERIAL_TARGET_MAX
                    for value in targets.values()
                )
            ):
                raise ValueError("材料目标必须包含全部物品及非负整数数量")
        if "stamina_advanced_order" in data:
            order = data["stamina_advanced_order"]
            if (
                not isinstance(order, list)
                or len(order) != len(ADVANCED_MATERIAL_NAMES)
                or set(order) != set(ADVANCED_MATERIAL_NAMES)
            ):
                raise ValueError("高级材料优先级列表必须包含全部可显示物品且不能重复")
        if "stamina_advanced_targets" in data:
            targets = data["stamina_advanced_targets"]
            if not isinstance(targets, dict) or set(targets) != set(
                ADVANCED_MATERIAL_NAMES
            ):
                raise ValueError("高级材料目标必须包含全部可显示物品")
            for name, value in targets.items():
                try:
                    decimal = Decimal(str(value))
                except (InvalidOperation, ValueError):
                    raise ValueError(f"高级材料目标数量无效：{name}") from None
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not decimal.is_finite()
                    or not 0 <= decimal <= MATERIAL_TARGET_MAX
                    or (
                        name in MATERIAL_CONVERSIONS
                        and decimal * 100 != int(decimal * 100)
                    )
                    or (name not in MATERIAL_CONVERSIONS and decimal != int(decimal))
                ):
                    raise ValueError(f"高级材料目标数量无效：{name}")
        if "task_error_action" in data and data["task_error_action"] not in (
            "skip",
            "stop",
        ):
            raise ValueError("设置字段 task_error_action 必须为 skip 或 stop")
        if "debug_recognition_overlay" in data and not isinstance(
            data["debug_recognition_overlay"], bool
        ):
            raise ValueError("设置字段 debug_recognition_overlay 必须为布尔值")
        defaults.update({key: data[key] for key in defaults if key in data})
        effective_cards = (
            PERSONA_CARDS_BY_TIER[defaults["stamina_persona_tier"]]
            if defaults["stamina_category"] == "personas"
            else STAMINA_CARDS[defaults["stamina_category"]]
        )
        if defaults["stamina_card"] not in effective_cards:
            defaults["stamina_card"] = effective_cards[0]
    return defaults


def save_settings(data, path=CONFIG):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)
