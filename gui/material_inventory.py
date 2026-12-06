"""Fixed material catalogue and parsing of live reward detail OCR."""

from __future__ import annotations

import json
import re
from datetime import datetime
from fractions import Fraction

from gui.paths import ROOT

# Growth-material order, excluding the weekly recall card.  往日回溯 moves
# between the first and last slot as the weekly task resets or completes.
MATERIAL_CARD_REWARDS = (
    ("旖旎香调", ("鸢尾花醇香", "鸢尾花浓香", "鸢尾花之香")),
    ("装配治艺", ("顶尖矿石", "优质矿石", "粗制矿石")),
    ("灵之参悟", ("香塔L", "香塔M", "香塔S")),
    ("空之宝库", ("不羁纹章·空", "魂石")),
    ("耀之宝库", ("不羁纹章·耀", "魂石")),
    ("荣级求索", ("传记全书", "传记断章", "魂石")),
    ("辎械求索", ("万用零件·大", "万用零件·中", "魂石")),
    ("人格求索", ("人格面具精魄", "人格面具精碎", "魂石")),
    ("穹星求索", ("星辰之铃", "魂石")),
    ("溯香之庭", ("芳香之种", "魂石")),
    ("财路求索", ("魂石",)),
)
MATERIAL_NAMES = tuple(
    dict.fromkeys(name for _, rewards in MATERIAL_CARD_REWARDS for name in rewards)
)
# For three-tier materials, 3 low = 1 middle and 3 middle = 1 high,
# hence 9 low = 1 high.  Keep raw OCR balances for basic mode.
MATERIAL_CONVERSIONS = {
    "鸢尾花醇香": (("鸢尾花浓香", 3), ("鸢尾花之香", 9)),
    "顶尖矿石": (("优质矿石", 3), ("粗制矿石", 9)),
    "香塔L": (("香塔M", 3), ("香塔S", 9)),
    "传记全书": (("传记断章", 4),),
    "万用零件·大": (("万用零件·中", 4),),
    # The live game OCR and existing scans call the lower item 精碎.
    # User-facing 精粹 is an alias for this same inventory item.
    "人格面具精魄": (("人格面具精碎", 4),),
}
CONVERTED_MATERIAL_NAMES = frozenset(
    lower for ingredients in MATERIAL_CONVERSIONS.values() for lower, _ in ingredients
)
ADVANCED_MATERIAL_NAMES = tuple(
    name for name in MATERIAL_NAMES if name not in CONVERTED_MATERIAL_NAMES
)
MATERIAL_INVENTORY_PATH = ROOT / "config" / "material_inventory.json"
MATERIAL_ICON_DIR = ROOT / "config" / "material_icons"


def advanced_material_balances(raw_balances):
    """Show each lower-tier holding once, as a fraction of its top tier."""
    if set(raw_balances) != set(MATERIAL_NAMES):
        raise ValueError("材料背包记录不完整")
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in raw_balances.values()
    ):
        raise ValueError("材料背包包含无效数量")
    return {
        name: Fraction(raw_balances[name])
        + sum(
            (
                Fraction(raw_balances[lower], ratio)
                for lower, ratio in MATERIAL_CONVERSIONS.get(name, ())
            ),
            Fraction(),
        )
        for name in ADVANCED_MATERIAL_NAMES
    }


def display_material_quantity(name, quantity, advanced_mode):
    if advanced_mode and name in MATERIAL_CONVERSIONS:
        return f"{float(quantity):.2f}"
    return str(quantity)


def parse_material_detail(results, expected_name):
    """Return owned amount and name box only for an exact fixed material name."""
    names = [
        item
        for item in results
        if item["text"].replace(" ", "") == expected_name and item["score"] >= 0.75
    ]
    counts = set()
    for item in results:
        match = re.fullmatch(r"拥有\s*[:：]\s*([\d,]+)", item["text"].strip())
        if match and item["score"] >= 0.70:
            counts.add(int(match.group(1).replace(",", "")))
    if len(names) != 1 or len(counts) != 1:
        raise ValueError(f"奖励详情未可靠识别 {expected_name} 的名称和持有数量")
    return counts.pop(), names[0]["box"]


def save_material_inventory(items, cards, path=MATERIAL_INVENTORY_PATH, icon_prefix=""):
    """Publish only a complete scan; duplicate rewards share one balance."""
    if set(items) != set(MATERIAL_NAMES):
        missing = set(MATERIAL_NAMES) - set(items)
        raise ValueError(f"材料扫描不完整：{sorted(missing)}")
    data = {
        "scanned_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "cards": list(cards),
        "items": [
            {
                "name": name,
                "quantity": items[name],
                "icon": f"{icon_prefix}{index:02d}.png",
            }
            for index, name in enumerate(MATERIAL_NAMES)
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)
    return data


def load_material_inventory(path=MATERIAL_INVENTORY_PATH):
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise TypeError("材料背包记录格式无效")
    return data


def update_material_inventory(owned, card, drops, path=MATERIAL_INVENTORY_PATH):
    """Atomically replace verified post-battle owned amounts, preserving icons."""
    data = load_material_inventory(path)
    if data is None or {item.get("name") for item in data["items"]} != set(
        MATERIAL_NAMES
    ):
        raise ValueError("缺少完整材料背包记录，请先运行材料识别")
    if not owned or not set(owned) <= set(MATERIAL_NAMES):
        raise ValueError("结算材料名称无效")
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in owned.values()
    ):
        raise ValueError("结算材料持有数量无效")
    if set(drops) != set(owned) or any(
        isinstance(value, bool) or not isinstance(value, int) or value <= 0
        for value in drops.values()
    ):
        raise ValueError("结算奖励数量无效")
    for item in data["items"]:
        if item["name"] in owned:
            item["quantity"] = owned[item["name"]]
    data["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    data["last_battle"] = {"card": card, "drops": drops}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)
    return data
