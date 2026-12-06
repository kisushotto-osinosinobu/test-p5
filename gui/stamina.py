"""Recognition and catalogue data for the stamina spending task."""

from __future__ import annotations

import re
from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np

from gui.screen_state import reward_popup_frame

STAMINA_CATEGORY_NAMES = {
    "materials": "养成材料",
    "personas": "人格面具",
    "revelations": "启示套装",
}

PERSONA_CARDS_BY_TIER = {
    "I": ("背背鬼", "女梦魔", "杰克灯笼", "双角兽", "花魄"),
    "II": ("天使", "斗牛士", "朱雀", "木灵", "欧若博司"),
    "III": ("金鬼", "安祖", "凤凰", "克洛托", "风鬼", "黑软泥怪"),
    "IV": ("增长天王", "荒魂", "佳塔由", "天蛾人", "迦温", "托特", "米特拉斯"),
    "V": ("荼吉尼", "巴古斯", "帕祖祖", "鸠盘茶", "奇稻田姬", "百臂巨人", "基力梅卡拉"),
    "VI": ("黑骑士", "克鲁贝洛斯", "斯尔特", "那伽王", "巴隆"),
    "VII": ("奈比洛斯", "奥伯隆", "狄俄尼索斯", "羽蛇神"),
}

STAMINA_CARDS = {
    "materials": (
        "旖旎香调",
        "装配治艺",
        "灵之参悟",
        "空之宝库",
        "耀之宝库",
        "荣级求索",
        "辎械求索",
        "人格求索",
        "穹星求索",
        "溯香之庭",
        "财路求索",
        "往日回溯",
    ),
    "personas": tuple(
        name for cards in PERSONA_CARDS_BY_TIER.values() for name in cards
    ),
    "revelations": (
        "澄明之语（喜悦 / 反思）",
        "焕新之语（繁荣 / 决绝）",
        "执着之语（沉沦 / 坚韧）",
        "丰收之语（丰饶 / 获得）",
        "蛰伏之语（悦伤 / 改变）",
        "权衡之语（谨慎 / 执着）",
        "君王之语（徒劳 / 失望）",
        "享乐之语（凯旋 / 挫败）",
        "懈怠之语（忧思 / 和解）",
        "本能之语（美德 / 压抑）",
        "和谐之语（欢愉 / 职责）",
        "从容之语（和平 / 干扰）",
        "自然之语（主权 / 转变）",
        "抗争之语（英勇 / 争执）",
        "生机之语（爱 / 奢华）",
        "决胜之语（力量 / 告捷）",
        "羁绊之语（富足 / 真谛）",
    ),
}


def material_catalogue_order(first_slot_text: str) -> tuple[str, ...]:
    """Locate the weekly recall card without assuming whether it was cleared."""
    materials = STAMINA_CARDS["materials"][:-1]
    title = "".join(first_slot_text.split())
    if "往日回溯" in title:
        return ("往日回溯",) + materials
    if "旖旎香调" in title:
        return materials + ("往日回溯",)
    raise ValueError(f"无法确认材料目录首张卡片：{first_slot_text}")


PERSONA_STAMINA_COST_BY_TIER = {
    "I": 30,
    "II": 40,
    "III": 40,
    "IV": 50,
    "V": 50,
    "VI": 60,
    "VII": 60,
}
REVELATION_STAMINA_COST = 40
MATERIAL_STAMINA_COST_BY_CARD = {
    card: cost
    for cards, cost in (
        (("旖旎香调", "装配治艺", "灵之参悟", "空之宝库", "耀之宝库", "穹星求索"), 30),
        (("荣级求索", "辎械求索", "人格求索", "财路求索"), 20),
        (("溯香之庭",), 60),
    )
    for card in cards
}


def _edit_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for row, left_char in enumerate(left, 1):
        current = [row]
        for column, right_char in enumerate(right, 1):
            current.append(
                min(
                    previous[column] + 1,
                    current[column - 1] + 1,
                    previous[column - 1] + (left_char != right_char),
                )
            )
        previous = current
    return previous[-1]


def stamina_title_matches(expected: str, observed: str, candidates) -> bool:
    """Accept a stylized heading only when its closest catalogue name is unique."""
    title = observed.split("·", 1)[0]
    title = re.sub(r"[IVXⅠⅡⅢⅣⅤⅥⅦ]+$", "", "".join(title.split()))
    # Seen on the live 斗牛士 panel: stylized 牛 and 士 become 车 and 土.
    title = {"斗车土": "斗牛士"}.get(title, title)
    names = [name.split("（", 1)[0] for name in candidates]
    distances = {name: _edit_distance(title, name) for name in names}
    target = expected.split("（", 1)[0]
    if target not in distances:
        return False
    distance = distances[target]
    return (
        distance <= (1 if len(target) <= 3 else 2)
        and sum(value == distance for value in distances.values()) == 1
        and distance == min(distances.values())
    )


