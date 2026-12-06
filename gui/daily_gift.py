"""Fixed-position recognition helpers for the Daily Gift shop flow."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from gui.screen_state import ScreenState, screen_state_vision


class DailyGiftVision:
    def __init__(self, image_dir: Path):
        self.image_dir = Path(image_dir)
        self.shop_bang = self._dynamic_variants(self._read("daily_gift_shop_bang.png"))
        self.shop_marker = self._read("daily_gift_shop_marker.png")
        self.product_bang = self._dynamic_variants(
            self._read("daily_gift_product_bang.png")
        )
        self.special_tabs = (
            self._read("daily_gift_special_tab.png"),
            self._read("daily_gift_special_tab_selected.png"),
        )
        self.gift_item = self._read("daily_gift_item.jpg")
        self.buy_label = self._read("daily_gift_buy_label.png")
        self.free_badge = self._read("daily_gift_free.png")
        self.reward_get = self._read("daily_reward_get.png")

    def _read(self, name: str) -> np.ndarray:
        image = cv2.imread(str(self.image_dir / name))
        if image is None:
            raise RuntimeError(f"无法读取每日赠礼识别素材：{name}")
        return image

    @staticmethod
    def _match(image: np.ndarray, template: np.ndarray, roi, threshold):
        x0, y0, width, height = roi
        search = image[y0 : y0 + height, x0 : x0 + width]
        if search.shape[0] < template.shape[0] or search.shape[1] < template.shape[1]:
            return None
        result = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(result)
        if score < threshold:
            return None
        center = (
            x0 + location[0] + template.shape[1] // 2,
            y0 + location[1] + template.shape[0] // 2,
        )
        return center, float(score)

    @staticmethod
    def _dynamic_variants(template: np.ndarray) -> list[np.ndarray]:
        """Build variants for yellow/black alerts that wobble while visible."""
        variants = []
        for scale in (0.94, 1.0, 1.06):
            scaled = cv2.resize(
                template, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR
            )
            height, width = scaled.shape[:2]
            center = ((width - 1) / 2, (height - 1) / 2)
            for angle in (-10, -5, 0, 5, 10):
                matrix = cv2.getRotationMatrix2D(center, angle, 1)
                variants.append(
                    cv2.warpAffine(
                        scaled,
                        matrix,
                        (width, height),
                        flags=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE,
                    )
                )
        return variants

    @classmethod
    def _match_dynamic(cls, image: np.ndarray, variants, roi, threshold):
        best = None
        for template in variants:
            match = cls._match(image, template, roi, threshold)
            if match is not None and (best is None or match[1] > best[1]):
                best = match
        return best

    def is_main_menu(self, image: np.ndarray) -> bool:
        return screen_state_vision().classify(image) == ScreenState.MAIN

    def match_shop_alert(self, image: np.ndarray):
        # Match only the yellow/black exclamation mark. The shop lettering is
        # still visible after the reward is claimed and must not count.
        return self._match_dynamic(image, self.shop_bang, (230, 0, 160, 130), 0.66)

    def is_shop_home(self, image: np.ndarray) -> bool:
        return self._match(image, self.shop_marker, (0, 40, 350, 160), 0.82) is not None

    def match_product_alert(self, image: np.ndarray):
        return self._match_dynamic(image, self.product_bang, (40, 250, 160, 170), 0.64)

    def match_special_tab(self, image: np.ndarray):
        # Match the words within the tab strip, independent of tab order or alerts.
        return self._match_dynamic(image, self.special_tabs, (340, 80, 655, 65), 0.92)

    def match_gift_item(self, image: np.ndarray):
        return self._match(image, self.gift_item, (150, 130, 380, 310), 0.78)

    def match_buy_button(self, image: np.ndarray):
        if self._match(image, self.free_badge, (898, 518, 131, 90), 0.90) is None:
            return None
        return self._match(image, self.buy_label, (805, 558, 225, 125), 0.90)

    def match_reward_get(self, image: np.ndarray):
        height, width = image.shape[:2]
        return self._match(image, self.reward_get, (0, 0, width, height), 0.72)
