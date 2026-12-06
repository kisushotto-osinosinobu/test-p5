"""Pure inventory-keep planning for growth-material stamina spending."""

from dataclasses import dataclass
from fractions import Fraction

from gui.material_inventory import (
    ADVANCED_MATERIAL_NAMES,
    MATERIAL_CARD_REWARDS,
    MATERIAL_CONVERSIONS,
    MATERIAL_NAMES,
    advanced_material_balances,
)
from gui.stamina import (
    MATERIAL_STAMINA_COST_BY_CARD,
    PERSONA_CARDS_BY_TIER,
    PERSONA_STAMINA_COST_BY_TIER,
    REVELATION_STAMINA_COST,
    STAMINA_CARDS,
)

# The dedicated 财路求索 card is the source for 魂石.  All other rewards have
# one source card in the current material catalogue.
MATERIAL_FARM_CARD = {
    name: card for card, rewards in MATERIAL_CARD_REWARDS for name in rewards
}
MATERIAL_TARGET_MAX = 2_147_483_647
LEVEL_80_MATERIAL_TARGETS = {
    "鸢尾花醇香": 50.00,
    "顶尖矿石": 50.00,
    "香塔L": 50.00,
    "传记全书": 346.00,
    "万用零件·大": 308.00,
    "人格面具精魄": 0.00,
    "不羁纹章·空": 0,
    "不羁纹章·耀": 0,
    "星辰之铃": 0,
    "芳香之种": 0,
    "魂石": 1_000_000,
}

TASK_MAX_RUNS = 999_999


def validate_stamina_task_entries(entries: list[dict]) -> None:
    """Reject stale cards and unsafe counts before a task can start."""
    if not isinstance(entries, list):
        raise TypeError("体力任务列表必须为列表")
    for index, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise TypeError(f"第 {index} 项体力任务格式无效")
        category = entry.get("category")
        tier = entry.get("tier")
        card = entry.get("card")
        claim_runs = entry.get("claim_runs")
        planned_runs = entry.get("planned_runs")
        if category not in STAMINA_CARDS:
            raise ValueError(f"第 {index} 项体力任务分类无效")
        if category == "personas":
            if (
                tier not in PERSONA_CARDS_BY_TIER
                or card not in PERSONA_CARDS_BY_TIER[tier]
            ):
                raise ValueError(f"第 {index} 项人格面具阶级或卡片无效")
        elif tier is not None or card not in STAMINA_CARDS[category]:
            raise ValueError(f"第 {index} 项体力任务卡片无效")
        if card == "往日回溯":
            raise ValueError("往日回溯暂未开放自动战斗")
        if claim_runs != "auto" and (
            isinstance(claim_runs, bool)
            or not isinstance(claim_runs, int)
            or not 1 <= claim_runs <= 5
        ):
            raise ValueError(f"第 {index} 项领奖次数必须为 1–5 或自动最大")
        if (
            isinstance(planned_runs, bool)
            or not isinstance(planned_runs, int)
            or not 1 <= planned_runs <= TASK_MAX_RUNS
        ):
            raise ValueError(f"第 {index} 项刷取回数必须为 1–{TASK_MAX_RUNS}")


def stamina_task_cost(entry: dict) -> int:
    category = entry["category"]
    if category == "materials":
        return MATERIAL_STAMINA_COST_BY_CARD[entry["card"]]
    if category == "personas":
        return PERSONA_STAMINA_COST_BY_TIER[entry["tier"]]
    return REVELATION_STAMINA_COST


