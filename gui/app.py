from __future__ import annotations

import json
import sys
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .backend import MENU_TESTS, Backend
from .errors import Cancelled
from .material_inventory import (
    ADVANCED_MATERIAL_NAMES,
    MATERIAL_CARD_REWARDS,
    MATERIAL_CONVERSIONS,
    MATERIAL_ICON_DIR,
    MATERIAL_NAMES,
    advanced_material_balances,
    display_material_quantity,
    load_material_inventory,
)
from .paths import BUILTIN_RESOURCE, BUNDLE_ROOT, CONNECTION_RESOURCE, ROOT
from .recognition_overlay import RecognitionOverlay
from .scheduler import execute_queue
from .settings import default_settings, load_settings, save_settings
from .stamina import PERSONA_CARDS_BY_TIER, STAMINA_CARDS, STAMINA_CATEGORY_NAMES
from .stamina_plan import (
    LEVEL_80_MATERIAL_TARGETS,
    MATERIAL_FARM_CARD,
    MATERIAL_TARGET_MAX,
    TASK_MAX_RUNS,
    inventory_keep_plan,
    material_balances,
)


class Worker(QThread):
    message = Signal(str)
    result = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    preview = Signal(str)
    progress = Signal(int, int)
    task_status = Signal(str, str)

    def __init__(self, action, parent=None):
        super().__init__(parent)
        self.action = action
        self.cancel = threading.Event()

    def run(self):
        try:
            self.result.emit(self.action(self))
        except Cancelled:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001 - report worker failure to the GUI
            self.failed.emit(str(exc))


class OverlayProbeWorker(QThread):
    failed = Signal(str)

    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.cancel = threading.Event()

    def run(self):
        try:
            image = self.backend._screen(self.cancel)
            self.backend.ocr_image(image, (0, 0, 1280, 720), self.cancel)
        except Cancelled:
            pass
        except Exception as exc:  # noqa: BLE001 - report OCR probe failure to the GUI
            self.failed.emit(str(exc))


def label(text, name=None):
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(True)
    return widget


def button(text, callback, name=None):
    widget = QPushButton(text)
    if name:
        widget.setObjectName(name)
    widget.clicked.connect(callback)
    return widget


def card(title, description=""):
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)
    layout.addWidget(label(title, "cardTitle"))
    if description:
        layout.addWidget(label(description, "muted"))
    return frame, layout


