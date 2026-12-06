"""Dynamic image recognition helpers for the Daily Commission map."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np


@dataclass(frozen=True)
class CommissionTarget:
    kind: str
    center: tuple[int, int]
    radius: int


@dataclass
class CornerCommission:
    """A physical commission merged across the four camera limits."""

    kind: str
    world_center: tuple[float, float]
    views: dict[str, tuple[int, int]]


@dataclass
class CornerSnapshot:
    """Complete live map inventory, valid until claim or refresh."""

    targets: list[CornerCommission]
    current: np.ndarray
    shifts: dict[str, tuple[float, float]]

    def counts(self) -> dict[str, int]:
        return {
            kind: sum(target.kind == kind for target in self.targets)
            for kind in ("colorful", "yellow", "purple")
        }


@dataclass(frozen=True)
class ClaimInspection:
    center: tuple[int, int] | None
    template_score: float
    cyan_pixels: int
    on_map: bool
    panel_open: bool

    @property
    def available(self) -> bool:
        return (
            self.on_map
            and not self.panel_open
            and self.center is not None
            and self.template_score >= 0.78
            and self.cyan_pixels >= 1000
        )

    @property
    def suspicious(self) -> bool:
        return (
            self.on_map
            and not self.panel_open
            and self.cyan_pixels >= 3000
            and not self.available
        )


class DailyCommissionVision:
    """Recognize map state without depending on a commission's center icon."""

    PRIORITY: ClassVar[dict[str, int]] = {"colorful": 0, "yellow": 1, "purple": 2}

    def __init__(self, image_dir: Path):
        self.image_dir = Path(image_dir)
        self.claim_template = self._read("daily_one_click_claim.png")
        self.map_push_label = self._read("commission_map_push_label.png")
        self.reward_get_template = self._read("daily_reward_get.png")
        self.refresh_coupon_template = self._read("commission_refresh_coupon.png")
        dispatching_reference = self._read("commission_dispatching.png")
        dispatching_hsv = cv2.cvtColor(dispatching_reference, cv2.COLOR_BGR2HSV)
        self.dispatching_mask = cv2.inRange(
            dispatching_hsv, (18, 140, 130), (42, 255, 255)
        )

    @staticmethod
    def map_change_fraction(before: np.ndarray, after: np.ndarray) -> float:
        """Compare map scenery while ignoring most fixed buttons and timers."""
        if before.shape != after.shape or before.shape[:2] != (720, 1280):
            raise ValueError("委托地图画面必须是相同尺寸的 1280×720 图像")

        def scenery(image):
            gray = cv2.cvtColor(image[90:575, 90:1190], cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, (275, 121), interpolation=cv2.INTER_AREA)
            return cv2.GaussianBlur(small, (9, 9), 0)

        difference = cv2.absdiff(scenery(before), scenery(after))
        return float(np.count_nonzero(difference > 10) / difference.size)

    @staticmethod
    def counter_signature(image: np.ndarray) -> np.ndarray:
        """Return the yellow numerator glyph of the accepted-count display."""
        roi = image[605:660, 200:255]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        return cv2.inRange(hsv, (18, 140, 130), (42, 255, 255))

    @staticmethod
    def counter_changed(before: np.ndarray, after: np.ndarray) -> bool:
        old = DailyCommissionVision.counter_signature(before)
        new = DailyCommissionVision.counter_signature(after)
        return cv2.countNonZero(cv2.absdiff(old, new)) > 85

    @staticmethod
    def drag_origin(image: np.ndarray) -> tuple[int, int]:
        """Choose open red map scenery near the middle, clear of cards."""
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        red = cv2.inRange(hsv, (0, 95, 70), (10, 255, 255))
        red |= cv2.inRange(hsv, (170, 95, 70), (179, 255, 255))
        candidates = []
        for y in (280, 350, 420):
            for x in (500, 570, 640, 710, 780):
                patch = red[y - 22 : y + 22, x - 22 : x + 22]
                fraction = cv2.countNonZero(patch) / patch.size
                candidates.append((fraction, -((x - 640) ** 2) - (y - 350) ** 2, x, y))
        fraction, _, x, y = max(candidates)
        if fraction < 0.60:
            raise RuntimeError("委托地图中心没有可安全拖动的红色背景")
        return x, y

    def _read(self, name: str) -> np.ndarray:
        image = cv2.imread(str(self.image_dir / name))
        if image is None:
            raise RuntimeError(f"无法读取识别素材：{name}")
        return image

    @staticmethod
    def _hsv(image: np.ndarray):
        return cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2HSV))

    def map_label_score(self, image: np.ndarray) -> float:
        roi = image[565:640, 90:350]
        template = self.map_push_label
        if roi.shape[0] < template.shape[0] or roi.shape[1] < template.shape[1]:
            return 0.0
        return float(
            cv2.minMaxLoc(cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED))[1]
        )

    def is_commission_map(self, image: np.ndarray) -> bool:
        if self.map_label_score(image) < 0.80:
            return False
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        red = cv2.inRange(hsv, (0, 95, 70), (10, 255, 255))
        red |= cv2.inRange(hsv, (170, 95, 70), (179, 255, 255))
        return cv2.countNonZero(red) / red.size > 0.30

    @staticmethod
    def map_translation(reference: np.ndarray, current: np.ndarray):
        """Estimate map scenery displacement while omitting the fixed HUD."""
        if reference.shape != current.shape or reference.shape[:2] != (720, 1280):
            raise ValueError("委托地图画面必须是相同尺寸的 1280×720 图像")
        roi = np.s_[70:570, 80:1100]
        first = cv2.cvtColor(reference[roi], cv2.COLOR_BGR2GRAY).astype(np.float32)
        second = cv2.cvtColor(current[roi], cv2.COLOR_BGR2GRAY).astype(np.float32)
        shift, response = cv2.phaseCorrelate(first, second)
        return (float(shift[0]), float(shift[1])), float(response)

    @staticmethod
    def map_feature_translation(
        reference: np.ndarray,
        current: np.ndarray,
    ) -> tuple[tuple[float, float], float]:
        """Match overlapping scenery; ignore fixed HUD when camera is far apart."""
        if reference.shape != current.shape or reference.shape[:2] != (720, 1280):
            raise ValueError("委托地图画面必须是相同尺寸的 1280×720 图像")
        mask = np.zeros((720, 1280), dtype=np.uint8)
        mask[85:565, 55:1225] = 255
        sift = cv2.SIFT_create(nfeatures=3000)
        first = cv2.cvtColor(reference, cv2.COLOR_BGR2GRAY)
        second = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
        key_a, desc_a = sift.detectAndCompute(first, mask)
        key_b, desc_b = sift.detectAndCompute(second, mask)
        if desc_a is None or desc_b is None:
            raise ValueError("委托地图缺少可匹配的道路或建筑特征")
        pairs = cv2.BFMatcher().knnMatch(desc_a, desc_b, k=2)
        matches = [a for a, b in pairs if a.distance < 0.75 * b.distance]
        if len(matches) < 20:
            raise ValueError("相邻委托画面的场景重叠不足")
        points_a = np.float32([key_a[match.queryIdx].pt for match in matches])
        points_b = np.float32([key_b[match.trainIdx].pt for match in matches])
        transform, inliers = cv2.estimateAffinePartial2D(
            points_a,
            points_b,
            method=cv2.RANSAC,
            ransacReprojThreshold=3,
        )
        if transform is None or inliers is None:
            raise ValueError("无法对齐相邻委托画面")
        confidence = float(np.mean(inliers))
        scale = float(np.hypot(transform[0, 0], transform[0, 1]))
        if int(np.count_nonzero(inliers)) < 18 or confidence < 0.22:
            raise ValueError("委托地图对齐的场景内点不足")
        if abs(scale - 1.0) > 0.025 or abs(transform[0, 1]) > 0.025:
            raise ValueError("委托地图对齐出现异常缩放或旋转")
        return (float(transform[0, 2]), float(transform[1, 2])), confidence

    @staticmethod
    def has_dispatch_panel(image: np.ndarray) -> bool:
        height, width = image.shape[:2]
        panel = image[30 : height - 10, int(width * 0.70) :]
        hsv = cv2.cvtColor(panel, cv2.COLOR_BGR2HSV)
        white = cv2.inRange(hsv, (0, 0, 170), (179, 80, 255))
        return cv2.countNonZero(white) / white.size > 0.42

    @staticmethod
    def slots_are_filled(image: np.ndarray) -> bool:
        # Before auto assignment these three cards are almost entirely black
        # and white. Character portraits introduce a large saturated area.
        roi = image[475:595, 880:1190]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        # Some valid teams are mostly grayscale, so retain weakly saturated
        # portrait pixels while the empty black/white plus cards stay near 0.
        saturated = cv2.inRange(hsv, (0, 30, 40), (179, 255, 255))
        return cv2.countNonZero(saturated) / saturated.size > 0.10

    def inspect_claim(self, image: np.ndarray) -> ClaimInspection:
        """Check the map and the cyan button before accepting a template hit."""
        template = self.claim_template
        roi_x, roi_y = 970, 400
        roi = image[roi_y:650, roi_x:1280]
        button = image[460:590, 1050:1270]
        hsv = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)
        cyan_pixels = cv2.countNonZero(cv2.inRange(hsv, (85, 120, 80), (115, 255, 255)))
        on_map = self.is_commission_map(image)
        panel_open = self.has_dispatch_panel(image)
        if roi.shape[0] < template.shape[0] or roi.shape[1] < template.shape[1]:
            return ClaimInspection(None, 0.0, cyan_pixels, on_map, panel_open)
        result = cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(result)
        x = roi_x + location[0] + template.shape[1] // 2
        y = roi_y + location[1] + template.shape[0] // 2
        center = (x, y)
        if not (1070 <= x <= 1240 and 475 <= y <= 580):
            center = None
        return ClaimInspection(center, float(score), cyan_pixels, on_map, panel_open)

    def match_claim(self, image: np.ndarray, threshold: float = 0.78):
        inspection = self.inspect_claim(image)
        if not inspection.available or inspection.template_score < threshold:
            return None
        return inspection.center, inspection.template_score

    def match_reward_get(self, image: np.ndarray, threshold: float = 0.72):
        """Find the GET reward confirmation shown after claiming rewards."""
        template = self.reward_get_template
        if image.shape[0] < template.shape[0] or image.shape[1] < template.shape[1]:
            return None
        result = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(result)
        if score < threshold:
            return None
        x = location[0] + template.shape[1] // 2
        y = location[1] + template.shape[0] // 2
        return (x, y), float(score)

    def has_refresh_coupon(self, image: np.ndarray) -> bool:
        """Return True when the refresh control shows a ticket and count."""
        template = self.refresh_coupon_template
        roi = image[570:720, 1050:1280]
        if roi.shape[0] < template.shape[0] or roi.shape[1] < template.shape[1]:
            return False
        result = cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)
        return cv2.minMaxLoc(result)[1] >= 0.75

    def detect_dispatching(self, image: np.ndarray) -> list[tuple[int, int]]:
        """Locate yellow ``派遣中`` labels on already dispatched cards."""
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        yellow = cv2.inRange(hsv, (18, 140, 130), (42, 255, 255))
        template = self.dispatching_mask
        if yellow.shape[0] < template.shape[0] or yellow.shape[1] < template.shape[1]:
            return []
        result = cv2.matchTemplate(yellow, template, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(result >= 0.58)
        candidates = sorted(
            (
                (
                    float(result[y, x]),
                    int(x + template.shape[1] // 2),
                    int(y + template.shape[0] // 2),
                )
                for y, x in zip(ys, xs)
            ),
            reverse=True,
        )
        selected: list[tuple[int, int]] = []
        for _, x, y in candidates:
            if all(
                (x - old_x) ** 2 + (y - old_y) ** 2 > 45**2 for old_x, old_y in selected
            ):
                selected.append((x, y))
        return selected

    def dispatched_target_visible(
        self, before: np.ndarray, after: np.ndarray, center: tuple[int, int]
    ) -> bool:
        """Confirm a newly dispatched card after the map recenters on it."""
        (dx, dy), response = self.map_translation(before, after)
        if response < 0.18:
            return False
        expected_x, expected_y = center[0] + dx, center[1] + dy
        return any(
            abs(x - expected_x) <= 110 and abs(y - expected_y) <= 90
            for x, y in self.detect_dispatching(after)
        )

    def detect_commissions(self, image: np.ndarray) -> list[CommissionTarget]:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (7, 7), 1.5)
        circles = cv2.HoughCircles(
            gray,
            cv2.HOUGH_GRADIENT,
            1.2,
            55,
            param1=100,
            param2=45,
            minRadius=25,
            maxRadius=50,
        )
        if circles is None:
            return []
        h, s, v = DailyCommissionVision._hsv(image)
        height, width = image.shape[:2]
        yy, xx = np.ogrid[:height, :width]
        dispatching_labels = self.detect_dispatching(image)
        targets = []
        for x, y, radius in np.round(circles[0]).astype(int):
            # Only complete map circles are actionable. This also excludes the
            # top toolbar, bottom counter/refresh controls and the detail panel.
            if x - radius < 40 or x + radius > width - 55:
                continue
            if y - radius < 75 or y + radius > height - 30:
                continue
            if y + radius > height - 95 and (x < 400 or x > 1050):
                continue  # fixed counter and refresh controls
            # An already dispatched commission keeps its card on the map. Its
            # center icon and ring still look actionable, so exclude the card
            # whenever its nearby yellow ``派遣中`` label is present.
            if any(
                abs(x - label_x) <= 110 and abs(y - label_y) <= 90
                for label_x, label_y in dispatching_labels
            ):
                continue
            distance = np.sqrt((xx - x) ** 2 + (yy - y) ** 2)
            annulus = (distance > radius * 0.72) & (distance < radius * 1.15)
            count = max(1, int(np.count_nonzero(annulus)))
            vivid = (s > 100) & (v > 100)
            yellow = np.count_nonzero(annulus & vivid & (h >= 18) & (h <= 42)) / count
            purple = np.count_nonzero(annulus & vivid & (h >= 125) & (h <= 175)) / count
            blue = (
                np.count_nonzero(annulus & (s > 60) & (v > 100) & (h >= 90) & (h < 130))
                / count
            )
            if blue > 0.10:
                kind = "colorful"
            elif yellow > 0.14:
                kind = "yellow"
            elif purple > 0.14:
                kind = "purple"
            else:
                continue
            targets.append(CommissionTarget(kind, (int(x), int(y)), int(radius)))
        return sorted(
            targets,
            key=lambda target: (
                self.PRIORITY[target.kind],
                (target.center[0] - width / 2) ** 2
                + (target.center[1] - height / 2) ** 2,
            ),
        )

    @staticmethod
    def is_counter_full(image: np.ndarray) -> bool:
        roi = image[600:690, 180:300]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        yellow = cv2.inRange(hsv, (18, 150, 150), (42, 255, 255))
        count, labels, stats, _ = cv2.connectedComponentsWithStats(yellow)
        components = []
        for index in range(1, count):
            x, y, width, height, area = stats[index]
            if 8 <= width <= 24 and 18 <= height <= 32 and area >= 50:
                component = (labels[y : y + height, x : x + width] == index).astype(
                    np.uint8
                ) * 255
                components.append((int(x), component))
        components.sort(key=lambda item: item[0])
        if len(components) < 3:
            return False

        def normalized(component):
            height, width = component.shape
            scale = min(26 / width, 36 / height)
            resized = cv2.resize(
                component,
                (round(width * scale), round(height * scale)),
                interpolation=cv2.INTER_NEAREST,
            )
            canvas = np.zeros((40, 30), dtype=np.uint8)
            y = (40 - resized.shape[0]) // 2
            x = (30 - resized.shape[1]) // 2
            canvas[y : y + resized.shape[0], x : x + resized.shape[1]] = resized
            return canvas

        numerator = normalized(components[0][1])
        denominator = normalized(components[-1][1])
        score = float(
            cv2.matchTemplate(numerator, denominator, cv2.TM_CCOEFF_NORMED)[0, 0]
        )
        return score >= 0.82
