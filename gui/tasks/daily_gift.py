"""DailyGiftTask domain workflow."""

from gui.daily_gift import DailyGiftVision
from gui.errors import Cancelled
from gui.paths import BUILTIN_RESOURCE


class DailyGiftTask:
    def _return_shop_to_main(self, vision, cancel, log):
        for attempt in range(5):
            screen = self._screen(cancel)
            if vision.is_main_menu(screen):
                return screen
            self._key(4, cancel)
            self._wait_seconds(1.0, cancel)
            log(f"正在退出商店并返回主菜单（{attempt + 1}/5）")
        screen = self._screen(cancel)
        if vision.is_main_menu(screen):
            return screen
        raise RuntimeError("连续返回后仍未识别到游戏主菜单")

    def _observe_dynamic_alert(self, matcher, cancel, timeout=2.6):
        """Observe a full wobble cycle before deciding an alert is absent."""
        return self._wait_for_screen(
            lambda image: matcher(image) is not None, timeout, cancel, interval=0.16
        )

    def _verify_daily_gift_completion(self, vision, main_screen, cancel, log):
        """Confirm the Product category no longer carries its yellow alert."""
        if self._observe_dynamic_alert(vision.match_shop_alert, cancel) is None:
            log("商店图标黄色感叹号已消失，每日赠礼完成")
            return main_screen
        self._click(310, 55, cancel)
        shop = self._wait_for_screen(vision.is_shop_home, 8, cancel)
        if shop is None:
            raise RuntimeError("每日赠礼复核时未能重新进入商店")
        has_product_alert = (
            self._observe_dynamic_alert(vision.match_product_alert, cancel) is not None
        )
        final = self._return_shop_to_main(vision, cancel, log)
        if has_product_alert:
            raise RuntimeError("每日赠礼复核未通过：商品入口仍有黄色感叹号")
        log("每日赠礼复核通过：商品入口没有黄色感叹号")
        return final

    def run_daily_gift(self, cancel, log):
        """Claim the fixed-position free gift in the shop once per day."""
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        vision = DailyGiftVision(BUILTIN_RESOURCE / "image")
        screen = self._screen(cancel)
        if not vision.is_main_menu(screen):
            raise RuntimeError("每日赠礼开始前未识别到游戏主菜单")
        if self._observe_dynamic_alert(vision.match_shop_alert, cancel) is None:
            log("商店图标没有黄色感叹号，今日赠礼已领取")
            return screen

        self._click(310, 55, cancel)
        log("已识别商店黄色感叹号并点击商店")
        try:
            shop = self._wait_for_screen(vision.is_shop_home, 8, cancel)
            if shop is None:
                raise RuntimeError("点击商店后未识别到商店主界面")
            if self._observe_dynamic_alert(vision.match_product_alert, cancel) is None:
                log("商品入口没有黄色感叹号，今日赠礼已领取")
                return self._return_shop_to_main(vision, cancel, log)

            self._click(88, 380, cancel)
            log("已识别商品黄色感叹号并点击商品")
            products = self._wait_for_screen(
                lambda image: (
                    vision.is_shop_home(image)
                    and (
                        vision.match_gift_item(image) is not None
                        or vision.match_special_tab(image) is not None
                    )
                ),
                3,
                cancel,
            )
            gift = vision.match_gift_item(products) if products is not None else None
            if gift is None:
                special = (
                    vision.match_special_tab(products) if products is not None else None
                )
                if special is None:
                    log("未识别到特惠商品，跳过该步骤，继续查找每日赠礼")
                else:
                    self._click(*special[0], cancel)
                    log(f"已点击特惠商品 {special[0]}，识别分数 {special[1]:.2f}")
                products = self._wait_for_screen(
                    lambda image: (
                        vision.is_shop_home(image)
                        and vision.match_gift_item(image) is not None
                    ),
                    8,
                    cancel,
                )
                if products is None:
                    self.record_recognition_failure(
                        "daily_gift_item",
                        self._screen(cancel),
                        {"special_tab_found": special is not None},
                    )
                    raise RuntimeError("商品页未识别到每日赠礼")
                gift = vision.match_gift_item(products)

            self._click(*gift[0], cancel)
            log("已识别并点击每日赠礼")
            detail = self._wait_for_screen(
                lambda image: vision.match_buy_button(image) is not None, 8, cancel
            )
            if detail is None:
                self.record_recognition_failure(
                    "daily_gift_free_buy", self._screen(cancel), {}
                )
                raise RuntimeError("每日赠礼详情未同时识别到免费标识和购买按钮")
            buy = vision.match_buy_button(detail)
            self._click(*buy[0], cancel)
            log("已点击免费购买，等待 GET 奖励确认")

            reward = self._wait_for_screen(
                lambda image: vision.match_reward_get(image) is not None, 8, cancel
            )
            if reward is None:
                raise RuntimeError("购买每日赠礼后未识别到 GET 获得奖励图标")
            reward_get = vision.match_reward_get(reward)
            self._click(*reward_get[0], cancel)
            log("已识别并点击 GET，每日赠礼领取完成")
            dismissed = self._wait_for_screen(
                lambda image: vision.match_reward_get(image) is None, 8, cancel
            )
            if dismissed is None:
                raise RuntimeError("点击 GET 后奖励界面未关闭")
            final = self._return_shop_to_main(vision, cancel, log)
            final = self._verify_daily_gift_completion(vision, final, cancel, log)
            log("每日赠礼执行完成，已返回主界面")
            return final
        except Cancelled:
            raise
        except Exception:
            try:
                self._return_shop_to_main(vision, cancel, log)
            except Exception as recovery_error:  # noqa: BLE001 - retain original error
                log(f"每日赠礼恢复主界面失败：{recovery_error}")
            raise
