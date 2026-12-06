"""Regression against actual 1280x720 battle and result screenshots."""

import unittest
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np

from gui.backend import Backend
from gui.paths import BUILTIN_RESOURCE
from gui.screen_state import ScreenState, screen_state_vision
from gui.stamina import StaminaVision
from gui.stamina_battle import StaminaBattleVision

DATA = Path(__file__).parent / "data"


def frame(name):
    image = cv2.imread(str(DATA / name))
    if image is None:
        raise FileNotFoundError(name)
    return image


class StaminaBattleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vision = StaminaBattleVision(BUILTIN_RESOURCE / "image")

    def test_four_battle_icons_and_three_speeds(self):
        for speed in (1, 2, 3):
            with self.subTest(speed=speed):
                image = frame(f"battle_speed_x{speed}_live.png")
                self.assertTrue(self.vision.is_battle(image))
                self.assertEqual(self.vision.speed_multiplier(image), speed)
                self.assertEqual(
                    screen_state_vision().classify(image),
                    ScreenState.BATTLE_ACTIVE,
                )

    def test_pause_confirm_defeat_and_continue_are_distinct(self):
        confirm = frame("battle_retreat_confirm_live.png")
        defeat = frame("battle_defeat_live.png")
        self.assertTrue(self.vision.is_retreat_confirm(confirm))
        self.assertFalse(self.vision.has_continue_prompt(confirm))
        self.assertEqual(
            screen_state_vision().classify(confirm),
            ScreenState.BATTLE_RETREAT_CONFIRM,
        )
        self.assertTrue(self.vision.has_continue_prompt(defeat))
        self.assertEqual(
            screen_state_vision().classify(defeat),
            ScreenState.BATTLE_DEFEAT,
        )

    def test_android_boot_and_launcher_are_not_game_pages(self):
        classifier = screen_state_vision()
        self.assertEqual(
            classifier.classify(frame("android_booting_live.png")),
            ScreenState.ANDROID_BOOTING,
        )
        self.assertEqual(
            classifier.classify(frame("wakeup_android_home.png")),
            ScreenState.ANDROID_HOME,
        )

    def test_claim_animation_reward_and_popup(self):
        claim = frame("battle_claim_live.png")
        animation = frame("battle_claim_animation_live.png")
        reward = frame("battle_reward_live.png")
        popup = frame("battle_reward_popup_live.png")
        self.assertTrue(self.vision.is_claim(claim))
        self.assertEqual(
            self.vision.claim_count(
                [
                    {
                        "text": "1",
                        "score": 0.741421,
                    }
                ]
            ),
            1,
        )
        self.assertTrue(self.vision.has_claim_skip(animation))
        self.assertTrue(self.vision.is_reward(reward))
        self.assertFalse(self.vision.is_reward_popup(reward))
        self.assertTrue(self.vision.is_reward_popup(popup))
        self.assertEqual(
            screen_state_vision().classify(popup),
            ScreenState.BATTLE_REWARD_DETAIL,
        )

    def test_reward_result_exits_before_any_escape(self):
        backend = Backend()
        reward = frame("battle_reward_live.png")
        returned = [
            frame("stamina_tertiary_live.png"),
            frame("stamina_secondary.png"),
            frame("stamina_materials.png"),
        ]
        actions = []
        backend._click = Mock(side_effect=lambda *args: actions.append("exit"))
        backend._key = Mock(side_effect=lambda *args: actions.append("escape"))
        backend._wait_for_screen = Mock(side_effect=returned)
        cancel = object()
        backend._exit_reward_to_catalogue(Mock(), self.vision, reward, cancel)
        self.assertEqual(actions, ["exit", "escape", "escape"])
        backend._click.assert_called_once_with(*self.vision.REWARD_EXIT, cancel)

    def test_persona_reward_exits_directly_to_catalogue(self):
        backend = Backend()
        reward = frame("battle_reward_live.png")
        backend._click = Mock()
        backend._key = Mock()
        backend._wait_for_screen = Mock(
            side_effect=[
                frame("stamina_tertiary_live.png"),
                frame("stamina_materials.png"),
            ]
        )
        cancel = object()
        backend._exit_reward_to_catalogue(
            Mock(), self.vision, reward, cancel, category="personas"
        )
        backend._click.assert_called_once_with(*self.vision.REWARD_EXIT, cancel)
        backend._key.assert_called_once_with(4, cancel)

    def test_fast_battle_can_reach_claim_before_first_poll(self):
        backend = Backend()
        claim = frame("battle_claim_live.png")
        backend._screen = Mock(return_value=claim)
        log = Mock()
        self.assertIs(backend._wait_for_battle_claim(self.vision, object(), log), claim)
        log.assert_called_once_with("战斗结束较快，首次稳定画面已是领奖次数页")

    def test_persona_reward_popup_may_not_show_owned_count(self):
        self.assertTrue(
            self.vision.is_reward_popup(frame("persona_reward_popup_live.jpg"))
        )
        result = [
            {"text": "杰克灯笼", "score": 0.999, "box": [589, 254, 78, 31]},
            {"text": "人格面具", "score": 0.999, "box": [590, 289, 73, 23]},
        ]
        self.assertIsNone(self.vision.reward_popup_owned(result, "杰克灯笼"))
        self.assertEqual(
            self.vision.reward_popup_owned(
                result + [{"text": "拥有: 6", "score": 0.9, "box": [500, 350, 80, 20]}],
                "杰克灯笼",
            ),
            6,
        )

    def test_claimed_stamina_reads_only_digits_before_slash(self):
        header = frame("stamina_55_header_live.png")
        catalogue = np.zeros((720, 1280, 3), dtype=np.uint8)
        catalogue[0:75, 1050:1280] = header
        vision = StaminaVision(BUILTIN_RESOURCE / "image")
        self.assertEqual(vision.read_stamina(catalogue), 55)

    def test_tilted_reward_rows_allow_unique_ocr_glyph_error(self):
        results = [
            {"text": "鸢尾花醇香", "score": 0.93, "box": [236, 302, 89, 25]},
            {"text": "鸢尾花浓香", "score": 0.93, "box": [241, 357, 90, 25]},
            {"text": "莺尾花之香", "score": 0.92, "box": [246, 409, 91, 28]},
            {"text": "魂石", "score": 1.0, "box": [250, 468, 41, 22]},
            {"text": "X1", "score": 1.0, "box": [471, 294, 31, 25]},
            {"text": "X4", "score": 0.98, "box": [475, 347, 34, 28]},
            {"text": "X3", "score": 1.0, "box": [478, 402, 35, 28]},
            {"text": "X1200", "score": 1.0, "box": [465, 453, 69, 32]},
        ]
        names = ("鸢尾花醇香", "鸢尾花浓香", "鸢尾花之香", "魂石")
        rows = self.vision.reward_rows(results, names)
        self.assertEqual([rows[name][0] for name in names], [1, 4, 3, 1200])
        self.assertTrue(all(165 <= rows[name][1][0] <= 180 for name in names))
        without_rare_drop = [
            item for item in results if item["text"] not in ("鸢尾花醇香", "X1")
        ]
        observed = self.vision.reward_rows(without_rare_drop, names)
        self.assertEqual(set(observed), set(names[1:]))


if __name__ == "__main__":
    unittest.main()
