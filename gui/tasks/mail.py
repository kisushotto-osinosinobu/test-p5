"""Claim mailbox attachments and verify that reward alerts are gone."""

from gui.errors import Cancelled
from gui.mail import MailVision
from gui.paths import BUILTIN_RESOURCE


class MailTask:
    def _leave_mail_to_main(self, cancel, log):
        for attempt in range(4):
            screen = self._screen(cancel)
            if self._is_main_menu_image(screen):
                return screen
            self._key(4, cancel)
            main = self._wait_for_screen(self._is_main_menu_image, 3, cancel)
            if main is not None:
                log(f"已按 ESC 从邮箱返回主界面（{attempt + 1} 次）")
                return main
        raise RuntimeError("退出邮箱后未识别到游戏主界面")

    def _observe_mail_alert(self, vision, cancel):
        return self._wait_for_screen(
            lambda image: vision.match_reward_alert(image) is not None,
            2.5,
            cancel,
            interval=0.18,
        )

    def _claim_mail_get_pages(self, vision, cancel, log):
        reward = self._wait_for_screen(
            lambda image: vision.match_reward_get(image) is not None, 8, cancel
        )
        if reward is None:
            self.record_recognition_failure(
                "mail_get_missing",
                self._screen(cancel),
                {"reason": "点击收取全部后未出现 GET"},
            )
            raise RuntimeError("点击收取全部后未识别到 GET 奖励")
        for page in range(32):
            get = vision.match_reward_get(reward)
            if get is None:
                raise RuntimeError("奖励画面中的 GET 图标未能复核")
            self._click(*get[0], cancel)
            log(f"已点击第 {page + 1} 页 GET 奖励")
            self._wait_seconds(0.55, cancel)
            next_screen = self._wait_for_screen(
                lambda image: (
                    vision.match_reward_get(image) is not None
                    or vision.is_mailbox_ready(image)
                ),
                6,
                cancel,
            )
            if next_screen is None:
                raise RuntimeError("点击 GET 后未识别到下一页奖励或邮箱")
            if vision.match_reward_get(next_screen) is None:
                return next_screen, page + 1
            reward = next_screen
        raise RuntimeError("邮件奖励连续出现超过 32 页，停止重复点击")

    def run_mail_claim(self, cancel, log):
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        vision = MailVision(BUILTIN_RESOURCE / "image")
        screen = self._screen(cancel)
        if not self._is_main_menu_image(screen):
            raise RuntimeError("领取邮件开始前未识别到游戏主界面")

        self._click(700, 640, cancel)
        log("已点击主菜单的菜单入口")
        try:
            phone = self._wait_for_screen(
                lambda image: (
                    vision.is_phone_page_one(image) or vision.is_phone_page_two(image)
                ),
                8,
                cancel,
            )
            if phone is None:
                self.record_recognition_failure(
                    "mail_phone_unknown",
                    self._screen(cancel),
                    {"reason": "手机界面未识别到背包或乐园图标"},
                )
                raise RuntimeError("点击菜单后未识别到手机界面")
            if vision.is_phone_page_one(phone):
                log("已通过背包图标确认手机第一页")
                self._click(950, 365, cancel)
                self._swipe(1090, 365, 790, 365, 380, cancel)
                phone = self._wait_for_screen(vision.is_phone_page_two, 6, cancel)
                if phone is None:
                    raise RuntimeError("向左拖动后未识别到乐园图标")
            log("已通过乐园图标确认手机第二页")
            stable = self.wait_for_stable_match(
                vision.match_phone_mail, cancel, timeout=3
            )
            if stable is None:
                raise RuntimeError("手机第二页未稳定识别到邮件图标")
            self._click(*stable[1][0], cancel)
            log("已识别并点击邮件图标")
            mailbox = self._wait_for_screen(vision.is_mailbox_ready, 8, cancel)
            if mailbox is None:
                raise RuntimeError("进入邮箱后未识别到收藏邮件和邮箱页面")
            log("已通过收藏邮件图标确认邮箱界面")

            total_get = 0
            for attempt in range(5):
                if self._observe_mail_alert(vision, cancel) is None:
                    log("邮箱列表没有黄黑感叹号，邮件奖励领取完成")
                    final = self._leave_mail_to_main(cancel, log)
                    log(f"领取邮件任务完成，共点击 {total_get} 页 GET")
                    return final
                mailbox = self._screen(cancel)
                claim = vision.match_claim_all(mailbox)
                if claim is None:
                    self.record_recognition_failure(
                        "mail_claim_all_missing",
                        mailbox,
                        {"reason": "邮箱有黄黑感叹号但未识别到收取全部"},
                    )
                    raise RuntimeError("邮箱有未领取奖励，但未识别到收取全部")
                self._click(*claim[0], cancel)
                log(f"第 {attempt + 1} 次点击收取全部")
                mailbox, pages = self._claim_mail_get_pages(vision, cancel, log)
                total_get += pages
                if not vision.is_mailbox_ready(mailbox):
                    raise RuntimeError("领取 GET 后未返回邮箱页面")

            failed = self._screen(cancel)
            self.record_recognition_failure(
                "mail_alert_persists",
                failed,
                {"reason": "重复收取后邮箱仍有黄黑感叹号"},
            )
            raise RuntimeError("重复领取后邮箱仍有黄黑感叹号")
        except Cancelled:
            raise
        except Exception:
            try:
                self._leave_mail_to_main(cancel, log)
            except Exception as recovery_error:  # noqa: BLE001 - retain original error
                log(f"领取邮件恢复主界面失败：{recovery_error}")
            raise
