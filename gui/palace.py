"""Recognition helpers for the My Palace daily reward flow."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from gui.screen_state import ScreenState, screen_state_vision


class PalaceVision:
    ROW_CENTERS = (199, 313, 426, 541)

    def __init__(self, image_dir: Path):
        self.image_dir = Path(image_dir)
        self.main_marker = self._read("menu_palace.png")
        self.information = self._read("palace_home_info.png")
        self.residence = self._read("palace_residence_button.png")
        self.residents_title = self._read("palace_residents_title.png")
        self.affinity_claim = self._read("palace_affinity_claim.png")
        self.affinity_zero = self._read("palace_affinity_zero.png")
        self.total_claim = self._read("palace_total_claim.png")
        self.total_zero = self._read("palace_total_zero.png")
        self.reward_get = self._read("daily_reward_get.png")
        self.confirm_yes = self._read("palace_confirm_yes.png")

    def _read(self, name: str) -> np.ndarray:
        image = cv2.imread(str(self.image_dir / name))
        if image is None:
            raise RuntimeError(f"无法读取我的宫殿识别素材：{name}")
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

    def match_palace_entry(self, image: np.ndarray):
        return self._match(image, self.main_marker, (820, 530, 230, 190), 0.72)

    def is_main_menu(self, image: np.ndarray) -> bool:
        return screen_state_vision().classify(image) == ScreenState.MAIN

    def match_information(self, image: np.ndarray):
        return self._match(image, self.information, (1010, 560, 180, 160), 0.70)

    def is_palace_home(self, image: np.ndarray) -> bool:
        return self.match_information(image) is not None

    def match_residence(self, image: np.ndarray):
        return self._match(image, self.residence, (70, 210, 430, 180), 0.72)

    def is_information_screen(self, image: np.ndarray) -> bool:
        return self.match_residence(image) is not None

    def is_residents_screen(self, image: np.ndarray) -> bool:
        return (
            self._match(image, self.residents_title, (280, 0, 430, 160), 0.72)
            is not None
        )

    @staticmethod
    def _digit_components(image: np.ndarray, center_y: int) -> int:
        """Count numeric glyphs in a fixed affinity label (one for 1-9, two for 10)."""
        right = round(516 + 0.132 * center_y)
        roi = image[center_y - 14 : center_y + 14, right - 43 : right - 2]
        if roi.shape[:2] != (28, 41):
            return 0
        # Labels can be white or cyan when selected. Comparing each pixel with
        # the median label background isolates the dark number in both states.
        background = np.median(roi.reshape(-1, 3), axis=0)
        if float(np.max(background)) < 150:
            return 0
        distance = np.linalg.norm(roi.astype(np.float32) - background, axis=2)
        mask = (distance > 75).astype(np.uint8) * 255
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        glyphs = 0
        for index in range(1, count):
            _, _, width, height, area = stats[index]
            if 4 <= width <= 15 and 12 <= height <= 23 and 30 <= area <= 220:
                glyphs += 1
        return glyphs

    def rows_below_level_ten(self, image: np.ndarray) -> list[tuple[int, int]]:
        """Return occupied affinity rows whose displayed level is 1 through 9."""
        if not self.is_residents_screen(image):
            return []
        rows = []
        for center_y in self.ROW_CENTERS:
            if self._digit_components(image, center_y) == 1:
                rows.append((500, center_y))
        return rows

    def match_affinity_claim(self, image: np.ndarray):
        return self._match(image, self.affinity_claim, (950, 520, 310, 190), 0.68)

    def match_affinity_zero(self, image: np.ndarray):
        """Confirm an affinity payout only after its meter reads 0/XXXX."""
        return self._match(image, self.affinity_zero, (900, 390, 360, 150), 0.85)

    def match_total_claim(self, image: np.ndarray):
        return self._match(image, self.total_claim, (1040, 540, 240, 180), 0.68)

    def match_total_zero(self, image: np.ndarray):
        """Confirm the Palace token payout after the displayed amount is 0."""
        return self._match(image, self.total_zero, (880, 540, 400, 160), 0.85)

    def match_reward_get(self, image: np.ndarray):
        height, width = image.shape[:2]
        return self._match(image, self.reward_get, (0, 0, width, height), 0.72)

    def match_exit_yes(self, image: np.ndarray):
        return self._match(image, self.confirm_yes, (1040, 330, 240, 220), 0.70)
