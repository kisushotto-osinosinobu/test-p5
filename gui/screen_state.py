"""Classify game pages from fixed-position visual anchors."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import ClassVar

import cv2
import numpy as np

from gui.paths import BUILTIN_RESOURCE
from gui.stamina_battle import StaminaBattleVision


class ScreenState(StrEnum):
    MAIN = "主界面"
    EXIT_CONFIRM = "退出游戏确认"
    STAMINA_HUB = "异世界导航"
    STAMINA_CATALOGUE = "体力卡片目录"
    STAMINA_SECONDARY = "等级选择"
    STAMINA_TERTIARY = "关卡确认"
    REWARD_DETAIL = "奖励详情"
    BATTLE_PREPARATION = "战斗准备"
    BATTLE_PRESET = "预设阵容"
    BATTLE_ACTIVE = "战斗中"
    BATTLE_CLAIM = "领取次数"
    BATTLE_REWARD = "战斗奖励"
    BATTLE_REWARD_DETAIL = "战斗奖励详情"
    BATTLE_PAUSE = "战斗暂停"
    BATTLE_RETREAT_CONFIRM = "撤退二次确认"
    BATTLE_DEFEAT = "战斗失败"
    CONTINUE_PROMPT = "点击空白继续"
    ANDROID_BOOTING = "模拟器启动中"
    ANDROID_HOME = "模拟器桌面"
    UNKNOWN = "未知或过渡画面"


class ScreenStateVision:
    """Read only; shared icons such as Back, Home and stamina are not anchors."""

    ANCHORS: ClassVar[dict[str, tuple[str, tuple[int, int, int, int]]]] = {
        "exit_prompt": ("game_exit_prompt.png", (430, 260, 430, 180)),
        "exit_cancel": ("game_exit_cancel.png", (820, 320, 330, 230)),
        "sortie": ("stamina_sortie.png", (990, 590, 280, 115)),
        "reward_detail": ("stamina_reward_detail.png", (410, 330, 270, 150)),
        "ready": ("stamina_ready.png", (950, 520, 310, 180)),
        "tertiary": ("stamina_tertiary_marker.png", (500, 175, 220, 125)),
        "level": ("stamina_level_selected.png", (80, 100, 450, 560)),
        "cap": ("stamina_cap_240.png", (1120, 10, 130, 70)),
        "realm": ("stamina_realm_entry.png", (70, 250, 430, 150)),
        "metaverse": ("menu_metaverse.png", (1080, 540, 200, 180)),
        "metaverse_label": ("menu_metaverse_label.png", (1080, 590, 200, 100)),
        "city": ("menu_city.png", (950, 550, 200, 170)),
        "android_booting": ("android_booting_marker.png", (470, 285, 360, 110)),
        "android_home": ("android_launcher_marker.png", (445, 135, 230, 145)),
        "p5x_icon": ("android_p5x_icon.png", (350, 100, 530, 260)),
    }

    def __init__(self):
        self.templates = {}
        for name, (filename, _) in self.ANCHORS.items():
            template = cv2.imread(str(BUILTIN_RESOURCE / "image" / filename))
            if template is None:
                raise RuntimeError(f"无法读取页面状态识别素材：{filename}")
            self.templates[name] = template

    def score(self, image: np.ndarray, name: str) -> float:
        _, (x, y, width, height) = self.ANCHORS[name]
        template = self.templates[name]
        search = image[y : y + height, x : x + width]
        if search.shape[0] < template.shape[0] or search.shape[1] < template.shape[1]:
            return 0.0
        result = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        return float(cv2.minMaxLoc(result)[1])

    def p5x_icon_center(self, image: np.ndarray) -> tuple[int, int] | None:
        _, (x, y, width, height) = self.ANCHORS["p5x_icon"]
        template = self.templates["p5x_icon"]
        scores = cv2.matchTemplate(
            image[y : y + height, x : x + width],
            template,
            cv2.TM_CCOEFF_NORMED,
        )
        _, score, _, point = cv2.minMaxLoc(scores)
        if score < 0.88:
            return None
        return x + point[0] + template.shape[1] // 2, y + point[1] + template.shape[
            0
        ] // 2

    def classify(self, image: np.ndarray) -> ScreenState:
        if (
            self.score(image, "exit_prompt") >= 0.82
            and self.score(image, "exit_cancel") >= 0.82
        ):
            return ScreenState.EXIT_CONFIRM
        if self.score(image, "android_booting") >= 0.85:
            return ScreenState.ANDROID_BOOTING
        if self.p5x_icon_center(image) is not None:
            return ScreenState.ANDROID_HOME
        if self.score(image, "android_home") >= 0.85:
            return ScreenState.ANDROID_HOME
        battle = stamina_battle_vision()
        if battle.is_retreat_confirm(image):
            return ScreenState.BATTLE_RETREAT_CONFIRM
        if battle.is_pause(image):
            return ScreenState.BATTLE_PAUSE
        if battle.is_defeat(image):
            return ScreenState.BATTLE_DEFEAT
        if battle.has_continue_prompt(image):
            return ScreenState.CONTINUE_PROMPT
        if battle.is_reward_popup(image):
            return ScreenState.BATTLE_REWARD_DETAIL
        if battle.is_reward(image):
            return ScreenState.BATTLE_REWARD
        if battle.is_claim(image):
            return ScreenState.BATTLE_CLAIM
        if battle.is_preset(image):
            return ScreenState.BATTLE_PRESET
        if battle.is_battle(image):
            return ScreenState.BATTLE_ACTIVE
        if self.score(image, "sortie") >= 0.84:
            return ScreenState.BATTLE_PREPARATION
        if self.score(image, "ready") >= 0.80 and (
            self.score(image, "reward_detail") >= 0.75 or reward_popup_frame(image)
        ):
            return ScreenState.REWARD_DETAIL
        if self.score(image, "ready") >= 0.80 and self.score(image, "tertiary") >= 0.75:
            return ScreenState.STAMINA_TERTIARY
        if self.score(image, "level") >= 0.82:
            return ScreenState.STAMINA_SECONDARY
        if self.score(image, "cap") >= 0.86:
            return ScreenState.STAMINA_CATALOGUE
        if self.score(image, "realm") >= 0.82:
            return ScreenState.STAMINA_HUB
        if self.score(image, "city") >= 0.80 and (
            self.score(image, "metaverse") >= 0.80
            or self.score(image, "metaverse_label") >= 0.90
        ):
            return ScreenState.MAIN
        return ScreenState.UNKNOWN


@lru_cache(maxsize=1)
def screen_state_vision() -> ScreenStateVision:
    return ScreenStateVision()


@lru_cache(maxsize=1)
def stamina_battle_vision() -> StaminaBattleVision:
    return StaminaBattleVision(BUILTIN_RESOURCE / "image")


def reward_popup_frame(image: np.ndarray) -> bool:
    """Find the tall pale border shared by material and revelation details."""
    hsv = cv2.cvtColor(image[105:605, 426:853], cv2.COLOR_BGR2HSV)
    pale = (hsv[:, :, 1] < 80) & (hsv[:, :, 2] > 140)
    left = int(np.count_nonzero(pale[:, :5]))
    right = int(np.count_nonzero(pale[:, 422:427]))
    return left >= 1800 and right >= 1800
