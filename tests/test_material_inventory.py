"""Regression for the live material reward screenshots from 2026-10-26."""

import tempfile
import unittest
from pathlib import Path

from gui.material_inventory import (
    ADVANCED_MATERIAL_NAMES,
    MATERIAL_CARD_REWARDS,
    MATERIAL_NAMES,
    advanced_material_balances,
    display_material_quantity,
    parse_material_detail,
    save_material_inventory,
)


class MaterialInventoryTests(unittest.TestCase):
    def test_fixed_scope_excludes_recall_and_merges_soul_stone(self):
        self.assertEqual(len(MATERIAL_CARD_REWARDS), 11)
        self.assertEqual(len(MATERIAL_NAMES), 20)
        self.assertNotIn("往日回溯", [card for card, _ in MATERIAL_CARD_REWARDS])
        self.assertEqual(MATERIAL_NAMES.count("魂石"), 1)

    def test_parse_observed_popup_text_and_eight_digit_balance(self):
        results = [
            {
                "text": "异世界探索获得的神秘石头",
                "score": 1.0,
                "box": [476, 300, 180, 20],
            },
            {"text": "魂石", "score": 1.0, "box": [588, 157, 44, 30]},
            {"text": "货币", "score": 1.0, "box": [588, 190, 44, 20]},
            {"text": "拥有:8019288", "score": 0.958, "box": [740, 195, 87, 20]},
        ]
        self.assertEqual(
            parse_material_detail(results, "魂石"), (8019288, [588, 157, 44, 30])
        )
        with self.assertRaises(ValueError):
            parse_material_detail(results, "不羁纹章·空")

    def test_incomplete_scan_does_not_replace_saved_inventory(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "materials.json"
            path.write_text("old", encoding="utf-8")
            with self.assertRaises(ValueError):
                save_material_inventory({"魂石": 8019288}, [], path)
            self.assertEqual(path.read_text(encoding="utf-8"), "old")

    def test_advanced_conversion_hides_consumed_tiers_and_keeps_other_integers(self):
        raw = {name: 0 for name in MATERIAL_NAMES}
        raw.update(
            {
                "鸢尾花醇香": 58,
                "鸢尾花浓香": 316,
                "鸢尾花之香": 341,
                "顶尖矿石": 35,
                "优质矿石": 247,
                "粗制矿石": 228,
                "香塔L": 13,
                "香塔M": 79,
                "香塔S": 63,
                "传记全书": 440,
                "传记断章": 391,
                "万用零件·大": 4589,
                "万用零件·中": 560,
                "人格面具精魄": 1679,
                "人格面具精碎": 294,
                "魂石": 8019288,
            }
        )
        advanced = advanced_material_balances(raw)
        self.assertEqual(len(advanced), 11)
        self.assertEqual(set(advanced), set(ADVANCED_MATERIAL_NAMES))
        self.assertNotIn("鸢尾花浓香", advanced)
        self.assertEqual(
            display_material_quantity("鸢尾花醇香", advanced["鸢尾花醇香"], True),
            "201.22",
        )
        self.assertEqual(
            display_material_quantity("顶尖矿石", advanced["顶尖矿石"], True), "142.67"
        )
        self.assertEqual(
            display_material_quantity("香塔L", advanced["香塔L"], True), "46.33"
        )
        self.assertEqual(
            display_material_quantity("传记全书", advanced["传记全书"], True), "537.75"
        )
        self.assertEqual(
            display_material_quantity("万用零件·大", advanced["万用零件·大"], True),
            "4729.00",
        )
        self.assertEqual(
            display_material_quantity("人格面具精魄", advanced["人格面具精魄"], True),
            "1752.50",
        )
        self.assertEqual(
            display_material_quantity("魂石", advanced["魂石"], True), "8019288"
        )
        self.assertEqual(raw["鸢尾花浓香"], 316)


if __name__ == "__main__":
    unittest.main()
