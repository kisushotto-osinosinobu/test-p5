"""FtbP5X-MAA desktop entry and packaged live battle verification."""

import sys
import threading
import traceback
from datetime import datetime
from math import ceil


def verify_desktop_build():
    """Check the installed desktop resources without an emulator or user settings."""
    import json

    from maa.resource import Resource
    from PySide6.QtWidgets import QApplication

    from gui.backend import Backend
    from gui.paths import BUILTIN_RESOURCE, CONNECTION_RESOURCE, ROOT

    report = ROOT / "debug" / "desktop_build_check.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    try:
        Backend.require_ocr_model(BUILTIN_RESOURCE)
        for bundle, entry in (
            (BUILTIN_RESOURCE, "WakeUp"),
            (CONNECTION_RESOURCE, "ConnectionCheck"),
        ):
            resource = Resource()
            if not resource.post_bundle(str(bundle)).wait().succeeded:
                raise RuntimeError(f"Cannot load resource bundle: {bundle.name}")
            if entry not in resource.node_list:
                raise RuntimeError(f"Missing pipeline entry: {entry}")
        app = QApplication(["FtbP5X-MAA", "-platform", "offscreen"])
        from gui.app import MainWindow

        window = MainWindow()
        app.processEvents()
        result = {"passed": True, "title": window.windowTitle()}
    except Exception:  # noqa: BLE001 - the windowless executable needs a report
        result = {"passed": False, "error": traceback.format_exc()}
    report.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return 0 if result["passed"] else 1


def verify_stamina_battle():
    """Run one plan-selected fight from the packaged program for release QA."""
    from gui.backend import Backend
    from gui.material_inventory import (
        advanced_material_balances,
        load_material_inventory,
    )
    from gui.paths import ROOT
    from gui.settings import load_settings
    from gui.stamina_plan import material_balances

    folder = ROOT / "debug" / "stamina_battles"
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / f"packaged_{datetime.now():%Y%m%d_%H%M%S}.log"
    cancel = threading.Event()
    backend = Backend()
    settings = load_settings()
    current = advanced_material_balances(material_balances(load_material_inventory()))
    settings["stamina_advanced_mode"] = True
    settings["stamina_claim_runs"] = 1
    settings["stamina_advanced_targets"] = dict(settings["stamina_advanced_targets"])
    settings["stamina_advanced_targets"]["香塔L"] = ceil(current["香塔L"]) + 1

    def log(message):
        with report.open("a", encoding="utf-8") as stream:
            stream.write(f"{datetime.now():%H:%M:%S} {message}\n")

    try:
        backend.ensure_connection(settings["adb"], settings["address"], cancel, log)
        backend.ensure_main_menu(cancel, log)
        rows = backend.run_stamina_spend(cancel, log, settings, max_battles=1)
        if len(rows) != 1 or rows[0]["card"] != "灵之参悟":
            raise RuntimeError("打包版未完成预期的计划选卡实战")
        backend.verify_main_menu_with_escape(cancel, log)
        log("打包版实机闭环通过")
        return 0
    except Exception:  # noqa: BLE001 - QA entry must log and recover
        log(traceback.format_exc())
        try:
            backend.ensure_main_menu(cancel, log)
        except Exception:  # noqa: BLE001 - preserve the original QA error
            log(traceback.format_exc())
        return 1


