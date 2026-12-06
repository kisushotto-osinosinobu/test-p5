"""Stable desktop facade over device control and task workflows."""

from pathlib import Path
from typing import ClassVar

from maa.context import ContextEventSink
from maa.event_sink import NotificationType
from maa.resource import Resource
from maa.tasker import Tasker

from gui.errors import Cancelled
from gui.paths import (
    BUILTIN_RESOURCE,
    BUNDLE_ROOT,
    CONFIG,
    CONNECTION_RESOURCE,
    ROOT,
    SOURCE_ROOT,
)
from gui.recognition_debug import pipeline_debug_event
from gui.runtime import AutomationRuntime
from gui.scheduler import execute_queue, run_main_menu_task
from gui.settings import load_settings, save_settings
from gui.tasks.city_schedule import CityScheduleTask
from gui.tasks.daily_commission import DailyCommissionTask
from gui.tasks.daily_gift import DailyGiftTask
from gui.tasks.mail import MailTask
from gui.tasks.palace import PalaceTask
from gui.tasks.stamina import StaminaTask
from gui.tasks.wakeup import WakeUpTask

__all__ = [
    "BUILTIN_RESOURCE",
    "BUNDLE_ROOT",
    "CONFIG",
    "CONNECTION_RESOURCE",
    "MENU_TESTS",
    "ROOT",
    "SOURCE_ROOT",
    "Backend",
    "Cancelled",
    "execute_queue",
    "load_settings",
    "run_main_menu_task",
    "save_settings",
]

MENU_TESTS = (
    {"id": "shop", "title": "商店", "entry": "MenuTestShop"},
    {"id": "pass", "title": "通行证", "entry": "MenuTestPass"},
    {"id": "mail", "title": "邮件", "entry": "MenuTestMail"},
    {"id": "sns", "title": "SNS", "entry": "MenuTestSns"},
    {"id": "task", "title": "委托", "entry": "MenuTestTask"},
    {"id": "palace", "title": "我的宫殿", "entry": "MenuTestPalace"},
    {"id": "city", "title": "都市", "entry": "MenuTestCity"},
    {"id": "metaverse", "title": "异世界", "entry": "MenuTestMetaverse"},
)


class PipelineLogSink(ContextEventSink):
    MESSAGES: ClassVar[dict[str, str]] = {
        "WakeUpDesktopApp": "已识别并点击游戏图标；等待 20 秒",
        "WakeUpSkipIntro": "已点击屏幕跳过开场动画",
        "WakeUpEnterGame": "已识别并点击进入游戏按钮；等待 15 秒",
        "WakeUpEnterGameRetry": "登录按钮仍然可见，已再次点击",
        "WakeUpLoginTooFast": "检测到登录过快提示，已关闭并等待后重试",
        "WakeUpMainScreen": "已 OCR 确认进入游戏主界面",
    }

    def __init__(self, log, publish=None, enabled=None):
        super().__init__()
        self.log = log
        self.publish = publish
        self.enabled = enabled

    def on_node_recognition(self, context, noti_type, detail):
        if (
            noti_type != NotificationType.Succeeded
            or self.publish is None
            or (self.enabled is not None and not self.enabled())
        ):
            return
        recognized = context.tasker.get_recognition_detail(detail.reco_id)
        if recognized is not None:
            event = pipeline_debug_event(detail.name, recognized)
            if event is not None:
                self.publish(event)

    def on_node_action(self, context, noti_type, detail):
        if noti_type == NotificationType.Succeeded and detail.name in self.MESSAGES:
            self.log(self.MESSAGES[detail.name])


class Backend(
    WakeUpTask,
    DailyCommissionTask,
    DailyGiftTask,
    MailTask,
    PalaceTask,
    StaminaTask,
    CityScheduleTask,
    AutomationRuntime,
):
    def pipeline(self, resource_path, entry, cancel, log=None):
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        if not Path(resource_path).is_dir():
            raise ValueError(f"资源目录不存在：{resource_path}")
        self.tasker = None
        self.resource = Resource()
        self.wait(self.resource.post_bundle(resource_path), cancel)
        self.tasker = Tasker()
        if (
            not self.tasker.bind(self.resource, self.controller)
            or not self.tasker.inited
        ):
            raise RuntimeError("任务执行器初始化失败")
        if log:
            self.pipeline_log_sink = PipelineLogSink(
                log,
                self.publish_recognition,
                lambda: self.debug_boxes_enabled,
            )
            if self.tasker.add_context_sink(self.pipeline_log_sink) is None:
                raise RuntimeError("无法注册任务进度监听器")
        self.wait(self.tasker.post_task(entry), cancel, self.tasker.post_stop)

    @staticmethod
    def require_ocr_model(resource_path):
        model = Path(resource_path) / "model" / "ocr"
        missing = [
            name
            for name in ("det.onnx", "rec.onnx", "keys.txt")
            if not (model / name).is_file()
        ]
        if missing:
            raise RuntimeError(
                "OCR 模型未安装，缺少："
                + ", ".join(missing)
                + "。请按开发文档下载 ppocr_v6-small.zip 并解压到 "
                + str(model)
            )
