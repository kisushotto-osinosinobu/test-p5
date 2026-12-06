"""Device control, screen capture, recovery and common vision actions."""

import json
import os
import subprocess
import time
import winreg
from datetime import datetime
from pathlib import Path

import cv2
from maa.controller import AdbController
from maa.define import MaaAdbInputMethodEnum, MaaAdbScreencapMethodEnum
from maa.pipeline import JOCR, JRecognitionType
from maa.resource import Resource
from maa.tasker import Tasker
from maa.toolkit import AdbDevice, Toolkit

from gui.device_connection import instance_index, launch_command, select_device
from gui.errors import Cancelled
from gui.paths import BUILTIN_RESOURCE, ROOT
from gui.recognition_debug import ocr_debug_event
from gui.screen_state import ScreenState, screen_state_vision, stamina_battle_vision


class AutomationRuntime:
    def __init__(self):
        self.controller = None
        self.device = None
        self.tasker = None
        self.resource = None
        self.initialized = False
        self.connection_adb = ""
        self.connection_address = ""
        self._ocr_resource = None
        self._ocr_tasker = None
        self._ocr_controller = None
        self.recognition_observer = None
        self.debug_boxes_enabled = False

    def publish_recognition(self, event):
        if self.debug_boxes_enabled and self.recognition_observer is not None:
            self.recognition_observer(event)

    def initialize(self):
        if not self.initialized:
            if not Toolkit.init_option(ROOT):
                raise RuntimeError("MaaFramework 初始化失败")
            self.initialized = True

    def discover(self, adb):
        self.initialize()
        if adb and not Path(adb).is_file():
            raise ValueError("ADB 文件不存在，请选择雷电目录下的 adb.exe")
        return Toolkit.find_adb_devices(adb or None)

    @staticmethod
    def _registry_install_dirs():
        paths = []
        registry_keys = (
            (winreg.HKEY_CURRENT_USER, r"Software\leidian\ldplayer9"),
            (winreg.HKEY_CURRENT_USER, r"Software\leidian\LDPlayer9"),
        )
        for root, key_name in registry_keys:
            try:
                with winreg.OpenKey(root, key_name) as key:
                    value, _ = winreg.QueryValueEx(key, "InstallDir")
                    if value:
                        paths.append(Path(value.strip().strip('"')))
            except OSError:
                pass
        return paths

    @classmethod
    def find_emulator_home(cls, adb=""):
        candidates = []
        if adb:
            candidates.append(Path(adb).expanduser().parent)
        candidates.extend(cls._registry_install_dirs())
        for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(variable)
            if base:
                candidates.extend(
                    (Path(base) / "LDPlayer" / "LDPlayer9", Path(base) / "LDPlayer9")
                )
        seen = set()
        for path in candidates:
            try:
                path = path.resolve()
            except OSError:
                continue
            key = str(path).lower()
            if (
                key not in seen
                and (path / "adb.exe").is_file()
                and any(
                    (path / name).is_file()
                    for name in ("ldconsole.exe", "dnconsole.exe", "dnplayer.exe")
                )
            ):
                return path
            seen.add(key)
        return None

    @staticmethod
    def _instance_index(address):
        return instance_index(address)

    @staticmethod
    def _wait_seconds(seconds, cancel):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if cancel.wait(min(0.1, max(0, deadline - time.monotonic()))):
                raise Cancelled()

    @classmethod
    def launch_emulator(cls, home, address, cancel, log):
        if cancel.is_set():
            raise Cancelled()
        command, target = launch_command(home, address)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            command,
            cwd=str(home),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        log(f"已请求启动{target}，等待 ADB 检测到指定实例")

    @staticmethod
    def _has_target(devices, address):
        return select_device(devices, address, bool(address)) is not None

    def _clear_connection(self):
        self.controller = None
        self.device = None
        self.tasker = None
        self.resource = None

    def _cached_device_usable(self, adb, address, cancel, log):
        if not self.controller or not self.controller.connected or not self.device:
            return False
        if address and self.device.address != address:
            log("连接地址已改变，重新选择模拟器")
            return False
        if adb and Path(self.connection_adb).resolve() != Path(adb).resolve():
            log("ADB 路径已改变，重新连接模拟器")
            return False
        try:
            self._screen(cancel)
        except RuntimeError:
            log("已有控制器无法截图，重新连接模拟器")
            return False
        log(f"已复用并验证模拟器连接 · {self.device.address}")
        return True

    def ensure_connection(self, adb, address, cancel, log):
        if cancel.is_set():
            raise Cancelled()
        explicit_adb = bool(adb)
        if explicit_adb and not Path(adb).is_file():
            raise ValueError(f"ADB 文件不存在：{adb}")
        home = self.find_emulator_home(adb)
        effective_adb = (
            str(Path(adb)) if explicit_adb else (str(home / "adb.exe") if home else "")
        )
        if self._cached_device_usable(effective_adb, address, cancel, log):
            return self.device
        self._clear_connection()
        devices = self.discover(effective_adb)
        device = select_device(devices, address, explicit_adb)
        if (
            device is None
            and explicit_adb
            and address
            and instance_index(address) is None
        ):
            # A manually supplied TCP address cannot identify an LDPlayer index.
            # Try that exact address directly; never launch another instance.
            return self.connect(effective_adb, address, cancel, log)
        if device is None:
            if not home:
                raise RuntimeError(
                    "未发现目标模拟器，且无法定位雷电安装目录；请设置 ADB 路径"
                )
            self.launch_emulator(home, address, cancel, log)
        deadline = time.monotonic() + (90 if device is None else 20)
        last_error = None
        while time.monotonic() < deadline:
            if cancel.is_set():
                raise Cancelled()
            devices = self.discover(effective_adb)
            device = select_device(devices, address, explicit_adb)
            if device is not None:
                try:
                    return self.connect(
                        effective_adb or str(device.adb_path),
                        device.address,
                        cancel,
                        log,
                    )
                except RuntimeError as exc:
                    last_error = exc
            self._wait_seconds(1, cancel)
        detail = f"：{last_error}" if last_error else ""
        raise RuntimeError(f"模拟器连接超时，未获得可截图的目标设备{detail}")

    @staticmethod
    def wait(job, cancel, stop=None):
        stopping = False
        while not job.done:
            if cancel.is_set() and stop and not stopping:
                stop()
                stopping = True
            time.sleep(0.05)
        if cancel.is_set():
            raise Cancelled()
        if not job.succeeded:
            raise RuntimeError("MaaFramework 操作失败，详细信息请查看 debug 日志")

    def connect(self, adb, address, cancel, log):
        self._clear_connection()
        devices = self.discover(adb)
        if cancel.is_set():
            raise Cancelled()
        device = select_device(devices, address, bool(adb))
        if device is None and address and adb:
            device = AdbDevice(
                "手动指定",
                Path(adb),
                address,
                MaaAdbScreencapMethodEnum.Default,
                MaaAdbInputMethodEnum.Default,
                {},
            )
        if device is None:
            raise RuntimeError(
                "未发现目标设备。请启动雷电并开启本地 ADB 调试，再搜索设备"
            )
        log(f"正在连接 {device.name} · {device.address}")
        controller = AdbController(
            device.adb_path,
            device.address,
            device.screencap_methods,
            device.input_methods,
            device.config,
        )
        self.wait(controller.post_connection(), cancel)
        if not controller.connected:
            raise RuntimeError("控制器未连接")
        if not controller.set_screenshot_target_short_side(720):
            raise RuntimeError("无法设置截图尺寸")
        self.wait(controller.post_screencap(), cancel)
        image = controller.cached_image
        if image is None or image.shape[:2] != (720, 1280):
            raise RuntimeError("模拟器已连接，但未获得 1280×720 游戏截图")
        self.controller, self.device = controller, device
        self.connection_adb = str(device.adb_path)
        self.connection_address = device.address
        log(f"连接成功 · {device.address}")
        return device

    def capture(self, cancel):
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        self.wait(self.controller.post_screencap(), cancel)
        image = self.controller.cached_image
        if image is None or image.size == 0:
            raise RuntimeError("设备返回了空截图")
        ok, png = cv2.imencode(".png", image)
        if not ok:
            raise RuntimeError("截图编码失败")
        folder = ROOT / "debug" / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{datetime.now():%Y%m%d_%H%M%S_%f}.png"
        path.write_bytes(png.tobytes())
        return path

    def _screen(self, cancel):
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        self.wait(self.controller.post_screencap(), cancel)
        image = self.controller.cached_image
        if image is None or image.size == 0:
            raise RuntimeError("设备返回了空截图")
        return image.copy()

    def ocr_image(self, image, roi, cancel):
        """Recognize a bounded ROI with the bundled Maa OCR model."""
        if self._ocr_controller is not self.controller:
            self.require_ocr_model(BUILTIN_RESOURCE)
            resource = Resource()
            self.wait(resource.post_bundle(BUILTIN_RESOURCE), cancel)
            tasker = Tasker()
            if not tasker.bind(resource, self.controller) or not tasker.inited:
                raise RuntimeError("材料 OCR 任务执行器初始化失败")
            self._ocr_resource = resource
            self._ocr_tasker = tasker
            self._ocr_controller = self.controller
        job = self._ocr_tasker.post_recognition(
            JRecognitionType.OCR, JOCR(roi=roi, threshold=0.1), image
        )
        self.wait(job, cancel)
        detail = job.get()
        results = [
            {"text": item.text, "score": float(item.score), "box": item.box}
            for node in detail.nodes
            if node.recognition
            for item in node.recognition.all_results
        ]
        if self.debug_boxes_enabled:
            self.publish_recognition(ocr_debug_event(results, roi))
        return results

    @staticmethod
    def record_recognition_failure(name, image, details):
        """Keep the exact frame and scores that caused a decision to fail."""
        folder = ROOT / "debug" / "recognition"
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{datetime.now():%Y%m%d_%H%M%S_%f}_{name}"
        path = folder / f"{stem}.png"
        if not cv2.imwrite(str(path), image):
            raise RuntimeError("无法保存识别失败现场截图")
        path.with_suffix(".json").write_text(
            json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return path

    def wait_for_stable_match(
        self, recognizer, cancel, timeout=3, samples=2, interval=0.3
    ):
        """Require the same clickable target in consecutive screen captures."""
        deadline = time.monotonic() + timeout
        previous = None
        stable = 0
        while time.monotonic() < deadline:
            image = self._screen(cancel)
            match = recognizer(image)
            if match is None:
                previous, stable = None, 0
            else:
                point = match[0]
                if (
                    previous is not None
                    and abs(point[0] - previous[0]) <= 15
                    and abs(point[1] - previous[1]) <= 15
                ):
                    stable += 1
                else:
                    stable = 1
                previous = point
                if stable >= samples:
                    return image, match
            self._wait_seconds(interval, cancel)
        return None

    def _click(self, x, y, cancel):
        self.wait(self.controller.post_click(int(x), int(y)), cancel)

    def _key(self, key, cancel):
        self.wait(self.controller.post_click_key(int(key)), cancel)

    def _swipe(self, x1, y1, x2, y2, duration, cancel):
        self.wait(
            self.controller.post_swipe(
                int(x1), int(y1), int(x2), int(y2), int(duration)
            ),
            cancel,
        )

    def _wait_for_screen(self, predicate, timeout, cancel, interval=0.35):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            if cancel.is_set():
                raise Cancelled()
            last = self._screen(cancel)
            if predicate(last):
                return last
            self._wait_seconds(interval, cancel)
        return None

    @staticmethod
    def _is_main_menu_image(image):
        return screen_state_vision().classify(image) == ScreenState.MAIN

    @staticmethod
    def screen_state(image):
        return screen_state_vision().classify(image)

    @staticmethod
    def _game_exit_cancel(image):
        prompt = cv2.imread(str(BUILTIN_RESOURCE / "image" / "game_exit_prompt.png"))
        cancel = cv2.imread(str(BUILTIN_RESOURCE / "image" / "game_exit_cancel.png"))
        if prompt is None or cancel is None:
            raise RuntimeError("无法读取退出游戏弹窗识别素材")
        has_prompt = AutomationRuntime._template_center(
            image, prompt, (430, 260, 430, 180), 0.82
        )
        if has_prompt is None:
            return None
        return AutomationRuntime._template_center(
            image, cancel, (820, 320, 330, 230), 0.82
        )

    def ensure_main_menu(self, cancel, log):
        """Use Back repeatedly to recover an unexpected game page."""
        screen = self._screen(cancel)
        exit_cancel = self._game_exit_cancel(screen)
        if exit_cancel is not None:
            self._click(exit_cancel[0], exit_cancel[1], cancel)
            log("已识别退出游戏提示并点击取消")
            self._wait_seconds(1.2, cancel)
            screen = self._screen(cancel)
        if self._is_main_menu_image(screen):
            self._wait_seconds(0.4, cancel)
            stable = self._screen(cancel)
            if self._is_main_menu_image(stable):
                return stable
            screen = stable
        log("当前画面不是主菜单，正在按 ESC 尝试返回")
        yes_template = cv2.imread(
            str(BUILTIN_RESOURCE / "image" / "palace_confirm_yes.png")
        )
        if yes_template is None:
            raise RuntimeError("无法读取宫殿退出确认素材")
        for attempt in range(20):
            state = self.screen_state(screen)
            if state == ScreenState.ANDROID_BOOTING:
                log("模拟器仍在启动，等待桌面或游戏主界面")
                screen = self._wait_for_screen(
                    lambda frame: (
                        self.screen_state(frame)
                        in (ScreenState.ANDROID_HOME, ScreenState.MAIN)
                    ),
                    120,
                    cancel,
                    interval=2,
                )
                if screen is None:
                    raise RuntimeError("模拟器启动后未出现桌面或游戏主界面")
                continue
            if state == ScreenState.ANDROID_HOME:
                log("识别到模拟器桌面，执行开始唤醒")
                return self.run_wakeup(cancel, log)
            if state in (ScreenState.BATTLE_DEFEAT, ScreenState.CONTINUE_PROMPT):
                self._click(640, 673, cancel)
                log("已识别点击任意空白处继续提示，点击底部小字继续")
                self._wait_seconds(1.2, cancel)
                screen = self._screen(cancel)
                continue
            if state == ScreenState.BATTLE_REWARD_DETAIL:
                self._key(4, cancel)
                log("已关闭奖励图标详情")
                self._wait_seconds(0.7, cancel)
                screen = self._screen(cancel)
                continue
            if state == ScreenState.BATTLE_REWARD:
                self._click(*stamina_battle_vision().REWARD_EXIT, cancel)
                log("奖励页通过退出按钮返回关卡，未按 ESC")
                screen = self._wait_for_screen(
                    lambda frame: (
                        self.screen_state(frame) == ScreenState.STAMINA_TERTIARY
                    ),
                    12,
                    cancel,
                )
                if screen is None:
                    raise RuntimeError("奖励页退出后未识别到关卡确认画面")
                continue
            if state == ScreenState.BATTLE_CLAIM:
                self._click(58, 36, cancel)
                log("领奖次数页通过左上返回按钮退出")
                screen = self._wait_for_screen(
                    lambda frame: (
                        self.screen_state(frame)
                        not in (ScreenState.BATTLE_CLAIM, ScreenState.UNKNOWN)
                    ),
                    8,
                    cancel,
                )
                if screen is None:
                    raise RuntimeError("领奖次数页返回后未识别到稳定画面")
                continue
            if state in (
                ScreenState.BATTLE_ACTIVE,
                ScreenState.BATTLE_PAUSE,
                ScreenState.BATTLE_RETREAT_CONFIRM,
            ):
                battle = stamina_battle_vision()
                if state == ScreenState.BATTLE_ACTIVE:
                    self._key(4, cancel)
                    log("战斗中按 ESC，等待暂停画面")
                    screen = self._wait_for_screen(battle.is_pause, 8, cancel)
                    if screen is None:
                        raise RuntimeError("战斗中 ESC 后未识别到暂停画面")
                    continue
                if state == ScreenState.BATTLE_PAUSE:
                    self._click(897, 659, cancel)
                    log("已点击暂停画面的撤退按钮")
                    screen = self._wait_for_screen(battle.is_retreat_confirm, 6, cancel)
                    if screen is None:
                        raise RuntimeError("撤退后未识别到二次确认")
                    continue
                self._click(1165, 437, cancel)
                log("已确认撤退，等待失败画面继续提示")
                screen = self._wait_for_screen(battle.has_continue_prompt, 20, cancel)
                if screen is None:
                    raise RuntimeError("确认撤退后未识别到继续提示")
                continue
            if state == ScreenState.MAIN:
                self._wait_seconds(0.4, cancel)
                stable = self._screen(cancel)
                if self._is_main_menu_image(stable):
                    log("已通过固定位置的都市与异世界图标确认主界面")
                    return stable
                screen = stable
                state = self.screen_state(screen)
            if state == ScreenState.UNKNOWN:
                settled = self._wait_for_screen(
                    lambda image: self.screen_state(image) != ScreenState.UNKNOWN,
                    1.5,
                    cancel,
                )
                if settled is not None:
                    screen = settled
                    continue
            if state in (
                ScreenState.STAMINA_TERTIARY,
                ScreenState.STAMINA_SECONDARY,
                ScreenState.STAMINA_CATALOGUE,
                ScreenState.STAMINA_HUB,
            ):
                self._key(4, cancel)
                log(f"当前为{state}，按 ESC 返回上一级")
                self._wait_seconds(1.2, cancel)
                screen = self._screen(cancel)
                if self.screen_state(screen) == state:
                    self._click(60, 38, cancel)
                    log("ESC 后页面未变化，点击左上返回箭头")
                    self._wait_seconds(1.2, cancel)
                    screen = self._screen(cancel)
                    if self.screen_state(screen) == state:
                        self.record_recognition_failure(
                            "stamina_back_stuck",
                            screen,
                            {"state": str(state)},
                        )
                        raise RuntimeError(f"{state} 的 ESC 和返回箭头均未生效")
                continue
            exit_cancel = self._game_exit_cancel(screen)
            if exit_cancel is not None:
                self._click(exit_cancel[0], exit_cancel[1], cancel)
                log("已识别红色退出游戏确认，游戏仍有响应；已点击取消")
                self._wait_seconds(1.2, cancel)
                screen = self._screen(cancel)
                if self._is_main_menu_image(screen):
                    log("已确认取消退出并返回游戏主菜单")
                    return screen
            else:
                yes = self._template_center(
                    screen, yes_template, (1040, 330, 240, 220), 0.70
                )
                if yes is not None:
                    self._click(yes[0], yes[1], cancel)
                    log("已识别宫殿退出确认并点击 Yes")
                else:
                    self._key(4, cancel)
                    log(f"当前为{state}，已按 ESC 并检测画面（{attempt + 1}/20）")
            self._wait_seconds(1.2, cancel)
            screen = self._screen(cancel)
            if self._is_main_menu_image(screen):
                continue
            # An ESC sent during the final transition can open the game's
            # own quit prompt. Cancel it before accepting the dimmed menu
            # underneath as a recovered main menu.
            exit_cancel = self._game_exit_cancel(screen)
            if exit_cancel is not None:
                self._click(exit_cancel[0], exit_cancel[1], cancel)
                log("已识别红色退出游戏确认，游戏仍有响应；已点击取消")
                self._wait_seconds(1.2, cancel)
                screen = self._screen(cancel)
                if self._is_main_menu_image(screen):
                    log("已确认取消退出并返回游戏主菜单")
                    return screen
        log("连续按 20 次 ESC 均未出现红色退出游戏确认，判定模拟器卡死")
        return self.restart_emulator_after_hang(cancel, log)

    def verify_main_menu_with_escape(self, cancel, log):
        """Confirm the main menu by opening and cancelling its quit prompt."""
        self.ensure_main_menu(cancel, log)
        self._key(4, cancel)
        prompt = self._wait_for_screen(
            lambda image: self._game_exit_cancel(image) is not None,
            4,
            cancel,
            interval=0.4,
        )
        if prompt is None:
            raise RuntimeError("任务结束后按 ESC 未出现退出游戏确认，无法确认主界面")
        exit_cancel = self._game_exit_cancel(prompt)
        self._click(exit_cancel[0], exit_cancel[1], cancel)
        main = self._wait_for_screen(self._is_main_menu_image, 5, cancel)
        if main is None:
            raise RuntimeError("点击退出游戏取消后未识别到主界面")
        log("已通过 ESC 退出游戏确认框验证当前处于主界面")
        return main

    def restart_emulator_after_hang(self, cancel, log):
        """Restart the current LDPlayer instance and wake the game again."""
        adb = self.connection_adb
        address = self.connection_address
        home = self.find_emulator_home(adb)
        index = self._instance_index(address)
        console = next(
            (
                home / name
                for name in ("ldconsole.exe", "dnconsole.exe")
                if home and (home / name).is_file()
            ),
            None,
        )
        if not home or not console or index is None:
            raise RuntimeError("画面疑似卡死，但无法确定当前雷电实例以执行重启")

        log(f"正在重启卡死的雷电实例 {index}")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            [str(console), "quit", "--index", str(index)],
            cwd=str(home),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            timeout=15,
            check=False,
        )
        self.controller = None
        self.device = None
        self.tasker = None
        self.resource = None
        self._wait_seconds(4, cancel)
        self.launch_emulator(home, address, cancel, log)

        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            devices = self.discover(adb)
            if self._has_target(devices, address):
                break
            self._wait_seconds(1, cancel)
        else:
            raise RuntimeError("重启雷电后 60 秒内 ADB 未就绪")
        self.connect(adb, address, cancel, log)
        log("雷电已重启并重新连接，正在重新唤醒游戏")
        self.require_ocr_model(BUILTIN_RESOURCE)
        self.pipeline(BUILTIN_RESOURCE, "WakeUp", cancel, log)
        main = self._wait_for_screen(self._is_main_menu_image, 15, cancel)
        if main is None:
            raise RuntimeError("重启模拟器并唤醒游戏后未识别到主菜单")
        log("模拟器卡死恢复完成，已重新识别到游戏主菜单")
        return main

    @staticmethod
    def _template_center(image, template, roi=None, threshold=0.72):
        x0 = y0 = 0
        search = image
        if roi:
            x0, y0, width, height = roi
            search = image[y0 : y0 + height, x0 : x0 + width]
        if search.shape[0] < template.shape[0] or search.shape[1] < template.shape[1]:
            return None
        result = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(result)
        if score < threshold:
            return None
        return (
            x0 + location[0] + template.shape[1] // 2,
            y0 + location[1] + template.shape[0] // 2,
            float(score),
        )
