"""Regression for developer overlay settings and recognition box records."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from maa.event_sink import NotificationType

from gui.backend import PipelineLogSink
from gui.recognition_debug import ocr_debug_event, pipeline_debug_event
from gui.recognition_overlay import parse_ldconsole_list2
from gui.settings import default_settings, load_settings, save_settings


class RecognitionOverlayTests(unittest.TestCase):
    def test_default_disabled_and_setting_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "desktop.json"
            settings = default_settings()
            self.assertFalse(settings["debug_recognition_overlay"])
            settings["debug_recognition_overlay"] = True
            save_settings(settings, path)
            self.assertTrue(load_settings(path)["debug_recognition_overlay"])
            settings["debug_recognition_overlay"] = "on"
            save_settings(settings, path)
            with self.assertRaises(ValueError):
                load_settings(path)

    def test_real_ocr_box_keeps_absolute_screen_coordinates(self):
        event = ocr_debug_event(
            [{"text": "厄抑之境", "score": 0.93, "box": (280, 320, 150, 38)}],
            (230, 270, 260, 120),
        )
        self.assertEqual(event["roi"], (230, 270, 260, 120))
        self.assertEqual(
            {key: event["boxes"][0][key] for key in ("x", "y", "w", "h")},
            {"x": 280, "y": 320, "w": 150, "h": 38},
        )

    def test_pipeline_hit_box_and_ldplayer_instance(self):
        detail = SimpleNamespace(filtered_results=[], hit=True, box=(900, 600, 120, 70))
        event = pipeline_debug_event("MenuTestMetaverse", detail)
        self.assertEqual(event["boxes"][0]["label"], "MenuTestMetaverse")
        self.assertEqual(
            parse_ldconsole_list2(
                "0,雷电模拟器,919086,262406,1,10720,5884,1280,720,240\n"
                "1,雷电2,1,2,1,3,4,1280,720,240",
                0,
            ),
            (919086, 262406),
        )

    def test_pipeline_does_not_query_results_when_overlay_is_off(self):
        context = Mock()
        detail = SimpleNamespace(reco_id=12, name="Preview")
        published = []
        sink = PipelineLogSink(Mock(), published.append, lambda: False)
        sink.on_node_recognition(context, NotificationType.Succeeded, detail)
        context.tasker.get_recognition_detail.assert_not_called()
        sink.enabled = lambda: True
        context.tasker.get_recognition_detail.return_value = SimpleNamespace(
            filtered_results=[], hit=True, box=(12, 34, 56, 78)
        )
        sink.on_node_recognition(context, NotificationType.Succeeded, detail)
        self.assertEqual(published[0]["boxes"][0]["x"], 12)


if __name__ == "__main__":
    unittest.main()
