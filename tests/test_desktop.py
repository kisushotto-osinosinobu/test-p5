import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

from gui.backend import (
    MENU_TESTS,
    Backend,
    Cancelled,
    execute_queue,
    load_settings,
    run_main_menu_task,
    save_settings,
)
from gui.city_schedule import CityScheduleVision, ScheduleCard
from gui.daily_commission import (
    ClaimInspection,
    CornerCommission,
    CornerSnapshot,
    DailyCommissionVision,
)
from gui.daily_gift import DailyGiftVision
from gui.errors import CityScheduleNoProgress
from gui.mail import MailVision
from gui.palace import PalaceVision
from gui.screen_state import ScreenState, screen_state_vision
from gui.stamina import PERSONA_CARDS_BY_TIER, STAMINA_CARDS, StaminaVision


class DesktopTests(unittest.TestCase):
    def test_mail_pages_and_reward_states_use_live_screenshots(self):
        root = Path(__file__).resolve().parents[1]
        vision = MailVision(root / "assets/resource/image")
        data = root / "tests/data"
        first, second, unclaimed, reward, claimed = [
            cv2.imread(str(data / f"{name}.png"))
            for name in (
                "mail_phone_page1",
                "mail_phone_page2",
                "mail_unclaimed",
                "mail_reward_get",
                "mail_claimed",
            )
        ]
        self.assertTrue(vision.is_phone_page_one(first))
        self.assertFalse(vision.is_phone_page_two(first))
        self.assertTrue(vision.is_phone_page_two(second))
        self.assertIsNotNone(vision.match_phone_mail(second))
        self.assertTrue(vision.is_mailbox_ready(unclaimed))
        self.assertIsNotNone(vision.match_claim_all(unclaimed))
        self.assertIsNotNone(vision.match_reward_alert(unclaimed))
        self.assertFalse(vision.is_mailbox_ready(reward))
        self.assertIsNotNone(vision.match_reward_get(reward))
        self.assertTrue(vision.is_mailbox_ready(claimed))
        self.assertIsNone(vision.match_reward_alert(claimed))
        self.assertIsNone(vision.match_reward_get(claimed))

        # Phone wallpaper colors change; the icon strokes remain the anchor.
        recolored = second.copy()
        phone = recolored[30:700, 705:1190]
        hsv = cv2.cvtColor(phone, cv2.COLOR_BGR2HSV)
        colored = (hsv[:, :, 1] > 130) & (hsv[:, :, 2] > 95)
        hsv[:, :, 0][colored] = (hsv[:, :, 0][colored].astype(np.uint16) + 75) % 180
        recolored[30:700, 705:1190] = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        self.assertTrue(vision.is_phone_page_two(recolored))
        self.assertIsNotNone(vision.match_phone_mail(recolored))

    def test_mail_claim_advances_multiple_get_pages(self):
        root = Path(__file__).resolve().parents[1]
        vision = MailVision(root / "assets/resource/image")
        reward = cv2.imread(str(root / "tests/data/mail_reward_get.png"))
        claimed = cv2.imread(str(root / "tests/data/mail_claimed.png"))
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend._wait_for_screen = Mock(side_effect=[reward, reward, claimed])
        backend._click = Mock()
        backend._wait_seconds = Mock()

        result, pages = backend._claim_mail_get_pages(vision, cancel, log)

        self.assertIs(result, claimed)
        self.assertEqual(pages, 2)
        self.assertEqual(backend._click.call_count, 2)
        self.assertEqual(
            [call.args[:2] for call in backend._click.call_args_list],
            [(611, 230), (611, 230)],
        )

    def test_mail_claim_scans_phone_pages_and_claims_alerted_mail(self):
        root = Path(__file__).resolve().parents[1]
        data = root / "tests/data"
        first, second, unclaimed, claimed = [
            cv2.imread(str(data / f"{name}.png"))
            for name in (
                "mail_phone_page1",
                "mail_phone_page2",
                "mail_unclaimed",
                "mail_claimed",
            )
        ]
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        backend._screen = Mock(side_effect=[object(), unclaimed])
        backend._is_main_menu_image = Mock(return_value=True)
        backend._wait_for_screen = Mock(side_effect=[first, second, unclaimed])
        backend.wait_for_stable_match = Mock(return_value=(second, ((799, 445), 1.0)))
        backend._observe_mail_alert = Mock(side_effect=[unclaimed, None])
        backend._claim_mail_get_pages = Mock(return_value=(claimed, 8))
        backend._leave_mail_to_main = Mock(return_value=claimed)
        backend._click = Mock()
        backend._swipe = Mock()

        result = backend.run_mail_claim(cancel, log)

        self.assertIs(result, claimed)
        self.assertEqual(
            [call.args[:2] for call in backend._click.call_args_list],
            [(700, 640), (950, 365), (799, 445), (349, 630)],
        )
        backend._swipe.assert_called_once_with(1090, 365, 790, 365, 380, cancel)
        backend._claim_mail_get_pages.assert_called_once()
        log.assert_any_call("领取邮件任务完成，共点击 8 页 GET")

    def test_game_icon_click_waits_twenty_seconds(self):
        path = (
            Path(__file__).resolve().parents[1] / "assets/resource/pipeline/wakeup.json"
        )
        pipeline = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(pipeline["WakeUpDesktopApp"]["post_delay"], 20_000)
        self.assertEqual(pipeline["WakeUpEnterGame"]["post_delay"], 15_000)
        self.assertEqual(pipeline["WakeUpLoginTooFast"]["target"], [1150, 420])
        self.assertIn("WakeUpLoginTooFast", pipeline["WakeUpEnterGameRetry"]["next"])

    def test_menu_smoke_pipeline_covers_requested_menus(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "assets/resource/pipeline/menu_test.json"
        )
        pipeline = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(
            [item["title"] for item in MENU_TESTS],
            ["商店", "通行证", "邮件", "SNS", "委托", "我的宫殿", "都市", "异世界"],
        )
        for item in MENU_TESTS:
            self.assertIn(item["entry"], pipeline)
            self.assertEqual(pipeline[item["entry"]]["template"], "menu_task.png")
        self.assertEqual(pipeline["MenuTestPalaceBack"]["key"], [4])
        self.assertEqual(pipeline["MenuTestPalaceClick"]["post_delay"], 5_000)
        self.assertEqual(
            pipeline["MenuTestPalaceConfirm"]["template"], "palace_confirm_yes.png"
        )
        for name, node in pipeline.items():
            if name.endswith("Click") or name == "MenuTestPalaceConfirm":
                self.assertIs(node["target"], True)

    def test_daily_commission_vision_prioritizes_rings(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        map_image = cv2.imread(str(root / "tests/data/commission_map.png"))
        targets = vision.detect_commissions(map_image)
        self.assertGreaterEqual(len(targets), 7)
        self.assertEqual(targets[0].kind, "colorful")
        self.assertIn("yellow", {target.kind for target in targets})
        self.assertIn("purple", {target.kind for target in targets})

    def test_daily_commission_map_uses_live_lower_left_push_label(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        data = root / "tests/data"
        for filename in (
            "commission_map_live.png",
            "commission_map.png",
            "commission_pan_upper_left.jpg",
        ):
            image = cv2.imread(str(data / filename))
            self.assertGreater(vision.map_label_score(image), 0.95, filename)
            self.assertTrue(vision.is_commission_map(image), filename)
        panel = cv2.imread(str(data / "commission_panel_unavailable_live.png"))
        main = cv2.imread(str(data / "main_outdoor_live.png"))
        self.assertFalse(vision.is_commission_map(panel))
        self.assertFalse(vision.is_commission_map(main))
        self.assertLess(vision.map_label_score(main), 0.3)

        center = cv2.imread(str(data / "commission_pan_center.jpg"))
        corner = cv2.imread(str(data / "commission_pan_upper_left.jpg"))
        (dx, dy), response = vision.map_translation(center, corner)
        self.assertGreater(response, 0.18)
        self.assertGreater(dx, 200)
        self.assertGreater(dy, 120)

    def test_one_click_claim_uses_current_button_reference(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        claim_map = cv2.imread(
            str(root / "assets/resource/image/daily_commission_reference.png")
        )
        live_claim = cv2.imread(str(root / "tests/data/commission_live_claim.png"))
        plain_map = cv2.imread(str(root / "tests/data/commission_map.png"))

        for image in (claim_map, live_claim):
            match = vision.match_claim(image)
            self.assertIsNotNone(match)
            self.assertGreater(match[1], 0.95)
            self.assertGreater(vision.inspect_claim(image).cyan_pixels, 7000)
        self.assertIsNone(vision.match_claim(plain_map))
        self.assertFalse(vision.inspect_claim(plain_map).suspicious)

        # The button template on an unrelated page is never a safe click.
        other_page = np.zeros_like(claim_map)
        x, y = 1060, 495
        icon = vision.claim_template
        other_page[y : y + icon.shape[0], x : x + icon.shape[1]] = icon
        self.assertIsNone(vision.match_claim(other_page))

        # A changed cyan control is treated as uncertain, not as no reward.
        altered = plain_map.copy()
        altered[475:565, 1075:1250] = (255, 220, 0)
        inspection = vision.inspect_claim(altered)
        self.assertTrue(inspection.suspicious)
        self.assertIsNone(vision.match_claim(altered))

    def test_reward_get_icon_is_recognized(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        icon = cv2.imread(str(root / "assets/resource/image/daily_reward_get.png"))
        canvas = np.full((720, 1280, 3), 30, dtype=np.uint8)
        x, y = 520, 300
        canvas[y : y + icon.shape[0], x : x + icon.shape[1]] = icon

        match = vision.match_reward_get(canvas)
        self.assertIsNotNone(match)
        self.assertEqual(match[0], (x + icon.shape[1] // 2, y + icon.shape[0] // 2))

        overlay = cv2.imread(str(root / "tests/data/commission_get_overlay.png"))
        restored = cv2.imread(str(root / "tests/data/commission_after_claim.png"))
        self.assertIsNotNone(vision.match_reward_get(overlay))
        self.assertIsNone(vision.match_claim(overlay))
        self.assertIsNone(vision.match_reward_get(restored))
        self.assertTrue(vision.is_commission_map(restored))

    def test_live_commission_claim_frames_close_get_with_escape(self):
        root = Path(__file__).resolve().parents[1]
        data = root / "tests/data"
        vision = DailyCommissionVision(root / "assets/resource/image")
        initial = cv2.imread(str(data / "commission_live_claim.png"))
        overlay = cv2.imread(str(data / "commission_get_overlay.png"))
        restored = cv2.imread(str(data / "commission_after_claim.png"))
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend._screen = Mock(side_effect=[initial, initial])
        backend._wait_seconds = Mock()
        backend._click = Mock()
        backend._key = Mock()
        stable = backend.wait_for_stable_match(vision.match_claim, cancel, samples=2)
        self.assertEqual(stable[1][0], (1159, 527))

        frames = iter((overlay, restored))
        backend._wait_for_screen = Mock(
            side_effect=lambda predicate, *args, **kwargs: (
                frame if predicate(frame := next(frames)) else None
            )
        )
        result = backend._claim_daily_rewards(vision, stable[1], cancel, log)
        self.assertIs(result, restored)
        backend._click.assert_called_once_with(1159, 527, cancel)
        backend._key.assert_called_once_with(4, cancel)

    def test_daily_gift_fixed_screens_are_recognized(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyGiftVision(root / "assets/resource/image")
        data = root / "tests/data"
        main = cv2.imread(str(data / "daily_gift_main.png"))
        shop = cv2.imread(str(data / "daily_gift_shop.png"))
        products = cv2.imread(str(data / "daily_gift_products.png"))
        detail = cv2.imread(str(data / "daily_gift_detail.png"))

        self.assertTrue(vision.is_main_menu(main))
        self.assertFalse(
            vision.is_main_menu(cv2.imread(str(data / "main_transition_live.png")))
        )
        self.assertIsNotNone(vision.match_shop_alert(main))
        self.assertTrue(vision.is_shop_home(shop))
        self.assertIsNotNone(vision.match_product_alert(shop))
        self.assertIsNotNone(vision.match_special_tab(products))
        self.assertIsNotNone(vision.match_gift_item(products))
        self.assertIsNotNone(vision.match_buy_button(detail))

    def test_daily_gift_recognizes_reordered_tab_and_requires_free_badge(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyGiftVision(root / "assets/resource/image")
        data = root / "tests/data"
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[80:145, 340:995] = cv2.imread(str(data / "daily_gift_tabs_20261206.png"))
        (x, y), _ = vision.match_special_tab(frame)
        self.assertTrue(520 < x < 652 and 90 < y < 135)
        detail = cv2.imread(str(data / "daily_gift_detail.png"))
        detail[518:608, 898:1029] = 0
        self.assertIsNone(vision.match_buy_button(detail))

    def test_daily_gift_shop_alert_matches_the_exclamation_not_the_label(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyGiftVision(root / "assets/resource/image")
        image = cv2.imread(str(root / "tests/data/daily_gift_main.png"))
        # Remove only the fixed exclamation area while retaining the shop icon.
        image[5:55, 300:355] = image[60:110, 300:355]
        self.assertIsNone(vision.match_shop_alert(image))

    def test_daily_gift_product_alert_matches_across_wobble_cycle(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyGiftVision(root / "assets/resource/image")
        for index in range(1, 4):
            crop = cv2.imread(
                str(root / f"tests/data/daily_gift_product_wobble_{index}.png")
            )
            image = np.zeros((720, 1280, 3), dtype=np.uint8)
            image[250:420, 40:200] = crop
            self.assertIsNotNone(
                vision.match_product_alert(image), f"wobble frame {index}"
            )

    def test_palace_fixed_screens_and_affinity_levels_are_recognized(self):
        root = Path(__file__).resolve().parents[1]
        vision = PalaceVision(root / "assets/resource/image")
        data = root / "tests/data"
        main = cv2.imread(str(data / "palace_main.png"))
        home = cv2.imread(str(data / "palace_home.png"))
        info = cv2.imread(str(data / "palace_info.png"))
        residents = cv2.imread(str(data / "palace_residents.png"))
        claim = cv2.imread(str(data / "palace_claim.png"))
        affinity_zero = cv2.imread(str(data / "palace_affinity_zero.png"))
        confirm = cv2.imread(str(data / "palace_exit_confirm.png"))

        self.assertTrue(vision.is_main_menu(main))
        self.assertFalse(
            vision.is_main_menu(cv2.imread(str(data / "main_transition_live.png")))
        )
        self.assertTrue(vision.is_palace_home(home))
        self.assertTrue(vision.is_information_screen(info))
        self.assertTrue(vision.is_residents_screen(residents))
        self.assertEqual(vision.rows_below_level_ten(residents), [(500, 426)])
        self.assertIsNone(vision.match_affinity_claim(residents))
        self.assertIsNotNone(vision.match_affinity_claim(claim))
        self.assertIsNone(vision.match_affinity_zero(claim))
        self.assertIsNotNone(vision.match_affinity_zero(affinity_zero))
        self.assertIsNotNone(vision.match_total_claim(info))
        self.assertIsNotNone(vision.match_exit_yes(confirm))

        token_zero = cv2.imread(
            str(root / "assets/resource/image/palace_total_zero.png")
        )
        token_canvas = np.zeros((720, 1280, 3), dtype=np.uint8)
        token_canvas[
            580 : 580 + token_zero.shape[0], 920 : 920 + token_zero.shape[1]
        ] = token_zero
        self.assertIsNotNone(vision.match_total_zero(token_canvas))

    def test_city_schedule_reads_values_and_prioritizes_reward_icons(self):
        root = Path(__file__).resolve().parents[1]
        vision = CityScheduleVision(root / "assets/resource/image")
        data = root / "tests/data"
        samples = {
            "city_night_1.png": (4362155, 1, "夜晚"),
            "city_after_2_zero.png": (4367501, 0, "放学后"),
            "city_after_1.png": (4372029, 4, "放学后"),
            "city_evening_2.png": (4376717, 3, "傍晚"),
            "city_evening_1.png": (4381245, 2, "傍晚"),
            "city_crystal_cards.png": (4386591, 12, "放学后"),
        }
        for name, expected in samples.items():
            image = cv2.imread(str(data / name))
            self.assertTrue(vision.is_schedule_screen(image), name)
            self.assertEqual(vision.read_cash(image), expected[0], name)
            self.assertEqual(vision.read_action_points(image), expected[1], name)
            self.assertEqual(vision.time_period(image), expected[2], name)
            self.assertEqual(vision.multiplier(image), 1, name)

        crystal = cv2.imread(str(data / "city_crystal_cards.png"))
        cards = vision.classify_cards(crystal)
        self.assertEqual(len(cards), 6)
        self.assertEqual(cards[0].kind, "crystal")
        self.assertTrue(cards[4].rank_max)
        self.assertEqual(vision.choose_card(crystal).index, 0)

        completed = cv2.imread(str(data / "city_after_1.png"))
        self.assertTrue(vision.classify_cards(completed)[5].completed)
        completed_live = cv2.imread(str(data / "city_completed_live.png"))
        live_cards = vision.classify_cards(completed_live, 5)
        self.assertTrue(live_cards[5].completed)
        completed_detail = cv2.imread(str(data / "city_completed_detail.png"))
        self.assertFalse(vision.is_confirmation(completed_detail))

        after_two = cv2.imread(str(data / "city_after_2_zero.png"))
        self.assertTrue(vision.classify_cards(after_two)[4].blacklisted)
        self.assertEqual(vision.classify_cards(after_two)[4].kind, "movie")
        movie_detail = cv2.imread(str(data / "city_blacklist_movie_detail.png"))
        self.assertEqual(vision.read_cash(movie_detail), 4396183)
        self.assertEqual(vision.read_action_points(movie_detail), 6)
        self.assertTrue(vision.is_blacklisted_confirmation(movie_detail))

        movie_category = cv2.imread(str(data / "city_movie_category_confirmation.png"))
        self.assertEqual(vision.confirmation_kind(movie_category), "movie")
        self.assertTrue(vision.is_movie_confirmation(movie_category))
        self.assertTrue(vision.is_blacklisted_confirmation(movie_category))

        divination = cv2.imread(str(data / "city_divination_confirmation.png"))
        self.assertEqual(vision.read_cash(divination), 4454015)
        self.assertEqual(vision.read_action_points(divination), 0)
        self.assertEqual(vision.confirmation_kind(divination), "divination")
        self.assertTrue(vision.is_divination_confirmation(divination))
        self.assertTrue(vision.is_blacklisted_confirmation(divination))

    def test_city_multiplier_reads_three_and_rejects_missing_digit(self):
        root = Path(__file__).resolve().parents[1]
        vision = CityScheduleVision(root / "assets/resource/image")
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[84:129, 983:1201] = cv2.imread(
            str(root / "tests/data/city_multiplier_three_hud.png")
        )
        self.assertEqual(vision.multiplier(frame), 3)
        frame[93:120, 1106:1125] = 0
        self.assertIsNone(vision.multiplier(frame))

    def test_city_schedule_confirmation_rechecks_reward_category(self):
        root = Path(__file__).resolve().parents[1]
        vision = CityScheduleVision(root / "assets/resource/image")
        crystal = cv2.imread(str(root / "tests/data/city_confirm_crystal.png"))
        work = cv2.imread(str(root / "tests/data/city_confirm_work.png"))

        self.assertTrue(vision.is_confirmation(crystal))
        self.assertTrue(vision.is_confirmation(work))
        self.assertEqual(vision.confirmation_kind(crystal), "crystal")
        self.assertEqual(vision.confirmation_kind(work), "work")
        self.assertTrue(vision.confirmation_matches(crystal, "crystal"))
        self.assertFalse(vision.confirmation_matches(crystal, "work"))

    def test_stamina_catalogue_reads_value_categories_and_complete_card_lists(self):
        root = Path(__file__).resolve().parents[1]
        vision = StaminaVision(root / "assets/resource/image")
        data = root / "tests/data"
        navigation = cv2.imread(str(data / "stamina_navigation.png"))
        samples = {
            "stamina_materials.png": "materials",
            "stamina_personas.png": "personas",
            "stamina_revelations.png": "revelations",
        }

        self.assertIsNotNone(vision.match_realm_entry(navigation))
        for name, category in samples.items():
            image = cv2.imread(str(data / name))
            self.assertTrue(vision.is_stamina_screen(image), name)
            self.assertEqual(vision.read_stamina(image), 268, name)
            self.assertEqual(vision.selected_category(image), category, name)
        self.assertEqual(
            {name: len(cards) for name, cards in STAMINA_CARDS.items()},
            {"materials": 12, "personas": 39, "revelations": 17},
        )
        self.assertEqual(
            list(PERSONA_CARDS_BY_TIER), ["I", "II", "III", "IV", "V", "VI", "VII"]
        )

        secondary = cv2.imread(str(data / "stamina_secondary.png"))
        tertiary = cv2.imread(str(data / "stamina_tertiary.png"))
        reward_detail = cv2.imread(str(data / "stamina_reward_detail.png"))
        self.assertTrue(vision.is_secondary_screen(secondary))
        self.assertTrue(vision.is_tertiary_screen(tertiary))
        self.assertTrue(vision.quick_clear_enabled(tertiary))
        self.assertEqual(vision.read_stamina_cost(tertiary), 30)
        self.assertEqual(len(vision.reward_icons(tertiary)), 4)
        self.assertTrue(vision.is_reward_detail(reward_detail))
        revelation_detail = cv2.imread(
            str(data / "stamina_revelation_reward_detail_live.png")
        )
        self.assertTrue(vision.is_reward_detail(revelation_detail))
        personas = cv2.imread(str(data / "stamina_personas.png"))
        self.assertEqual(vision.selected_persona_tier(personas), "I")

        live_materials = cv2.imread(str(data / "stamina_materials_191.png"))
        self.assertTrue(vision.is_stamina_screen(live_materials))
        self.assertEqual(vision.read_stamina(live_materials), 191)

        persona_tertiary = cv2.imread(str(data / "stamina_persona_tertiary.png"))
        self.assertTrue(vision.is_tertiary_screen(persona_tertiary))
        self.assertFalse(vision.quick_clear_enabled(persona_tertiary))
        self.assertEqual(vision.read_stamina_cost(persona_tertiary), 30)
        persona_rewards = vision.reward_icons(persona_tertiary)
        self.assertEqual(
            [center for _, center, _ in persona_rewards],
            [
                (730, 205),
                (855, 190),
                (980, 175),
                (1105, 160),
            ],
        )

    def test_fixed_screen_anchors_distinguish_stamina_pages_and_transition(self):
        data = Path(__file__).resolve().parents[1] / "tests/data"
        classifier = screen_state_vision()
        samples = {
            "main_outdoor_live.png": ScreenState.MAIN,
            "main_transition_live.png": ScreenState.UNKNOWN,
            "stamina_navigation.png": ScreenState.STAMINA_HUB,
            "stamina_materials.png": ScreenState.STAMINA_CATALOGUE,
            "stamina_secondary_three_live.png": ScreenState.STAMINA_SECONDARY,
            "stamina_tertiary_live.png": ScreenState.STAMINA_TERTIARY,
            "stamina_battle_preparation_live.png": ScreenState.BATTLE_PREPARATION,
            "stamina_reward_detail.png": ScreenState.REWARD_DETAIL,
            "stamina_revelation_reward_detail_live.png": ScreenState.REWARD_DETAIL,
            "game_exit_confirm.png": ScreenState.EXIT_CONFIRM,
        }
        for filename, expected in samples.items():
            with self.subTest(filename=filename):
                image = cv2.imread(str(data / filename))
                self.assertEqual(classifier.classify(image), expected)

        vision = StaminaVision(data.parents[1] / "assets/resource/image")
        three = cv2.imread(str(data / "stamina_secondary_three_live.png"))
        six = cv2.imread(str(data / "stamina_secondary.png"))
        self.assertTrue(vision.is_secondary_screen(three))
        self.assertTrue(vision.is_secondary_screen(six))
        self.assertLess(vision.match_selected_level(three)[0][1], 380)
        self.assertGreater(vision.match_selected_level(six)[0][1], 570)

    def test_rainy_main_screen_uses_metaverse_text_alongside_city_anchor(self):
        data = Path(__file__).resolve().parents[1] / "tests/data"
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[540:702, 950:] = cv2.imread(str(data / "main_rainy_hud.png"))
        classifier = screen_state_vision()
        self.assertEqual(classifier.classify(frame), ScreenState.MAIN)
        frame[:, :1080] = 0
        self.assertIsNot(classifier.classify(frame), ScreenState.MAIN)

    def test_dispatched_cards_are_excluded_from_commission_targets(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        image = cv2.imread(str(root / "tests/data/commission_dispatching_map.png"))
        labels = vision.detect_dispatching(image)
        targets = vision.detect_commissions(image)

        self.assertGreaterEqual(len(labels), 3)
        for target in targets:
            self.assertTrue(
                all(
                    abs(target.center[0] - x) > 110 or abs(target.center[1] - y) > 90
                    for x, y in labels
                )
            )

    def test_commission_corner_boundary_uses_map_scenery(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        data = root / "tests/data"
        center = cv2.imread(str(data / "commission_pan_center.jpg"))
        upper_left = cv2.imread(str(data / "commission_pan_upper_left.jpg"))
        stable = cv2.imread(str(data / "commission_pan_upper_left_stable.jpg"))
        self.assertGreater(vision.map_change_fraction(center, upper_left), 0.5)
        self.assertLess(vision.map_change_fraction(upper_left, stable), 0.06)
        for image in (center, upper_left, stable):
            x, y = vision.drag_origin(image)
            self.assertTrue(450 <= x <= 820 and 250 <= y <= 450)

        backend, cancel, log = Backend(), threading.Event(), Mock()
        final = cv2.imread(str(data / "commission_pan_upper_left_stable2.jpg"))
        backend._screen = Mock(side_effect=[center, upper_left, stable, final])
        backend._swipe = Mock()
        backend._wait_seconds = Mock()
        result = backend._pan_daily_map_to_corner(
            vision, backend.CORNERS[0], cancel, log
        )
        self.assertIs(result, final)
        self.assertEqual(backend._swipe.call_count, 3)
        for call in backend._swipe.call_args_list:
            x1, y1, x2, y2, _, _ = call.args
            self.assertGreater(x2, x1)
            self.assertGreater(y2, y1)

    def test_commission_counter_must_change_after_dispatch(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        empty = cv2.imread(str(root / "tests/data/commission_map.png"))
        full = cv2.imread(str(root / "tests/data/commission_live_full.png"))
        self.assertTrue(vision.counter_changed(empty, full))
        self.assertFalse(vision.counter_changed(full, full))
        self.assertTrue(vision.is_counter_full(full))

    def test_dispatched_card_is_confirmed_after_map_recenters(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        before = cv2.imread(
            str(root / "tests/data/commission_before_dispatch_live.png")
        )
        after = cv2.imread(str(root / "tests/data/commission_after_dispatch_live.png"))
        self.assertFalse(vision.counter_changed(before, after))
        self.assertTrue(vision.dispatched_target_visible(before, after, (748, 568)))

    def test_refresh_coupon_is_distinguished_from_free_refresh(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        free = cv2.imread(str(root / "tests/data/commission_map.png"))
        coupon = cv2.imread(str(root / "tests/data/commission_coupon_map.png"))
        self.assertFalse(vision.has_refresh_coupon(free))
        self.assertTrue(vision.has_refresh_coupon(coupon))

    def test_daily_commission_panel_and_counter_states(self):
        root = Path(__file__).resolve().parents[1]
        vision = DailyCommissionVision(root / "assets/resource/image")
        empty = cv2.imread(str(root / "tests/data/commission_panel_empty.png"))
        filled = cv2.imread(str(root / "tests/data/commission_panel_filled.png"))
        map_image = cv2.imread(str(root / "tests/data/commission_map.png"))

        self.assertTrue(vision.has_dispatch_panel(empty))
        self.assertFalse(vision.slots_are_filled(empty))
        self.assertTrue(vision.slots_are_filled(filled))
        self.assertFalse(vision.is_counter_full(map_image))

    def test_daily_commission_uses_builtin_resource_and_updates_preview(self):
        backend, cancel, preview, log = Mock(), threading.Event(), Mock(), Mock()
        backend.capture.return_value = Path("daily-commission.png")
        tasks = [{"id": "daily_commission", "title": "每日委托", "entry": None}]
        execute_queue(
            backend,
            tasks,
            {"resource": "other", "daily_use_refresh_coupon": True},
            cancel,
            log,
            preview,
            Mock(),
        )
        backend.run_daily_commission.assert_called_once_with(cancel, log, True)
        backend.pipeline.assert_not_called()
        preview.assert_called_once_with("daily-commission.png")

    def test_daily_gift_uses_backend_flow_and_updates_preview(self):
        backend, cancel, preview, log = Mock(), threading.Event(), Mock(), Mock()
        backend.capture.return_value = Path("daily-gift.png")
        tasks = [{"id": "daily_gift", "title": "每日赠礼", "entry": None}]

        execute_queue(backend, tasks, {}, cancel, log, preview, Mock())

        backend.run_daily_gift.assert_called_once_with(cancel, log)
        backend.verify_main_menu_with_escape.assert_called_once_with(cancel, log)
        preview.assert_called_once_with("daily-gift.png")

    def test_palace_uses_backend_flow_and_updates_preview(self):
        backend, cancel, preview, log = Mock(), threading.Event(), Mock(), Mock()
        backend.capture.return_value = Path("palace.png")
        tasks = [{"id": "palace", "title": "我的宫殿", "entry": None}]

        execute_queue(backend, tasks, {}, cancel, log, preview, Mock())

        backend.run_palace.assert_called_once_with(cancel, log, 4)
        backend.ensure_main_menu.assert_called_once_with(cancel, log)
        preview.assert_called_once_with("palace.png")

    def test_city_schedule_uses_backend_flow_and_updates_preview(self):
        backend, cancel, preview, log = Mock(), threading.Event(), Mock(), Mock()
        backend.capture.return_value = Path("city.png")
        tasks = [{"id": "city_schedule", "title": "都市日程", "entry": None}]

        execute_queue(
            backend,
            tasks,
            {"city_high_reward_multiplier": 3},
            cancel,
            log,
            preview,
            Mock(),
        )

        backend.run_city_schedule.assert_called_once_with(
            cancel, log, 3, None, None, None, True
        )
        backend.ensure_main_menu.assert_called_once_with(cancel, log)
        preview.assert_called_once_with("city.png")

    def test_stamina_task_uses_inventory_flow_and_updates_preview(self):
        backend, cancel, preview, log = Mock(), threading.Event(), Mock(), Mock()
        backend.capture.return_value = Path("stamina.png")
        tasks = [{"id": "stamina", "title": "材料识别", "entry": None}]

        execute_queue(
            backend,
            tasks,
            {},
            cancel,
            log,
            preview,
            Mock(),
        )

        backend.run_material_inventory.assert_called_once_with(cancel, log)
        backend.ensure_main_menu.assert_called_once_with(cancel, log)
        backend.verify_main_menu_with_escape.assert_called_once_with(cancel, log)
        preview.assert_called_once_with("stamina.png")

    @patch("gui.tasks.stamina.StaminaVision")
    def test_stamina_inventory_confirms_all_categories_without_spending(
        self, vision_type
    ):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        materials, personas, revelations, final = [Mock() for _ in range(4)]
        backend._enter_stamina_catalogue = Mock(return_value=materials)
        backend._wait_for_screen = Mock(side_effect=[personas, revelations])
        backend._click = Mock()
        backend.ensure_main_menu = Mock(return_value=final)
        backend._locate_stamina_card = Mock()
        backend._inspect_stamina_details = Mock(return_value=30)
        vision = vision_type.return_value
        vision.read_stamina.return_value = 268
        vision.selected_category.side_effect = [
            "materials",
            "materials",
            "materials",
            "personas",
        ]
        vision.CATEGORY_POINTS = {
            "materials": (100, 395),
            "personas": (100, 520),
            "revelations": (110, 640),
        }

        result = backend.run_stamina_inventory(
            cancel, log, "materials", "I", "旖旎香调"
        )

        self.assertIs(result, final)
        self.assertEqual(
            [call.args[:2] for call in backend._click.call_args_list],
            [(100, 520), (110, 640)],
        )
        log.assert_any_call("已读取当前体力 268/240，默认分类为养成材料")
        log.assert_any_call(
            "卡片详情与战斗准备界面核验完成；未点击潜行出击，不会消耗体力"
        )

    @patch("gui.tasks.city_schedule.CityScheduleVision")
    def test_city_schedule_stops_only_after_action_reaches_zero(self, vision_type):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        first, confirmation, zero, final = [Mock() for _ in range(4)]
        backend._enter_city_schedule = Mock(side_effect=[first, zero])
        backend._set_city_multiplier = Mock(return_value=first)
        backend._probe_city_available_count = Mock(return_value=(first, 6))
        card = ScheduleCard(0, (710, 250), "crystal")
        backend._select_city_card = Mock(return_value=(card, confirmation))
        backend._wait_city_event = Mock()
        backend._leave_city_schedule = Mock(return_value=final)
        personality = {
            name: 20
            for name in ("knowledge", "courage", "dexterity", "kindness", "charm")
        }
        backend._inspect_city_personality = Mock(return_value=(first, personality))
        backend._claim_city_personality_overflow = Mock(return_value=zero)
        backend._click = Mock()
        vision = vision_type.return_value
        vision.read_cash.side_effect = [1000, 1010]
        vision.read_action_points.side_effect = [1, 0]
        vision.time_period.return_value = "夜晚"
        vision.match_go.return_value = ((1110, 510), 0.99)
        vision.KIND_NAMES = {"crystal": "晶珀日程"}

        result = backend.run_city_schedule(cancel, log, 1)

        self.assertIs(result, final)
        backend._click.assert_called_once_with(1110, 510, cancel)
        backend._wait_city_event.assert_called_once_with(vision, cancel, log)
        backend._leave_city_schedule.assert_called_once_with(cancel, log)
        log.assert_any_call(
            "已确认行动值为 0/20，都市日程任务完成；共执行 1 次，现金变化 +10"
        )

    @patch("gui.tasks.city_schedule.CityScheduleVision")
    def test_city_schedule_does_not_repeat_when_go_spends_no_action(self, vision_type):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        frame = object()
        backend.ensure_main_menu = Mock()
        backend._enter_city_schedule = Mock(return_value=frame)
        backend._inspect_city_personality = Mock(return_value=(frame, {}))
        backend._set_city_multiplier = Mock(return_value=frame)
        backend._probe_city_available_count = Mock(return_value=(frame, 6))
        backend._select_city_card = Mock(
            return_value=(ScheduleCard(0, (710, 250), "work"), frame)
        )
        backend._wait_city_event = Mock()
        backend._wait_for_screen = Mock(return_value=None)
        backend._screen = Mock(return_value=frame)
        backend._click = Mock()
        backend._leave_city_schedule = Mock()
        backend.record_recognition_failure = Mock(return_value="evidence.png")
        vision = vision_type.return_value
        vision.read_cash.return_value = 1000
        vision.read_action_points.return_value = 2
        vision.KIND_NAMES = {"work": "打工日程"}
        vision.match_go.return_value = ((1110, 510), 0.99)

        with self.assertRaisesRegex(CityScheduleNoProgress, "已停止重复执行"):
            run_main_menu_task(
                backend,
                "都市日程",
                lambda: backend.run_city_schedule(
                    cancel, log, 3, personality_values={"charm": 20}
                ),
                cancel,
                log,
            )
        backend._set_city_multiplier.assert_called_once_with(
            vision, frame, 1, cancel, log
        )
        backend._click.assert_called_once_with(1110, 510, cancel)
        backend.ensure_main_menu.assert_called_once_with(cancel, log)
        backend._leave_city_schedule.assert_called_once_with(cancel, log)

    @patch("gui.tasks.city_schedule.CityScheduleVision")
    def test_city_schedule_accepts_action_refill_after_confirmed_night_event(
        self, vision_type
    ):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        frame = object()
        backend._enter_city_schedule = Mock(return_value=frame)
        backend._inspect_city_personality = Mock(return_value=(frame, {}))
        backend._set_city_multiplier = Mock(return_value=frame)
        backend._probe_city_available_count = Mock(return_value=(frame, 6))
        backend._select_city_card = Mock(
            return_value=(ScheduleCard(0, (710, 250), "work"), frame)
        )
        backend._wait_city_event = Mock(return_value=True)
        backend._wait_for_screen = Mock()
        backend._leave_city_schedule = Mock(return_value=frame)
        backend._click = Mock()
        vision = vision_type.return_value
        vision.read_cash.side_effect = [1000, 1001, 1002]
        vision.read_action_points.side_effect = [1, 2, 0]
        vision.time_period.side_effect = ["夜晚", "放学后", "傍晚"]
        vision.match_go.return_value = ((1110, 510), 0.99)
        vision.KIND_NAMES = {"work": "打工日程"}

        self.assertIs(
            backend.run_city_schedule(
                cancel,
                log,
                personality_values={"charm": 20},
                claim_personality_overflow=False,
            ),
            frame,
        )
        self.assertEqual(backend._click.call_count, 2)
        backend._wait_for_screen.assert_not_called()
        log.assert_any_call("已确认夜间日程领取奖励并跨天，行动值补充至 2/20")

    def test_city_personality_values_and_overflow_controls_are_recognized(self):
        root = Path(__file__).resolve().parents[1]
        vision = CityScheduleVision(root / "assets/resource/image")
        personality = cv2.imread(str(root / "tests/data/city_personality_all_20.png"))
        overflow = cv2.imread(str(root / "tests/data/city_personality_overflow.png"))
        fallback = {name: 1 for name in vision.PERSONALITY_NAMES}

        self.assertTrue(vision.is_personality_screen(personality))
        self.assertEqual(
            vision.read_personality_values(personality, fallback),
            {name: 20 for name in vision.PERSONALITY_NAMES},
        )
        self.assertIsNotNone(vision.match_personality_top_alert(personality))
        self.assertTrue(vision.is_personality_overflow(overflow))
        self.assertEqual(vision.read_personality_overflow_progress(overflow), 415)
        self.assertIsNotNone(vision.match_personality_convert(overflow))
        below_threshold = cv2.imread(
            str(root / "tests/data/city_personality_overflow_196.png")
        )
        self.assertTrue(vision.is_personality_overflow(below_threshold))
        self.assertEqual(
            vision.read_personality_overflow_progress(below_threshold), 196
        )
        short_counter = np.zeros_like(overflow)
        short_counter[317:337, 932:1011] = cv2.imread(
            str(root / "tests/data/city_personality_overflow_7_counter.png")
        )
        self.assertEqual(vision.read_personality_overflow_progress(short_counter), 7)
        schedule = np.zeros((720, 1280, 3), dtype=np.uint8)
        height, width = vision.personality_alert.shape[:2]
        schedule[550 : 550 + height, 1040 : 1040 + width] = vision.personality_alert
        self.assertIsNotNone(vision.match_personality_entry_alert(schedule))

    def test_city_personality_overflow_claim_clicks_alert_convert_and_get(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        schedule, personality, overflow, reward, board = [Mock() for _ in range(5)]
        vision = Mock()
        vision.match_personality_entry_alert.return_value = ((1170, 620), 0.9)
        vision.personality_entry_point.return_value = (1165, 630)
        vision.is_personality_screen.side_effect = lambda image: image is personality
        vision.is_personality_overflow.side_effect = lambda image: image is overflow
        vision.match_personality_top_alert.return_value = ((1010, 43), 0.9)
        vision.read_personality_overflow_progress.return_value = 200
        vision.match_personality_convert.return_value = ((1170, 430), 0.9)
        vision.match_reward_get.side_effect = lambda image: (
            ((640, 340), 0.9) if image is reward else None
        )
        vision.is_schedule_screen.side_effect = lambda image: image is board
        backend._wait_for_screen = Mock(
            side_effect=[personality, overflow, reward, personality, None, board]
        )
        backend._screen = Mock(return_value=personality)
        backend._click = Mock()
        backend._key = Mock()

        result = backend._claim_city_personality_overflow(vision, schedule, cancel, log)

        self.assertIs(result, board)
        self.assertEqual(
            [call.args[:2] for call in backend._click.call_args_list],
            [(1165, 630), (1010, 43), (1170, 430), (640, 340)],
        )
        self.assertEqual(
            [call.args for call in backend._key.call_args_list], [(4, cancel)] * 2
        )

    def test_city_personality_overflow_below_200_returns_without_converting(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        schedule, personality, overflow, board = [Mock() for _ in range(4)]
        vision = Mock()
        vision.match_personality_entry_alert.return_value = ((1170, 620), 0.9)
        vision.personality_entry_point.return_value = (1165, 630)
        vision.is_personality_screen.side_effect = lambda image: image is personality
        vision.is_personality_overflow.side_effect = lambda image: image is overflow
        vision.is_schedule_screen.side_effect = lambda image: image is board
        vision.match_personality_top_alert.return_value = ((1010, 43), 0.9)
        vision.read_personality_overflow_progress.return_value = 196
        backend._wait_for_screen = Mock(
            side_effect=[personality, overflow, personality, board]
        )
        backend._click = Mock()
        backend._key = Mock()

        result = backend._claim_city_personality_overflow(vision, schedule, cancel, log)

        self.assertIs(result, board)
        self.assertEqual(
            [call.args[:2] for call in backend._click.call_args_list],
            [(1165, 630), (1010, 43), (600, 650)],
        )
        vision.match_personality_convert.assert_not_called()
        backend._key.assert_called_once_with(4, cancel)

    def test_city_personality_overflow_is_skipped_without_alert(self):
        backend, cancel, log, schedule, vision = (
            Backend(),
            threading.Event(),
            Mock(),
            Mock(),
            Mock(),
        )
        vision.match_personality_entry_alert.return_value = None
        backend._click = Mock()

        result = backend._claim_city_personality_overflow(vision, schedule, cancel, log)

        self.assertIs(result, schedule)
        backend._click.assert_not_called()
        log.assert_called_once_with("人格指数没有黄色感叹号，无超额经验奖励可领取")

    @patch("gui.tasks.city_schedule.time.monotonic", side_effect=[0, 0, 5])
    def test_city_schedule_probes_last_slot_to_detect_five_available(self, _clock):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        board, detail = Mock(), Mock()
        backend._click = Mock()
        backend._screen = Mock(return_value=detail)
        backend._key = Mock()
        backend._wait_seconds = Mock()
        backend._wait_for_screen = Mock(return_value=board)
        vision = Mock()
        vision.CARD_CENTERS = CityScheduleVision.CARD_CENTERS
        vision.match_go.return_value = None
        vision.is_schedule_screen.return_value = False

        result, count = backend._probe_city_available_count(vision, board, cancel, log)

        self.assertIs(result, board)
        self.assertEqual(count, 5)
        backend._click.assert_called_once_with(1140, 465, cancel)
        backend._key.assert_called_once_with(4, cancel)
        log.assert_called_once_with(
            "第 6 个日程详情没有红底白字前往，确认它已完成；当前可执行 5/6"
        )

    @patch("gui.tasks.palace.PalaceVision")
    def test_palace_claims_affinity_and_total_rewards_then_returns_main(
        self, vision_type
    ):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        screens = [Mock() for _ in range(12)]
        (
            main,
            home,
            info,
            residents,
            selected,
            affinity_reward,
            residents_after,
            info_again,
            total_reward,
            info_after,
            home_after,
            confirm,
            final,
        ) = screens + [Mock()]
        backend._screen = Mock(side_effect=[main, selected])
        backend._click = Mock()
        backend._key = Mock()
        backend._wait_seconds = Mock()
        backend._wait_for_screen = Mock(
            side_effect=[
                home,
                info,
                residents,
                affinity_reward,
                residents_after,
                info_again,
                total_reward,
                info_after,
                home_after,
                confirm,
                final,
            ]
        )
        vision = vision_type.return_value
        vision.match_palace_entry.return_value = ((930, 650), 0.99)
        vision.match_information.return_value = ((1100, 650), 0.99)
        vision.match_residence.return_value = ((300, 300), 0.99)
        vision.rows_below_level_ten.side_effect = [
            [(500, 426)],
            [],
        ]
        vision.match_affinity_claim.side_effect = [
            None,
            ((1100, 620), 0.99),
            None,
        ]
        vision.match_reward_get.side_effect = [
            ((640, 340), 0.99),
            ((640, 340), 0.99),
        ]
        vision.match_total_claim.return_value = ((1190, 625), 0.99)
        vision.match_exit_yes.return_value = ((1160, 430), 0.99)

        result = backend.run_palace(cancel, log)

        self.assertIs(result, final)
        self.assertEqual(
            [call.args[:2] for call in backend._click.call_args_list],
            [
                (930, 650),
                (1100, 650),
                (300, 300),
                (500, 426),
                (1100, 620),
                (640, 340),
                (1190, 625),
                (640, 340),
                (1160, 430),
            ],
        )
        self.assertEqual(
            [call.args[0] for call in backend._key.call_args_list], [4, 4, 4]
        )
        backend._wait_seconds.assert_any_call(6, cancel)

    @patch("gui.tasks.palace.PalaceVision")
    def test_palace_zero_affinity_setting_skips_resident_rewards(self, vision_type):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        main, home, info, home_after, confirm, final = [Mock() for _ in range(6)]
        backend._screen = Mock(return_value=main)
        backend._click = Mock()
        backend._key = Mock()
        backend._wait_seconds = Mock()
        backend._wait_for_screen = Mock(
            side_effect=[home, info, home_after, confirm, final]
        )
        vision = vision_type.return_value
        vision.match_palace_entry.return_value = ((930, 650), 0.99)
        vision.match_information.return_value = ((1100, 650), 0.99)
        vision.match_total_claim.return_value = None
        vision.match_exit_yes.return_value = ((1160, 430), 0.99)

        result = backend.run_palace(cancel, log, 0)

        self.assertIs(result, final)
        vision.match_residence.assert_not_called()
        vision.rows_below_level_ten.assert_not_called()
        log.assert_any_call("契合度未满级角色数量设为 0，跳过角色契合度奖励")

    def test_main_menu_task_recovers_and_retries_once(self):
        backend, cancel, log = Mock(), threading.Event(), Mock()
        action = Mock(side_effect=[RuntimeError("bad screen"), "done"])

        result = run_main_menu_task(backend, "每日任务", action, cancel, log)

        self.assertEqual(result, "done")
        self.assertEqual(backend.ensure_main_menu.call_count, 2)
        self.assertEqual(action.call_count, 2)
        log.assert_any_call("已返回主菜单，重新执行每日任务")

    def test_main_menu_recovery_cancels_game_exit_prompt(self):
        root = Path(__file__).resolve().parents[1]
        backend, cancel, log = Backend(), threading.Event(), Mock()
        exit_prompt = cv2.imread(str(root / "tests/data/game_exit_confirm.png"))
        main = cv2.imread(str(root / "tests/data/palace_main.png"))
        backend._screen = Mock(side_effect=[exit_prompt, main, main])
        backend._click = Mock()
        backend._key = Mock()
        backend._wait_seconds = Mock()
        backend._wait_for_screen = Mock(return_value=None)

        result = backend.ensure_main_menu(cancel, log)

        self.assertIs(result, main)
        backend._click.assert_called_once_with(975, 435, cancel)
        backend._key.assert_not_called()
        log.assert_any_call("已识别退出游戏提示并点击取消")

    def test_main_menu_recovery_restarts_emulator_after_repeated_esc(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        screen, recovered = np.zeros((720, 1280, 3), dtype=np.uint8), Mock()
        backend._screen = Mock(return_value=screen)
        backend._game_exit_cancel = Mock(return_value=None)
        backend._is_main_menu_image = Mock(return_value=False)
        backend._key = Mock()
        backend._wait_seconds = Mock()
        backend._wait_for_screen = Mock(return_value=None)
        backend.restart_emulator_after_hang = Mock(return_value=recovered)

        result = backend.ensure_main_menu(cancel, log)

        self.assertIs(result, recovered)
        self.assertEqual(backend._key.call_count, 20)
        backend.restart_emulator_after_hang.assert_called_once_with(cancel, log)
        log.assert_any_call("连续按 20 次 ESC 均未出现红色退出游戏确认，判定模拟器卡死")

    @patch("gui.tasks.daily_gift.DailyGiftVision")
    def test_daily_gift_without_shop_alert_is_already_complete(self, vision_type):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        screen = Mock()
        backend._screen = Mock(return_value=screen)
        backend._observe_dynamic_alert = Mock(return_value=None)
        vision = vision_type.return_value
        vision.is_main_menu.return_value = True
        vision.match_shop_alert.return_value = None

        result = backend.run_daily_gift(cancel, log)

        self.assertIs(result, screen)
        backend.controller.post_click.assert_not_called()
        log.assert_any_call("商店图标没有黄色感叹号，今日赠礼已领取")

    @patch("gui.tasks.daily_gift.DailyGiftVision")
    def test_daily_gift_without_product_alert_returns_main_and_completes(
        self, vision_type
    ):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        main, shop, final = Mock(), Mock(), Mock()
        backend._screen = Mock(return_value=main)
        backend._click = Mock()
        backend._wait_for_screen = Mock(return_value=shop)
        backend._observe_dynamic_alert = Mock(side_effect=[main, None])
        backend._return_shop_to_main = Mock(return_value=final)
        vision = vision_type.return_value
        vision.is_main_menu.return_value = True
        vision.match_shop_alert.return_value = ((330, 25), 0.9)
        vision.match_product_alert.return_value = None

        result = backend.run_daily_gift(cancel, log)

        self.assertIs(result, final)
        backend._click.assert_called_once_with(310, 55, cancel)
        backend._return_shop_to_main.assert_called_once_with(vision, cancel, log)
        log.assert_any_call("商品入口没有黄色感叹号，今日赠礼已领取")

    @patch("gui.tasks.daily_gift.DailyGiftVision")
    def test_daily_gift_clicks_fixed_steps_and_confirms_get(self, vision_type):
        for special in (((603, 113), 0.99), None):
            with self.subTest(special=special):
                self.check_daily_gift_purchase_flow(vision_type.return_value, special)

    def check_daily_gift_purchase_flow(self, vision, special):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        screens = [Mock() for _ in range(8)]
        main, shop, products, gifts, detail, reward, dismissed, final = screens
        backend._screen = Mock(return_value=main)
        backend._click = Mock()
        backend._wait_seconds = Mock()
        backend._wait_for_screen = Mock(
            side_effect=[
                shop,
                products if special else None,
                gifts,
                detail,
                reward,
                dismissed,
            ]
        )
        backend._observe_dynamic_alert = Mock(side_effect=[main, shop])
        backend._return_shop_to_main = Mock(return_value=final)
        backend._verify_daily_gift_completion = Mock(return_value=final)
        vision.is_main_menu.return_value = True
        vision.match_shop_alert.return_value = ((330, 25), 0.9)
        vision.match_product_alert.return_value = ((120, 330), 0.8)
        vision.match_special_tab.return_value = special
        vision.match_gift_item.side_effect = lambda screen: (
            ((350, 286), 0.99) if screen is gifts else None
        )
        vision.match_buy_button.return_value = ((926, 637), 0.99)
        vision.match_reward_get.return_value = ((640, 340), 0.99)

        result = backend.run_daily_gift(cancel, log)

        self.assertIs(result, final)
        expected = [(310, 55), (88, 380)]
        if special:
            expected.append(special[0])
        else:
            log.assert_any_call("未识别到特惠商品，跳过该步骤，继续查找每日赠礼")
        self.assertEqual(
            [call.args[:2] for call in backend._click.call_args_list],
            [*expected, (350, 286), (926, 637), (640, 340)],
        )
        backend._verify_daily_gift_completion.assert_called_once_with(
            vision, final, cancel, log
        )

    def test_settings_roundtrip_and_invalid_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "desktop.json"
            expected = load_settings(path)
            expected["adb"] = r"D:\中文目录\adb.exe"
            expected["custom_tasks"] = ["HomeCheck"]
            expected["daily_use_refresh_coupon"] = True
            expected["palace_affinity_count"] = 3
            expected["city_high_reward_multiplier"] = 3
            save_settings(expected, path)
            self.assertEqual(load_settings(path), expected)
            path.write_text('{"custom_tasks":[123]}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_settings(path)
            path.write_text('{"daily_use_refresh_coupon":"yes"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_settings(path)
            path.write_text('{"palace_affinity_count":5}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_settings(path)
            path.write_text('{"city_high_reward_multiplier":2}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_settings(path)
            path.write_text('{"city_high_reward_multiplier":true}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_settings(path)
            path.write_text('{"stamina_category":"unknown"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_settings(path)
            path.write_text(
                '{"stamina_category":"personas","stamina_persona_tier":"I",'
                '"stamina_card":"橘施香调"}',
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_settings(path)
            path.write_text('{"stamina_persona_tier":"VIII"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_settings(path)

    def test_legacy_stamina_card_setting_is_migrated_to_persona_tier(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "desktop.json"
            path.write_text(
                '{"stamina_category":"personas","stamina_card":"IV阶 · 托特"}',
                encoding="utf-8",
            )

            settings = load_settings(path)

            self.assertEqual(settings["stamina_persona_tier"], "IV")
            self.assertEqual(settings["stamina_card"], "托特")

    @patch("gui.tasks.daily_commission.DailyCommissionVision")
    def test_daily_commission_uses_global_color_priority_without_reentering(
        self, vision_type
    ):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        center, partial, full, corner = object(), object(), object(), object()
        colorful, yellow = Mock(kind="colorful"), Mock(kind="yellow")
        vision = vision_type.return_value
        vision.is_counter_full.side_effect = lambda image: image is full
        vision.has_refresh_coupon.return_value = True
        backend._enter_and_claim_daily_map = Mock(return_value=center)
        backend._prepare_daily_map = Mock(return_value=center)
        entries = [
            CornerCommission("colorful", (600, 350), {"左上": (900, 540)}),
            CornerCommission("yellow", (200, 350), {"左下": (500, 200)}),
        ]
        snapshot = CornerSnapshot(entries, center, {})
        backend._scan_daily_corners = Mock(return_value=snapshot)
        backend._navigate_to_corner_target = Mock(
            side_effect=[(corner, colorful), (corner, yellow)]
        )
        backend._inspect_daily_claim = Mock(side_effect=[(partial, None), (full, None)])
        backend._dispatch_commission = Mock(side_effect=[partial, full])
        backend._refresh_daily_map = Mock()
        backend._recenter_daily_map = Mock()
        backend._verify_daily_completion = Mock(return_value=full)

        backend.run_daily_commission(cancel, log, use_refresh_coupon=False)

        self.assertEqual(
            [call.args[1].kind for call in backend._dispatch_commission.call_args_list],
            ["colorful", "yellow"],
        )
        self.assertEqual(backend._prepare_daily_map.call_count, 1)
        self.assertEqual(backend._scan_daily_corners.call_count, 1)
        backend._recenter_daily_map.assert_not_called()
        backend._refresh_daily_map.assert_not_called()
        backend._verify_daily_completion.assert_called_once_with(vision, cancel, log)

    @patch("gui.tasks.daily_commission.DailyCommissionVision")
    def test_daily_commission_refresh_rebuilds_all_region_counts(self, vision_type):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        center, after = object(), object()
        colorful = Mock(kind="colorful")
        vision = vision_type.return_value
        vision.is_counter_full.side_effect = lambda image: image is after
        vision.has_refresh_coupon.return_value = False
        first = CornerSnapshot(
            [CornerCommission("yellow", (600, 350), {"左上": (600, 350)})], center, {}
        )
        second = CornerSnapshot(
            [CornerCommission("colorful", (600, 350), {"左上": (600, 350)})], center, {}
        )
        backend._enter_and_claim_daily_map = Mock(return_value=center)
        backend._prepare_daily_map = Mock(return_value=center)
        backend._scan_daily_corners = Mock(side_effect=[first, second])
        backend._refresh_daily_map = Mock(return_value=center)
        backend._recenter_daily_map = Mock(return_value=center)
        backend._navigate_to_corner_target = Mock(return_value=(center, colorful))
        backend._inspect_daily_claim = Mock(return_value=(after, None))
        backend._dispatch_commission = Mock(return_value=after)
        backend._verify_daily_completion = Mock(return_value=after)

        backend.run_daily_commission(cancel, log)

        backend._refresh_daily_map.assert_called_once_with(vision, cancel, log)
        self.assertEqual(backend._scan_daily_corners.call_count, 2)
        backend._dispatch_commission.assert_called_once_with(
            vision, colorful, center, cancel, log
        )

    @patch("gui.tasks.daily_commission.DailyCommissionVision")
    def test_daily_claim_rebuilds_four_corner_inventory(self, vision_type):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        center, after, claimed, full = (object() for _ in range(4))
        colorful = Mock(kind="colorful")
        vision = vision_type.return_value
        vision.is_counter_full.side_effect = lambda image: image is full
        first = CornerSnapshot(
            [CornerCommission("colorful", (600, 100), {"左上": (900, 300)})], center, {}
        )
        second = CornerSnapshot([], full, {})
        backend._enter_and_claim_daily_map = Mock(return_value=center)
        backend._prepare_daily_map = Mock(return_value=center)
        backend._scan_daily_corners = Mock(side_effect=[first, second])
        backend._navigate_to_corner_target = Mock(return_value=(center, colorful))
        backend._dispatch_commission = Mock(return_value=after)
        backend._inspect_daily_claim = Mock(return_value=(after, (1160, 520)))
        backend._claim_daily_rewards = Mock(return_value=claimed)
        backend._recenter_daily_map = Mock(return_value=center)
        backend._verify_daily_completion = Mock(return_value=full)

        backend.run_daily_commission(cancel, log)

        backend._claim_daily_rewards.assert_called_once()
        self.assertEqual(backend._scan_daily_corners.call_count, 2)
        self.assertIs(backend._scan_daily_corners.call_args_list[1].args[1], claimed)

    def test_daily_map_preparation_keeps_current_map_open(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        vision, center = Mock(), object()
        vision.is_commission_map.return_value = True
        backend._zoom_out_daily_map = Mock()
        backend._screen = Mock(return_value=center)
        backend._key = Mock()
        self.assertIs(backend._prepare_daily_map(vision, cancel, log), center)
        backend._zoom_out_daily_map.assert_called_once_with(cancel, log)
        backend._key.assert_not_called()

    def test_region_selection_prefers_all_color_then_yellow_then_purple(self):
        backend = Backend()
        colorful = CornerCommission("colorful", (600, 350), {})
        yellow = CornerCommission("yellow", (200, 350), {})
        purple = CornerCommission("purple", (100, 100), {})
        snapshot = CornerSnapshot([yellow, purple, colorful], None, {})
        self.assertIs(backend._select_corner_target(snapshot), colorful)
        snapshot.targets.remove(colorful)
        self.assertIs(backend._select_corner_target(snapshot), yellow)

    @patch("gui.tasks.daily_commission.DailyCommissionVision")
    def test_daily_commission_stops_immediately_when_counter_is_full(self, vision_type):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        screen = Mock()
        vision = vision_type.return_value
        vision.match_claim.return_value = None
        vision.inspect_claim.return_value = ClaimInspection(None, 0.1, 0, True, False)
        vision.is_counter_full.return_value = True
        vision.is_commission_map.return_value = False
        backend._enter_daily_commission = Mock(return_value=screen)
        backend._prepare_daily_map = Mock()
        backend._dispatch_commission = Mock()
        backend._verify_daily_completion = Mock(return_value=screen)
        backend._key = Mock()
        backend._wait_seconds = Mock()

        backend.run_daily_commission(cancel, log)

        backend._prepare_daily_map.assert_not_called()
        backend._dispatch_commission.assert_not_called()
        backend._verify_daily_completion.assert_called_once_with(vision, cancel, log)

    @patch("gui.tasks.daily_commission.DailyCommissionVision")
    def test_daily_claim_requires_get_confirmation_before_counter(self, vision_type):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        map_screen, reward_screen, final_screen = Mock(), Mock(), Mock()
        vision = vision_type.return_value
        vision.match_claim.return_value = ((1160, 520), 0.99)
        vision.inspect_claim.return_value = ClaimInspection(
            (1160, 520), 0.99, 8000, True, False
        )
        vision.match_reward_get.return_value = ((640, 340), 0.99)
        vision.is_counter_full.return_value = True
        vision.is_commission_map.return_value = False
        backend._enter_daily_commission = Mock(return_value=map_screen)
        backend.wait_for_stable_match = Mock(
            return_value=(map_screen, ((1160, 520), 0.99))
        )
        backend._wait_for_screen = Mock(side_effect=[reward_screen, map_screen])
        backend._screen = Mock(return_value=final_screen)
        backend._click = Mock()
        backend._prepare_daily_map = Mock()
        backend._verify_daily_completion = Mock(return_value=final_screen)
        backend._key = Mock()
        backend._wait_seconds = Mock()

        backend.run_daily_commission(cancel, log)

        self.assertEqual(
            [call.args[:2] for call in backend._click.call_args_list], [(1160, 520)]
        )
        backend._key.assert_called_once_with(4, cancel)
        backend._prepare_daily_map.assert_not_called()
        log.assert_any_call("已识别 GET 奖励画面并按 ESC 关闭")

    def test_daily_completion_reenters_and_requires_no_claim_and_five_of_five(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        vision = Mock()
        first_main, verification, final_main = Mock(), Mock(), Mock()
        backend._leave_daily_commission = Mock(side_effect=[first_main, final_main])
        backend._enter_daily_commission = Mock(return_value=verification)
        vision.match_claim.return_value = None
        vision.inspect_claim.return_value = ClaimInspection(None, 0.1, 0, True, False)
        vision.is_counter_full.return_value = True

        result = backend._verify_daily_completion(vision, cancel, log, "圆环识别失败")

        self.assertIs(result, final_main)
        self.assertEqual(backend._leave_daily_commission.call_count, 2)
        backend._enter_daily_commission.assert_called_once_with(vision, cancel, log)
        log.assert_any_call("每日委托复核通过：无一键领取且委托数量为 5/5")

    def test_daily_completion_failure_still_returns_to_main_menu(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        vision = Mock()
        backend._leave_daily_commission = Mock(side_effect=[Mock(), Mock()])
        backend._enter_daily_commission = Mock(return_value=Mock())
        vision.match_claim.return_value = None
        vision.inspect_claim.return_value = ClaimInspection(None, 0.1, 0, True, False)
        vision.is_counter_full.return_value = False
        backend.record_recognition_failure = Mock(return_value=Path("incomplete.png"))

        with self.assertRaisesRegex(RuntimeError, "委托数量不是 5/5"):
            backend._verify_daily_completion(vision, cancel, log)

        self.assertEqual(backend._leave_daily_commission.call_count, 2)

    @patch("gui.tasks.daily_commission.DailyCommissionVision")
    def test_missing_center_rings_returns_to_main_for_verification(self, vision_type):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        backend.controller = Mock(connected=True)
        screen, final = Mock(), Mock()
        vision = vision_type.return_value
        vision.match_claim.return_value = None
        vision.inspect_claim.return_value = ClaimInspection(None, 0.1, 0, True, False)
        vision.is_counter_full.return_value = False
        vision.detect_commissions.return_value = []
        vision.has_refresh_coupon.return_value = True
        backend._enter_daily_commission = Mock(return_value=screen)
        backend._prepare_daily_map = Mock(return_value=screen)
        backend._scan_daily_corners = Mock(return_value=CornerSnapshot([], screen, {}))
        backend._verify_daily_completion = Mock(return_value=final)

        result = backend.run_daily_commission(cancel, log)

        self.assertIs(result, final)
        backend._scan_daily_corners.assert_called_once()
        backend._verify_daily_completion.assert_called_once_with(
            vision, cancel, log, "四角均无可派遣的完整圆环"
        )

    def test_failed_task_prevents_later_tasks_when_stop_is_selected(self):
        backend = Mock()
        backend.capture.side_effect = RuntimeError("disconnected")
        status = Mock()
        tasks = [
            {"id": "capture", "title": "capture"},
            {"id": "diagnostic", "title": "check"},
        ]
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            execute_queue(
                backend,
                tasks,
                {"task_error_action": "stop"},
                threading.Event(),
                Mock(),
                Mock(),
                Mock(),
                status,
            )
        backend.pipeline.assert_not_called()
        self.assertEqual(
            [call.args for call in status.call_args_list],
            [("capture", "running"), ("capture", "failed")],
        )

    def test_failed_task_is_skipped_by_default(self):
        backend, status, log = Mock(), Mock(), Mock()
        backend.capture.side_effect = RuntimeError("disconnected")
        tasks = [
            {"id": "capture", "title": "capture"},
            {"id": "diagnostic", "title": "diagnostic"},
        ]

        execute_queue(
            backend, tasks, {}, threading.Event(), log, Mock(), Mock(), status
        )

        backend.pipeline.assert_called_once()
        self.assertEqual(
            [call.args for call in status.call_args_list],
            [
                ("capture", "running"),
                ("capture", "failed"),
                ("diagnostic", "running"),
                ("diagnostic", "success"),
            ],
        )
        log.assert_any_call("已按设置跳过出错任务 · capture")
        log.assert_any_call("任务出错 · capture · RuntimeError: disconnected")

    def test_daily_commission_error_logs_reason_without_rescanning(self):
        backend, log = Mock(), Mock()
        backend.run_daily_commission.side_effect = RuntimeError("四角位置闭环不一致")
        execute_queue(
            backend,
            [{"id": "daily_commission", "title": "每日委托"}],
            {},
            threading.Event(),
            log,
            Mock(),
            Mock(),
            Mock(),
        )
        backend.run_daily_commission.assert_called_once()
        log.assert_any_call("任务出错 · 每日委托 · RuntimeError: 四角位置闭环不一致")

    def test_main_menu_completion_is_verified_with_exit_prompt(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        recovered, prompt, main = Mock(), Mock(), Mock()
        backend.ensure_main_menu = Mock(return_value=recovered)
        backend._key = Mock()
        backend._wait_for_screen = Mock(side_effect=[prompt, main])
        backend._game_exit_cancel = Mock(return_value=(960, 420, 0.9))
        backend._click = Mock()
        backend._is_main_menu_image = Mock(return_value=True)

        result = backend.verify_main_menu_with_escape(cancel, log)

        self.assertIs(result, main)
        backend._key.assert_called_once_with(4, cancel)
        backend._click.assert_called_once_with(960, 420, cancel)
        log.assert_called_once_with("已通过 ESC 退出游戏确认框验证当前处于主界面")

    def test_successful_task_reports_running_then_success(self):
        backend, status = Mock(), Mock()
        backend.capture.return_value = Path("screen.png")
        task = [{"id": "capture", "title": "capture"}]

        execute_queue(
            backend, task, {}, threading.Event(), Mock(), Mock(), Mock(), status
        )

        self.assertEqual(
            [call.args for call in status.call_args_list],
            [("capture", "running"), ("capture", "success")],
        )

    def test_cancel_between_tasks_prevents_next_task(self):
        backend, cancel = Mock(), threading.Event()
        backend.capture.return_value = Path("screen.png")
        tasks = [
            {"id": "capture", "title": "capture"},
            {"id": "diagnostic", "title": "check"},
        ]
        with self.assertRaises(Cancelled):
            execute_queue(
                backend, tasks, {}, cancel, Mock(), lambda _: cancel.set(), Mock()
            )
        backend.pipeline.assert_not_called()

    def test_cancel_running_native_job_requests_stop_once(self):
        from unittest.mock import PropertyMock

        job, cancel, stop = Mock(), threading.Event(), Mock()
        type(job).done = PropertyMock(side_effect=[False, False, True])
        cancel.set()
        with self.assertRaises(Cancelled):
            Backend.wait(job, cancel, stop)
        stop.assert_called_once()

    def test_unknown_device_does_not_pick_another_instance(self):
        from unittest.mock import patch

        backend = Backend()
        backend.discover = Mock(return_value=[Mock(address="emulator-5554")])
        with patch("gui.runtime.AdbController") as controller:
            with self.assertRaisesRegex(RuntimeError, "未发现目标设备"):
                backend.connect("", "emulator-9999", threading.Event(), Mock())
            controller.assert_not_called()

    def test_wakeup_requires_ocr_model(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            self.assertRaisesRegex(RuntimeError, "OCR 模型未安装"),
        ):
            Backend.require_ocr_model(folder)

    def test_wakeup_queue_runs_domain_workflow_and_updates_preview(self):
        backend, cancel, preview, log = Mock(), threading.Event(), Mock(), Mock()
        backend.capture.return_value = Path("main-screen.png")
        tasks = [{"id": "wakeup", "title": "开始唤醒", "entry": None}]
        execute_queue(
            backend, tasks, {"resource": "other"}, cancel, log, preview, Mock()
        )
        backend.run_wakeup.assert_called_once_with(cancel, log)
        backend.verify_main_menu_with_escape.assert_not_called()
        preview.assert_called_once_with("main-screen.png")

    def test_wakeup_from_android_home_skips_escape_recovery(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        root = Path(__file__).resolve().parents[1]
        home = cv2.imread(str(root / "tests/data/wakeup_android_home.png"))
        main = cv2.imread(str(root / "tests/data/commission_after_claim.png"))
        backend.controller = Mock(connected=True)
        backend._screen = Mock(return_value=home)
        backend._is_main_menu_image = Mock(side_effect=lambda x: x is main)
        backend.require_ocr_model = Mock()
        backend._click = Mock()
        backend._wait_seconds = Mock()
        backend.pipeline = Mock()
        backend._wait_for_screen = Mock(return_value=main)
        backend.verify_main_menu_with_escape = Mock(return_value=main)
        backend.ensure_main_menu = Mock()

        self.assertIs(backend.run_wakeup(cancel, log), main)

        backend.require_ocr_model.assert_called_once_with(root / "assets/resource")
        backend._click.assert_called_once_with(546, 189, cancel)
        backend._wait_seconds.assert_called_once_with(20, cancel)
        backend.pipeline.assert_called_once_with(
            root / "assets/resource", "WakeUp", cancel, log
        )
        backend.ensure_main_menu.assert_not_called()
        backend.verify_main_menu_with_escape.assert_called_once_with(cancel, log)

    def test_failed_wakeup_on_android_home_does_not_send_escape(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        home = cv2.imread(
            str(
                Path(__file__).resolve().parents[1]
                / "tests/data/wakeup_android_home.png"
            )
        )
        backend.run_wakeup = Mock(side_effect=RuntimeError("game icon missing"))
        backend._screen = Mock(return_value=home)
        backend.verify_main_menu_with_escape = Mock()
        backend.ensure_main_menu = Mock()

        with self.assertRaisesRegex(RuntimeError, "无法安全执行后续任务"):
            execute_queue(
                backend,
                [{"id": "wakeup", "title": "开始唤醒", "entry": None}],
                {"task_error_action": "skip"},
                cancel,
                log,
                Mock(),
                Mock(),
            )

        backend.ensure_main_menu.assert_not_called()
        backend.verify_main_menu_with_escape.assert_not_called()

    def test_emulator_home_is_inferred_from_adb(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / "adb.exe").touch()
            (home / "ldconsole.exe").touch()
            self.assertEqual(
                Backend.find_emulator_home(home / "adb.exe"), home.resolve()
            )

    def test_ensure_connection_launches_offline_emulator_then_connects(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        home = Path("C:/LDPlayer/LDPlayer9")
        device = Mock(address="emulator-5554")
        backend.find_emulator_home = Mock(return_value=home)
        backend.discover = Mock(side_effect=[[], [], [device]])
        backend.launch_emulator = Mock()
        backend._wait_seconds = Mock()
        backend.connect = Mock(return_value=device)

        result = backend.ensure_connection("", "emulator-5554", cancel, log)

        self.assertIs(result, device)
        backend.launch_emulator.assert_called_once_with(
            home, "emulator-5554", cancel, log
        )
        backend.connect.assert_called_once_with(
            str(home / "adb.exe"), "emulator-5554", cancel, log
        )

    def test_running_ldplayer_connects_without_known_install_directory(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        device = SimpleNamespace(
            name="LDPlayer 9",
            adb_path=Path("C:/custom/adb.exe"),
            address="emulator-5554",
        )
        backend.find_emulator_home = Mock(return_value=None)
        backend.discover = Mock(return_value=[device])
        backend.connect = Mock(return_value=device)
        backend.launch_emulator = Mock()

        self.assertIs(backend.ensure_connection("", "", cancel, log), device)

        backend.connect.assert_called_once_with(
            str(device.adb_path), "emulator-5554", cancel, log
        )
        backend.launch_emulator.assert_not_called()

    def test_connection_retries_until_discovered_device_can_screenshot(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        home = Path("C:/LD")
        device = SimpleNamespace(address="emulator-5554", adb_path=home / "adb.exe")
        backend.find_emulator_home = Mock(return_value=home)
        backend.discover = Mock(return_value=[device])
        backend.connect = Mock(side_effect=[RuntimeError("截图暂不可用"), device])
        backend._wait_seconds = Mock()

        self.assertIs(
            backend.ensure_connection("", device.address, cancel, log), device
        )

        self.assertEqual(backend.connect.call_count, 2)
        backend._wait_seconds.assert_called_once_with(1, cancel)

    def test_changing_selected_instance_invalidates_cached_controller(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        old = SimpleNamespace(address="emulator-5554")
        new = SimpleNamespace(address="emulator-5556", adb_path=Path("C:/LD/adb.exe"))
        backend.controller = Mock(connected=True)
        backend.device = old
        backend.connection_adb = "C:/LD/adb.exe"
        backend.find_emulator_home = Mock(return_value=Path("C:/LD"))
        backend.discover = Mock(return_value=[old, new])
        backend.connect = Mock(return_value=new)
        backend._screen = Mock()

        self.assertIs(backend.ensure_connection("", "emulator-5556", cancel, log), new)

        backend._screen.assert_not_called()
        backend.connect.assert_called_once_with(
            "C:\\LD\\adb.exe", "emulator-5556", cancel, log
        )

    def test_connection_requires_a_real_1280_by_720_screenshot(self):
        backend, cancel, log = Backend(), threading.Event(), Mock()
        device = SimpleNamespace(
            name="LDPlayer",
            address="emulator-5554",
            adb_path=Path("C:/LD/adb.exe"),
            screencap_methods=Mock(),
            input_methods=Mock(),
            config={},
        )
        backend.discover = Mock(return_value=[device])
        backend.wait = Mock()
        with patch("gui.runtime.AdbController") as controller_type:
            controller = controller_type.return_value
            controller.connected = True
            controller.set_screenshot_target_short_side.return_value = True
            controller.cached_image = np.zeros((720, 1280, 3), dtype=np.uint8)
            self.assertIs(
                backend.connect(str(device.adb_path), device.address, cancel, log),
                device,
            )
            controller.post_screencap.assert_called_once()
            controller.cached_image = np.zeros((480, 800, 3), dtype=np.uint8)
            with self.assertRaisesRegex(RuntimeError, "1280×720"):
                backend.connect(str(device.adb_path), device.address, cancel, log)
        self.assertIsNone(backend.controller)

    def test_launch_emulator_uses_selected_instance_without_fixed_sleep(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / "ldconsole.exe").touch()
            cancel, log = threading.Event(), Mock()
            with (
                patch("gui.runtime.subprocess.Popen") as popen,
                patch.object(Backend, "_wait_seconds") as wait,
            ):
                Backend.launch_emulator(home, "emulator-5558", cancel, log)
            self.assertEqual(popen.call_args.args[0][-2:], ["--index", "2"])
            wait.assert_not_called()

    def test_unmapped_address_never_launches_default_instance(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / "dnplayer.exe").touch()
            with (
                patch("gui.runtime.subprocess.Popen") as popen,
                self.assertRaisesRegex(RuntimeError, "无法从连接地址"),
            ):
                Backend.launch_emulator(
                    home, "127.0.0.1:5555", threading.Event(), Mock()
                )
            popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
