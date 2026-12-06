"""Inventory-keep plan ordering and settings migration."""

import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from gui.material_inventory import MATERIAL_NAMES
from gui.settings import default_settings, load_settings, save_settings
from gui.stamina_plan import (
    LEVEL_80_MATERIAL_TARGETS,
    MATERIAL_FARM_CARD,
    inventory_keep_plan,
    material_balances,
    next_stamina_task,
    stamina_task_cost,
    validate_stamina_task_entries,
)


class StaminaPlanTests(unittest.TestCase):
    def setUp(self):
        self.balances = {name: 0 for name in MATERIAL_NAMES}
        self.targets = {name: 0 for name in MATERIAL_NAMES}
        self.order = list(MATERIAL_NAMES)

    def test_auto_priority_uses_shortfall_ratio_and_skips_satisfied(self):
        first, second, third = MATERIAL_NAMES[:3]
        self.balances.update({first: 80, second: 20, third: 120})
        self.targets.update({first: 100, second: 100, third: 100})
        manual = inventory_keep_plan(
            self.balances, self.targets, self.order, auto_priority=False
        )
        auto = inventory_keep_plan(
            self.balances, self.targets, self.order, auto_priority=True
        )
        self.assertEqual([need.name for need in manual], [first, second])
        self.assertEqual([need.name for need in auto], [second, first])
        self.assertEqual(auto[0].shortage_ratio, Fraction(4, 5))

    def test_equal_ratio_keeps_manual_order_and_shared_soul_stone_has_card(self):
        first, second = MATERIAL_NAMES[:2]
        self.targets.update({first: 100, second: 50, "魂石": 100})
        self.balances.update({first: 50, second: 25, "魂石": 20})
        self.order = [second, first] + [
            name for name in self.order if name not in (first, second)
        ]
        plan = inventory_keep_plan(self.balances, self.targets, self.order)
        self.assertEqual(plan[0].name, "魂石")
        self.assertEqual(plan[0].card, "财路求索")
        self.assertEqual(MATERIAL_FARM_CARD["魂石"], "财路求索")
        self.assertEqual([plan[1].name, plan[2].name], [second, first])

    def test_incomplete_scan_cannot_be_treated_as_zero_stock(self):
        with self.assertRaises(ValueError):
            material_balances({"items": [{"name": "魂石", "quantity": 0}]})
        with self.assertRaises(ValueError):
            inventory_keep_plan({}, self.targets, self.order)

    def test_settings_default_auto_on_and_round_trip_targets_order(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "desktop.json"
            defaults = default_settings()
            self.assertEqual(defaults["stamina_plan_mode"], "inventory_keep")
            self.assertTrue(defaults["stamina_auto_material_priority"])
            self.assertTrue(defaults["material_advanced_mode"])
            self.assertTrue(defaults["stamina_advanced_mode"])
            self.assertTrue(defaults["stamina_show_material_icons"])
            self.assertFalse(defaults["stamina_target_preset_enabled"])
            self.assertEqual(
                defaults["stamina_target_preset"], "single_character_80_skill_8"
            )
            self.assertEqual(
                defaults["stamina_advanced_targets"], LEVEL_80_MATERIAL_TARGETS
            )
            self.assertTrue(
                all(
                    value == 0
                    for value in defaults["stamina_material_targets"].values()
                )
            )
            defaults["stamina_material_targets"]["魂石"] = 10_000_000
            defaults["stamina_material_order"].reverse()
            defaults["stamina_target_preset_enabled"] = True
            save_settings(defaults, path)
            loaded = load_settings(path)
            self.assertEqual(loaded["stamina_material_targets"]["魂石"], 10_000_000)
            self.assertEqual(
                loaded["stamina_material_order"], defaults["stamina_material_order"]
            )
            self.assertTrue(loaded["stamina_target_preset_enabled"])

    def test_advanced_plan_uses_exact_converted_balance_and_decimal_target(self):
        self.balances.update({"香塔L": 13, "香塔M": 79, "香塔S": 63})
        targets = {name: 0 for name in LEVEL_80_MATERIAL_TARGETS}
        targets["香塔L"] = 50.00
        plan = inventory_keep_plan(
            self.balances, targets, list(targets), advanced_mode=True
        )
        self.assertEqual([need.name for need in plan], ["香塔L"])
        self.assertEqual(plan[0].current, Fraction(139, 3))
        self.assertEqual(plan[0].shortfall, Fraction(11, 3))
        self.assertEqual(plan[0].card, "灵之参悟")

    def test_advanced_settings_validate_decimal_precision(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "desktop.json"
            data = default_settings()
            data["stamina_advanced_targets"]["鸢尾花醇香"] = 50.25
            save_settings(data, path)
            self.assertEqual(
                load_settings(path)["stamina_advanced_targets"]["鸢尾花醇香"],
                50.25,
            )
            data["stamina_advanced_targets"]["鸢尾花醇香"] = 50.001
            save_settings(data, path)
            with self.assertRaises(ValueError):
                load_settings(path)

    def test_task_mode_uses_order_affordability_and_five_claim_cap(self):
        entries = [
            {
                "category": "personas",
                "tier": "VII",
                "card": "羽蛇神",
                "claim_runs": "auto",
                "planned_runs": 99,
            },
            {
                "category": "materials",
                "tier": None,
                "card": "财路求索",
                "claim_runs": "auto",
                "planned_runs": 99,
            },
            {
                "category": "revelations",
                "tier": None,
                "card": "澄明之语（喜悦 / 反思）",
                "claim_runs": 2,
                "planned_runs": 3,
            },
        ]
        self.assertEqual(stamina_task_cost(entries[0]), 60)
        self.assertEqual(stamina_task_cost(entries[1]), 20)
        self.assertEqual(stamina_task_cost(entries[2]), 40)
        self.assertEqual(next_stamina_task(entries, [0, 0, 0], 50), (1, 2))
        self.assertEqual(next_stamina_task(entries, [0, 0, 0], 260), (0, 4))
        self.assertEqual(next_stamina_task(entries, [0, 0, 0], 600), (0, 5))
        self.assertEqual(next_stamina_task(entries, [99, 99, 2], 120), (2, 1))
        self.assertIsNone(next_stamina_task(entries, [0, 0, 0], 19))
        self.assertEqual(
            next_stamina_task(entries, [0, 0, 0], 120, loop=True, cursor=1), (1, 5)
        )
        self.assertEqual(
            next_stamina_task(entries, [0, 0, 0], 120, loop=True, cursor=2), (2, 2)
        )

    def test_task_mode_rejects_invalid_cards_and_round_trips(self):
        entry = {
            "category": "personas",
            "tier": "II",
            "card": "朱雀",
            "claim_runs": "auto",
            "planned_runs": 9999,
        }
        validate_stamina_task_entries([entry])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "desktop.json"
            settings = default_settings()
            settings["stamina_plan_mode"] = "task_list"
            settings["stamina_task_loop"] = True
            settings["stamina_task_entries"] = [entry]
            save_settings(settings, path)
            loaded = load_settings(path)
            self.assertEqual(loaded["stamina_task_entries"], [entry])
            self.assertTrue(loaded["stamina_task_loop"])
            for invalid in (
                {**entry, "tier": "I"},
                {**entry, "claim_runs": 6},
                {**entry, "planned_runs": 0},
                {**entry, "category": "materials", "tier": None, "card": "往日回溯"},
            ):
                settings["stamina_task_entries"] = [invalid]
                save_settings(settings, path)
                with self.assertRaises(ValueError):
                    load_settings(path)


if __name__ == "__main__":
    unittest.main()
