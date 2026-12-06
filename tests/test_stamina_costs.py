"""Regression for live 2026-10-26 stamina headings and weekly card order."""

import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import cv2
import numpy as np

from gui.scheduler import execute_queue
from gui.stamina import (
    PERSONA_CARDS_BY_TIER,
    STAMINA_CARDS,
    StaminaVision,
    material_catalogue_order,
    stamina_title_matches,
)


class StaminaCostTests(unittest.TestCase):
    def test_live_ready_cost_60_is_not_misread_as_zero(self):
        fixture = cv2.imread(
            str(Path(__file__).parent / "fixtures" / "stamina_cost_60_live.png")
        )
        self.assertIsNotNone(fixture)
        screen = np.full((720, 1280, 3), 255, dtype=np.uint8)
        screen[655:705, 1135:1215] = fixture
        vision = StaminaVision(Path(__file__).parents[1] / "assets/resource/image")
        self.assertEqual(vision.read_stamina_cost(screen), 60)

    def test_audit_task_runs_without_combat_and_verifies_main_menu(self):
        backend, log, preview = Mock(), Mock(), Mock()
        backend.capture.return_value = Path("main.png")
        cancel = Event()
        execute_queue(
            backend,
            [{"id": "stamina_cost_audit", "title": "体力消耗核验", "entry": None}],
            {},
            cancel,
            log,
            preview,
            Mock(),
        )
        backend.run_stamina_cost_audit.assert_called_once_with(cancel, log)
        backend.verify_main_menu_with_escape.assert_called_once_with(cancel, log)
        backend.post_click.assert_not_called()

    def test_weekly_recall_moves_between_first_and_last_slot(self):
        reset = material_catalogue_order("往日 回溯")
        cleared = material_catalogue_order("旖旎 香调")
        self.assertEqual(reset[0], "往日回溯")
        self.assertEqual(cleared[-1], "往日回溯")
        self.assertEqual(reset[1:], cleared[:-1])
        with self.assertRaises(ValueError):
            material_catalogue_order("未知标题")

    def test_stylized_live_ocr_requires_unique_nearest_title(self):
        cases = (
            ("财路求索", "财赂求索·LV80", STAMINA_CARDS["materials"]),
            ("懈怠之语（忧思 / 和解）", "懈意之语V·LV80", STAMINA_CARDS["revelations"]),
            ("花魄", "花·LV21", PERSONA_CARDS_BY_TIER["I"]),
            ("欧若博司", "欧著博同·LV2112", PERSONA_CARDS_BY_TIER["II"]),
            ("荼吉尼", "荼周尼·LV50ExP125", PERSONA_CARDS_BY_TIER["V"]),
            ("斗牛士", "斗车土·LV21", PERSONA_CARDS_BY_TIER["II"]),
        )
        for expected, observed, candidates in cases:
            with self.subTest(expected=expected):
                self.assertTrue(stamina_title_matches(expected, observed, candidates))
        self.assertFalse(
            stamina_title_matches("斗牛士", "朱雀·LV21", PERSONA_CARDS_BY_TIER["II"])
        )


if __name__ == "__main__":
    unittest.main()