class MainWindow(QMainWindow):
    recognition_event = Signal(object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("FtbP5X-MAA · P5X 自动化助手")
        self.setWindowIcon(QIcon(str(BUNDLE_ROOT / "assets" / "FtbP5X-MAA.svg")))
        self.resize(1180, 760)
        self.setMinimumSize(1020, 680)
        self.backend = Backend()
        self.worker = None
        self.connected = False
        self.busy = False
        self.operation_failed = False
        self.menu_testing = False
        self.close_pending = False
        self.last_capture = None
        self.pixmap = QPixmap()
        self.task_checks = []
        self.task_status_labels = {}
        self.mutating = []
        try:
            self.settings = load_settings()
        except (OSError, TypeError, ValueError):
            self.settings = default_settings()

        host = QWidget()
        self.setCentralWidget(host)
        shell = QVBoxLayout(host)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        shell.addWidget(self.build_header())
        self.pages = QStackedWidget()
        self.pages.addWidget(self.build_home())
        self.pages.addWidget(self.build_battle_settings())
        self.pages.addWidget(self.build_tools())
        self.pages.addWidget(self.build_settings())
        shell.addWidget(self.pages, 1)

        self.setStyleSheet(
            (BUNDLE_ROOT / "gui" / "theme.qss").read_text(encoding="utf-8")
        )
        self.recognition_overlay = RecognitionOverlay()
        self.recognition_event.connect(self.recognition_overlay.show_recognition)
        self.backend.recognition_observer = self.recognition_event.emit
        self.backend.debug_boxes_enabled = self.debug_overlay_choice.currentData()
        self.recognition_overlay.set_connection(
            self.settings["adb"], self.settings["address"]
        )
        self.recognition_overlay.set_enabled(self.debug_overlay_choice.currentData())
        self.overlay_probe = None
        self.overlay_probe_error = None
        self.overlay_probe_timer = QTimer(self)
        self.overlay_probe_timer.setInterval(3000)
        self.overlay_probe_timer.timeout.connect(self.maybe_probe_overlay)
        self.overlay_probe_timer.start()
        self.refresh_enabled()
        self.log("FtbP5X-MAA 已就绪；点击 Link Start! 会自动启动并连接雷电模拟器。")

    def build_header(self):
        header = QFrame()
        header.setObjectName("header")
        row = QHBoxLayout(header)
        row.setContentsMargins(22, 12, 22, 0)
        logo = QLabel()
        logo.setPixmap(
            QIcon(str(BUNDLE_ROOT / "assets" / "FtbP5X-MAA.svg")).pixmap(34, 34)
        )
        row.addWidget(logo)
        row.addWidget(label("FtbP5X-MAA", "brand"))
        row.addSpacing(34)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for index, title in enumerate(("一键长草", "自动战斗", "小工具", "设置")):
            item = QPushButton(title)
            item.setObjectName("nav")
            item.setCheckable(True)
            item.clicked.connect(
                lambda checked=False, page=index: self.pages.setCurrentIndex(page)
            )
            self.nav_group.addButton(item, index)
            row.addWidget(item)
        self.nav_group.button(0).setChecked(True)
        row.addStretch()
        row.addWidget(label("MaaFramework 5.14", "muted"))
        return header

    def build_home(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(14)

        left, tasks = card("任务列表", "运行中显示 …，完成显示 ✓，失败或停止显示 ✕")
        left.setMinimumWidth(250)
        left.setMaximumWidth(290)
        self.check_layout = QVBoxLayout()
        self.add_task("wakeup", "开始唤醒", "完成标准：识别到游戏主菜单")
        self.add_task(
            "daily_gift", "每日赠礼", "完成标准：主菜单或商品入口无黄色感叹号"
        )
        self.add_task(
            "mail_claim", "领取邮件", "收取全部附件，逐页确认 GET，复核无黄黑感叹号"
        )
        self.add_task(
            "daily_commission", "每日委托", "完成标准：复核无一键领取且为 5/5"
        )
        self.add_task("palace", "我的宫殿", "领取契合等级与宫殿累计奖励并返回主菜单")
        self.add_task(
            "city_schedule", "都市日程", "按奖励优先级执行日程直到行动值为 0/20"
        )
        self.add_task("stamina", "材料识别", "统计养成材料持有数量；不消耗体力")
        self.add_task(
            "stamina_spend",
            "消耗体力",
            "按库存目标自动选择材料、战斗并核对奖励",
        )
        self.stamina_spend_check = self.task_checks[-1][0]
        self.stamina_spend_check.setChecked(False)
        for entry in self.settings["custom_tasks"]:
            self.add_task(f"custom:{entry}", entry, "自定义 Pipeline", entry)
        self.check_layout.addStretch()
        task_box = QWidget()
        task_box.setLayout(self.check_layout)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(task_box)
        tasks.addWidget(scroll, 1)
        selection = QHBoxLayout()
        selection.addWidget(button("全选", lambda: self.set_all_tasks(True), "small"))
        selection.addWidget(button("清空", lambda: self.set_all_tasks(False), "small"))
        tasks.addLayout(selection)
        tasks.addWidget(label("完成后", "muted"))
        self.after_action = QComboBox()
        self.after_action.addItems(("保持模拟器运行",))
        tasks.addWidget(self.after_action)
        self.start_button = button("Link Start!", self.start_tasks, "primary")
        self.stop_button = button("■  停止当前脚本", self.stop_work, "danger")
        tasks.addWidget(self.start_button)
        tasks.addWidget(self.stop_button)
        layout.addWidget(left)

        self.task_detail_stack = QStackedWidget()
        empty_detail, empty_layout = card(
            "任务设置", "点击“开始唤醒”右侧齿轮查看连接与启动设置"
        )
        empty_badge = label("⚙", "hero")
        empty_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_badge, 1)
        self.task_detail_stack.addWidget(empty_detail)

        middle, connection = card("连接与启动", "默认自动启动雷电并连接 ADB")
        middle.setMinimumWidth(320)
        middle.setMaximumWidth(365)
        self.auto_launch = QCheckBox("是否自动启动客户端")
        self.auto_launch.setChecked(True)
        self.auto_launch.setEnabled(False)
        connection.addWidget(self.auto_launch)
        connection.addWidget(label("客户端类型", "muted"))
        self.client_type = QComboBox()
        self.client_type.addItem("官服")
        connection.addWidget(self.client_type)
        connection.addWidget(label("连接配置", "sectionTitle"))
        connection.addWidget(label("ADB 路径", "muted"))
        adb_row = QHBoxLayout()
        self.adb = QLineEdit(self.settings["adb"])
        self.adb.setPlaceholderText("自动从雷电注册表发现")
        adb_row.addWidget(self.adb, 1)
        adb_row.addWidget(button("选择", self.browse_adb, "small"))
        connection.addLayout(adb_row)
        connection.addWidget(label("连接地址", "muted"))
        address_row = QHBoxLayout()
        self.address = QComboBox()
        self.address.setEditable(True)
        self.address.setEditText(self.settings["address"])
        self.address.lineEdit().setPlaceholderText("例如 emulator-5554")
        address_row.addWidget(self.address, 1)
        address_row.addWidget(button("搜索", self.discover, "small"))
        connection.addLayout(address_row)
        self.connect_button = button("连接模拟器", self.connect_device)
        connection.addWidget(self.connect_button)
        connection.addSpacing(6)
        connection.addWidget(label("当前状态", "sectionTitle"))
        self.status = label("●  未连接", "status")
        connection.addWidget(self.status)
        self.state_text = label("可直接开始，程序会自动启动并连接雷电", "muted")
        connection.addWidget(self.state_text)
        connection.addStretch()
        connection.addWidget(label("开始唤醒流程", "sectionTitle"))
        connection.addWidget(
            label(
                "选择指定实例 → 等待 ADB 和 1280×720 截图就绪 → "
                "识别当前画面 → 必要时 OCR 启动游戏并进入 → "
                "通过 ESC 退出确认框复核主界面",
                "muted",
            )
        )
        self.task_detail_stack.addWidget(middle)

        daily_card, daily = card("每日委托", "九宫格统一按彩色、黄色、紫色优先级派遣")
        self.daily_use_refresh_coupon = QCheckBox("使用刷新券刷新")
        self.daily_use_refresh_coupon.setChecked(
            self.settings["daily_use_refresh_coupon"]
        )
        self.daily_use_refresh_coupon.setToolTip(
            "默认只使用免费刷新；勾选后允许在按钮显示券数量时刷新"
        )
        daily.addWidget(self.daily_use_refresh_coupon)
        daily.addWidget(label("执行流程", "sectionTitle"))
        daily.addWidget(
            label(
                "进入委托 → 优先一键领取并按 ESC 关闭 GET → 按 4 次 F5 缩小地图 → "
                "记录中心画面，拖到四角固定边界，将目标归入 1–9 格并合并重复目标 → "
                "全图按彩色、黄色、紫色优先级派遣；无彩色时按设置刷新并重扫 → "
                "派遣后按 ESC 回委托地图，从当前画面继续拖到目标角落；"
                "刷新或领奖后从头识别九宫格 → "
                "识别 5/5 → 返回主菜单 → 重新进入复核无一键领取且为 5/5 → 返回主菜单。",
                "muted",
            )
        )
        daily.addSpacing(12)
        daily.addWidget(label("识别说明", "sectionTitle"))
        daily.addWidget(
            label(
                "九宫格编号：1 2 3 / 4 5 6 / 7 8 9。圆环只读取外圈颜色。"
                "从红色地图背景拖动，连续两次画面不变即确认角落边界；"
                "同一目标可在相邻画面出现，但只计一次。派遣成功后对应格子数量减 1。",
                "muted",
            )
        )
        daily.addStretch()
        self.task_detail_stack.addWidget(daily_card)
        self.mutating.append(self.daily_use_refresh_coupon)

        gift_card, gift = card("每日赠礼", "识别固定商店界面并领取免费礼包")
        gift.addWidget(label("完成标准", "sectionTitle"))
        gift.addWidget(
            label(
                "主菜单商店没有黄色感叹号，或进入商店后商品入口没有黄色感叹号时，"
                "直接判定今日已领取。",
                "muted",
            )
        )
        gift.addSpacing(10)
        gift.addWidget(label("执行流程", "sectionTitle"))
        gift.addWidget(
            label(
                "识别黄色感叹号 → 商店 → 商品 → 特惠商品（未识别则跳过）→ 每日赠礼 → "
                "免费购买 → 点击 GET 确认 → 返回主菜单 → 复核商品入口感叹号。",
                "muted",
            )
        )
        gift.addStretch()
        self.task_detail_stack.addWidget(gift_card)

        palace_card, palace = card("我的宫殿", "领取入住伙伴契合奖励与宫殿累计奖励")
        palace.addWidget(label("契合度未满级角色数量：", "sectionTitle"))
        self.palace_affinity_count = QComboBox()
        self.palace_affinity_count.addItems(("0", "1", "2", "3", "4及以上"))
        self.palace_affinity_count.setCurrentIndex(
            self.settings.get("palace_affinity_count", 4)
        )
        self.palace_affinity_count.setToolTip(
            "按所选数量领取契合等级奖励；选择 0 时只领取宫殿代币奖励"
        )
        palace.addWidget(self.palace_affinity_count)
        palace.addWidget(label("完成标准", "sectionTitle"))
        palace.addWidget(
            label(
                "检查所有入住伙伴，忽略契合等级 10，最多领取 4 次可用契合奖励；"
                "随后领取宫殿累计奖励，并确认离开宫殿返回游戏主菜单。",
                "muted",
            )
        )
        palace.addSpacing(10)
        palace.addWidget(label("执行流程", "sectionTitle"))
        palace.addWidget(
            label(
                "主菜单 → 我的宫殿 → 等待 6 秒 → 信息 → 入住管理 → "
                "识别契合等级 1-9 → 领取 → GET（最多 4 次）→ ESC → "
                "领取宫殿累计奖励 → GET → ESC → ESC → Yes → 返回主菜单。",
                "muted",
            )
        )
        palace.addStretch()
        self.task_detail_stack.addWidget(palace_card)
        self.mutating.append(self.palace_affinity_count)

        city_card, city = card("都市日程", "识别六个日程的奖励图标并自动消耗行动值")
        city.addWidget(label("高额奖励倍数：", "sectionTitle"))
        self.city_high_reward_multiplier = QComboBox()
        self.city_high_reward_multiplier.addItem("1倍（默认，每次消耗 1 点）", 1)
        self.city_high_reward_multiplier.addItem("3倍（高额日程消耗 3 点）", 3)
        selected_multiplier = self.settings.get("city_high_reward_multiplier", 1)
        self.city_high_reward_multiplier.setCurrentIndex(
            1 if selected_multiplier == 3 else 0
        )
        self.city_high_reward_multiplier.setToolTip(
            "每次进入都市后先识别当前倍率，再按设置点击红色双向箭头切换"
        )
        city.addWidget(self.city_high_reward_multiplier)
        city.addWidget(label("执行优先级（拖动调整，从上到下）", "sectionTitle"))
        self.city_priority_list = QListWidget()
        self.city_priority_list.setDragDropMode(
            QAbstractItemView.DragDropMode.InternalMove
        )
        self.city_priority_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.city_priority_list.setFixedHeight(158)
        priority_names = {
            "crystal": "晶珀",
            "affinity": "未满级好感度",
            "work": "打工",
            "stats": "五维",
            "club": "社团",
            "divination": "占卜",
        }
        priority = self.settings.get("city_priority", list(priority_names))
        for kind in priority:
            self.city_priority_list.addItem(priority_names[kind])
            self.city_priority_list.item(self.city_priority_list.count() - 1).setData(
                Qt.ItemDataRole.UserRole, kind
            )
        city.addWidget(self.city_priority_list)

        city.addWidget(label("黑名单", "sectionTitle"))
        blacklist_row = QHBoxLayout()
        self.city_blacklist_movie = QCheckBox("看电影")
        self.city_blacklist_divination = QCheckBox("占卜")
        blacklist = set(self.settings.get("city_blacklist", ("movie", "divination")))
        self.city_blacklist_movie.setChecked("movie" in blacklist)
        self.city_blacklist_divination.setChecked("divination" in blacklist)
        blacklist_row.addWidget(self.city_blacklist_movie)
        blacklist_row.addWidget(self.city_blacklist_divination)
        blacklist_row.addStretch()
        city.addLayout(blacklist_row)

        city.addWidget(label("当前人格指数（1–20）", "sectionTitle"))
        city.addWidget(
            label(
                "任务开始后会打开人格指数界面，用图像中的 MAX/数值确认满级项；"
                "未识别到满级时使用这里保存的当前值。五项均为 20 时，五维优先级自动降到社团之后。",
                "muted",
            )
        )
        personality_names = {
            "knowledge": "知识",
            "courage": "勇气",
            "dexterity": "灵巧",
            "kindness": "体贴",
            "charm": "魅力",
        }
        saved_personality = self.settings.get(
            "city_personality_values", {name: 1 for name in personality_names}
        )
        self.city_personality_values = {}
        personality_grid = QGridLayout()
        for index, (name, title) in enumerate(personality_names.items()):
            personality_grid.addWidget(label(title), index // 3 * 2, index % 3)
            value = QSpinBox()
            value.setRange(1, 20)
            value.setValue(saved_personality.get(name, 1))
            personality_grid.addWidget(value, index // 3 * 2 + 1, index % 3)
            self.city_personality_values[name] = value
        city.addLayout(personality_grid)
        self.city_claim_personality_overflow = QCheckBox(
            "行动值耗尽后领取人格指数超额奖励"
        )
        self.city_claim_personality_overflow.setChecked(
            self.settings.get("city_claim_personality_overflow", True)
        )
        city.addWidget(self.city_claim_personality_overflow)

        city.addWidget(label("执行规则", "sectionTitle"))
        city.addWidget(
            label(
                "每轮先识别全部六张卡片的"
                "奖励图标；先点击第 6 位确认当前是 5/6 还是 6/6，排除“已完成”、"
                "RANK MAX 和设置中的黑名单，再点击最高优先级日程；确认页会再次"
                "核对奖励图标和黑名单，匹配后才点击前往。",
                "muted",
            )
        )
        city.addSpacing(10)
        city.addWidget(label("完成标准", "sectionTitle"))
        city.addWidget(
            label(
                "记录现金、当前时段与行动值；事件自动进行并确认 GET，返回主菜单后继续。"
                "跨天过场会持续等待，直到重新进入都市并识别行动值 0/20 后返回主菜单。",
                "muted",
            )
        )
        city_scroll = QScrollArea()
        city_scroll.setWidgetResizable(True)
        city_scroll.setFrameShape(QFrame.Shape.NoFrame)
        city_scroll.setWidget(city_card)
        self.task_detail_stack.addWidget(city_scroll)
        self.mutating.extend(
            (
                self.city_high_reward_multiplier,
                self.city_priority_list,
                self.city_blacklist_movie,
                self.city_blacklist_divination,
                *self.city_personality_values.values(),
                self.city_claim_personality_overflow,
            )
        )

        stamina_card, stamina = card("材料背包", "自动识别养成材料持有数量")
        stamina.addWidget(
            label(
                f"扫描 {len(MATERIAL_CARD_REWARDS)} 张养成材料卡片；"
                "往日回溯及面具图标不参与识别。重复出现的魂石只显示一次。",
                "muted",
            )
        )
        self.material_status = label("尚未扫描", "sectionTitle")
        stamina.addWidget(self.material_status)
        self.material_advanced_mode = QCheckBox(
            "高级模式：低级材料折算为高级材料（保留两位小数）"
        )
        self.material_advanced_mode.setChecked(self.settings["material_advanced_mode"])
        self.material_advanced_mode.toggled.connect(self.refresh_material_inventory)
        stamina.addWidget(self.material_advanced_mode)
        self.material_rows = QGridLayout()
        self.material_rows.setSpacing(10)
        stamina.addLayout(self.material_rows)
        stamina.addStretch()
        stamina_scroll = QScrollArea()
        stamina_scroll.setWidgetResizable(True)
        stamina_scroll.setFrameShape(QFrame.Shape.NoFrame)
        stamina_scroll.setWidget(stamina_card)
        self.task_detail_stack.addWidget(stamina_scroll)
        self.refresh_material_inventory()

        mail_card, mail = card("领取邮件", "领取邮箱中所有可领取的附件")
        mail.addWidget(label("执行流程", "sectionTitle"))
        mail.addWidget(
            label(
                "主界面 → 菜单 → 通过背包图标确认手机第一页 → "
                "向左滑到乐园所在的第二页 → 邮件 → 收取全部 → "
                "逐页点击 GET → 确认邮箱没有黄黑感叹号 → ESC 返回主界面。",
                "muted",
            )
        )
        mail.addSpacing(10)
        mail.addWidget(label("完成标准", "sectionTitle"))
        mail.addWidget(
            label(
                "邮箱列表没有黄黑感叹号，且已返回游戏主界面；"
                "随后通过 ESC 退出游戏确认框复核。",
                "muted",
            )
        )
        mail.addStretch()
        self.task_detail_stack.addWidget(mail_card)

        plan_card, plan = card("消耗体力计划", "选择库存保持或按卡片顺序刷取")
        self.stamina_plan_mode = QComboBox()
        self.stamina_plan_mode.addItem("模式 1 · 库存保持", "inventory_keep")
        self.stamina_plan_mode.addItem("模式 2 · 任务模式", "task_list")
        self.stamina_plan_mode.setCurrentIndex(
            1 if self.settings["stamina_plan_mode"] == "task_list" else 0
        )
        plan.addWidget(self.stamina_plan_mode)
        self.stamina_mode_stack = QStackedWidget()
        plan.addWidget(self.stamina_mode_stack)
        inventory_widget = QWidget()
        inventory = QVBoxLayout(inventory_widget)
        inventory.setContentsMargins(0, 0, 0, 0)
        inventory.setSpacing(10)
        inventory.addWidget(
            label(
                "给每种材料设置目标数量。目标为 0 表示暂不执行；库存达到目标后跳过。"
                "拖动列表可调整手动顺序；自动排序关闭时从上到下执行。",
                "muted",
            )
        )
        self.stamina_auto_material_priority = QCheckBox(
            "自动材料优先级（按缺口占目标比例排序）"
        )
        self.stamina_auto_material_priority.setChecked(
            self.settings.get("stamina_auto_material_priority", True)
        )
        inventory.addWidget(self.stamina_auto_material_priority)
        self.stamina_advanced_mode = QCheckBox("高级模式：按高级材料折算库存和目标")
        self.stamina_advanced_mode.setChecked(self.settings["stamina_advanced_mode"])
        inventory.addWidget(self.stamina_advanced_mode)
        self.stamina_show_material_icons = QCheckBox("显示材料图标")
        self.stamina_show_material_icons.setChecked(
            self.settings["stamina_show_material_icons"]
        )
        inventory.addWidget(self.stamina_show_material_icons)
        preset_row = QHBoxLayout()
        self.stamina_target_preset_enabled = QCheckBox("使用默认预设目标")
        self.stamina_target_preset_enabled.setChecked(
            self.settings["stamina_target_preset_enabled"]
        )
        self.stamina_target_preset = QComboBox()
        self.stamina_target_preset.addItem(
            "单角色 80 级 · 技能 8 级", "single_character_80_skill_8"
        )
        self.stamina_target_preset.setEnabled(
            self.stamina_target_preset_enabled.isChecked()
        )
        preset_row.addWidget(self.stamina_target_preset_enabled)
        preset_row.addWidget(self.stamina_target_preset, 1)
        inventory.addLayout(preset_row)
        self.stamina_material_targets = dict(self.settings["stamina_material_targets"])
        self.stamina_advanced_targets = dict(self.settings["stamina_advanced_targets"])
        self.stamina_orders = {
            False: list(self.settings["stamina_material_order"]),
            True: list(self.settings["stamina_advanced_order"]),
        }
        self.stamina_material_order = QListWidget()
        self.stamina_material_order.setDragDropMode(
            QAbstractItemView.DragDropMode.InternalMove
        )
        self.stamina_material_order.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.stamina_material_order.setFixedHeight(250)
        self.stamina_material_order.setIconSize(QSize(32, 32))
        self.populate_stamina_material_order()
        inventory.addWidget(self.stamina_material_order)
        self.stamina_goal_item = label("选择材料设置目标", "sectionTitle")
        inventory.addWidget(self.stamina_goal_item)
        self.stamina_goal_value = QDoubleSpinBox()
        self.stamina_goal_value.setRange(0, MATERIAL_TARGET_MAX)
        self.stamina_goal_value.setValue(0)
        inventory.addWidget(self.stamina_goal_value)
        inventory.addWidget(
            label("当前执行顺序（读取上次材料识别的库存）", "sectionTitle")
        )
        self.stamina_plan_preview = QPlainTextEdit()
        self.stamina_plan_preview.setReadOnly(True)
        self.stamina_plan_preview.setFixedHeight(165)
        inventory.addWidget(self.stamina_plan_preview)
        inventory.addWidget(
            label(
                "高级模式使用默认 80 级预设，可逐项修改。战斗队伍、领奖次数与最低体力在自动战斗页设置。",
                "muted",
            )
        )
        inventory.addStretch()
        self.stamina_mode_stack.addWidget(inventory_widget)

        self.stamina_task_widget = QWidget()
        task_plan = QVBoxLayout(self.stamina_task_widget)
        task_plan.setContentsMargins(0, 0, 0, 0)
        task_plan.setSpacing(10)
        task_plan.addWidget(
            label(
                "从上到下依次执行。当前体力除以单次消耗并向下取整；结果为 0 时跳过该卡。"
                "每次领奖最多 5 次，且不会超过本项剩余计划回数。",
                "muted",
            )
        )
        self.stamina_task_loop = QCheckBox(
            "循环执行卡片列表，直到没有可支付且未完成的卡片"
        )
        self.stamina_task_loop.setChecked(self.settings["stamina_task_loop"])
        task_plan.addWidget(self.stamina_task_loop)
        self.stamina_task_rows = []
        self.stamina_task_rows_layout = QVBoxLayout()
        self.stamina_task_rows_layout.setSpacing(8)
        task_plan.addLayout(self.stamina_task_rows_layout)
        self.stamina_task_add_button = button("新增卡片", self.add_stamina_task_row)
        task_plan.addWidget(self.stamina_task_add_button)
        task_plan.addStretch()
        self.stamina_mode_stack.addWidget(self.stamina_task_widget)
        for entry in self.settings["stamina_task_entries"]:
            self.add_stamina_task_row(entry)
        self.stamina_mode_stack.setCurrentIndex(self.stamina_plan_mode.currentIndex())
        self.stamina_plan_mode.currentIndexChanged.connect(
            self.stamina_mode_stack.setCurrentIndex
        )
        plan_scroll = QScrollArea()
        plan_scroll.setWidgetResizable(True)
        plan_scroll.setFrameShape(QFrame.Shape.NoFrame)
        plan_scroll.setWidget(plan_card)
        self.task_detail_stack.addWidget(plan_scroll)
        self.stamina_material_order.currentItemChanged.connect(self.select_stamina_goal)
        self.stamina_material_order.model().rowsMoved.connect(self.refresh_stamina_plan)
        self.stamina_goal_value.valueChanged.connect(self.update_stamina_goal)
        self.stamina_auto_material_priority.toggled.connect(self.refresh_stamina_plan)
        self.stamina_advanced_mode.toggled.connect(self.change_stamina_advanced_mode)
        self.stamina_show_material_icons.toggled.connect(self.refresh_stamina_plan)
        self.stamina_target_preset_enabled.toggled.connect(
            self.apply_stamina_target_preset
        )
        self.stamina_material_order.setCurrentRow(0)
        self.refresh_stamina_plan()
        self.mutating.extend(
            (
                self.stamina_plan_mode,
                self.stamina_auto_material_priority,
                self.stamina_material_order,
                self.stamina_goal_value,
                self.stamina_advanced_mode,
                self.stamina_show_material_icons,
                self.stamina_target_preset_enabled,
                self.stamina_target_preset,
                self.material_advanced_mode,
                self.stamina_task_widget,
            )
        )

        self.task_detail_stack.setCurrentIndex(0)
        layout.addWidget(self.task_detail_stack)

        right = QVBoxLayout()
        log_card, log_layout = card("运行日志", "实时显示连接、识别和点击状态")
        self.full_log = QPlainTextEdit()
        self.full_log.setReadOnly(True)
        self.full_log.setMaximumBlockCount(1000)
        log_layout.addWidget(self.full_log, 1)
        self.recent_log = self.full_log
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        log_layout.addWidget(self.progress)
        log_actions = QHBoxLayout()
        log_actions.addWidget(button("导出日志", self.export_logs, "small"))
        log_actions.addWidget(
            button("日志目录", lambda: self.open_folder(ROOT / "debug"), "small")
        )
        log_actions.addStretch()
        log_layout.addLayout(log_actions)
        right.addWidget(log_card, 1)
        layout.addLayout(right, 1)

        self.mutating.extend([self.connect_button])
        return page

    def build_placeholder(self, title, description, badge):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(40, 40, 40, 40)
        box, content = card(title, description)
        content.addSpacing(30)
        badge_label = label(badge, "hero")
        badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(badge_label, 1)
        layout.addWidget(box)
        return page

    def build_battle_settings(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(40, 40, 40, 40)
        box, content = card("自动战斗", "按库存目标选择养成材料并自动战斗")
        content.addWidget(label("预设队伍名称（留空使用第一个预设）", "sectionTitle"))
        self.stamina_team_name = QLineEdit(self.settings["stamina_team_name"])
        self.stamina_team_name.setMaxLength(40)
        content.addWidget(self.stamina_team_name)
        content.addWidget(label("库存保持模式每场最多领奖次数", "sectionTitle"))
        self.stamina_claim_runs = QSpinBox()
        self.stamina_claim_runs.setRange(1, 99)
        self.stamina_claim_runs.setValue(self.settings["stamina_claim_runs"])
        content.addWidget(self.stamina_claim_runs)
        content.addWidget(label("结束任务的最低体力", "sectionTitle"))
        self.stamina_min_remaining = QSpinBox()
        self.stamina_min_remaining.setRange(0, 240)
        self.stamina_min_remaining.setValue(self.settings["stamina_min_remaining"])
        content.addWidget(self.stamina_min_remaining)
        content.addStretch()
        layout.addWidget(box)
        self.mutating.extend(
            (
                self.stamina_team_name,
                self.stamina_claim_runs,
                self.stamina_min_remaining,
            )
        )
        return page

    def build_tools(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(14)
        screen_card, screen = card("设备画面", "最近一次任务截图")
        self.preview_label = label("尚未获取画面")
        self.preview_label.setObjectName("preview")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumSize(620, 360)
        screen.addWidget(self.preview_label, 1)
        self.preview_info = label("短边 720 px · PNG", "muted")
        screen.addWidget(self.preview_info)
        actions = QHBoxLayout()
        self.capture_button = button("刷新截图", self.capture, "primarySmall")
        actions.addWidget(self.capture_button)
        actions.addWidget(
            button(
                "截图目录",
                lambda: self.open_folder(ROOT / "debug" / "screenshots"),
                "small",
            )
        )
        actions.addStretch()
        screen.addLayout(actions)
        layout.addWidget(screen_card, 3)

        right_column = QVBoxLayout()
        tool_card, tools = card("设备工具", "截图与日志辅助工具")
        tools.addWidget(
            label("设备画面已从任务首页移入此处。完成开始唤醒后会自动更新。", "muted")
        )
        tools.addWidget(button("获取设备截图", self.capture))
        tools.addWidget(
            button(
                "打开截图目录", lambda: self.open_folder(ROOT / "debug" / "screenshots")
            )
        )
        tools.addWidget(
            button("打开日志目录", lambda: self.open_folder(ROOT / "debug"))
        )
        right_column.addWidget(tool_card)

        test_card, tests = card("运行测试设置", "逐项进入菜单并返回主菜单")
        self.menu_test_checks = []
        test_grid = QGridLayout()
        test_grid.setHorizontalSpacing(10)
        test_grid.setVerticalSpacing(2)
        for index, item in enumerate(MENU_TESTS):
            check = QCheckBox(item["title"])
            check.setChecked(True)
            test_grid.addWidget(check, index // 2, index % 2)
            self.menu_test_checks.append((check, item))
            self.mutating.append(check)
        tests.addLayout(test_grid)
        selection = QHBoxLayout()
        select_all = button("全选", lambda: self.set_all_menu_tests(True), "small")
        clear_all = button("清空", lambda: self.set_all_menu_tests(False), "small")
        selection.addWidget(select_all)
        selection.addWidget(clear_all)
        tests.addLayout(selection)
        self.menu_test_button = button(
            "运行菜单往返测试", self.start_menu_tests, "primarySmall"
        )
        tests.addWidget(self.menu_test_button)
        self.menu_test_progress = QProgressBar()
        self.menu_test_progress.setRange(0, 100)
        tests.addWidget(self.menu_test_progress)
        self.menu_test_status = label("就绪 · 将测试 8 个菜单", "muted")
        tests.addWidget(self.menu_test_status)
        self.mutating.extend((select_all, clear_all, self.menu_test_button))
        right_column.addWidget(test_card, 1)
        layout.addLayout(right_column, 1)
        return page

    def build_settings(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)

        menu_card, menu = card("设置", "参考 MAA 的分类设置")
        menu_card.setMinimumWidth(190)
        menu_card.setMaximumWidth(220)
        self.settings_menu = QListWidget()
        self.settings_menu.addItems(
            ("连接设置", "运行设置", "启动设置", "界面设置", "开发设置", "关于我们")
        )
        menu.addWidget(self.settings_menu, 1)
        layout.addWidget(menu_card)

        self.settings_stack = QStackedWidget()

        connection_card, connection = card("连接设置", "雷电模拟器、ADB 与开发诊断")
        self.settings_auto_detect = QCheckBox("自动检测连接")
        self.settings_auto_detect.setChecked(True)
        connection.addWidget(self.settings_auto_detect)
        connection.addWidget(label("连接配置", "muted"))
        self.settings_connection = QComboBox()
        self.settings_connection.addItem("雷电模拟器")
        connection.addWidget(self.settings_connection)
        connection.addWidget(label("连接地址", "muted"))
        address_row = QHBoxLayout()
        self.settings_address = QComboBox()
        self.settings_address.setEditable(True)
        self.settings_address.setEditText(self.address.currentText())
        address_row.addWidget(self.settings_address, 1)
        address_row.addWidget(button("搜索", self.discover_from_settings, "small"))
        connection.addLayout(address_row)
        connection.addWidget(label("ADB 路径", "muted"))
        adb_row = QHBoxLayout()
        self.settings_adb = QLineEdit(self.adb.text())
        self.settings_adb.setPlaceholderText("自动从雷电注册表发现")
        adb_row.addWidget(self.settings_adb, 1)
        adb_row.addWidget(button("选择", self.browse_settings_adb, "small"))
        connection.addLayout(adb_row)
        connection.addWidget(label("LD 安装路径由 ADB 路径自动推断", "muted"))
        connection.addWidget(button("连接模拟器", self.connect_from_settings))
        self.settings_status = label("●  未连接", "status")
        connection.addWidget(self.settings_status)
        connection.addSpacing(8)
        connection.addWidget(label("连接测试", "sectionTitle"))
        connection.addWidget(
            label("工具已从任务队列移入设置，不参与日常任务勾选。", "muted")
        )
        test_row = QHBoxLayout()
        self.settings_capture_button = button("获取设备截图", self.capture)
        self.diagnostic_button = button("验证任务引擎", self.run_diagnostic)
        test_row.addWidget(self.settings_capture_button)
        test_row.addWidget(self.diagnostic_button)
        connection.addLayout(test_row)
        connection.addStretch()
        self.settings_stack.addWidget(connection_card)

        resource_card, content = card("运行设置", "自定义 Pipeline 开发入口")
        content.addWidget(label("任务出错时", "sectionTitle"))
        self.task_error_action = QComboBox()
        self.task_error_action.addItem("跳过当前任务并继续（默认）", "skip")
        self.task_error_action.addItem("停止全部任务", "stop")
        self.task_error_action.setCurrentIndex(
            1 if self.settings.get("task_error_action", "skip") == "stop" else 0
        )
        self.task_error_action.setToolTip(
            "跳过时会先恢复主界面并用 ESC 退出确认框验证，再执行下一项"
        )
        content.addWidget(self.task_error_action)
        content.addWidget(label("任务资源目录", "muted"))
        row = QHBoxLayout()
        self.resource = QLineEdit(self.settings["resource"])
        row.addWidget(self.resource, 1)
        row.addWidget(button("选择目录", self.browse_resource, "small"))
        content.addLayout(row)
        content.addWidget(label("新增 Pipeline 入口节点", "muted"))
        row = QHBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("例如 DailyReward")
        row.addWidget(self.entry, 1)
        row.addWidget(button("添加任务", self.add_custom, "small"))
        row.addWidget(button("移除已选自定义任务", self.remove_custom, "small"))
        content.addLayout(row)
        content.addWidget(button("保存设置", self.save))
        content.addWidget(
            button(
                "打开开发说明",
                lambda: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(
                        str(ROOT / "docs" / "zh_cn" / "develop" / "desktop_gui.md")
                    )
                ),
            )
        )
        content.addStretch()
        self.settings_stack.addWidget(resource_card)
        self.mutating.append(self.task_error_action)

        self.settings_stack.addWidget(
            self.build_settings_placeholder(
                "启动设置", "开始任务时自动启动目标雷电实例，并等待 ADB 就绪。"
            )
        )
        self.settings_stack.addWidget(
            self.build_settings_placeholder(
                "界面设置", "当前使用 FtbP5X-MAA 绿黑主题与 MAA 分类布局。"
            )
        )
        developer_card, developer = card(
            "开发设置", "实机 OCR 和 MaaFramework 识别结果可视化"
        )
        developer.addWidget(label("模拟器识别标识框", "sectionTitle"))
        self.debug_overlay_choice = QComboBox()
        self.debug_overlay_choice.addItem("禁用标识框（默认）", False)
        self.debug_overlay_choice.addItem("开启标识框", True)
        self.debug_overlay_choice.setCurrentIndex(
            1 if self.settings["debug_recognition_overlay"] else 0
        )
        developer.addWidget(self.debug_overlay_choice)
        developer.addWidget(
            label(
                "开启后在雷电模拟器画面上绘制 OCR 文字框、识别范围及分数；"
                "遮罩透传鼠标操作。任务运行时显示实际识别结果，空闲时定期识别当前画面。",
                "muted",
            )
        )
        self.overlay_probe_button = button("立即识别当前画面", self.maybe_probe_overlay)
        developer.addWidget(self.overlay_probe_button)
        self.debug_overlay_status = label("连接模拟器后可显示识别框", "muted")
        developer.addWidget(self.debug_overlay_status)
        developer.addSpacing(18)
        developer.addWidget(label("体力消耗核验", "sectionTitle"))
        developer.addWidget(
            label(
                "逐卡进入三级确认页，核对名称与 READY 下方的单次体力消耗，"
                "保存实机截图和结果；跳过往日回溯，不进入战斗。完成后返回主界面。",
                "muted",
            )
        )
        self.stamina_audit_button = button(
            "运行体力消耗核验", self.run_stamina_cost_audit_test
        )
        developer.addWidget(self.stamina_audit_button)
        self.mutating.append(self.stamina_audit_button)
        developer.addStretch()
        self.settings_stack.addWidget(developer_card)
        self.debug_overlay_choice.currentIndexChanged.connect(
            self.on_overlay_choice_changed
        )
        self.settings_stack.addWidget(
            self.build_settings_placeholder(
                "关于我们", "FtbP5X-MAA · MaaFramework 5.14.3"
            )
        )
        layout.addWidget(self.settings_stack, 1)
        self.settings_menu.currentRowChanged.connect(
            self.settings_stack.setCurrentIndex
        )
        self.settings_menu.setCurrentRow(0)

        self.adb.textChanged.connect(self.settings_adb.setText)
        self.settings_adb.textChanged.connect(self.adb.setText)
        self.address.lineEdit().textChanged.connect(self.settings_address.setEditText)
        self.settings_address.lineEdit().textChanged.connect(self.address.setEditText)
        return page

    @staticmethod
    def build_settings_placeholder(title, description):
        box, content = card(title, description)
        content.addStretch()
        return box

    def add_task(self, task_id, title, description, entry=None):
        row = QFrame()
        row.setObjectName("taskRow")
        box = QHBoxLayout(row)
        box.setContentsMargins(8, 5, 8, 5)
        check = QCheckBox(title)
        check.setChecked(task_id in self.settings["selected"])
        check.setToolTip(description)
        box.addWidget(check, 1)
        status = label("")
        status.setObjectName("taskStatus")
        status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status.setFixedSize(24, 24)
        status.setToolTip("任务尚未执行")
        box.addWidget(status)
        gear = QPushButton("⚙")
        gear.setObjectName("gear")
        gear.setToolTip(description)
        gear.setFixedSize(30, 30)
        gear.clicked.connect(
            lambda checked=False, item_id=task_id: self.show_task_settings(item_id)
        )
        box.addWidget(gear)
        self.check_layout.addWidget(row)
        task = {"id": task_id, "title": title, "entry": entry}
        self.task_checks.append((check, task, row))
        self.task_status_labels[task_id] = status
        self.mutating.extend((check, gear))

    def add_stamina_task_row(self, entry=None):
        if not isinstance(entry, dict):
            entry = {
                "category": "materials",
                "tier": None,
                "card": STAMINA_CARDS["materials"][0],
                "claim_runs": "auto",
                "planned_runs": 1,
            }
        frame = QFrame()
        frame.setObjectName("taskRow")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(8, 6, 8, 6)
        top = QHBoxLayout()
        number = label("", "sectionTitle")
        category = QComboBox()
        for key, title in STAMINA_CATEGORY_NAMES.items():
            category.addItem(title, key)
        category.setCurrentIndex(category.findData(entry["category"]))
        tier = QComboBox()
        for value in PERSONA_CARDS_BY_TIER:
            tier.addItem(f"{value} 阶", value)
        tier.setCurrentIndex(max(0, tier.findData(entry["tier"])))
        card_choice = QComboBox()
        top.addWidget(number)
        top.addWidget(category)
        top.addWidget(tier)
        top.addWidget(card_choice, 1)
        layout.addLayout(top)
        bottom = QHBoxLayout()
        bottom.addWidget(label("领奖次数"))
        claim = QComboBox()
        for count in range(1, 6):
            claim.addItem(str(count), count)
        claim.addItem("自动最大（最多 5）", "auto")
        claim.setCurrentIndex(claim.findData(entry["claim_runs"]))
        bottom.addWidget(claim)
        bottom.addWidget(label("刷取回数"))
        planned = QSpinBox()
        planned.setRange(1, TASK_MAX_RUNS)
        planned.setValue(entry["planned_runs"])
        bottom.addWidget(planned)
        up = button("↑", lambda: self.move_stamina_task_row(row, -1), "small")
        down = button("↓", lambda: self.move_stamina_task_row(row, 1), "small")
        delete = button("删除", lambda: self.remove_stamina_task_row(row), "small")
        bottom.addWidget(up)
        bottom.addWidget(down)
        bottom.addWidget(delete)
        layout.addLayout(bottom)
        row = {
            "widget": frame,
            "number": number,
            "category": category,
            "tier": tier,
            "card": card_choice,
            "claim_runs": claim,
            "planned_runs": planned,
        }
        self.stamina_task_rows.append(row)
        self.stamina_task_rows_layout.addWidget(frame)
        self.refresh_stamina_task_cards(row, entry["card"])
        category.currentIndexChanged.connect(
            lambda _index, item=row: self.refresh_stamina_task_cards(item)
        )
        tier.currentIndexChanged.connect(
            lambda _index, item=row: self.refresh_stamina_task_cards(item)
        )
        self.renumber_stamina_task_rows()

    def refresh_stamina_task_cards(self, row, preferred=None):
        category = row["category"].currentData()
        is_persona = category == "personas"
        row["tier"].setVisible(is_persona)
        cards = (
            PERSONA_CARDS_BY_TIER[row["tier"].currentData()]
            if is_persona
            else tuple(card for card in STAMINA_CARDS[category] if card != "往日回溯")
        )
        choice = row["card"]
        previous = preferred or choice.currentData()
        choice.blockSignals(True)
        choice.clear()
        icon_by_card = {}
        if category == "materials":
            try:
                inventory = load_material_inventory()
                icons = {
                    item["name"]: MATERIAL_ICON_DIR / item["icon"]
                    for item in (inventory or {}).get("items", [])
                }
                icon_by_card = {
                    card: icons.get(rewards[0])
                    for card, rewards in MATERIAL_CARD_REWARDS
                }
            except (OSError, ValueError, TypeError, KeyError):
                pass
        for card in cards:
            icon_path = icon_by_card.get(card)
            if icon_path is not None and icon_path.is_file():
                choice.addItem(QIcon(str(icon_path)), card, card)
            else:
                choice.addItem(card, card)
        choice.setCurrentIndex(max(0, choice.findData(previous)))
        choice.blockSignals(False)

    def renumber_stamina_task_rows(self):
        for index, row in enumerate(self.stamina_task_rows, 1):
            row["number"].setText(f"{index}.")

    def move_stamina_task_row(self, row, offset):
        index = self.stamina_task_rows.index(row)
        target = index + offset
        if not 0 <= target < len(self.stamina_task_rows):
            return
        self.stamina_task_rows.pop(index)
        self.stamina_task_rows.insert(target, row)
        self.stamina_task_rows_layout.removeWidget(row["widget"])
        self.stamina_task_rows_layout.insertWidget(target, row["widget"])
        self.renumber_stamina_task_rows()

    def remove_stamina_task_row(self, row):
        self.stamina_task_rows.remove(row)
        self.stamina_task_rows_layout.removeWidget(row["widget"])
        row["widget"].deleteLater()
        self.renumber_stamina_task_rows()

    def stamina_task_entries(self):
        return [
            {
                "category": row["category"].currentData(),
                "tier": (
                    row["tier"].currentData()
                    if row["category"].currentData() == "personas"
                    else None
                ),
                "card": row["card"].currentData(),
                "claim_runs": row["claim_runs"].currentData(),
                "planned_runs": row["planned_runs"].value(),
            }
            for row in self.stamina_task_rows
        ]

    def stamina_order_names(self):
        return [
            self.stamina_material_order.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.stamina_material_order.count())
        ]

    def populate_stamina_material_order(self):
        advanced = self.stamina_advanced_mode.isChecked()
        self.stamina_material_order.clear()
        for name in self.stamina_orders[advanced]:
            self.stamina_material_order.addItem(name)
            self.stamina_material_order.item(
                self.stamina_material_order.count() - 1
            ).setData(Qt.ItemDataRole.UserRole, name)

    def change_stamina_advanced_mode(self, enabled):
        self.stamina_orders[not enabled] = self.stamina_order_names()
        self.populate_stamina_material_order()
        self.stamina_material_order.setCurrentRow(0)
        self.refresh_stamina_plan()

    def apply_stamina_target_preset(self, enabled):
        self.stamina_target_preset.setEnabled(enabled)
        if not enabled:
            return
        self.stamina_advanced_targets = dict(LEVEL_80_MATERIAL_TARGETS)
        self.stamina_advanced_mode.setChecked(True)
        self.populate_stamina_material_order()
        self.stamina_material_order.setCurrentRow(0)
        self.refresh_stamina_plan()

    def refresh_material_inventory(self, *_signal_args):
        if not hasattr(self, "material_rows"):
            return
        while self.material_rows.count():
            item = self.material_rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        try:
            inventory = load_material_inventory()
        except (OSError, ValueError, TypeError) as exc:
            self.material_status.setText(f"材料记录读取失败：{exc}")
            return
        if inventory is None:
            self.material_status.setText("尚未扫描 · 运行“材料识别”后显示物品")
            return
        advanced = self.material_advanced_mode.isChecked()
        try:
            raw = material_balances(inventory)
        except (ValueError, TypeError) as exc:
            self.material_status.setText(f"材料记录读取失败：{exc}")
            return
        balances = advanced_material_balances(raw) if advanced else raw
        items = {item["name"]: item for item in inventory["items"]}
        names = ADVANCED_MATERIAL_NAMES if advanced else MATERIAL_NAMES
        self.material_status.setText(
            f"上次扫描：{inventory['scanned_at']} · 显示 {len(names)} 种材料"
        )
        for index, name in enumerate(names):
            item = items[name]
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(3, 3, 3, 3)
            icon = QLabel()
            icon.setFixedSize(54, 54)
            path = MATERIAL_ICON_DIR / item["icon"]
            pixmap = QPixmap(str(path))
            if not pixmap.isNull():
                icon.setPixmap(
                    pixmap.scaled(
                        54,
                        54,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            layout.addWidget(icon)
            quantity = display_material_quantity(name, balances[name], advanced)
            layout.addWidget(label(f"{name}：{quantity}"))
            self.material_rows.addWidget(row, index // 2, index % 2)
        if hasattr(self, "stamina_plan_preview"):
            self.refresh_stamina_plan()
        for task_row in getattr(self, "stamina_task_rows", ()):
            if task_row["category"].currentData() == "materials":
                self.refresh_stamina_task_cards(
                    task_row, task_row["card"].currentData()
                )

    def select_stamina_goal(self, item, _previous=None):
        if item is None:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        advanced = self.stamina_advanced_mode.isChecked()
        targets = (
            self.stamina_advanced_targets if advanced else self.stamina_material_targets
        )
        self.stamina_goal_value.blockSignals(True)
        self.stamina_goal_value.setDecimals(
            2 if advanced and name in MATERIAL_CONVERSIONS else 0
        )
        self.stamina_goal_value.setValue(targets[name])
        self.stamina_goal_value.blockSignals(False)
        self.stamina_goal_item.setText(
            f"{name} · 来源卡片：{MATERIAL_FARM_CARD[name]} · 目标数量"
        )

    def update_stamina_goal(self, value):
        item = self.stamina_material_order.currentItem()
        if item is None:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        advanced = self.stamina_advanced_mode.isChecked()
        targets = (
            self.stamina_advanced_targets if advanced else self.stamina_material_targets
        )
        targets[name] = (
            value if advanced and name in MATERIAL_CONVERSIONS else int(value)
        )
        if self.stamina_target_preset_enabled.isChecked():
            self.stamina_target_preset_enabled.setChecked(False)
        self.refresh_stamina_plan()

    def refresh_stamina_plan(self, *_signal_args):
        try:
            inventory = load_material_inventory()
            balances = material_balances(inventory)
        except (OSError, ValueError, TypeError) as exc:
            balances = None
            self.stamina_plan_preview.setPlainText(str(exc))
        advanced = self.stamina_advanced_mode.isChecked()
        display_balances = (
            advanced_material_balances(balances)
            if advanced and balances is not None
            else balances
        )
        targets = (
            self.stamina_advanced_targets if advanced else self.stamina_material_targets
        )
        inventory_items = (
            {item["name"]: item for item in inventory["items"]}
            if balances is not None
            else {}
        )
        order = []
        for index in range(self.stamina_material_order.count()):
            item = self.stamina_material_order.item(index)
            name = item.data(Qt.ItemDataRole.UserRole)
            order.append(name)
            current = (
                "未识别"
                if display_balances is None
                else display_material_quantity(name, display_balances[name], advanced)
            )
            target = display_material_quantity(name, targets[name], advanced)
            item.setText(f"{name}  当前 {current}  目标 {target}")
            icon_path = MATERIAL_ICON_DIR / inventory_items.get(name, {}).get(
                "icon", ""
            )
            item.setIcon(
                QIcon(str(icon_path))
                if (
                    self.stamina_show_material_icons.isChecked() and icon_path.is_file()
                )
                else QIcon()
            )
            item.setToolTip(f"来源：{MATERIAL_FARM_CARD[name]}")
        if balances is None:
            return
        plan = inventory_keep_plan(
            balances,
            targets,
            order,
            self.stamina_auto_material_priority.isChecked(),
            advanced_mode=advanced,
        )
        if not plan:
            self.stamina_plan_preview.setPlainText(
                "没有待刷取的材料；目标为 0 或库存已达到目标。"
            )
            return
        lines = [
            f"{index}. {need.name} "
            f"{display_material_quantity(need.name, need.current, advanced)}/"
            f"{display_material_quantity(need.name, need.target, advanced)} "
            f"缺 {display_material_quantity(need.name, need.shortfall, advanced)}"
            f"（{float(need.shortage_ratio) * 100:.1f}%）"
            f" → {need.card}"
            for index, need in enumerate(plan, 1)
        ]
        self.stamina_plan_preview.setPlainText("\n".join(lines))

    def show_task_settings(self, task_id):
        if task_id == "wakeup":
            self.task_detail_stack.setCurrentIndex(1)
            self.log("已打开开始唤醒的连接与启动设置")
        elif task_id == "daily_commission":
            self.task_detail_stack.setCurrentIndex(2)
            self.log("已打开每日委托流程说明")
        elif task_id == "daily_gift":
            self.task_detail_stack.setCurrentIndex(3)
            self.log("已打开每日赠礼流程说明")
        elif task_id == "palace":
            self.task_detail_stack.setCurrentIndex(4)
            self.log("已打开我的宫殿流程说明")
        elif task_id == "city_schedule":
            self.task_detail_stack.setCurrentIndex(5)
            self.log("已打开都市日程流程说明")
        elif task_id == "stamina":
            self.task_detail_stack.setCurrentIndex(6)
            self.refresh_material_inventory()
            self.log("已打开材料背包")
        elif task_id == "mail_claim":
            self.task_detail_stack.setCurrentIndex(7)
            self.log("已打开领取邮件流程说明")
        elif task_id == "stamina_spend":
            self.task_detail_stack.setCurrentIndex(8)
            self.refresh_stamina_plan()
            self.log("已打开消耗体力的库存保持计划")
        else:
            self.pages.setCurrentIndex(3)
            self.nav_group.button(3).setChecked(True)
            self.settings_menu.setCurrentRow(1)

    def set_all_tasks(self, checked):
        for check, _, _ in self.task_checks:
            if check.isEnabled():
                check.setChecked(checked)

    def current_settings(self):
        self.stamina_orders[self.stamina_advanced_mode.isChecked()] = (
            self.stamina_order_names()
        )
        return {
            "adb": self.adb.text().strip(),
            "address": self.address.currentText().strip(),
            "resource": self.resource.text().strip(),
            "custom_tasks": [
                task["entry"] for _, task, _ in self.task_checks if task["entry"]
            ],
            "selected": [
                task["id"] for check, task, _ in self.task_checks if check.isChecked()
            ],
            "daily_use_refresh_coupon": self.daily_use_refresh_coupon.isChecked(),
            "palace_affinity_count": self.palace_affinity_count.currentIndex(),
            "city_high_reward_multiplier": self.city_high_reward_multiplier.currentData(),
            "city_priority": [
                self.city_priority_list.item(index).data(Qt.ItemDataRole.UserRole)
                for index in range(self.city_priority_list.count())
            ],
            "city_blacklist": [
                kind
                for kind, checked in (
                    ("movie", self.city_blacklist_movie.isChecked()),
                    ("divination", self.city_blacklist_divination.isChecked()),
                )
                if checked
            ],
            "city_personality_values": {
                name: spin.value()
                for name, spin in self.city_personality_values.items()
            },
            "city_claim_personality_overflow": self.city_claim_personality_overflow.isChecked(),
            "stamina_category": self.settings["stamina_category"],
            "stamina_persona_tier": self.settings["stamina_persona_tier"],
            "stamina_card": self.settings["stamina_card"],
            "stamina_plan_mode": self.stamina_plan_mode.currentData(),
            "stamina_task_entries": self.stamina_task_entries(),
            "stamina_task_loop": self.stamina_task_loop.isChecked(),
            "stamina_auto_material_priority": (
                self.stamina_auto_material_priority.isChecked()
            ),
            "material_advanced_mode": self.material_advanced_mode.isChecked(),
            "stamina_advanced_mode": self.stamina_advanced_mode.isChecked(),
            "stamina_show_material_icons": (
                self.stamina_show_material_icons.isChecked()
            ),
            "stamina_target_preset_enabled": self.stamina_target_preset_enabled.isChecked(),
            "stamina_target_preset": self.stamina_target_preset.currentData(),
            "stamina_team_name": self.stamina_team_name.text().strip(),
            "stamina_claim_runs": self.stamina_claim_runs.value(),
            "stamina_min_remaining": self.stamina_min_remaining.value(),
            "stamina_material_order": self.stamina_orders[False],
            "stamina_material_targets": dict(self.stamina_material_targets),
            "stamina_advanced_order": self.stamina_orders[True],
            "stamina_advanced_targets": dict(self.stamina_advanced_targets),
            "task_error_action": self.task_error_action.currentData(),
            "debug_recognition_overlay": self.debug_overlay_choice.currentData(),
        }

    def save(self):
        try:
            self.settings = self.current_settings()
            save_settings(self.settings)
            self.log("设置已保存")
            return True
        except OSError as exc:
            self.on_error(f"保存设置失败：{exc}")
            return False

    def log(self, text):
        line = f"{datetime.now():%H:%M:%S}  {text}"
        self.full_log.appendPlainText(line)
        try:
            folder = ROOT / "debug"
            folder.mkdir(exist_ok=True)
            with (folder / "desktop.log").open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        except OSError:
            pass

    def refresh_enabled(self):
        for item in self.mutating:
            item.setEnabled(not self.busy)
        self.start_button.setEnabled(not self.busy)
        self.start_button.setVisible(not self.busy)
        self.capture_button.setEnabled(not self.busy)
        self.settings_capture_button.setEnabled(not self.busy)
        self.diagnostic_button.setEnabled(not self.busy)
        self.overlay_probe_button.setEnabled(self.connected and not self.busy)
        self.stop_button.setVisible(self.busy)
        self.stop_button.setEnabled(self.busy)

    def on_overlay_choice_changed(self, _index):
        enabled = bool(self.debug_overlay_choice.currentData())
        self.backend.debug_boxes_enabled = enabled
        self.recognition_overlay.set_connection(
            self.backend.connection_adb or self.adb.text().strip(),
            self.backend.connection_address or self.address.currentText().strip(),
        )
        self.recognition_overlay.set_enabled(enabled)
        self.overlay_probe_error = None
        if enabled:
            self.debug_overlay_status.setText("已开启 · 连接模拟器后自动显示识别框")
            QTimer.singleShot(100, self.maybe_probe_overlay)
        else:
            self.stop_overlay_probe()
            self.debug_overlay_status.setText("已禁用识别框")
        self.save()

    def maybe_probe_overlay(self, _checked=False):
        if (
            not self.debug_overlay_choice.currentData()
            or not self.connected
            or self.busy
            or self.overlay_probe_error is not None
            or self.overlay_probe is not None
        ):
            return
        self.overlay_probe = OverlayProbeWorker(self.backend, self)
        self.overlay_probe.failed.connect(self.on_overlay_probe_error)
        self.overlay_probe.finished.connect(self.overlay_probe_finished)
        self.overlay_probe.start()

    def on_overlay_probe_error(self, message):
        self.overlay_probe_error = message
        self.debug_overlay_status.setText(f"OCR 预览失败：{message}")
        self.log(f"开发标识框 OCR 预览失败 · {message}")

    def overlay_probe_finished(self):
        worker = self.overlay_probe
        if worker is not None:
            worker.deleteLater()
            self.overlay_probe = None

    def stop_overlay_probe(self) -> bool:
        worker = self.overlay_probe
        if worker is None or not worker.isRunning():
            return True
        worker.cancel.set()
        return worker.wait(5000)

    def set_task_status(self, task_id, state):
        status = self.task_status_labels.get(task_id)
        if status is None:
            return
        appearances = {
            "idle": ("", ""),
            "running": ("…", "color: #f1c75b; font-size: 18px; font-weight: 800;"),
            "success": ("✓", "color: #65e695; font-size: 19px; font-weight: 900;"),
            "failed": ("✕", "color: #ff6b73; font-size: 18px; font-weight: 900;"),
        }
        text, style = appearances.get(state, appearances["idle"])
        status.setText(text)
        status.setStyleSheet(style)
        tooltips = {
            "idle": "任务尚未执行",
            "running": "任务正在运行",
            "success": "任务目标已完成",
            "failed": "任务停止或未达到完成标准",
        }
        status.setToolTip(tooltips.get(state, tooltips["idle"]))

    def launch(self, action, callback, text):
        if self.busy:
            return
        if not self.stop_overlay_probe():
            self.on_error("OCR 预览仍在运行，请稍后重试")
            return
        self.busy = True
        self.operation_failed = False
        self.state_text.setText(text)
        self.refresh_enabled()
        self.worker = Worker(action, self)
        self.worker.message.connect(self.log)
        self.worker.failed.connect(self.on_error)
        self.worker.cancelled.connect(self.on_cancelled)
        self.worker.preview.connect(self.show_preview)
        self.worker.progress.connect(self.update_progress)
        self.worker.task_status.connect(self.set_task_status)
        self.worker.result.connect(callback)
        self.worker.finished.connect(self.finished)
        self.worker.start()

    def finished(self):
        self.busy = False
        self.stop_button.setText("■  停止当前脚本")
        if not self.connected:
            self.status.setText("●  未连接")
            self.settings_status.setText("●  未连接")
        self.refresh_enabled()
        QTimer.singleShot(300, self.maybe_probe_overlay)
        if not self.operation_failed:
            self.state_text.setText(
                "就绪 · 已连接" if self.connected else "就绪 · 未连接"
            )
        self.menu_testing = False
        self.worker.deleteLater()
        self.worker = None
        if self.close_pending:
            self.close()

    def on_error(self, text):
        self.operation_failed = True
        self.log(f"失败 · {text}")
        self.state_text.setText("操作失败 · 请查看运行日志")
        if self.menu_testing:
            self.menu_test_status.setText(f"测试失败 · {text}")

    def on_cancelled(self):
        self.operation_failed = True
        self.log("操作已停止")
        self.state_text.setText("已停止")
        if self.menu_testing:
            self.menu_test_status.setText("菜单往返测试已停止")

    def discover(self):
        self.launch(
            lambda w: self.backend.discover(self.adb.text().strip()),
            self.devices_found,
            "正在搜索设备…",
        )

    def devices_found(self, devices):
        previous = self.address.currentText()
        settings_previous = self.settings_address.currentText()
        addresses = [
            device.address
            for device in {item.address: item for item in devices}.values()
        ]
        self.address.blockSignals(True)
        self.address.clear()
        self.address.addItems(addresses)
        if previous:
            self.address.setEditText(previous)
        self.address.blockSignals(False)
        self.settings_address.blockSignals(True)
        self.settings_address.clear()
        self.settings_address.addItems(addresses)
        if settings_previous or previous:
            self.settings_address.setEditText(settings_previous or previous)
        self.settings_address.blockSignals(False)
        for device in {item.address: item for item in devices}.values():
            self.log(f"发现设备 · {device.name} · {device.address}")
        if not devices:
            self.log("未发现运行中的设备；开始任务时将自动启动雷电")

    def discover_from_settings(self):
        self.adb.setText(self.settings_adb.text().strip())
        self.address.setEditText(self.settings_address.currentText().strip())
        self.discover()

    def connect_device(self):
        if not self.save():
            return
        data = dict(self.settings)
        self.connected = False
        self.status.setText("●  正在连接")
        self.settings_status.setText("●  正在连接")
        self.launch(
            lambda w: self.backend.ensure_connection(
                data["adb"], data["address"], w.cancel, w.message.emit
            ),
            self.device_connected,
            "正在启动并连接模拟器…",
        )

    def device_connected(self, device):
        if Path(device.adb_path).is_file():
            self.adb.setText(str(device.adb_path))
        self.address.setEditText(device.address)
        self.connected = True
        self.status.setText(f"●  已连接 {device.address}")
        self.settings_status.setText(f"●  已连接 {device.address}")
        self.recognition_overlay.set_connection(str(device.adb_path), device.address)
        self.overlay_probe_error = None
        self.debug_overlay_status.setText(
            "已连接 · 标识框已开启"
            if self.debug_overlay_choice.currentData()
            else "已连接 · 标识框已禁用"
        )
        self.save()
        QTimer.singleShot(300, self.maybe_probe_overlay)

    def connect_from_settings(self):
        self.adb.setText(self.settings_adb.text().strip())
        self.address.setEditText(self.settings_address.currentText().strip())
        self.connect_device()

    def start_tasks(self):
        tasks = [dict(task) for check, task, _ in self.task_checks if check.isChecked()]
        if not tasks:
            self.log("请至少勾选一个任务")
            return
        if not self.save():
            return
        self.progress.setValue(0)
        for _, task, _ in self.task_checks:
            self.set_task_status(task["id"], "idle")
        data = dict(self.settings)
        if not self.connected:
            self.status.setText("●  自动连接中")

        def action(worker):
            try:
                device = self.backend.ensure_connection(
                    data["adb"], data["address"], worker.cancel, worker.message.emit
                )
            except Exception:
                worker.task_status.emit(tasks[0]["id"], "failed")
                raise
            execute_queue(
                self.backend,
                tasks,
                data,
                worker.cancel,
                worker.message.emit,
                worker.preview.emit,
                worker.progress.emit,
                worker.task_status.emit,
            )
            return device

        self.launch(action, self.tasks_finished, "正在启动、连接并执行任务…")

    def tasks_finished(self, device):
        self.device_connected(device)
        self.refresh_material_inventory()
        self.log("全部已选任务执行完成")

    def run_stamina_cost_audit_test(self):
        if not self.save():
            return
        data = dict(self.settings)

        def action(worker):
            device = self.backend.ensure_connection(
                data["adb"], data["address"], worker.cancel, worker.message.emit
            )
            execute_queue(
                self.backend,
                [{"id": "stamina_cost_audit", "title": "体力消耗核验", "entry": None}],
                {"task_error_action": "stop"},
                worker.cancel,
                worker.message.emit,
                worker.preview.emit,
                worker.progress.emit,
            )
            return device

        self.launch(action, self.stamina_cost_audit_test_finished, "正在核验体力消耗…")

    def stamina_cost_audit_test_finished(self, device):
        self.device_connected(device)
        self.log("开发测试完成 · 体力消耗核验")

    def capture(self):
        if not self.save():
            return
        data = dict(self.settings)

        def action(worker):
            device = self.backend.ensure_connection(
                data["adb"], data["address"], worker.cancel, worker.message.emit
            )
            return device, str(self.backend.capture(worker.cancel))

        self.launch(action, self.capture_finished, "正在连接并获取设备截图…")

    def capture_finished(self, result):
        device, path = result
        self.device_connected(device)
        self.show_preview(path)

    def run_diagnostic(self):
        if not self.save():
            return
        data = dict(self.settings)

        def action(worker):
            device = self.backend.ensure_connection(
                data["adb"], data["address"], worker.cancel, worker.message.emit
            )
            self.backend.pipeline(CONNECTION_RESOURCE, "ConnectionCheck", worker.cancel)
            return device

        self.launch(action, self.diagnostic_finished, "正在验证 MaaFramework 任务引擎…")

    def diagnostic_finished(self, device):
        self.device_connected(device)
        self.log("任务引擎验证通过 · ConnectionCheck")

    def set_all_menu_tests(self, checked):
        for check, _ in self.menu_test_checks:
            check.setChecked(checked)

    def start_menu_tests(self):
        selected = [
            dict(item) for check, item in self.menu_test_checks if check.isChecked()
        ]
        if not selected:
            self.log("请至少选择一个菜单测试")
            return
        if not self.save():
            return
        data = dict(self.settings)
        self.menu_testing = True
        self.menu_test_progress.setValue(0)
        self.menu_test_status.setText(f"正在测试 · 0 / {len(selected)}")

        def action(worker):
            device = self.backend.ensure_connection(
                data["adb"], data["address"], worker.cancel, worker.message.emit
            )
            for index, item in enumerate(selected, 1):
                worker.message.emit(f"菜单测试开始 · {item['title']}")
                self.backend.pipeline(BUILTIN_RESOURCE, item["entry"], worker.cancel)
                worker.message.emit(f"菜单测试通过 · {item['title']} · 已返回主菜单")
                worker.progress.emit(index, len(selected))
            path = self.backend.capture(worker.cancel)
            worker.preview.emit(str(path))
            return device, len(selected)

        self.launch(action, self.menu_tests_finished, "正在运行菜单往返测试…")

    def menu_tests_finished(self, result):
        device, count = result
        self.device_connected(device)
        self.menu_test_progress.setValue(100)
        self.menu_test_status.setText(f"全部通过 · {count} / {count}")
        self.log(f"菜单往返测试完成 · {count} 项全部通过")

    def show_preview(self, path):
        self.last_capture = path
        self.pixmap = QPixmap(path)
        self.fit_preview()
        self.preview_info.setText(
            f"{self.pixmap.width()} × {self.pixmap.height()} · {datetime.now():%H:%M:%S}"
        )
        self.log(f"设备画面已更新 · {Path(path).name}")

    def fit_preview(self):
        if not self.pixmap.isNull():
            self.preview_label.setPixmap(
                self.pixmap.scaled(
                    self.preview_label.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "preview_label"):
            self.fit_preview()

    def update_progress(self, done, total):
        self.progress.setValue(round(done / total * 100))
        self.menu_test_progress.setValue(round(done / total * 100))
        if self.menu_testing:
            self.menu_test_status.setText(f"正在测试 · {done} / {total}")
        self.state_text.setText(f"任务进度 · {done} / {total}")

    def stop_work(self):
        if self.worker:
            self.worker.cancel.set()
            self.stop_button.setEnabled(False)
            self.stop_button.setText("正在停止…")
            self.state_text.setText("正在停止…")
            self.log("已请求停止")

    def browse_adb(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择雷电 adb.exe", "", "ADB (adb.exe)"
        )
        if path:
            self.adb.setText(path)
            self.connected = False
            self.refresh_enabled()

    def browse_settings_adb(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择雷电 adb.exe", "", "ADB (adb.exe)"
        )
        if path:
            self.settings_adb.setText(path)
            self.connected = False
            self.refresh_enabled()

    def browse_resource(self):
        path = QFileDialog.getExistingDirectory(
            self, "选择资源目录", self.resource.text()
        )
        if path:
            self.resource.setText(path)

    def add_custom(self):
        entry = self.entry.text().strip()
        if not entry or any(task["entry"] == entry for _, task, _ in self.task_checks):
            self.log("请输入不重复的 Pipeline 入口节点名")
            return
        self.add_task(f"custom:{entry}", entry, "自定义 Pipeline", entry)
        self.entry.clear()
        self.save()

    def remove_custom(self):
        targets = [
            (check, task, row)
            for check, task, row in self.task_checks
            if check.isChecked() and task["entry"]
        ]
        if not targets:
            self.log("没有勾选可移除的自定义任务")
            return
        for check, task, row in targets:
            self.task_checks.remove((check, task, row))
            self.task_status_labels.pop(task["id"], None)
            for widget in (check, *row.findChildren(QPushButton)):
                if widget in self.mutating:
                    self.mutating.remove(widget)
            row.deleteLater()
        self.save()
        self.log(f"已移除 {len(targets)} 个自定义任务")

    def export_logs(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出日志", "FtbP5X-MAA.log", "日志 (*.log)"
        )
        if path:
            Path(path).write_text(self.full_log.toPlainText(), encoding="utf-8")
            self.log("日志已导出")

    def open_folder(self, path):
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
            self.close_pending = True
            self.stop_work()
            return
        if not self.stop_overlay_probe():
            event.ignore()
            QTimer.singleShot(500, self.close)
            return
        self.recognition_overlay.set_enabled(False)
        if not self.save():
            answer = QMessageBox.question(
                self, "设置未保存", "无法保存设置，仍然关闭窗口？"
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("FtbP5X-MAA")
    app.setOrganizationName("FtbP5X-MAA")
    app.setStyle("Fusion")
    window = MainWindow()
    if "--verify-material-ui" in sys.argv:
        rows = [
            window.stamina_material_order.item(index)
            for index in range(window.stamina_material_order.count())
        ]
        report = {
            "advanced_inventory": window.material_advanced_mode.isChecked(),
            "advanced_plan": window.stamina_advanced_mode.isChecked(),
            "show_icons": window.stamina_show_material_icons.isChecked(),
            "plan_rows": len(rows),
            "loaded_icons": sum(not item.icon().isNull() for item in rows),
            "first_row": rows[0].text() if rows else "",
        }
        report["passed"] = bool(
            report["advanced_inventory"]
            and report["advanced_plan"]
            and report["show_icons"]
            and report["plan_rows"] == 11
            and report["loaded_icons"] == 11
            and "201.22" in report["first_row"]
        )
        folder = ROOT / "debug"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "material_ui_selftest.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return 0 if report["passed"] else 1
    window.show()
    if "--verify-overlay" in sys.argv:
        from .recognition_overlay import render_client_rect

        window.backend.debug_boxes_enabled = True
        window.recognition_overlay.set_enabled(True)
        report = {"started": False, "ocr_count": 0, "device": None}
        data = dict(window.settings)

        def probe(worker):
            device = window.backend.ensure_connection(
                data["adb"],
                data["address"],
                worker.cancel,
                worker.message.emit,
            )
            image = window.backend._screen(worker.cancel)
            results = window.backend.ocr_image(image, (0, 0, 1280, 720), worker.cancel)
            return device, len(results)

        def probe_finished(result):
            report["device"], report["ocr_count"] = result
            window.recognition_overlay.set_connection(
                str(result[0].adb_path), result[0].address
            )

        def inspect_probe():
            if window.busy:
                report["started"] = True
            elif report["started"]:
                target = window.recognition_overlay.target
                rect = render_client_rect(target[1]) if target else None
                boxes = window.recognition_overlay.event.get("boxes", [])
                passed = bool(
                    not window.operation_failed
                    and report["device"]
                    and target
                    and rect
                    and boxes
                    and window.recognition_overlay._make_click_through()
                )
                folder = ROOT / "debug" / "recognition"
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "overlay_selftest.json").write_text(
                    json.dumps(
                        {
                            "passed": passed,
                            "ocr_count": report["ocr_count"],
                            "box_count": len(boxes),
                            "target": target,
                            "render_rect": rect,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                app.exit(0 if passed else 1)
                return
            QTimer.singleShot(100, inspect_probe)

        QTimer.singleShot(
            0, lambda: window.launch(probe, probe_finished, "正在核验识别标识框…")
        )
        QTimer.singleShot(100, inspect_probe)
        return app.exec()
    verification_action = None
    if "--verify-wakeup" in sys.argv:
        for check, task, _ in window.task_checks:
            check.setChecked(task["id"] == "wakeup")
        verification_action = window.start_tasks
    elif "--verify-daily" in sys.argv:
        for check, task, _ in window.task_checks:
            check.setChecked(task["id"] == "daily_commission")
        verification_action = window.start_tasks
    elif "--verify-gift" in sys.argv:
        for check, task, _ in window.task_checks:
            check.setChecked(task["id"] == "daily_gift")
        verification_action = window.start_tasks
    elif "--verify-mail" in sys.argv:
        for check, task, _ in window.task_checks:
            check.setChecked(task["id"] == "mail_claim")
        verification_action = window.start_tasks
    elif "--verify-palace" in sys.argv:
        for check, task, _ in window.task_checks:
            check.setChecked(task["id"] == "palace")
        verification_action = window.start_tasks
    elif "--verify-city" in sys.argv:
        for check, task, _ in window.task_checks:
            check.setChecked(task["id"] == "city_schedule")
        verification_action = window.start_tasks
    elif "--verify-materials" in sys.argv or "--verify-stamina" in sys.argv:
        for check, task, _ in window.task_checks:
            check.setChecked(task["id"] == "stamina")
        verification_action = window.start_tasks
    elif "--verify-stamina-costs" in sys.argv:
        verification_action = window.run_stamina_cost_audit_test
    elif "--verify-menus" in sys.argv:
        window.set_all_menu_tests(True)
        verification_action = window.start_menu_tests

    if verification_action:
        verification = {"started": False}
        window.task_error_action.setCurrentIndex(
            window.task_error_action.findData("stop")
        )

        def finish_verification():
            if window.busy:
                verification["started"] = True
            elif verification["started"]:
                app.exit(1 if window.operation_failed or not window.connected else 0)
                return
            QTimer.singleShot(100, finish_verification)

        QTimer.singleShot(0, verification_action)
        QTimer.singleShot(100, finish_verification)
    return app.exec()