def verify_daily_corners():
    """Read one complete four-corner map inventory from the packaged app."""
    from gui.backend import Backend
    from gui.daily_commission import DailyCommissionVision
    from gui.paths import BUILTIN_RESOURCE, ROOT
    from gui.settings import load_settings

    folder = ROOT / "debug" / "daily_commission"
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / f"packaged_corners_{datetime.now():%Y%m%d_%H%M%S}.log"
    cancel = threading.Event()
    backend = Backend()
    settings = load_settings()
    vision = DailyCommissionVision(BUILTIN_RESOURCE / "image")

    def log(message):
        with report.open("a", encoding="utf-8") as stream:
            stream.write(f"{datetime.now():%H:%M:%S} {message}\n")

    try:
        backend.ensure_connection(settings["adb"], settings["address"], cancel, log)
        backend.ensure_main_menu(cancel, log)
        screen = backend._enter_daily_commission(vision, cancel, log)
        screen = backend._prepare_daily_map(vision, cancel, log)
        snapshot = backend._scan_daily_corners(vision, screen, cancel, log)
        if len(snapshot.targets) != sum(snapshot.counts().values()):
            raise RuntimeError("四角委托去重后的总数与种类数量不一致")
        backend._leave_daily_commission(vision, cancel, log)
        backend.verify_main_menu_with_escape(cancel, log)
        log(f"打包版四角扫描通过：{snapshot.counts()}")
        return 0
    except Exception:  # noqa: BLE001 - QA entry must log and recover
        log(traceback.format_exc())
        try:
            backend.ensure_main_menu(cancel, log)
        except Exception:  # noqa: BLE001 - preserve the original QA error
            log(traceback.format_exc())
        return 1


def verify_stamina_task_mode_skip():
    """Packaged read-only QA for ordered task rows with unaffordable cards."""
    from gui.backend import Backend
    from gui.paths import BUILTIN_RESOURCE, ROOT
    from gui.settings import load_settings
    from gui.stamina import StaminaVision

    folder = ROOT / "debug" / "stamina_battles"
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / f"packaged_task_mode_{datetime.now():%Y%m%d_%H%M%S}.log"
    cancel = threading.Event()
    backend = Backend()
    settings = load_settings()
    vision = StaminaVision(BUILTIN_RESOURCE / "image")

    def log(message):
        with report.open("a", encoding="utf-8") as stream:
            stream.write(f"{datetime.now():%H:%M:%S} {message}\n")

    try:
        backend.ensure_connection(settings["adb"], settings["address"], cancel, log)
        backend.ensure_main_menu(cancel, log)
        catalogue = backend._enter_stamina_catalogue(vision, cancel, log)
        stamina = vision.read_stamina(catalogue)
        if stamina is None or stamina >= 55:
            raise RuntimeError("当前体力不低于 55，不能安全进行无消耗的跳过核验")
        backend.ensure_main_menu(cancel, log)
        settings["stamina_plan_mode"] = "task_list"
        settings["stamina_task_loop"] = True
        settings["stamina_task_entries"] = [
            {
                "category": "personas",
                "tier": "VII",
                "card": "羽蛇神",
                "claim_runs": "auto",
                "planned_runs": 2,
            },
            {
                "category": "materials",
                "tier": None,
                "card": "溯香之庭",
                "claim_runs": 5,
                "planned_runs": 3,
            },
        ]
        rows = backend.run_stamina_spend(cancel, log, settings)
        if rows:
            raise RuntimeError("低体力跳过核验意外执行了战斗")
        backend.verify_main_menu_with_escape(cancel, log)
        log("打包版任务模式低体力跳过与主界面复核通过")
        return 0
    except Exception:  # noqa: BLE001 - QA entry must log and recover
        log(traceback.format_exc())
        try:
            backend.ensure_main_menu(cancel, log)
        except Exception:  # noqa: BLE001 - preserve the original QA error
            log(traceback.format_exc())
        return 1


if __name__ == "__main__":
    if "--verify-desktop-build" in sys.argv:
        raise SystemExit(verify_desktop_build())
    if "--verify-stamina-battle" in sys.argv:
        raise SystemExit(verify_stamina_battle())
    if "--verify-daily-corners" in sys.argv:
        raise SystemExit(verify_daily_corners())
    if "--verify-stamina-task-mode-skip" in sys.argv:
        raise SystemExit(verify_stamina_task_mode_skip())
    from gui.app import main

    raise SystemExit(main())
