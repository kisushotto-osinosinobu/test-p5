"""Sequential task queue with one recovery boundary per task."""

from gui.errors import Cancelled, CityScheduleNoProgress
from gui.paths import CONNECTION_RESOURCE


def error_reason(error):
    """Keep the immediate failure and its root cause in every task log."""
    reasons = []
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        reasons.append(f"{type(error).__name__}: {error}")
        error = error.__cause__ or error.__context__
    return " ← ".join(reasons)


def run_main_menu_task(backend, title, action, cancel, log):
    """Recover to the main menu before a task and retry it once on failure."""
    backend.ensure_main_menu(cancel, log)
    try:
        return action()
    except (Cancelled, CityScheduleNoProgress):
        raise
    except RuntimeError as first_error:
        log(
            f"{title}执行异常：{error_reason(first_error)}；正在尝试返回主菜单后重新执行一次"
        )
        try:
            backend.ensure_main_menu(cancel, log)
        except Exception as recovery_error:  # noqa: BLE001 - retain original error
            log(f"{title}恢复主菜单失败：{error_reason(recovery_error)}")
            raise first_error
        log(f"已返回主菜单，重新执行{title}")
        try:
            return action()
        except Exception as retry_error:
            log(f"{title}重新执行失败：{error_reason(retry_error)}")
            raise


def execute_queue(
    backend, tasks, settings, cancel, log, preview, progress, task_status=None
):
    error_action = settings.get("task_error_action", "skip")
    for index, task in enumerate(tasks):
        if cancel.is_set():
            raise Cancelled()
        log(f"开始任务 · {task['title']}")
        if task_status:
            task_status(task["id"], "running")
        try:
            if task["id"] == "wakeup":
                backend.run_wakeup(cancel, log)
                path = backend.capture(cancel)
                preview(str(path))
                log("已确认进入游戏主界面")
            elif task["id"] == "daily_commission":
                backend.ensure_main_menu(cancel, log)
                backend.run_daily_commission(
                    cancel, log, settings.get("daily_use_refresh_coupon", False)
                )
                path = backend.capture(cancel)
                preview(str(path))
                log("每日委托检查完成")
            elif task["id"] == "daily_gift":
                run_main_menu_task(
                    backend,
                    "每日赠礼",
                    lambda: backend.run_daily_gift(cancel, log),
                    cancel,
                    log,
                )
                path = backend.capture(cancel)
                preview(str(path))
                log("每日赠礼检查完成")
            elif task["id"] == "mail_claim":
                run_main_menu_task(
                    backend,
                    "领取邮件",
                    lambda: backend.run_mail_claim(cancel, log),
                    cancel,
                    log,
                )
                path = backend.capture(cancel)
                preview(str(path))
                log("领取邮件检查完成")
            elif task["id"] == "palace":
                run_main_menu_task(
                    backend,
                    "我的宫殿",
                    lambda: backend.run_palace(
                        cancel, log, settings.get("palace_affinity_count", 4)
                    ),
                    cancel,
                    log,
                )
                path = backend.capture(cancel)
                preview(str(path))
                log("我的宫殿检查完成")
            elif task["id"] == "city_schedule":
                run_main_menu_task(
                    backend,
                    "都市日程",
                    lambda: backend.run_city_schedule(
                        cancel,
                        log,
                        settings.get("city_high_reward_multiplier", 1),
                        settings.get("city_priority"),
                        settings.get("city_blacklist"),
                        settings.get("city_personality_values"),
                        settings.get("city_claim_personality_overflow", True),
                    ),
                    cancel,
                    log,
                )
                path = backend.capture(cancel)
                preview(str(path))
                log("都市日程检查完成")
            elif task["id"] == "stamina":
                run_main_menu_task(
                    backend,
                    "材料识别",
                    lambda: backend.run_material_inventory(cancel, log),
                    cancel,
                    log,
                )
                path = backend.capture(cancel)
                preview(str(path))
                log("养成材料持有数量统计完成")
            elif task["id"] == "stamina_cost_audit":
                run_main_menu_task(
                    backend,
                    "体力消耗核验",
                    lambda: backend.run_stamina_cost_audit(cancel, log),
                    cancel,
                    log,
                )
                path = backend.capture(cancel)
                preview(str(path))
                log("体力卡片单次消耗统计完成")
            elif task["id"] == "stamina_spend":
                backend.ensure_main_menu(cancel, log)
                backend.run_stamina_spend(cancel, log, settings)
                path = backend.capture(cancel)
                preview(str(path))
                log("消耗体力与自动战斗任务完成")
            elif task["id"] == "capture":
                path = backend.capture(cancel)
                preview(str(path))
                log(f"截图已保存 · {path.name}")
            elif task["id"] == "diagnostic":
                backend.pipeline(CONNECTION_RESOURCE, "ConnectionCheck", cancel)
            else:
                run_main_menu_task(
                    backend,
                    task["title"],
                    lambda entry=task["entry"]: backend.pipeline(
                        settings["resource"], entry, cancel
                    ),
                    cancel,
                    log,
                )
            if task["id"] not in ("capture", "diagnostic", "wakeup"):
                backend.verify_main_menu_with_escape(cancel, log)
        except Cancelled:
            if task_status:
                task_status(task["id"], "failed")
            raise
        except Exception as exc:
            if task_status:
                task_status(task["id"], "failed")
            log(f"任务出错 · {task['title']} · {error_reason(exc)}")
            if error_action == "stop":
                raise
            log(f"已按设置跳过出错任务 · {task['title']}")
            if task["id"] == "wakeup":
                # A failed wake-up may leave Android on its launcher. ESC
                # recovery there would send 20 Back keys and restart LDPlayer.
                frame = backend._screen(cancel)
                if not backend._is_main_menu_image(frame):
                    raise RuntimeError(
                        "开始唤醒失败且当前不在游戏主界面，无法安全执行后续任务"
                    ) from exc
                backend.verify_main_menu_with_escape(cancel, log)
            elif task["id"] not in ("capture", "diagnostic"):
                try:
                    backend.verify_main_menu_with_escape(cancel, log)
                except Exception as recovery_error:  # noqa: BLE001 - recovery boundary
                    raise RuntimeError(
                        f"跳过任务后无法恢复并确认主界面：{recovery_error}"
                    ) from exc
            progress(index + 1, len(tasks))
            continue
        if task_status:
            task_status(task["id"], "success")
        log(f"任务完成 · {task['title']}")
        progress(index + 1, len(tasks))
