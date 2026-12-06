"""DailyCommissionTask domain workflow."""

import cv2
import numpy as np

from gui.daily_commission import (
    CornerCommission,
    CornerSnapshot,
    DailyCommissionVision,
)
from gui.paths import BUILTIN_RESOURCE


class DailyCommissionTask:
    CORNERS = (
        ("左上", 340, 190),
        ("右上", -340, 190),
        ("左下", 340, -190),
        ("右下", -340, -190),
    )
    SCAN_ORDER = ("左上", "右上", "右下", "左下")

    def _enter_daily_commission(self, vision, cancel, log):
        template = cv2.imread(str(BUILTIN_RESOURCE / "image" / "menu_task.png"))
        if template is None:
            raise RuntimeError("缺少委托主菜单图标素材")
        for attempt in range(3):
            screen = self._screen(cancel)
            if vision.is_commission_map(screen):
                log(
                    f"左下角派遣领奖推送图标已确认委托地图（{vision.map_label_score(screen):.3f}）"
                )
                return screen
            if not self._is_main_menu_image(screen):
                raise RuntimeError("当前既不是委托地图，也不是游戏主界面")
            match = self._template_center(
                screen, template, (690, 510, 270, 210), threshold=0.72
            )
            if not match:
                raise RuntimeError("未识别到主菜单的委托图标")
            self._click(match[0], match[1], cancel)
            log("已识别并点击委托图标，等待委托地图加载")
            entered = self._wait_for_screen(
                vision.is_commission_map, 6, cancel, interval=0.5
            )
            if entered is not None:
                log(
                    f"左下角派遣领奖推送图标已确认委托地图（{vision.map_label_score(entered):.3f}）"
                )
                return entered
            log(f"委托地图未打开，正在进行第 {attempt + 2} 次尝试")
        raise RuntimeError("连续 3 次点击后仍未进入委托界面")

    def _zoom_out_daily_map(self, cancel, log):
        # Android KEYCODE_F5. P5X uses it to reduce the commission map scale.
        for _ in range(4):
            self._key(135, cancel)
            self._wait_seconds(0.35, cancel)
        log("已按 4 次 F5 缩小委托地图")

    def _enter_and_claim_daily_map(self, vision, cancel, log):
        screen = self._enter_daily_commission(vision, cancel, log)
        screen, claim = self._inspect_daily_claim(vision, screen, cancel, log)
        if claim:
            return self._claim_daily_rewards(vision, claim, cancel, log)
        log("当前没有可用的一键领取按钮，已跳过")
        return screen

    def _prepare_daily_map(self, vision, cancel, log):
        self._zoom_out_daily_map(cancel, log)
        screen = self._screen(cancel)
        if not vision.is_commission_map(screen):
            raise RuntimeError("缩小后未识别到左下角派遣领奖推送图标")
        return screen

    def _pan_daily_map_to_corner(self, vision, corner, cancel, log):
        name, dx, dy = corner
        previous = self._screen(cancel)
        unchanged = 0
        for attempt in range(8):
            if not vision.is_commission_map(previous) or vision.has_dispatch_panel(
                previous
            ):
                raise RuntimeError(f"向{name}移动前已离开委托地图")
            x, y = vision.drag_origin(previous)
            end_x = min(1050, max(230, x + dx))
            end_y = min(555, max(145, y + dy))
            self._swipe(x, y, end_x, end_y, 900, cancel)
            self._wait_seconds(0.8, cancel)
            current = self._screen(cancel)
            if not vision.is_commission_map(current) or vision.has_dispatch_panel(
                current
            ):
                raise RuntimeError(f"向{name}拖动后未停留在委托地图")
            change = vision.map_change_fraction(previous, current)
            unchanged = unchanged + 1 if change < 0.06 else 0
            log(f"{name}区域第 {attempt + 1} 次拖动：地图变化 {change:.3f}")
            if unchanged >= 2:
                log(f"已到达{name}区域边界")
                return current
            previous = current
        evidence = self.record_recognition_failure(
            "commission_corner_boundary", previous, {"corner": name, "tries": 8}
        )
        raise RuntimeError(f"无法确认{name}区域边界；现场已保存：{evidence}")

    def _confirm_daily_target(self, vision, target, cancel):
        def recognize(image):
            matches = [
                item
                for item in vision.detect_commissions(image)
                if item.kind == target.kind
                and (item.center[0] - target.center[0]) ** 2
                + (item.center[1] - target.center[1]) ** 2
                <= 30**2
            ]
            if not matches:
                return None
            return matches[0].center, 1.0

        stable = self.wait_for_stable_match(recognize, cancel, timeout=3, samples=2)
        if stable is None:
            failed = self._screen(cancel)
            evidence = self.record_recognition_failure(
                "commission_ring_unstable",
                failed,
                {"kind": target.kind, "center": target.center},
            )
            raise RuntimeError(f"委托圆环未能连续稳定识别；现场已保存：{evidence}")
        _, match = stable
        return match[0]

    def _scan_daily_corners(self, vision, current, cancel, log):
        """Visit four camera limits and merge repeated rings by map position."""
        if not vision.is_commission_map(current):
            raise RuntimeError("扫描四角前未确认委托地图")
        images = {}
        shifts = {"左上": (0.0, 0.0)}
        previous_name = None
        for name in self.SCAN_ORDER:
            corner = next(item for item in self.CORNERS if item[0] == name)
            image = self._pan_daily_map_to_corner(vision, corner, cancel, log)
            images[name] = image
            if previous_name is not None:
                try:
                    step, confidence = vision.map_feature_translation(
                        images[previous_name], image
                    )
                except ValueError as exc:
                    evidence = self.record_recognition_failure(
                        "commission_corner_alignment",
                        image,
                        {"from": previous_name, "to": name, "error": str(exc)},
                    )
                    raise RuntimeError(f"四角画面未能可靠对齐：{evidence}") from exc
                last = shifts[previous_name]
                shifts[name] = (last[0] + step[0], last[1] + step[1])
                log(
                    f"{previous_name}→{name} 场景位移 ({step[0]:.0f}, {step[1]:.0f})，内点比例 {confidence:.2f}"
                )
            previous_name = name
        closure, confidence = vision.map_feature_translation(
            images["左下"], images["左上"]
        )
        residual = (shifts["左下"][0] + closure[0], shifts["左下"][1] + closure[1])
        if max(abs(value) for value in residual) > 28 or confidence < 0.22:
            evidence = self.record_recognition_failure(
                "commission_corner_loop",
                images["左下"],
                {"shifts": shifts, "residual": residual},
            )
            raise RuntimeError(f"四角位置闭环不一致：{evidence}")
        targets = []
        for name in self.SCAN_ORDER:
            dx, dy = shifts[name]
            detected = vision.detect_commissions(images[name])
            log(f"{name}画面识别到 {len(detected)} 个完整且未派遣的圆环")
            for item in detected:
                world = (item.center[0] - dx, item.center[1] - dy)
                duplicate = next(
                    (
                        entry
                        for entry in targets
                        if sum(
                            (a - b) ** 2
                            for a, b in zip(entry.world_center, world, strict=True)
                        )
                        <= 48**2
                    ),
                    None,
                )
                if duplicate is None:
                    targets.append(
                        CornerCommission(item.kind, world, {name: item.center})
                    )
                    continue
                if duplicate.kind != item.kind:
                    evidence = self.record_recognition_failure(
                        "commission_corner_kind_conflict",
                        images[name],
                        {
                            "world": world,
                            "first": duplicate.kind,
                            "second": item.kind,
                            "views": duplicate.views,
                        },
                    )
                    raise RuntimeError(f"重复委托的种类识别不一致：{evidence}")
                old_count = len(duplicate.views)
                duplicate.world_center = (
                    (duplicate.world_center[0] * old_count + world[0])
                    / (old_count + 1),
                    (duplicate.world_center[1] * old_count + world[1])
                    / (old_count + 1),
                )
                duplicate.views[name] = item.center
        snapshot = CornerSnapshot(targets, images["左下"], shifts)
        counts = snapshot.counts()
        log(
            f"四角去重后共有 {len(targets)} 个可派遣委托：彩色 {counts['colorful']}、黄色 {counts['yellow']}、紫色 {counts['purple']}"
        )
        for index, item in enumerate(targets, 1):
            log(
                f"委托 {index}：{item.kind}，地图位置 ({item.world_center[0]:.0f}, {item.world_center[1]:.0f})，可见画面 {','.join(item.views)}"
            )
        return snapshot

    @staticmethod
    def _select_corner_target(snapshot):
        return min(
            snapshot.targets,
            key=lambda item: (
                DailyCommissionVision.PRIORITY[item.kind],
                item.world_center[1],
                item.world_center[0],
            ),
            default=None,
        )

    def _navigate_to_corner_target(self, vision, entry, cancel, log):
        view = max(
            entry.views,
            key=lambda name: min(
                entry.views[name][0] - 40,
                1225 - entry.views[name][0],
                entry.views[name][1] - 75,
                690 - entry.views[name][1],
            ),
        )
        corner = next(item for item in self.CORNERS if item[0] == view)
        screen = self._pan_daily_map_to_corner(vision, corner, cancel, log)
        expected = entry.views[view]
        candidates = [
            target
            for target in vision.detect_commissions(screen)
            if target.kind == entry.kind
            and sum((a - b) ** 2 for a, b in zip(target.center, expected, strict=True))
            <= 48**2
        ]
        if not candidates:
            evidence = self.record_recognition_failure(
                "commission_corner_target_missing",
                screen,
                {
                    "kind": entry.kind,
                    "view": view,
                    "expected": expected,
                    "world": entry.world_center,
                },
            )
            raise RuntimeError(f"四角目标已移动或消失：{evidence}")
        target = min(
            candidates,
            key=lambda item: sum(
                (a - b) ** 2 for a, b in zip(item.center, expected, strict=True)
            ),
        )
        log(f"已在{view}画面复核 {entry.kind} 委托 {target.center}")
        return screen, target

    def _dispatch_commission(self, vision, target, before_map, cancel, log):
        confirmed_center = self._confirm_daily_target(vision, target, cancel)
        self._click(*confirmed_center, cancel)
        screen = self._wait_for_screen(vision.has_dispatch_panel, 5, cancel)
        if screen is None:
            raise RuntimeError("点击委托圆环后未出现派遣面板")
        names = {"colorful": "彩色", "yellow": "黄色", "purple": "紫色"}
        log(f"已打开{names[target.kind]}委托，正在一键委派")
        # The active hit area is left of the large lettering's visual center.
        screen = None
        for attempt in range(2):
            self._wait_seconds(0.8, cancel)
            current = self._screen(cancel)
            if vision.slots_are_filled(current):
                screen = current
                break
            self._click(900, 655, cancel)
            screen = self._wait_for_screen(vision.slots_are_filled, 6, cancel)
            if screen is not None:
                break
            log(f"一键委派后角色栏仍为空，等待面板稳定后重试（{attempt + 1}/2）")
        if screen is None:
            failed = self._screen(cancel)
            evidence = self.record_recognition_failure(
                "commission_autofill_empty",
                failed,
                {
                    "kind": target.kind,
                    "center": confirmed_center,
                    "panel_open": vision.has_dispatch_panel(failed),
                },
            )
            raise RuntimeError(f"一键委派后角色栏仍为空，可能无可用角色：{evidence}")
        before = screen[600:710, 1010:1240].copy()
        self._click(1120, 655, cancel)

        def dispatch_button_changed(image):
            current = image[600:710, 1010:1240]
            return float(np.mean(cv2.absdiff(before, current))) > 8.0

        confirmed = self._wait_for_screen(dispatch_button_changed, 6, cancel)
        if confirmed is None:
            failed = self._screen(cancel)
            evidence = self.record_recognition_failure(
                "commission_dispatch_button_unchanged",
                failed,
                {"target": target.kind, "center": confirmed_center},
            )
            raise RuntimeError(
                f"派遣按钮未切换为取消派遣，无法确认本次派遣；现场已保存：{evidence}"
            )
        log("派遣按钮已切换为取消派遣，本次派遣完成")
        # The button can change before its transition has finished, especially
        # on the fifth dispatch. Delay and retry Back instead of treating one
        # swallowed key event as a task failure.
        self._wait_seconds(1.0, cancel)
        for attempt in range(3):
            self._key(4, cancel)
            screen = self._wait_for_screen(
                lambda image: (
                    vision.is_commission_map(image)
                    and not vision.has_dispatch_panel(image)
                ),
                5,
                cancel,
            )
            if screen is not None:
                changed = self._wait_for_screen(
                    lambda image: (
                        vision.is_commission_map(image)
                        and vision.counter_changed(before_map, image)
                    ),
                    4,
                    cancel,
                )
                if changed is None:
                    if vision.dispatched_target_visible(
                        before_map, screen, confirmed_center
                    ):
                        log("计数暂未变化，但已在目标位置识别到派遣中卡片")
                        return screen
                    failed = self._screen(cancel)
                    evidence = self.record_recognition_failure(
                        "commission_counter_unchanged",
                        failed,
                        {"target": target.kind, "center": confirmed_center},
                    )
                    raise RuntimeError(
                        f"派遣后未确认计数或派遣中卡片；现场已保存：{evidence}"
                    )
                log("已确认可接受委托数量发生变化")
                return changed
            log(f"派遣面板仍然显示，正在第 {attempt + 2} 次返回")
        raise RuntimeError("连续 3 次返回后仍未离开派遣面板")

    def _refresh_daily_map(self, vision, cancel, log):
        before = self._screen(cancel)
        self._click(1170, 625, cancel)
        self._wait_seconds(1.0, cancel)
        dialog = self._screen(cancel)
        # The confirmation overlay darkens most of the map. Keep this check so
        # a missed Refresh click cannot turn the following click into map input.
        if float(np.mean(cv2.absdiff(before, dialog))) < 6:
            raise RuntimeError("点击刷新后未出现确认窗口")
        yes_template = cv2.imread(
            str(BUILTIN_RESOURCE / "image" / "palace_confirm_yes.png")
        )
        yes = self._template_center(dialog, yes_template, (1000, 330, 280, 230), 0.75)
        if not yes:
            raise RuntimeError("刷新确认窗口中未识别到 Yes 按钮")
        self._click(yes[0], yes[1], cancel)

        def refresh_finished(image):
            return (
                vision.is_commission_map(image)
                and self._template_center(
                    image, yes_template, (1000, 330, 280, 230), 0.75
                )
                is None
            )

        refreshed = self._wait_for_screen(refresh_finished, 6, cancel)
        if refreshed is None:
            raise RuntimeError("确认刷新后委托地图未恢复")
        log("已确认刷新委托，重新扫描四角区域")
        return refreshed

    def _claim_daily_rewards(self, vision, claim, cancel, log):
        """Claim available rewards and dismiss the mandatory GET screen."""
        self._click(*claim[0], cancel)
        log("已识别并点击一键领取，等待 GET 奖励确认")
        reward_screen = self._wait_for_screen(
            lambda image: vision.match_reward_get(image) is not None, 8, cancel
        )
        if reward_screen is None:
            failed = self._screen(cancel)
            observation = vision.inspect_claim(failed)
            evidence = self.record_recognition_failure(
                "commission_claim_result",
                failed,
                {
                    "template_score": observation.template_score,
                    "cyan_pixels": observation.cyan_pixels,
                    "on_map": observation.on_map,
                    "claim_still_available": observation.available,
                },
            )
            raise RuntimeError(f"点击一键领取后未识别到 GET；现场已保存：{evidence}")
        reward_get = vision.match_reward_get(reward_screen)
        if reward_get is None:
            raise RuntimeError("GET 获得奖励图标在点击前消失")
        self._key(4, cancel)
        log("已识别 GET 奖励画面并按 ESC 关闭")
        restored = self._wait_for_screen(
            lambda image: (
                vision.match_reward_get(image) is None
                and vision.is_commission_map(image)
            ),
            8,
            cancel,
        )
        if restored is None:
            failed = self._screen(cancel)
            evidence = self.record_recognition_failure(
                "commission_get_close",
                failed,
                {
                    "get_still_visible": vision.match_reward_get(failed) is not None,
                    "on_map": vision.is_commission_map(failed),
                },
            )
            raise RuntimeError(f"按 ESC 后未恢复到委托地图；现场已保存：{evidence}")
        return restored

    def _inspect_daily_claim(self, vision, screen, cancel, log):
        observation = vision.inspect_claim(screen)
        log(
            f"一键领取识别：模板分数 {observation.template_score:.3f}，"
            f"蓝色像素 {observation.cyan_pixels}，"
            f"地图状态 {'是' if observation.on_map else '否'}"
        )
        if observation.suspicious:
            stable = self.wait_for_stable_match(
                vision.match_claim, cancel, timeout=3, samples=2
            )
            if stable is not None:
                return stable
            evidence = self.record_recognition_failure(
                "commission_claim_uncertain",
                screen,
                {
                    "template_score": observation.template_score,
                    "cyan_pixels": observation.cyan_pixels,
                    "on_map": observation.on_map,
                    "panel_open": observation.panel_open,
                },
            )
            raise RuntimeError(
                f"一键领取按钮颜色存在但模板不匹配；现场已保存：{evidence}"
            )
        if not observation.available:
            return screen, None
        stable = self.wait_for_stable_match(
            vision.match_claim, cancel, timeout=3, samples=2
        )
        if stable is None:
            failed = self._screen(cancel)
            evidence = self.record_recognition_failure(
                "commission_claim_unstable",
                failed,
                {
                    "first_score": observation.template_score,
                    "first_cyan_pixels": observation.cyan_pixels,
                },
            )
            raise RuntimeError(f"一键领取图标未能连续稳定识别；现场已保存：{evidence}")
        return stable

    def _leave_daily_commission(self, vision, cancel, log):
        """Return from the commission map to the game main menu."""
        for attempt in range(3):
            self._key(4, cancel)
            main_screen = self._wait_for_screen(
                self._is_main_menu_image,
                5,
                cancel,
                interval=0.5,
            )
            if main_screen is not None:
                self._wait_seconds(0.4, cancel)
                stable = self._screen(cancel)
                if self._is_main_menu_image(stable):
                    return stable
            log(f"仍停留在委托界面，正在第 {attempt + 2} 次返回主菜单")
        raise RuntimeError("连续 3 次返回后仍未离开委托界面")

    def _verify_daily_completion(self, vision, cancel, log, reason=None):
        """Re-enter the map and require both no claim button and a 5/5 count."""
        self._leave_daily_commission(vision, cancel, log)
        if reason:
            log(f"{reason}；已返回主菜单，正在重新进入委托界面复核")
        else:
            log("已返回主菜单，正在重新进入委托界面复核完成状态")
        verification = self._enter_daily_commission(vision, cancel, log)
        observation = vision.inspect_claim(verification)
        has_claim = observation.available or observation.suspicious
        counter_full = vision.is_counter_full(verification)
        final = self._leave_daily_commission(vision, cancel, log)
        if has_claim or not counter_full:
            evidence = self.record_recognition_failure(
                "commission_completion_incomplete",
                verification,
                {"claim_available": has_claim, "counter_full": counter_full},
            )
            details = []
            if has_claim:
                details.append("仍存在一键领取")
            if not counter_full:
                details.append("委托数量不是 5/5")
            raise RuntimeError(
                "每日委托复核未通过："
                + "，".join(details)
                + f"；现场已保存：{evidence}"
            )
        log("每日委托复核通过：无一键领取且委托数量为 5/5")
        log("每日委托执行完成，已返回主界面")
        return final

    def run_daily_commission(self, cancel, log, use_refresh_coupon=False):
        """Scan all four camera limits before dispatching by global color priority."""
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        vision = DailyCommissionVision(BUILTIN_RESOURCE / "image")
        screen = self._enter_and_claim_daily_map(vision, cancel, log)
        if vision.is_counter_full(screen):
            log("领取检查后已识别可接受委托数 5/5，无需继续派遣")
        else:
            current = self._prepare_daily_map(vision, cancel, log)
            snapshot = self._scan_daily_corners(vision, current, cancel, log)
            log("已允许使用刷新券" if use_refresh_coupon else "刷新出现券数量时将跳过")
            refreshed = False
            dispatched = 0
            for _ in range(30):
                if vision.is_counter_full(snapshot.current):
                    log("已识别可接受委托数 5/5")
                    break
                entry = self._select_corner_target(snapshot)
                if (entry is None or entry.kind != "colorful") and not refreshed:
                    log("四角均无彩色委托，检查可用刷新")
                    refreshed = True
                    if (
                        vision.has_refresh_coupon(snapshot.current)
                        and not use_refresh_coupon
                    ):
                        log("刷新按钮显示刷新券数量，未勾选使用刷新券，已跳过刷新")
                    else:
                        current = self._refresh_daily_map(vision, cancel, log)
                        snapshot = self._scan_daily_corners(
                            vision, current, cancel, log
                        )
                        continue
                if entry is None:
                    return self._verify_daily_completion(
                        vision, cancel, log, "四角均无可派遣的完整圆环"
                    )
                target_screen, target = self._navigate_to_corner_target(
                    vision, entry, cancel, log
                )
                after = self._dispatch_commission(
                    vision, target, target_screen, cancel, log
                )
                snapshot.targets.remove(entry)
                snapshot.current = after
                dispatched += 1
                kind_name = {"colorful": "彩色", "yellow": "黄色", "purple": "紫色"}[
                    entry.kind
                ]
                counts = snapshot.counts()
                log(
                    f"已完成 {dispatched} 次委托派遣，{kind_name}委托数量减 1；"
                    f"剩余彩色 {counts['colorful']}、黄色 {counts['yellow']}、"
                    f"紫色 {counts['purple']}；已按 ESC 返回委托地图"
                )
                _, claim = self._inspect_daily_claim(vision, after, cancel, log)
                if claim:
                    claimed = self._claim_daily_rewards(vision, claim, cancel, log)
                    snapshot = self._scan_daily_corners(vision, claimed, cancel, log)
                    refreshed = False
                    log("领取奖励后委托已刷新，四角记录从头识别")
                    continue
                if vision.is_counter_full(after):
                    log("已识别可接受委托数 5/5")
                    break
            else:
                raise RuntimeError("达到安全循环上限，仍未识别到可接受委托数 5/5")
        return self._verify_daily_completion(vision, cancel, log)