class StaminaVision:
    """Read the fixed 1280x720 Metaverse and stamina catalogue screens."""

    CATEGORY_POINTS: ClassVar[dict[str, tuple[int, int]]] = {
        "materials": (100, 395),
        "personas": (100, 520),
        "revelations": (110, 640),
    }
    CATEGORY_ROIS: ClassVar[dict[str, tuple[int, int, int, int]]] = {
        "materials": (0, 320, 200, 465),
        "personas": (0, 445, 200, 590),
        "revelations": (0, 565, 200, 720),
    }
    PERSONA_TIER_POINTS: ClassVar[dict[str, tuple[int, int]]] = {
        "I": (590, 105),
        "II": (680, 105),
        "III": (770, 105),
        "IV": (865, 105),
        "V": (955, 105),
        "VI": (1045, 105),
        "VII": (1135, 105),
    }
    PERSONA_TIER_ROIS: ClassVar[dict[str, tuple[int, int, int, int]]] = {
        "I": (540, 75, 640, 145),
        "II": (630, 75, 730, 145),
        "III": (720, 75, 820, 145),
        "IV": (810, 75, 910, 145),
        "V": (900, 75, 1000, 145),
        "VI": (990, 75, 1090, 145),
        "VII": (1080, 75, 1180, 145),
    }
    CARD_CENTERS = (
        (330, 390),
        (535, 390),
        (740, 390),
        (945, 390),
        (1150, 390),
    )
    REWARD_CENTERS = (
        (730, 205),
        (855, 190),
        (980, 175),
        (1105, 160),
    )

    def __init__(self, image_dir: Path):
        self.image_dir = Path(image_dir)
        self.menu_metaverse = self._read("menu_metaverse.png")
        self.realm_entry = self._read("stamina_realm_entry.png")
        self.cap_240 = self._read("stamina_cap_240.png")
        self.level_selected = self._read("stamina_level_selected.png")
        self.tertiary_marker = self._read("stamina_tertiary_marker.png")
        self.ready = self._read("stamina_ready.png")
        self.reward_detail = self._read("stamina_reward_detail.png")
        self.material_titles = tuple(
            self._read(f"material_card_title_{index:02d}.png") for index in range(11)
        )
        self.digits = {}
        for digit in "0123456789":
            candidates = (
                self.image_dir / f"stamina_digit_{digit}.png",
                self.image_dir / f"city_action_digit_{digit}.png",
                self.image_dir / f"city_digit_{digit}.png",
            )
            self.digits[digit] = next(
                (
                    image
                    for path in candidates
                    if path.is_file()
                    and (image := cv2.imread(str(path), 0)) is not None
                ),
                None,
            )
        if any(image is None for image in self.digits.values()):
            raise RuntimeError("无法读取体力数字识别素材")
        self.cost_digits = {
            digit: cv2.imread(
                str(
                    self.image_dir
                    / (
                        "stamina_cost_digit_6.png"
                        if digit == "6"
                        else f"city_digit_{digit}.png"
                    )
                ),
                0,
            )
            for digit in "0123456789"
        }
        if any(image is None for image in self.cost_digits.values()):
            raise RuntimeError("无法读取单次体力消耗数字素材")

    def _read(self, name: str) -> np.ndarray:
        image = cv2.imread(str(self.image_dir / name))
        if image is None:
            raise RuntimeError(f"无法读取体力消耗识别素材：{name}")
        return image

    @staticmethod
    def _match(image: np.ndarray, template: np.ndarray, roi, threshold=0.72):
        x0, y0, width, height = roi
        search = image[y0 : y0 + height, x0 : x0 + width]
        if search.shape[0] < template.shape[0] or search.shape[1] < template.shape[1]:
            return None
        result = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(result)
        if score < threshold:
            return None
        return (
            (
                x0 + location[0] + template.shape[1] // 2,
                y0 + location[1] + template.shape[0] // 2,
            ),
            float(score),
        )

    def match_metaverse_entry(self, image: np.ndarray):
        return self._match(image, self.menu_metaverse, (1030, 485, 250, 235), 0.70)

    def match_realm_entry(self, image: np.ndarray):
        return self._match(image, self.realm_entry, (70, 250, 430, 150), 0.82)

    def is_stamina_screen(self, image: np.ndarray) -> bool:
        return self._match(image, self.cap_240, (1120, 10, 130, 70), 0.86) is not None

    @staticmethod
    def _cyan_pixels(image: np.ndarray, roi) -> int:
        x0, y0, x1, y1 = roi
        hsv = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
        hue, saturation, value = cv2.split(hsv)
        return int(
            np.sum((hue >= 85) & (hue <= 115) & (saturation > 130) & (value > 130))
        )

    def selected_category(self, image: np.ndarray) -> str | None:
        counts = {
            name: self._cyan_pixels(image, roi)
            for name, roi in self.CATEGORY_ROIS.items()
        }
        name = max(counts, key=counts.get)
        return name if counts[name] >= 3000 else None

    def selected_persona_tier(self, image: np.ndarray) -> str | None:
        counts = {
            name: self._cyan_pixels(image, roi)
            for name, roi in self.PERSONA_TIER_ROIS.items()
        }
        name = max(counts, key=counts.get)
        return name if counts[name] >= 1200 else None

    def read_stamina(self, image: np.ndarray) -> int | None:
        if not self.is_stamina_screen(image):
            return None
        gray = cv2.cvtColor(image[20:62, 1130:1225], cv2.COLOR_BGR2GRAY)
        mask = (gray > 170).astype(np.uint8) * 255
        _count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        components = []
        for x, y, width, height, area in stats[1:]:
            if 3 <= width <= 12 and 14 <= height <= 17 and area >= 15:
                components.append(
                    (x, y, width, height, area, mask[y : y + height, x : x + width])
                )
        components.sort(key=lambda item: item[0])
        value = []
        suffix = []
        after_slash = False
        for _, _, width, _, area, glyph in components:
            if width <= 6 and area <= 29 and value and not after_slash:
                after_slash = True
                continue
            normalized = cv2.resize(glyph, (16, 24), interpolation=cv2.INTER_NEAREST)
            scores = {
                digit: float(np.mean(normalized != template))
                for digit, template in self.digits.items()
            }
            (suffix if after_slash else value).append(min(scores, key=scores.get))
        if not value or "".join(suffix) != "240":
            return None
        return int("".join(value))

    def match_selected_level(self, image: np.ndarray):
        return self._match(image, self.level_selected, (80, 100, 450, 560), 0.82)

    def is_secondary_screen(self, image: np.ndarray) -> bool:
        return self.match_selected_level(image) is not None

    def is_tertiary_screen(self, image: np.ndarray) -> bool:
        marker = self._match(image, self.tertiary_marker, (500, 175, 220, 125), 0.75)
        ready = self.match_ready(image)
        return marker is not None and ready is not None

    def material_title_score(self, image: np.ndarray, index: int) -> float:
        """Compare the fixed card heading, independent of reward icons."""
        region = image[75:160, 555:865]
        template = self.material_titles[index]
        if region.shape != template.shape:
            return 0.0
        return float(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)[0, 0])

    def match_ready(self, image: np.ndarray):
        return self._match(image, self.ready, (950, 520, 310, 180), 0.80)

    def is_reward_detail(self, image: np.ndarray) -> bool:
        return self._match(
            image, self.reward_detail, (410, 330, 270, 150), 0.70
        ) is not None or reward_popup_frame(image)

    @staticmethod
    def _red_pixels(image: np.ndarray, roi) -> int:
        x0, y0, x1, y1 = roi
        hsv = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
        hue, saturation, value = cv2.split(hsv)
        return int(
            np.sum(((hue < 10) | (hue > 170)) & (saturation > 120) & (value > 100))
        )

    def has_page_arrow(self, image: np.ndarray, direction: str) -> bool:
        roi = (1225, 335, 1280, 440) if direction == "right" else (170, 350, 225, 470)
        return self._red_pixels(image, roi) >= 120

    @staticmethod
    def page_arrow_point(direction: str) -> tuple[int, int]:
        return (1250, 385) if direction == "right" else (198, 415)

    def quick_clear_enabled(self, image: np.ndarray) -> bool:
        return self._red_pixels(image, (940, 550, 975, 590)) >= 80

    def quick_clear_state(self, image: np.ndarray) -> int:
        """0 unavailable, 1 available and off, 2 red checkmark selected."""
        if self.quick_clear_enabled(image):
            return 2
        crop = image[559:585, 941:970]
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        white = int(np.count_nonzero((hsv[:, :, 1] < 70) & (hsv[:, :, 2] > 180)))
        return 1 if white >= 250 else 0

    @staticmethod
    def quick_clear_point() -> tuple[int, int]:
        return 956, 570

    def reward_icons(self, image: np.ndarray) -> list[tuple[int, tuple[int, int], str]]:
        icons = []
        for index, (x, y) in enumerate(self.REWARD_CENTERS):
            crop = image[y - 42 : y + 42, x - 58 : x + 58]
            hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
            _, saturation, value = cv2.split(hsv)
            if int(np.sum((saturation > 80) & (value > 80))) < 450:
                continue
            small = cv2.resize(crop, (8, 8), interpolation=cv2.INTER_AREA)
            fingerprint = f"{int(np.mean(small[:, :, 0])):02x}{int(np.mean(small[:, :, 1])):02x}{int(np.mean(small[:, :, 2])):02x}"
            icons.append((index, (x, y), fingerprint))
        return icons

    def read_stamina_cost(self, image: np.ndarray) -> int | None:
        gray = cv2.cvtColor(image[667:697, 1155:1190], cv2.COLOR_BGR2GRAY)
        mask = (gray < 80).astype(np.uint8) * 255
        _count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        value = []
        for x, y, width, height, area in sorted(
            stats[1:].tolist(), key=lambda item: item[0]
        ):
            if not (8 <= width <= 14 and 17 <= height <= 23 and area >= 60):
                continue
            glyph = mask[y : y + height, x : x + width]
            normalized = cv2.resize(glyph, (16, 24), interpolation=cv2.INTER_NEAREST)
            scores = {
                digit: float(np.mean(normalized != template))
                for digit, template in self.cost_digits.items()
            }
            value.append(min(scores, key=scores.get))
        return int("".join(value)) if value else None
