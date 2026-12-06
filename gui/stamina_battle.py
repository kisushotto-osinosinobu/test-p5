"""Fixed-position vision for material battles and their reward screens."""

from __future__ import annotations

import re
from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np


class StaminaBattleVision:
    """Classify observed 1280x720 battle pages without relying on the cap icon."""

    ICON_ROIS: ClassVar = {
        "details": (1000, 9, 1071, 62),
        "speed": (1070, 6, 1113, 63),
        "auto_off": (1138, 7, 1198, 64),
        "auto_on": (1138, 7, 1198, 64),
        "pause": (1205, 3, 1263, 66),
    }
    PANEL_ROIS: ClassVar = {
        "preset": (783, 8, 1130, 128),
        "claim": (707, 500, 867, 579),
        "reward": (878, 577, 1022, 689),
        "reward_popup": (412, 201, 468, 267),
        "pause_title": (0, 0, 430, 180),
        "retreat_prompt": (420, 260, 850, 430),
        "defeat": (335, 25, 940, 335),
        "continue": (455, 620, 825, 710),
        "skip": (1090, 0, 1270, 95),
    }
    TEMPLATES: ClassVar = {
        "details": "battle_detail_icon.png",
        "speed": "battle_speed_base_icon.png",
        "auto_off": "battle_auto_static_icon.png",
        "auto_on": "battle_auto_spinning_icon.png",
        "pause": "battle_pause_icon.png",
        "preset": "battle_preset_title.png",
        "claim": "battle_claim_title.png",
        "reward": "battle_reward_exit.png",
        "reward_popup": "battle_reward_popup_corner.png",
        "pause_title": "battle_pause_title.png",
        "retreat_prompt": "battle_retreat_prompt.png",
        "defeat": "battle_defeat_title.png",
        "continue": "screen_continue_prompt.png",
        "skip": "battle_claim_skip.png",
    }
    PRESET_NAME_ROIS = (
        (805, 135, 310, 48),
        (770, 299, 330, 52),
        (735, 463, 345, 54),
    )
    PRESET_ROW_POINTS = ((975, 153), (960, 320), (945, 485))
    PRESET_BUTTON = (1040, 663)
    PRESET_ENTRY = (1164, 46)
    CLAIM_PLUS = (1008, 535)
    CLAIM_CONFIRM = (1105, 630)
    REWARD_EXIT = (941, 641)
    CLAIM_SKIP = (1187, 35)
    AUTO_POINT = (1166, 36)
    SPEED_POINT = (1096, 35)
    PAUSE_POINT = (1234, 33)

    def __init__(self, image_dir: Path):
        self.templates = {}
        for key, filename in self.TEMPLATES.items():
            template = cv2.imread(str(Path(image_dir) / filename))
            if template is None:
                raise RuntimeError(f"无法读取战斗识别素材：{filename}")
            self.templates[key] = template
        self.speed_digits = {}
        for digit in (1, 2, 3):
            path = Path(image_dir) / f"battle_speed_digit_{digit}.png"
            template = cv2.imread(str(path))
            if template is None:
                raise RuntimeError(f"无法读取战斗倍速识别素材：{path.name}")
            self.speed_digits[digit] = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY) > 190

    def score(self, image: np.ndarray, key: str) -> float:
        x0, y0, x1, y1 = self.ICON_ROIS.get(key) or self.PANEL_ROIS[key]
        search = image[y0:y1, x0:x1]
        template = self.templates[key]
        if search.shape[0] < template.shape[0] or search.shape[1] < template.shape[1]:
            return 0.0
        return float(
            cv2.minMaxLoc(cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED))[1]
        )

    def battle_icon_scores(self, image: np.ndarray) -> dict[str, float]:
        scores = {key: self.score(image, key) for key in self.ICON_ROIS}
        return {
            "敌友详情": scores["details"],
            "功能快进": scores["speed"],
            "自动战斗": max(scores["auto_off"], scores["auto_on"]),
            "暂停": scores["pause"],
        }

    def is_battle(self, image: np.ndarray) -> bool:
        scores = self.battle_icon_scores(image)
        return all(
            value >= (0.72 if key == "自动战斗" else 0.77)
            for key, value in scores.items()
        )

    @staticmethod
    def auto_icon_changed(first: np.ndarray, second: np.ndarray) -> bool:
        """The active auto button rotates; an inactive button stays still."""
        x0, y0, x1, y1 = 1145, 14, 1191, 57
        first_gray = cv2.cvtColor(first[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        second_gray = cv2.cvtColor(second[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        first_white = first_gray > 190
        second_white = second_gray > 190
        return float(np.mean(first_white != second_white)) >= 0.10

    def is_preset(self, image: np.ndarray) -> bool:
        return self.score(image, "preset") >= 0.80

    def is_claim(self, image: np.ndarray) -> bool:
        return self.score(image, "claim") >= 0.80

    def is_reward(self, image: np.ndarray) -> bool:
        return self.score(image, "reward") >= 0.80

    def is_reward_popup(self, image: np.ndarray) -> bool:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        left = float(np.mean(gray[220:502, 422:435] > 200))
        right = float(np.mean(gray[220:502, 842:858] > 200))
        return left >= 0.45 and right >= 0.45 and self.is_reward(image)

    def is_pause(self, image: np.ndarray) -> bool:
        return self.score(image, "pause_title") >= 0.82

    def is_retreat_confirm(self, image: np.ndarray) -> bool:
        return self.is_pause(image) and self.score(image, "retreat_prompt") >= 0.82

    def is_defeat(self, image: np.ndarray) -> bool:
        return self.score(image, "defeat") >= 0.82

    def has_continue_prompt(self, image: np.ndarray) -> bool:
        return self.score(image, "continue") >= 0.82

    def has_claim_skip(self, image: np.ndarray) -> bool:
        return self.score(image, "skip") >= 0.82

    @staticmethod
    def claim_count(results) -> int | None:
        values = {
            int(item["text"])
            for item in results
            if item["score"] >= 0.70 and re.fullmatch(r"\d{1,2}", item["text"])
        }
        return values.pop() if len(values) == 1 else None

    @staticmethod
    def reward_popup_owned(results, expected_name: str) -> int | None:
        """Confirm the reward name; persona popups may omit an owned count."""
        names = [
            item
            for item in results
            if item["score"] >= 0.75 and item["text"].replace(" ", "") == expected_name
        ]
        if len(names) != 1:
            raise ValueError(f"奖励详情未可靠识别名称：{expected_name}")
        counts = {
            int(match.group(1).replace(",", ""))
            for item in results
            if item["score"] >= 0.70
            if (match := re.fullmatch(r"拥有\s*[:：]\s*([\d,]+)", item["text"].strip()))
        }
        if len(counts) > 1:
            raise ValueError(f"奖励详情持有数量存在冲突：{expected_name}")
        return counts.pop() if counts else None

    def speed_multiplier(self, image: np.ndarray) -> int | None:
        crop = image[28:49, 1108:1129]
        binary = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) > 190
        # Round-count graphics can overlap the right edge of this region.
        digit = binary[7:21, 7:16]
        scores = sorted(
            (
                (float(np.mean(digit == mask[7:21, 7:16])), value)
                for value, mask in self.speed_digits.items()
            ),
            reverse=True,
        )
        return (
            scores[0][1]
            if scores[0][0] >= 0.93 and (scores[0][0] - scores[1][0] >= 0.045)
            else None
        )

    @staticmethod
    def reward_rows(results, expected_names) -> dict[str, tuple[int, tuple[int, int]]]:
        """Bind every named reward to its xN on the same tilted list row."""
        output = {}
        name_items = [
            item
            for item in results
            if item["score"] >= 0.75
            and 220 <= item["box"][0] <= 390
            and 280 <= item["box"][1] <= 525
            and not re.fullmatch(r"[xX×]\d+", item["text"])
        ]
        if not name_items:
            raise ValueError("结算页未识别到任何材料奖励")
        for item in name_items:
            observed = item["text"].replace(" ", "")
            matches = [name for name in expected_names if name == observed]
            if not matches and len(observed) >= 4 and item["score"] >= 0.85:
                matches = [
                    name
                    for name in expected_names
                    if len(name) == len(observed)
                    and sum(a != b for a, b in zip(observed, name, strict=True)) == 1
                ]
            if len(matches) != 1 or matches[0] in output:
                raise ValueError(f"结算页未可靠识别奖励名称：{observed}")
            name = matches[0]
            box = item["box"]
            cy = box[1] + box[3] // 2
            counts = [
                int(match.group(1))
                for item in results
                if item["score"] >= 0.75
                and abs(item["box"][1] + item["box"][3] // 2 - cy) <= 31
                and (match := re.fullmatch(r"[xX×](\d+)", item["text"]))
            ]
            if len(counts) != 1 or counts[0] <= 0:
                raise ValueError(f"结算页未可靠识别奖励数量：{name}")
            output[name] = counts[0], (max(105, box[0] - 70), cy)
        return output
