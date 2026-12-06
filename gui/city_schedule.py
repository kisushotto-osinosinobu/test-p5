"""Recognition helpers for the City Schedule task."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np


@dataclass(frozen=True)
class ScheduleCard:
    index: int
    center: tuple[int, int]
    kind: str
    completed: bool = False
    rank_max: bool = False
    blacklisted: bool = False


class CityScheduleVision:
    """Read the fixed 1280x720 City Schedule layout.

    The character art changes for every event, so classification intentionally
    uses the small reward area at the left of each card.  A second reward check
    is performed on the confirmation page before the red Go button is clicked.
    """

    CARD_CENTERS = (
        (710, 250),
        (925, 250),
        (1140, 250),
        (710, 465),
        (925, 465),
        (1140, 465),
    )
    PRIORITY: ClassVar = {
        "crystal": 0,
        "affinity": 1,
        "work": 2,
        "stats": 3,
        "club": 4,
        "movie": 5,
        "divination": 6,
    }
    KIND_NAMES: ClassVar = {
        "crystal": "晶珀日程",
        "affinity": "好感度日程",
        "work": "打工日程",
        "stats": "五维日程",
        "club": "社团日程",
        "movie": "看电影日程",
        "divination": "占卜日程",
    }
    DEFAULT_PRIORITY = ("crystal", "affinity", "work", "stats", "club", "divination")
    DEFAULT_BLACKLIST = frozenset(("movie", "divination"))
    PERSONALITY_NAMES: ClassVar = {
        "knowledge": "知识",
        "courage": "勇气",
        "dexterity": "灵巧",
        "kindness": "体贴",
        "charm": "魅力",
    }
    PERSONALITY_ROIS: ClassVar = {
        "knowledge": (735, 35, 230, 130),
        "charm": (460, 210, 250, 150),
        "courage": (980, 200, 240, 160),
        "kindness": (530, 485, 230, 170),
        "dexterity": (850, 485, 240, 175),
    }
    PERSONALITY_VALUE_ROIS: ClassVar = {
        "knowledge": (848, 98, 885, 132),
        "charm": (590, 290, 635, 330),
        "courage": (1082, 290, 1130, 333),
        "kindness": (653, 580, 695, 622),
        "dexterity": (969, 580, 1007, 622),
    }

    def __init__(self, image_dir: Path):
        self.image_dir = Path(image_dir)
        self.menu_city = self._read("menu_city.png")
        self.screen_marker = self._read("city_screen_marker.png")
        self.go = self._read("city_go.png")
        self.completed = self._read("city_completed.png")
        self.rank_max = self._read("city_rank_max.png")
        self.club = self._read("city_club.png")
        self.together = self._read("city_together.png")
        self.blacklist_movie = self._read("city_blacklist_movie.png")
        self.blacklist_movie_confirmation = self._read(
            "city_blacklist_movie_confirmation.png"
        )
        self.movie_category = self._read("city_movie_category.png")
        self.movie_confirmation_art = self._read("city_movie_confirmation_art.png")
        self.divination_tag = self._read("city_divination_tag.png")
        self.divination_confirmation = self._read("city_divination_confirmation.png")
        self.personality_alert = self._read("city_personality_alert.png")
        self.personality_top_alert = self._read("city_personality_top_alert.png")
        self.personality_screen = self._read("city_personality_screen.png")
        self.personality_max = {
            name: self._read(f"city_personality_max_{name}.png")
            for name in self.PERSONALITY_NAMES
        }
        self.personality_overflow = self._read("city_personality_overflow.png")
        self.personality_convert = self._read("city_personality_convert.png")
        self.multiplier_digits = {
            value: self._read(f"city_multiplier_{value}.png") for value in (1, 3)
        }
        self.reward_get = self._read("daily_reward_get.png")
        self.time_templates = {
            "放学后": self._read("city_time_after_school.png"),
            "傍晚": self._read("city_time_evening.png"),
            "夜晚": self._read("city_time_night.png"),
        }
        self.digits = {
            digit: cv2.imread(str(self.image_dir / f"city_digit_{digit}.png"), 0)
            for digit in "0123456789"
        }
        if any(image is None for image in self.digits.values()):
            raise RuntimeError("无法读取都市日程数字识别素材")
        self.action_digits = dict(self.digits)
        for digit in "012346":
            image = cv2.imread(
                str(self.image_dir / f"city_action_digit_{digit}.png"), 0
            )
            if image is not None:
                self.action_digits[digit] = image

    def _read(self, name: str) -> np.ndarray:
        image = cv2.imread(str(self.image_dir / name))
        if image is None:
            raise RuntimeError(f"无法读取都市日程识别素材：{name}")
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

    def match_city_entry(self, image: np.ndarray):
        return self._match(image, self.menu_city, (930, 510, 220, 210), 0.70)

    def match_go(self, image: np.ndarray):
        return self._match(image, self.go, (900, 400, 380, 230), 0.72)

    def is_confirmation(self, image: np.ndarray) -> bool:
        return self.match_go(image) is not None

    def is_schedule_screen(self, image: np.ndarray) -> bool:
        marker = self._match(image, self.screen_marker, (950, 70, 300, 90), 0.78)
        if marker is None or self.is_confirmation(image):
            return False
        # Completed-card details have the same top bar but no six-card grid.
        # The grid contributes many stable white outlines and labels.
        hsv = cv2.cvtColor(image[140:550, 580:1270], cv2.COLOR_BGR2HSV)
        _, saturation, value = cv2.split(hsv)
        grid_white = int(np.sum((saturation < 70) & (value > 180)))
        return grid_white >= 30000

    def multiplier_scores(self, image: np.ndarray) -> dict[int, float]:
        # Use the common label as the anchor, then compare only the numeral.
        label = self.screen_marker[:, :111]
        if self._match(image, label, (980, 84, 126, 44), 0.78) is None:
            return {}
        scores = {}
        for value, template in self.multiplier_digits.items():
            match = self._match(image, template, (1106, 93, 19, 27), -1)
            if match is not None:
                scores[value] = match[1]
        return scores

    def multiplier(self, image: np.ndarray) -> int | None:
        scores = self.multiplier_scores(image)
        if len(scores) != 2:
            return None
        best, other = sorted(scores, key=scores.get, reverse=True)
        if scores[best] < 0.82 or scores[best] - scores[other] < 0.15:
            return None
        return best

    @staticmethod
    def multiplier_toggle() -> tuple[int, int]:
        return 1176, 106

    @staticmethod
    def _components(image: np.ndarray, roi, include_slash=False):
        x0, y0, x1, y1 = roi
        gray = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        mask = (gray > 170).astype(np.uint8) * 255
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        result = []
        minimum_area = 15 if include_slash else 20
        for x, y, width, height, area in stats[1:]:
            if 3 <= width <= 12 and 14 <= height <= 17 and area >= minimum_area:
                result.append(
                    (x, y, width, height, area, mask[y : y + height, x : x + width])
                )
        return sorted(result, key=lambda item: item[0])

    def _read_glyphs(self, components, templates=None, stop_at_slash=False) -> str:
        templates = templates or self.digits
        value = []
        for _, _, width, _, area, glyph in components:
            if stop_at_slash and width <= 5 and area <= 27 and value:
                break  # slash in x/20
            normalized = cv2.resize(glyph, (16, 24), interpolation=cv2.INTER_NEAREST)
            scores = {
                digit: float(np.mean(normalized != template))
                for digit, template in templates.items()
            }
            value.append(min(scores, key=scores.get))
        return "".join(value)

    def read_action_points(self, image: np.ndarray) -> int | None:
        text = self._read_glyphs(
            self._components(image, (1150, 15, 1230, 67), True),
            self.action_digits,
            stop_at_slash=True,
        )
        return int(text) if text else None

    def read_cash(self, image: np.ndarray) -> int | None:
        text = self._read_glyphs(self._components(image, (885, 15, 1050, 67), False))
        return int(text) if len(text) >= 5 else None

    def time_period(self, image: np.ndarray) -> str | None:
        roi = (0, 180, 180, 190)
        best = None
        for name, template in self.time_templates.items():
            match = self._match(image, template, roi, 0.52)
            if match is not None and (best is None or match[1] > best[1]):
                best = name, match[1]
        return best[0] if best else None

    @staticmethod
    def _color_counts(image: np.ndarray, roi) -> dict[str, int]:
        x0, y0, x1, y1 = roi
        hsv = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
        hue, saturation, value = cv2.split(hsv)
        return {
            "purple": int(
                np.sum((hue >= 125) & (hue <= 170) & (saturation > 100) & (value > 90))
            ),
            "green": int(
                np.sum((hue >= 35) & (hue <= 90) & (saturation > 100) & (value > 100))
            ),
            "orange": int(
                np.sum((hue >= 5) & (hue <= 30) & (saturation > 120) & (value > 100))
            ),
            "blue": int(
                np.sum((hue >= 90) & (hue <= 130) & (saturation > 80) & (value > 100))
            ),
            "red": int(
                np.sum(((hue < 10) | (hue > 170)) & (saturation > 120) & (value > 100))
            ),
        }

    def _card_roi(self, center):
        x, y = center
        return x - 135, y - 105, 270, 205

    def _card_match(self, image, template, center, threshold):
        return self._match(image, template, self._card_roi(center), threshold)

    def _card_multiscale_match(self, image, template, center, threshold):
        x0, y0, width, height = self._card_roi(center)
        search = image[y0 : y0 + height, x0 : x0 + width]
        for scale in (0.45, 0.50, 0.55, 0.60, 0.70, 0.80):
            resized = cv2.resize(
                template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA
            )
            if search.shape[0] < resized.shape[0] or search.shape[1] < resized.shape[1]:
                continue
            score = cv2.minMaxLoc(
                cv2.matchTemplate(search, resized, cv2.TM_CCOEFF_NORMED)
            )[1]
            if score >= threshold:
                return True
        return False

    def _classify_card(self, image: np.ndarray, center):
        completed = self._card_match(image, self.completed, center, 0.61) is not None
        rank_max = self._card_match(image, self.rank_max, center, 0.48) is not None
        club = self._card_match(image, self.club, center, 0.65) is not None
        together = self._card_match(image, self.together, center, 0.58) is not None
        movie_blacklisted = (
            self._card_match(image, self.movie_category, center, 0.85) is not None
        )
        divination = self._card_multiscale_match(
            image, self.divination_tag, center, 0.62
        )
        blacklisted = movie_blacklisted or divination
        x, y = center
        reward = self._color_counts(image, (x - 130, y - 85, x - 45, y + 10))
        if movie_blacklisted:
            kind = "movie"
        elif divination:
            kind = "divination"
        elif reward["purple"] >= 150:
            kind = "crystal"
        elif together or rank_max:
            kind = "affinity"
        elif reward["green"] >= 300:
            kind = "work"
        elif club:
            kind = "club"
        else:
            kind = "stats"
        return kind, completed, rank_max, blacklisted

    def classify_cards(
        self,
        image: np.ndarray,
        available_count: int | None = None,
        blacklist_kinds=None,
    ) -> list[ScheduleCard]:
        blacklist_kinds = (
            self.DEFAULT_BLACKLIST if blacklist_kinds is None else set(blacklist_kinds)
        )
        cards = []
        for index, center in enumerate(self.CARD_CENTERS):
            kind, visual_completed, rank_max, _ = self._classify_card(image, center)
            completed = (
                (available_count == 5 and index == 5)
                if available_count is not None
                else visual_completed
            )
            cards.append(
                ScheduleCard(
                    index, center, kind, completed, rank_max, kind in blacklist_kinds
                )
            )
        return cards

    def choose_card(self, image: np.ndarray) -> ScheduleCard | None:
        candidates = [
            card
            for card in self.classify_cards(image)
            if not card.completed
            and not card.blacklisted
            and not (card.kind == "affinity" and card.rank_max)
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda card: (self.PRIORITY[card.kind], card.index))

    def confirmation_kind(self, image: np.ndarray) -> str | None:
        if self.is_movie_confirmation(image):
            return "movie"
        if self.is_divination_confirmation(image):
            return "divination"
        colors = self._color_counts(image, (880, 270, 1170, 370))
        if colors["purple"] >= 500:
            return "crystal"
        if colors["green"] >= 500:
            return "work"
        if colors["blue"] >= 250 and colors["orange"] < 250:
            return "affinity"
        if colors["orange"] >= 250:
            return "stats"
        return "club" if max(colors.values(), default=0) > 60 else None

    def confirmation_matches(self, image: np.ndarray, expected: str) -> bool:
        actual = self.confirmation_kind(image)
        if expected in ("crystal", "work", "affinity"):
            return actual == expected
        # Club and five-stat reward badges vary in shape and secondary colors.
        # They still must yield a recognizable reward signature on this page.
        return actual in (expected, "stats", "club")

    def is_blacklisted_confirmation(
        self, image: np.ndarray, blacklist_kinds=None
    ) -> bool:
        blacklist_kinds = (
            self.DEFAULT_BLACKLIST if blacklist_kinds is None else set(blacklist_kinds)
        )
        return ("movie" in blacklist_kinds and self.is_movie_confirmation(image)) or (
            "divination" in blacklist_kinds and self.is_divination_confirmation(image)
        )

    def is_movie_confirmation(self, image: np.ndarray) -> bool:
        return (
            self._match(image, self.movie_confirmation_art, (550, 150, 300, 300), 0.85)
            is not None
        )

    def is_divination_confirmation(self, image: np.ndarray) -> bool:
        title = self._match(
            image, self.divination_confirmation, (550, 70, 550, 180), 0.78
        )
        tag = self._match(image, self.divination_tag, (650, 300, 250, 200), 0.78)
        return title is not None or tag is not None

    def match_personality_entry_alert(self, image: np.ndarray):
        return self._match(image, self.personality_alert, (1000, 500, 280, 220), 0.72)

    @staticmethod
    def personality_entry_point() -> tuple[int, int]:
        return 1165, 630

    def is_personality_screen(self, image: np.ndarray) -> bool:
        return (
            self._match(image, self.personality_screen, (700, 20, 300, 180), 0.75)
            is not None
        )

    def read_personality_values(
        self, image: np.ndarray, fallback: dict[str, int]
    ) -> dict[str, int]:
        values = {
            name: max(1, min(20, int(fallback.get(name, 1))))
            for name in self.PERSONALITY_NAMES
        }
        for name, template in self.personality_max.items():
            number = self._read_personality_number(
                image, self.PERSONALITY_VALUE_ROIS[name]
            )
            if number is not None:
                values[name] = number
            if self._match(image, template, self.PERSONALITY_ROIS[name], 0.72):
                values[name] = 20
        return values

    def _read_personality_number(self, image: np.ndarray, roi) -> int | None:
        x0, y0, x1, y1 = roi
        gray = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        # Personality numbers are black glyphs on yellow labels.  Reading the
        # rightmost adjacent components avoids the preceding Chinese label.
        mask = (gray < 100).astype(np.uint8) * 255
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        components = []
        for x, y, width, height, area in stats[1:]:
            if 3 <= width <= 12 and 18 <= height <= 25 and area >= 35:
                components.append((x, y, width, height, area))
        if not components:
            return None
        components.sort(key=lambda item: item[0])
        selected = [components[-1]]
        if len(components) >= 2:
            previous, last = components[-2], components[-1]
            gap = last[0] - (previous[0] + previous[2])
            if gap <= 4:
                selected.insert(0, previous)
        digits = []
        for x, y, width, height, _ in selected:
            glyph = cv2.resize(
                mask[y : y + height, x : x + width],
                (16, 24),
                interpolation=cv2.INTER_NEAREST,
            )
            scores = {
                digit: float(np.mean(glyph != template))
                for digit, template in self.action_digits.items()
            }
            digit = min(scores, key=scores.get)
            if scores[digit] > 0.48:
                return None
            digits.append(digit)
        value = int("".join(digits))
        return value if 1 <= value <= 20 else None

    def match_personality_top_alert(self, image: np.ndarray):
        return self._match(image, self.personality_top_alert, (930, 0, 170, 120), 0.72)

    def is_personality_overflow(self, image: np.ndarray) -> bool:
        return (
            self._match(image, self.personality_overflow, (300, 220, 800, 190), 0.75)
            is not None
        )

    def read_personality_overflow_progress(self, image: np.ndarray) -> int | None:
        """Read the fixed white x/200 counter on the overflow dialog."""
        gray = cv2.cvtColor(image[317:337, 932:1011], cv2.COLOR_BGR2GRAY)
        mask = (gray > 180).astype(np.uint8) * 255
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        glyphs = []
        for x, y, width, height, area in stats[1:]:
            if 3 <= width <= 12 and 14 <= height <= 18 and area >= 16:
                glyphs.append(
                    (x + 932, mask[y : y + height, x : x + width], width, area)
                )
        glyphs.sort(key=lambda item: item[0])
        if not 5 <= len(glyphs) <= 8:
            return None
        # The slash moves left when claiming rewards shortens the numerator.
        numerator, slash, denominator = glyphs[:-4], glyphs[-4], glyphs[-3:]
        if slash[2] > 6 or slash[3] > 45:
            return None

        def read_digits(items) -> str | None:
            result = []
            for _, glyph, _, _ in items:
                normalized = cv2.resize(
                    glyph, (16, 24), interpolation=cv2.INTER_NEAREST
                )
                scores = {
                    digit: float(np.mean(normalized != template))
                    for digit, template in self.digits.items()
                }
                digit = min(scores, key=scores.get)
                if scores[digit] > 0.24:
                    return None
                result.append(digit)
            return "".join(result)

        top = read_digits(numerator)
        bottom = read_digits(denominator)
        if top is None or bottom != "200":
            return None
        return int(top)

    def match_personality_convert(self, image: np.ndarray):
        return self._match(image, self.personality_convert, (1000, 300, 280, 260), 0.72)

    def match_reward_get(self, image: np.ndarray):
        height, width = image.shape[:2]
        return self._match(image, self.reward_get, (0, 0, width, height), 0.72)
