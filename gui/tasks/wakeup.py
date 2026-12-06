"""Game wake-up workflow after the controller has become screenshot-ready."""

from gui.paths import BUILTIN_RESOURCE
from gui.screen_state import ScreenState, screen_state_vision


class WakeUpTask:
    def run_wakeup(self, cancel, log):
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        self.require_ocr_model(BUILTIN_RESOURCE)
        screen = self._screen(cancel)
        vision = screen_state_vision()
        if vision.classify(screen) == ScreenState.ANDROID_BOOTING:
            log("模拟器仍在启动，等待 P5X 图标或游戏画面")
            screen = self._wait_for_screen(
                lambda frame: vision.classify(frame) != ScreenState.ANDROID_BOOTING,
                120,
                cancel,
                interval=2,
            )
            if screen is None:
                raise RuntimeError("模拟器启动后未出现可识别画面")
        icon = vision.p5x_icon_center(screen)
        if icon is not None:
            self._click(*icon, cancel)
            log(f"已识别并点击 P5X 图标 {icon}；等待游戏启动")
            self._wait_seconds(20, cancel)
            screen = self._screen(cancel)
        elif vision.classify(screen) == ScreenState.ANDROID_HOME:
            evidence = self.record_recognition_failure(
                "wakeup_p5x_icon_missing",
                screen,
                {"screen_state": "android_home"},
            )
            raise RuntimeError(f"模拟器桌面未找到 P5X 图标；现场已保存：{evidence}")
        if self._is_main_menu_image(screen):
            log("游戏已在主界面，跳过启动流程")
        else:
            log("设备已连接并可截图，开始识别游戏桌面或登录画面")
            try:
                self.pipeline(BUILTIN_RESOURCE, "WakeUp", cancel, log)
            except RuntimeError as exc:
                failed = self._screen(cancel)
                evidence = self.record_recognition_failure(
                    "wakeup_pipeline_failure",
                    failed,
                    {"pipeline_completed": False, "error": str(exc)},
                )
                raise RuntimeError(
                    f"唤醒流程识别或点击失败；现场已保存：{evidence}"
                ) from exc
            screen = self._wait_for_screen(
                self._is_main_menu_image, 15, cancel, interval=0.5
            )
            if screen is None:
                failed = self._screen(cancel)
                evidence = self.record_recognition_failure(
                    "wakeup_main_menu_missing",
                    failed,
                    {"pipeline_completed": True, "main_menu_recognized": False},
                )
                raise RuntimeError(
                    f"唤醒流程结束后未识别到游戏主界面；现场已保存：{evidence}"
                )
        return self.verify_main_menu_with_escape(cancel, log)
