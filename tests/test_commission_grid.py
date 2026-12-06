"""Four-corner map inventory against actual 1280x720 game captures."""

import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

import cv2

from gui.backend import Backend
from gui.daily_commission import CornerCommission, DailyCommissionVision


class CommissionCornerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        data = root / "tests" / "data"
        cls.images = {
            name: cv2.imread(str(data / f"commission_corner_{filename}.jpg"))
            for name, filename in (
                ("左上", "top_left"),
                ("右上", "top_right"),
                ("右下", "bottom_right"),
                ("左下", "bottom_left"),
            )
        }
        assert all(image is not None for image in cls.images.values())
        cls.vision = DailyCommissionVision(root / "assets/resource/image")

    def test_four_views_merge_repeated_icons_by_scene_position(self):
        backend = Backend()
        backend._pan_daily_map_to_corner = Mock(
            side_effect=lambda vision, corner, cancel, log: self.images[corner[0]]
        )
        snapshot = backend._scan_daily_corners(
            self.vision, self.images["左上"], threading.Event(), Mock()
        )
        self.assertEqual(
            snapshot.counts(),
            {
                "colorful": 0,
                "yellow": 6,
                "purple": 2,
            },
        )
        self.assertEqual(len(snapshot.targets), 8)
        self.assertGreaterEqual(
            sum(len(target.views) >= 2 for target in snapshot.targets), 3
        )
        self.assertAlmostEqual(snapshot.shifts["右上"][0], -710, delta=8)
        self.assertAlmostEqual(snapshot.shifts["左下"][1], -351, delta=8)

    def test_dispatch_rechecks_saved_corner_position(self):
        backend = Backend()
        backend._pan_daily_map_to_corner = Mock(return_value=self.images["左上"])
        entry = CornerCommission("yellow", (795, 398), {"左上": (795, 398)})
        image, target = backend._navigate_to_corner_target(
            self.vision, entry, threading.Event(), Mock()
        )
        self.assertIs(image, self.images["左上"])
        self.assertEqual(target.kind, "yellow")
        self.assertLess(
            sum((a - b) ** 2 for a, b in zip(target.center, (795, 398), strict=True)),
            48**2,
        )


if __name__ == "__main__":
    unittest.main()
