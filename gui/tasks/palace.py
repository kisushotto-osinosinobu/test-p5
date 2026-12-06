"""PalaceTask domain workflow."""

from gui.errors import Cancelled
from gui.palace import PalaceVision
from gui.paths import BUILTIN_RESOURCE


class PalaceTask:
    def _confirm_palace_get(self, vision, cancel, log, reward_name, completion=None):
        """Confirm GET when shown; affinity rewards can apply immediately."""
        reward = self._wait_for_screen(
            lambda image: (
                vision.match_reward_get(image) is not None
                or (completion is not None and completion(image))
            ),
            8,
            cancel,
        )
        if reward is None:
            raise RuntimeError(f"领取{reward_name}后未识别到 GET 获得奖励图标")
        reward_get = vision.match_reward_get(reward)
        if reward_get is not None:
            self._click(*reward_get[0], cancel)
            log(f"已点击 GET，确认领取{reward_name}")
            if completion is not None:
                reward = self._wait_for_screen(completion, 8, cancel)
                if reward is None:
                    raise RuntimeError(f"确认 GET 后未返回{reward_name}界面")
        else:
            log(f"{reward_name}已直接到账，本次没有出现 GET 确认")
        return reward

    def _leave_palace(self, vision, cancel, log):
        """Leave the palace from its home screen through the Yes prompt."""
        self._key(4, cancel)
        confirm = self._wait_for_screen(
            lambda image: vision.match_exit_yes(image) is not None, 5, cancel
        )
        if confirm is None:
            raise RuntimeError("离开我的宫殿时未识别到 Yes 确认按钮")
        yes = vision.match_exit_yes(confirm)
        self._click(*yes[0], cancel)
        main = self._wait_for_screen(vision.is_main_menu, 10, cancel)
        if main is None:
            raise RuntimeError("确认离开我的宫殿后未识别到游戏主菜单")
        log("已确认离开我的宫殿并返回主菜单")
        return main

    def _recover_palace_to_main(self, vision, cancel, log):
        """Best-effort cleanup used when a palace recognition step fails."""
        for _ in range(6):
            screen = self._screen(cancel)
            if vision.is_main_menu(screen):
                return screen
            yes = vision.match_exit_yes(screen)
            if yes is not None:
                self._click(*yes[0], cancel)
                main = self._wait_for_screen(vision.is_main_menu, 10, cancel)
                if main is not None:
                    return main
            else:
                self._key(4, cancel)
            self._wait_seconds(1, cancel)
        screen = self._screen(cancel)
        if vision.is_main_menu(screen):
            return screen
        log("我的宫殿异常恢复未能确认主菜单")
        return None

    def run_palace(self, cancel, log, affinity_count=4):
        """Claim resident affinity and accumulated Palace rewards."""
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        vision = PalaceVision(BUILTIN_RESOURCE / "image")
        screen = self._screen(cancel)
        entry = vision.match_palace_entry(screen)
        if entry is None:
            raise RuntimeError("我的宫殿开始前未识别到游戏主菜单入口")

        self._click(*entry[0], cancel)
        log("已点击我的宫殿，等待 6 秒进入宫殿主界面")
        self._wait_seconds(6, cancel)
        try:
            home = self._wait_for_screen(vision.is_palace_home, 6, cancel)
            if home is None:
                raise RuntimeError("等待后未识别到我的宫殿主界面")
            information = vision.match_information(home)
            self._click(*information[0], cancel)
            log("已识别并点击信息")

            info = self._wait_for_screen(vision.is_information_screen, 8, cancel)
            if info is None:
                raise RuntimeError("点击信息后未识别到我的宫殿信息界面")
            claim_limit = max(0, min(4, int(affinity_count)))
            affinity_claims = 0
            if claim_limit == 0:
                log("契合度未满级角色数量设为 0，跳过角色契合度奖励")
            else:
                residence = vision.match_residence(info)
                self._click(*residence[0], cancel)
                log("已识别并点击入住管理")
                residents = self._wait_for_screen(vision.is_residents_screen, 8, cancel)
                if residents is None:
                    raise RuntimeError("点击入住管理后未识别到入住管理界面")

                while affinity_claims < claim_limit:
                    claim = vision.match_affinity_claim(residents)
                    if claim is None:
                        # Only rows displaying levels 1-9 are candidates. Level 10
                        # has two numeric glyphs and is deliberately excluded.
                        claim_screen = None
                        for row in vision.rows_below_level_ten(residents):
                            self._click(*row, cancel)
                            self._wait_seconds(0.7, cancel)
                            candidate = self._screen(cancel)
                            claim = vision.match_affinity_claim(candidate)
                            if claim is not None:
                                claim_screen = candidate
                                break
                        if claim_screen is None:
                            log("未发现可领取的 1-9 级契合奖励，已跳过")
                            break
                        residents = claim_screen

                    self._click(*claim[0], cancel)
                    log("已点击契合等级右侧领取，等待契合度变为 0/XXXX")
                    residents = self._confirm_palace_get(
                        vision,
                        cancel,
                        log,
                        "契合等级奖励",
                        lambda image: (
                            vision.is_residents_screen(image)
                            and vision.match_affinity_zero(image) is not None
                        ),
                    )
                    affinity_claims += 1
                    log(
                        "已识别契合度 0/XXXX，契合等级奖励完成 "
                        f"{affinity_claims}/{claim_limit} 次"
                    )

                self._key(4, cancel)
                info = self._wait_for_screen(vision.is_information_screen, 8, cancel)
                if info is None:
                    raise RuntimeError("返回后未识别到我的宫殿信息界面")
            total_claim = vision.match_total_claim(info)
            if total_claim is not None:
                self._click(*total_claim[0], cancel)
                log("已识别并点击宫殿累计奖励领取")
                self._confirm_palace_get(vision, cancel, log, "宫殿累计奖励")
                info = self._wait_for_screen(
                    lambda image: (
                        vision.is_information_screen(image)
                        and vision.match_reward_get(image) is None
                        and vision.match_total_zero(image) is not None
                    ),
                    8,
                    cancel,
                )
                if info is None:
                    raise RuntimeError("累计奖励领取后未识别到代币数量 0")
                log("已识别宫殿代币数量 0，累计奖励领取完成")
            else:
                log("当前没有可领取的宫殿累计奖励，已跳过")

            self._key(4, cancel)
            home = self._wait_for_screen(vision.is_palace_home, 8, cancel)
            if home is None:
                raise RuntimeError("按 ESC 后未返回我的宫殿主界面")
            final = self._leave_palace(vision, cancel, log)
            log(f"我的宫殿任务完成：契合奖励领取 {affinity_claims} 次")
            return final
        except Cancelled:
            raise
        except Exception:
            try:
                self._recover_palace_to_main(vision, cancel, log)
            except Exception as recovery_error:  # noqa: BLE001 - retain original error
                log(f"宫殿恢复主界面失败：{recovery_error}")
            raise