def next_stamina_task(entries, completed, stamina, *, loop=False, cursor=0):
    """Return (row index, payable claim count), or None if no row can run."""
    validate_stamina_task_entries(entries)
    if len(completed) != len(entries) or any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in completed
    ):
        raise ValueError("体力任务已完成次数无效")
    if isinstance(stamina, bool) or not isinstance(stamina, int) or stamina < 0:
        raise ValueError("当前体力无效")
    if not entries:
        return None
    indices = (
        [(cursor + offset) % len(entries) for offset in range(len(entries))]
        if loop
        else range(len(entries))
    )
    for index in indices:
        entry = entries[index]
        remaining = entry["planned_runs"] - completed[index]
        available = stamina // stamina_task_cost(entry)
        if remaining <= 0 or available == 0:
            continue
        limit = 5 if entry["claim_runs"] == "auto" else entry["claim_runs"]
        return index, min(limit, available, remaining)
    return None


@dataclass(frozen=True)
class MaterialNeed:
    name: str
    card: str
    current: Fraction
    target: Fraction
    shortfall: Fraction
    manual_rank: int

    @property
    def shortage_ratio(self) -> Fraction:
        return Fraction(self.shortfall, self.target)


def material_balances(inventory: dict) -> dict[str, int]:
    """Require a complete, nonnegative material scan before planning."""
    if not isinstance(inventory, dict) or not isinstance(inventory.get("items"), list):
        raise TypeError("请先完成材料识别，再计算体力消耗计划")
    values = {}
    for item in inventory["items"]:
        if not isinstance(item, dict):
            raise TypeError("材料背包记录格式无效")
        name, quantity = item.get("name"), item.get("quantity")
        if name in values or name not in MATERIAL_NAMES:
            raise ValueError(f"材料背包有未知或重复物品：{name}")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
            raise ValueError(f"材料背包数量无效：{name}")
        values[name] = quantity
    if set(values) != set(MATERIAL_NAMES):
        raise ValueError("材料背包记录不完整，请重新执行材料识别")
    return values


def inventory_keep_plan(
    balances: dict[str, int],
    targets: dict,
    manual_order: list[str],
    auto_priority: bool = True,
    advanced_mode: bool = False,
) -> tuple[MaterialNeed, ...]:
    """Return unmet targets, sorted by shortage ratio or saved manual order."""
    if set(balances) != set(MATERIAL_NAMES):
        raise ValueError("材料背包记录不完整")
    names = ADVANCED_MATERIAL_NAMES if advanced_mode else MATERIAL_NAMES
    if set(targets) != set(names):
        raise ValueError("材料目标缺少物品或包含未知物品")
    if (
        not isinstance(manual_order, list)
        or len(manual_order) != len(names)
        or not all(isinstance(name, str) for name in manual_order)
        or set(manual_order) != set(names)
    ):
        raise ValueError("材料优先级列表必须包含全部物品且不能重复")
    if not isinstance(auto_priority, bool):
        raise TypeError("自动材料优先级设置必须为布尔值")
    if advanced_mode:
        balances = advanced_material_balances(balances)
    needs = []
    for rank, name in enumerate(manual_order):
        current, target = balances[name], targets[name]
        if (
            isinstance(current, bool)
            or not isinstance(current, (int, Fraction))
            or current < 0
            or isinstance(target, bool)
            or not isinstance(target, (int, float, Fraction))
        ):
            raise ValueError(f"材料目标或库存数量无效：{name}")
        target = (
            Fraction(str(target)) if isinstance(target, float) else Fraction(target)
        )
        if not 0 <= target <= MATERIAL_TARGET_MAX or (
            (
                advanced_mode
                and name in MATERIAL_CONVERSIONS
                and target * 100 != int(target * 100)
            )
            or (
                (not advanced_mode or name not in MATERIAL_CONVERSIONS)
                and target.denominator != 1
            )
        ):
            raise ValueError(f"材料目标数量无效：{name}")
        if target == 0 or current >= target:
            continue
        needs.append(
            MaterialNeed(
                name=name,
                card=MATERIAL_FARM_CARD[name],
                current=current,
                target=target,
                shortfall=target - current,
                manual_rank=rank,
            )
        )
    if auto_priority:
        needs.sort(key=lambda item: (-item.shortage_ratio, item.manual_rank))
    return tuple(needs)
