"""CityScheduleTask domain workflow."""

import time

from gui.city_schedule import CityScheduleVision
from gui.errors import Cancelled, CityScheduleNoProgress
from gui.paths import BUILTIN_RESOURCE


class CityScheduleTask:
    def _enter_city_schedule(self, vision, cancel, log):
        screen = self._screen(cancel)
        entry = vision.match_city_entry(screen)
        if entry is None:
            raise RuntimeError("都市日程开始前未识别到主菜单都市入口")
        self._click(*entry[0], cancel)
        log("已识别并点击都市，等待进入都市日程界面")
        schedule = self._wait_for_screen(vision.is_schedule_screen, 12, cancel)
        if schedule is None:
            raise RuntimeError("点击都市后未识别到都市日程界面")
        return schedule

    def _set_city_multiplier(self, vision, screen, multiplier, cancel, log):
        current = vision.multiplier(screen)
        if current is None:
            self.record_recognition_failure(
                "city_multiplier_unknown",
                screen,
                {"scores": vision.multiplier_scores(screen)},
            )
            raise RuntimeError("未能确认高额奖励是 1 倍还是 3 倍")
        if current == multiplier:
            log(f"高额奖励当前为 {current} 倍")
            return screen
        x, y = vision.multiplier_toggle()
        self._click(x, y, cancel)
        changed = self._wait_for_screen(
            lambda image: (
                vision.is_schedule_screen(image)
                and vision.multiplier(image) == multiplier
            ),
            5,
            cancel,
        )
        if changed is None:
            frame = self._screen(cancel)
            self.record_recognition_failure(
                "city_multiplier_toggle",
                frame,
                {
                    "before": current,
                    "target": multiplier,
                    "scores": vision.multiplier_scores(frame),
                },
            )
            raise RuntimeError(f"切换后未识别到高额奖励 {multiplier} 倍")
        log(f"已点击红色双向箭头，确认高额奖励由 {current} 倍切换为 {multiplier} 倍")
        return changed

    def _probe_city_available_count(self, vision, screen, cancel, log):
        """Click slot six: no red Go means that final slot is completed."""
        self._click(*vision.CARD_CENTERS[5], cancel)
        deadline = time.monotonic() + 4
        left_board = False
        count = None
        while time.monotonic() < deadline:
            candidate = self._screen(cancel)
            if vision.match_go(candidate) is not None:
                count = 6
                break
            if not vision.is_schedule_screen(candidate):
                left_board = True
            self._wait_seconds(0.25, cancel)
        if count is None:
            if not left_board:
                raise RuntimeError("点击第 6 个日程后画面无响应")
            count = 5
            log("第 6 个日程详情没有红底白字前往，确认它已完成；当前可执行 5/6")
        else:
            log("第 6 个日程详情存在红底白字前往；当前可执行 6/6")
        self._key(4, cancel)
        board = self._wait_for_screen(vision.is_schedule_screen, 6, cancel)
        if board is None:
            raise RuntimeError("探测第 6 个日程后未返回日程列表")
        return board, count

    def _select_city_card(
        self,
        vision,
        screen,
        available_count,
        cancel,
        log,
        priority_order=None,
        blacklist_kinds=None,
        personality_values=None,
    ):
        priority_order = list(priority_order or vision.DEFAULT_PRIORITY)
        blacklist_kinds = set(blacklist_kinds or ())
        personality_values = personality_values or {}
        cards = vision.classify_cards(screen, available_count, blacklist_kinds)
        descriptions = []
        for card in cards:
            state = (
                "已完成"
                if card.completed
                else (
                    "黑名单，跳过"
                    if card.blacklisted
                    else (
                        "RANK MAX，跳过"
                        if card.rank_max and card.kind == "affinity"
                        else "可执行"
                    )
                )
            )
            descriptions.append(
                f"{card.index + 1}:{vision.KIND_NAMES[card.kind]}({state})"
            )
        log("已识别当前 6 个日程：" + "；".join(descriptions))

        candidates = [
            card
            for card in cards
            if not card.completed
            and not card.blacklisted
            and not (card.kind == "affinity" and card.rank_max)
        ]
        rank = {kind: index for index, kind in enumerate(priority_order)}
        rank["movie"] = rank.get("stats", len(rank))
        stats_rank = rank.get("stats", len(rank))
        if personality_values and all(
            value >= 20 for value in personality_values.values()
        ):
            stats_rank = max(stats_rank, rank.get("club", stats_rank) + 0.5)

        def sort_key(card):
            return (
                stats_rank if card.kind == "stats" else rank.get(card.kind, len(rank)),
                card.index,
            )

        candidates.sort(key=sort_key)
        for card in candidates:
            self._click(*card.center, cancel)
            confirmation = self._wait_for_screen(vision.is_confirmation, 6, cancel)
            if confirmation is None:
                raise RuntimeError(f"点击第 {card.index + 1} 个日程后 6 秒内画面无响应")
            if vision.is_blacklisted_confirmation(confirmation, blacklist_kinds):
                actual = vision.confirmation_kind(confirmation) or "未知"
                log(
                    "确认页识别到黑名单日程"
                    f"{vision.KIND_NAMES.get(actual, actual)}，已返回并跳过"
                )
                self._key(4, cancel)
                screen = self._wait_for_screen(vision.is_schedule_screen, 5, cancel)
                if screen is None:
                    raise RuntimeError("跳过黑名单日程后未返回日程列表")
                continue
            if vision.confirmation_matches(confirmation, card.kind):
                log(f"确认页奖励图标与所选{vision.KIND_NAMES[card.kind]}一致")
                return card, confirmation
            actual = vision.confirmation_kind(confirmation) or "未知"
            log(
                f"第 {card.index + 1} 个日程确认页奖励分类为 {actual}，"
                "与卡片识别不一致，返回重新选择"
            )
            self._key(4, cancel)
            screen = self._wait_for_screen(vision.is_schedule_screen, 5, cancel)
            if screen is None:
                raise RuntimeError("奖励图标复核失败后未返回日程列表")
        raise RuntimeError("当前 6 个日程中没有可执行的日程")

    def _wait_city_event(self, vision, cancel, log):
        deadline = time.monotonic() + 240
        get_clicked = False
        while time.monotonic() < deadline:
            if cancel.is_set():
                raise Cancelled()
            screen = self._screen(cancel)
            reward = vision.match_reward_get(screen)
            if reward is not None:
                self._click(*reward[0], cancel)
                if not get_clicked:
                    log("日程事件结束，已点击 GET 确认奖励")
                get_clicked = True
                self._wait_seconds(0.8, cancel)
                continue
            if self._is_main_menu_image(screen):
                log("日程事件已结束并返回游戏主菜单")
                self._wait_seconds(2, cancel)
                return get_clicked
            self._wait_seconds(0.5, cancel)
        raise RuntimeError("日程事件 240 秒内未结束或未返回主菜单")

    def _leave_city_schedule(self, cancel, log):
        self._key(4, cancel)
        main = self._wait_for_screen(self._is_main_menu_image, 8, cancel)
        if main is None:
            main = self.ensure_main_menu(cancel, log)
        log("都市日程已返回游戏主菜单")
        return main

    def _inspect_city_personality(
        self, vision, schedule, configured_values, cancel, log
    ):
        self._click(*vision.personality_entry_point(), cancel)
        screen = self._wait_for_screen(vision.is_personality_screen, 6, cancel)
        if screen is None:
            raise RuntimeError("点击人格指数后未识别到人格指数界面")
        values = vision.read_personality_values(screen, configured_values)
        text = "、".join(
            f"{vision.PERSONALITY_NAMES[name]} {value}"
            for name, value in values.items()
        )
        log(f"已识别当前人格指数：{text}")
        self._key(4, cancel)
        board = self._wait_for_screen(vision.is_schedule_screen, 6, cancel)
        if board is None:
            raise RuntimeError("读取人格指数后未返回日程列表")
        return board, values

    def _claim_city_personality_overflow(self, vision, schedule, cancel, log):
        if vision.match_personality_entry_alert(schedule) is None:
            log("人格指数没有黄色感叹号，无超额经验奖励可领取")
            return schedule
        self._click(*vision.personality_entry_point(), cancel)
        personality = self._wait_for_screen(vision.is_personality_screen, 6, cancel)
        if personality is None:
            raise RuntimeError("点击人格指数感叹号后未进入人格指数界面")
        alert = vision.match_personality_top_alert(personality)
        if alert is None:
            raise RuntimeError("人格指数界面未识别到上方黄色感叹号")
        self._click(*alert[0], cancel)
        overflow = self._wait_for_screen(vision.is_personality_overflow, 6, cancel)
        if overflow is None:
            raise RuntimeError("未识别到人格指数超额经验转化界面")
        progress = vision.read_personality_overflow_progress(overflow)
        if progress is None:
            self.record_recognition_failure(
                "city_personality_overflow_progress",
                overflow,
                {"reason": "无法确认人格指数超额经验进度 x/200"},
            )
            raise RuntimeError("未能可靠识别人格指数超额经验进度 x/200")
        log(f"人格指数超额经验进度 {progress}/200")
        if progress < 200:
            log("超额经验不足 200，跳过奖励领取")
            self._click(600, 650, cancel)
            personality = self._wait_for_screen(vision.is_personality_screen, 6, cancel)
            if personality is None:
                raise RuntimeError("关闭超额经验界面后未返回人格指数界面")
            self._key(4, cancel)
            board = self._wait_for_screen(vision.is_schedule_screen, 6, cancel)
            if board is None:
                raise RuntimeError("跳过超额奖励后未返回日程列表")
            return board
        convert = vision.match_personality_convert(overflow)
        if convert is None:
            raise RuntimeError("未识别到人格指数转化按钮")
        self._click(*convert[0], cancel)
        reward = self._wait_for_screen(
            lambda image: vision.match_reward_get(image) is not None, 8, cancel
        )
        if reward is None:
            raise RuntimeError("人格指数转化后未识别到 GET 奖励确认")
        get = vision.match_reward_get(reward)
        self._click(*get[0], cancel)
        log("已完成人格指数超额经验转化并点击 GET 领取")
        personality = self._wait_for_screen(vision.is_personality_screen, 6, cancel)
        if personality is None:
            raise RuntimeError("领取人格指数超额奖励后未返回人格指数界面")
        self._key(4, cancel)
        board = self._wait_for_screen(vision.is_schedule_screen, 6, cancel)
        if board is None:
            frame = self._screen(cancel)
            if vision.is_personality_screen(frame) and not (
                vision.is_personality_overflow(frame) or vision.match_reward_get(frame)
            ):
                self._key(4, cancel)
                log("领奖动画结束后仍在人格指数页，补按一次 ESC")
                board = self._wait_for_screen(vision.is_schedule_screen, 6, cancel)
        if board is None:
            raise RuntimeError("领取人格指数超额奖励后未返回日程列表")
        return board

    def run_city_schedule(
        self,
        cancel,
        log,
        multiplier=1,
        priority_order=None,
        blacklist_kinds=None,
        personality_values=None,
        claim_personality_overflow=True,
    ):
        """Run schedule events by reward priority until action reaches 0/20."""
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        if multiplier not in (1, 3):
            raise ValueError("高额奖励倍率必须为 1 或 3")
        vision = CityScheduleVision(BUILTIN_RESOURCE / "image")
        priority_order = list(priority_order or vision.DEFAULT_PRIORITY)
        blacklist_kinds = set(
            vision.DEFAULT_BLACKLIST if blacklist_kinds is None else blacklist_kinds
        )
        personality_values = dict(
            personality_values or {name: 1 for name in vision.PERSONALITY_NAMES}
        )
        initial_cash = None
        personality_inspected = False
        previous_action = None
        previous_period = None
        reward_confirmed = False

        for completed in range(24):
            schedule = self._enter_city_schedule(vision, cancel, log)
            cash = vision.read_cash(schedule)
            action = vision.read_action_points(schedule)
            period = vision.time_period(schedule) or "未知时段"
            rollover = (
                reward_confirmed is True
                and previous_period == "夜晚"
                and period == "放学后"
            )
            if previous_action is not None and (
                action is None or (action >= previous_action and not rollover)
            ):
                updated = self._wait_for_screen(
                    lambda frame, prior=previous_action: (
                        vision.is_schedule_screen(frame)
                        and (points := vision.read_action_points(frame)) is not None
                        and points < prior
                    ),
                    3,
                    cancel,
                )
                if updated is None:
                    frame = self._screen(cancel)
                    evidence = self.record_recognition_failure(
                        "city_action_not_consumed",
                        frame,
                        {
                            "before": previous_action,
                            "after": vision.read_action_points(frame),
                        },
                    )
                    error = CityScheduleNoProgress(
                        f"点击前往后未确认行动值下降（原为 {previous_action}/20），"
                        f"已停止重复执行日程；现场：{evidence}"
                    )
                    try:
                        self._leave_city_schedule(cancel, log)
                    except RuntimeError as recovery_error:
                        raise error from recovery_error
                    raise error
                schedule = updated
                action = vision.read_action_points(schedule)
                cash = vision.read_cash(schedule)
                period = vision.time_period(schedule) or "未知时段"
            if cash is None or action is None:
                raise RuntimeError("未能读取都市日程的现金或行动值")
            if rollover and action >= previous_action:
                log(f"已确认夜间日程领取奖励并跨天，行动值补充至 {action}/20")
            if initial_cash is None:
                initial_cash = cash
            log(f"都市日程状态：{period}，现金 {cash:,}，行动值 {action}/20")
            if not personality_inspected:
                schedule, personality_values = self._inspect_city_personality(
                    vision, schedule, personality_values, cancel, log
                )
                personality_inspected = True
            if action == 0:
                if claim_personality_overflow:
                    schedule = self._claim_city_personality_overflow(
                        vision, schedule, cancel, log
                    )
                final = self._leave_city_schedule(cancel, log)
                log(
                    "已确认行动值为 0/20，都市日程任务完成；"
                    f"共执行 {completed} 次，现金变化 {cash - initial_cash:+,}"
                )
                return final

            effective_multiplier = multiplier if action >= multiplier else 1
            if effective_multiplier != multiplier:
                log(
                    f"剩余行动值 {action} 不足 {multiplier} 倍消耗，"
                    "本次切换为 1 倍以用完行动值"
                )
            schedule = self._set_city_multiplier(
                vision, schedule, effective_multiplier, cancel, log
            )
            schedule, available_count = self._probe_city_available_count(
                vision, schedule, cancel, log
            )
            card, confirmation = self._select_city_card(
                vision,
                schedule,
                available_count,
                cancel,
                log,
                priority_order,
                blacklist_kinds,
                personality_values,
            )
            go = vision.match_go(confirmation)
            if go is None:
                raise RuntimeError("奖励图标复核后未识别到红色前往按钮")
            self._click(*go[0], cancel)
            previous_action = action
            previous_period = period
            log(f"已点击前往，开始{vision.KIND_NAMES[card.kind]}；等待事件自动进行")
            reward_confirmed = self._wait_city_event(vision, cancel, log)

        raise RuntimeError("都市日程执行达到 24 次仍未识别到行动值 0/20")
