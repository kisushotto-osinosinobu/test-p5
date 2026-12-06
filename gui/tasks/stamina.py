"""StaminaTask domain workflow."""

import json
import re
import time
from datetime import datetime

import cv2

from gui.material_inventory import (
    MATERIAL_CARD_REWARDS,
    MATERIAL_ICON_DIR,
    MATERIAL_NAMES,
    load_material_inventory,
    parse_material_detail,
    save_material_inventory,
    update_material_inventory,
)
from gui.paths import BUILTIN_RESOURCE, ROOT
from gui.screen_state import ScreenState
from gui.stamina import (
    MATERIAL_STAMINA_COST_BY_CARD,
    PERSONA_CARDS_BY_TIER,
    PERSONA_STAMINA_COST_BY_TIER,
    REVELATION_STAMINA_COST,
    STAMINA_CARDS,
    STAMINA_CATEGORY_NAMES,
    StaminaVision,
    material_catalogue_order,
    stamina_title_matches,
)
from gui.stamina_battle import StaminaBattleVision
from gui.stamina_plan import (
    inventory_keep_plan,
    material_balances,
    next_stamina_task,
    stamina_task_cost,
    validate_stamina_task_entries,
)


class StaminaTask:
    def run_stamina_cost_audit(self, cancel, log):
        """Verify every non-recall card's live READY cost without spending stamina."""
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        vision = StaminaVision(BUILTIN_RESOURCE / "image")
        folder = ROOT / "debug" / "stamina_cost_audit"
        folder.mkdir(parents=True, exist_ok=True)
        session = datetime.now().strftime("%Y%m%d_%H%M%S")
        result_path = folder / f"{session}.json"
        rows = []
        stamina = None
        try:
            screen = self._enter_stamina_catalogue(vision, cancel, log)
            stamina = vision.read_stamina(screen)
            if stamina is None:
                raise RuntimeError("未能读取当前体力 x/240")
            log(f"体力消耗核验开始，当前体力 {stamina}/240")
            groups = [("materials", None), ("revelations", None)]
            groups.extend(("personas", tier) for tier in PERSONA_CARDS_BY_TIER)
            for category, tier in groups:
                screen = self._switch_stamina_category(
                    vision, screen, category, cancel, log
                )
                if tier is not None and vision.selected_persona_tier(screen) != tier:
                    self._click(*vision.PERSONA_TIER_POINTS[tier], cancel)
                    screen = self._wait_for_screen(
                        lambda image, selected_tier=tier: (
                            vision.is_stamina_screen(image)
                            and vision.selected_category(image) == "personas"
                            and vision.selected_persona_tier(image) == selected_tier
                        ),
                        6,
                        cancel,
                    )
                    if screen is None:
                        raise RuntimeError(f"未能选择人格面具 {tier} 阶")
                screen = self._rewind_stamina_page(vision, screen, cancel)
                physical_order = (
                    self._material_order(screen, cancel)
                    if category == "materials"
                    else PERSONA_CARDS_BY_TIER[tier]
                    if tier is not None
                    else STAMINA_CARDS["revelations"]
                )
                page_shift = 0
                for physical_index, card in enumerate(physical_order):
                    if card == "往日回溯":
                        continue
                    while physical_index - page_shift >= len(vision.CARD_CENTERS):
                        if not vision.has_page_arrow(screen, "right"):
                            raise RuntimeError(f"翻页前没有右侧红色三角：{card}")
                        before = screen[140:650, 235:1230]
                        self._click(*vision.page_arrow_point("right"), cancel)
                        changed = self._wait_for_screen(
                            lambda image, previous=before: (
                                vision.is_stamina_screen(image)
                                and float(
                                    cv2.absdiff(
                                        previous, image[140:650, 235:1230]
                                    ).mean()
                                )
                                >= 1.5
                            ),
                            3,
                            cancel,
                        )
                        if changed is None:
                            screen = self._screen(cancel)
                            self.record_recognition_failure(
                                "stamina_page_no_change",
                                screen,
                                {
                                    "card": card,
                                    "category": category,
                                    "tier": tier,
                                    "physical_index": physical_index,
                                    "page_shift": page_shift,
                                },
                            )
                            raise RuntimeError(f"右侧红色三角未切换卡片：{card}")
                        screen = changed
                        page_shift += 1
                    slot = physical_index - page_shift
                    self._click(*vision.CARD_CENTERS[slot], cancel)
                    if category != "personas":
                        secondary = self._wait_for_screen(
                            vision.is_secondary_screen, 8, cancel
                        )
                        if secondary is None:
                            raise RuntimeError(f"{card} 未进入等级选择画面")
                        selected = vision.match_selected_level(secondary)
                        self._click(*selected[0], cancel)
                    tertiary = self._wait_for_screen(
                        vision.is_tertiary_screen, 8, cancel
                    )
                    if tertiary is None:
                        raise RuntimeError(f"{card} 未进入三级确认画面")
                    title_results = self.ocr_image(
                        tertiary, (520, 55, 510, 145), cancel
                    )
                    title = "".join(
                        item["text"]
                        for item in sorted(
                            title_results, key=lambda item: item["box"][0]
                        )
                    )
                    title_match = stamina_title_matches(
                        card,
                        title,
                        tuple(name for name in physical_order if name != "往日回溯"),
                    )
                    cost = vision.read_stamina_cost(tertiary)
                    expected = (
                        REVELATION_STAMINA_COST
                        if category == "revelations"
                        else PERSONA_STAMINA_COST_BY_TIER[tier]
                        if tier is not None
                        else None
                    )
                    screenshot = (
                        f"{session}_{category}_{tier or 'all'}_{physical_index:02d}.png"
                    )
                    if not cv2.imwrite(str(folder / screenshot), tertiary):
                        raise RuntimeError(f"无法保存 {card} 的现场截图")
                    cost_template = screenshot.replace(".png", "_cost.png")
                    if not cv2.imwrite(
                        str(folder / cost_template),
                        tertiary[665:699, 1155:1190],
                    ):
                        raise RuntimeError(f"无法保存 {card} 的体力数字样本")
                    row = {
                        "category": category,
                        "tier": tier,
                        "card": card,
                        "physical_index": physical_index,
                        "title_ocr": title,
                        "title_match": title_match,
                        "tertiary_entered": True,
                        "cost": cost,
                        "expected": expected,
                        "screenshot": screenshot,
                        "cost_template": cost_template,
                        "verified": bool(
                            title_match
                            and cost is not None
                            and (expected is None or cost == expected)
                        ),
                    }
                    rows.append(row)
                    result_path.write_text(
                        json.dumps(
                            {"stamina": stamina, "rows": rows},
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                    log(
                        f"体力消耗核验 · {STAMINA_CATEGORY_NAMES[category]} "
                        f"{tier or ''} · {card} · 单次 {cost} · "
                        f"{'通过' if row['verified'] else '需复核'}"
                    )
                    self._key(4, cancel)
                    if category != "personas":
                        secondary = self._wait_for_screen(
                            vision.is_secondary_screen, 6, cancel
                        )
                        if secondary is None:
                            raise RuntimeError(f"{card} 返回等级选择画面失败")
                        self._key(4, cancel)
                    screen = self._wait_for_screen(
                        lambda image, selected_category=category: (
                            vision.is_stamina_screen(image)
                            and vision.selected_category(image) == selected_category
                        ),
                        8,
                        cancel,
                    )
                    if screen is None:
                        raise RuntimeError(f"{card} 返回体力卡片目录失败")
        finally:
            self.ensure_main_menu(cancel, log)
        if not rows or not all(row["verified"] for row in rows):
            raise RuntimeError(f"体力消耗核验有未确认卡片，见 {result_path}")
        log(f"体力消耗核验完成：{len(rows)} 张卡片，记录 {result_path}")
        return result_path

    def run_material_inventory(self, cancel, log):
        """Read owned material balances from every growth-material card."""
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        vision = StaminaVision(BUILTIN_RESOURCE / "image")
        screen = self._enter_stamina_catalogue(vision, cancel, log)
        screen = self._switch_stamina_category(vision, screen, "materials", cancel, log)
        screen = self._rewind_stamina_page(vision, screen, cancel)
        order = self._material_order(screen, cancel)
        first_material_offset = order.index(MATERIAL_CARD_REWARDS[0][0])

        scan_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        icon_folder = MATERIAL_ICON_DIR / scan_id
        icon_folder.mkdir(parents=True, exist_ok=True)
        quantities = {}
        scanned_cards = []
        for index, (card, names) in enumerate(MATERIAL_CARD_REWARDS):
            physical_index = index + first_material_offset
            if physical_index > 4:
                before = screen[140:650, 235:1230]
                self._click(*vision.page_arrow_point("right"), cancel)
                changed = self._wait_for_screen(
                    lambda image, previous=before: (
                        vision.is_stamina_screen(image)
                        and float(
                            cv2.absdiff(previous, image[140:650, 235:1230]).mean()
                        )
                        >= 1.5
                    ),
                    3,
                    cancel,
                )
                if changed is None:
                    screen = self._screen(cancel)
                    self.record_recognition_failure(
                        "material_page",
                        screen,
                        {
                            "card": card,
                            "index": index,
                            "physical_index": physical_index,
                        },
                    )
                    raise RuntimeError(f"材料目录未能翻到 {card}")
                screen = changed
            slot = min(physical_index, 4)
            self._click(*vision.CARD_CENTERS[slot], cancel)
            secondary = self._wait_for_screen(vision.is_secondary_screen, 8, cancel)
            if secondary is None:
                image = self._screen(cancel)
                self.record_recognition_failure(
                    "material_secondary", image, {"card": card}
                )
                raise RuntimeError(f"{card} 未进入等级选择画面")
            selected = vision.match_selected_level(secondary)
            self._click(*selected[0], cancel)
            tertiary = self._wait_for_screen(vision.is_tertiary_screen, 8, cancel)
            if tertiary is None:
                image = self._screen(cancel)
                self.record_recognition_failure(
                    "material_tertiary", image, {"card": card}
                )
                raise RuntimeError(f"{card} 未进入奖励画面")
            title_score = vision.material_title_score(tertiary, index)
            if title_score < 0.95:
                self.record_recognition_failure(
                    "material_card_title",
                    tertiary,
                    {"card": card, "score": title_score},
                )
                raise RuntimeError(f"卡片标题不匹配：{card} ({title_score:.3f})")
            icons = vision.reward_icons(tertiary)
            if [part[0] for part in icons] != list(range(len(names) + 1)):
                self.record_recognition_failure(
                    "material_reward_icons",
                    tertiary,
                    {"card": card, "indices": [part[0] for part in icons]},
                )
                raise RuntimeError(f"{card} 主要奖励图标数量不符")
            # Icon zero is character EXP.  The separate mask icon at the
            # bottom of this screen is outside the reward strip and ignored.
            for reward_index, expected_name in enumerate(names, 1):
                center = icons[reward_index][1]
                self._click(*center, cancel)
                detail = self._wait_for_screen(vision.is_reward_detail, 5, cancel)
                if detail is None:
                    image = self._screen(cancel)
                    self.record_recognition_failure(
                        "material_reward_popup",
                        image,
                        {"card": card, "name": expected_name},
                    )
                    raise RuntimeError(f"未能打开 {expected_name} 的奖励详情")
                results = self.ocr_image(detail, (425, 140, 430, 150), cancel)
                try:
                    count, name_box = parse_material_detail(results, expected_name)
                except ValueError:
                    self.record_recognition_failure(
                        "material_ocr",
                        detail,
                        {"card": card, "name": expected_name, "ocr": results},
                    )
                    raise
                if expected_name in quantities and quantities[expected_name] != count:
                    self.record_recognition_failure(
                        "material_duplicate",
                        detail,
                        {
                            "card": card,
                            "name": expected_name,
                            "previous": quantities[expected_name],
                            "current": count,
                        },
                    )
                    raise RuntimeError(f"重复材料 {expected_name} 持有数量不一致")
                if expected_name not in quantities:
                    quantities[expected_name] = count
                    icon_index = MATERIAL_NAMES.index(expected_name)
                    top = max(0, name_box[1] - 7)
                    icon = detail[top : top + 58, 455:582]
                    if icon.shape[:2] != (58, 127) or not cv2.imwrite(
                        str(icon_folder / f"{icon_index:02d}.png"), icon
                    ):
                        raise RuntimeError(f"保存 {expected_name} 图标失败")
                log(f"材料识别 · {card} · {expected_name}：{count}")
                self._key(4, cancel)
                tertiary = self._wait_for_screen(vision.is_tertiary_screen, 5, cancel)
                if tertiary is None:
                    raise RuntimeError(f"关闭 {expected_name} 详情后未返回奖励画面")
            scanned_cards.append(card)
            self._key(4, cancel)
            self._wait_seconds(0.5, cancel)
            self._key(4, cancel)
            screen = self._wait_for_screen(
                lambda image: (
                    vision.is_stamina_screen(image)
                    and vision.selected_category(image) == "materials"
                ),
                8,
                cancel,
            )
            if screen is None:
                raise RuntimeError(f"扫描 {card} 后未返回养成材料目录")

        self.ensure_main_menu(cancel, log)
        data = save_material_inventory(
            quantities, scanned_cards, icon_prefix=f"{scan_id}/"
        )
        log(f"材料识别完成：{len(scanned_cards)} 张卡片、{len(data['items'])} 种物品")
        return data

    def _enter_stamina_catalogue(self, vision, cancel, log):
        screen = self._screen(cancel)
        entry = vision.match_metaverse_entry(screen)
        if entry is None:
            raise RuntimeError("体力消耗开始前未识别到主菜单异世界入口")
        self._click(*entry[0], cancel)
        log("已识别并点击异世界，等待 4 秒进入异世界导航")
        self._wait_seconds(4, cancel)
        navigation = self._wait_for_screen(
            lambda image: vision.match_realm_entry(image) is not None, 8, cancel
        )
        if navigation is None:
            raise RuntimeError("等待 4 秒后未识别到异世界导航中的厄抑之境")
        realm = vision.match_realm_entry(navigation)
        self._click(*realm[0], cancel)
        log("已识别并点击厄抑之境")
        catalogue = self._wait_for_screen(
            lambda image: (
                vision.is_stamina_screen(image)
                and vision.selected_category(image) is not None
            ),
            12,
            cancel,
        )
        if catalogue is None:
            raise RuntimeError("点击厄抑之境后未识别到体力消耗界面")
        return catalogue

    def _switch_stamina_category(self, vision, screen, category, cancel, log):
        if vision.selected_category(screen) == category:
            return screen
        self._click(*vision.CATEGORY_POINTS[category], cancel)
        changed = self._wait_for_screen(
            lambda image: (
                vision.is_stamina_screen(image)
                and vision.selected_category(image) == category
            ),
            6,
            cancel,
        )
        if changed is None:
            raise RuntimeError(
                f"未能切换并识别体力分类：{STAMINA_CATEGORY_NAMES[category]}"
            )
        return changed

    def _rewind_stamina_page(self, vision, screen, cancel):
        """Move the remembered catalogue carousel to its leftmost position."""
        for _ in range(20):
            before = screen[140:650, 235:1230]
            self._click(*vision.page_arrow_point("left"), cancel)
            self._wait_seconds(0.7, cancel)
            screen = self._screen(cancel)
            if not vision.is_stamina_screen(screen):
                raise RuntimeError("向左翻页后离开了体力卡片目录")
            if float(cv2.absdiff(before, screen[140:650, 235:1230]).mean()) < 1.5:
                return screen
        self.record_recognition_failure("stamina_first_page", screen, {})
        raise RuntimeError("体力卡片目录未能定位到首页")

    def _material_order(self, screen, cancel):
        results = self.ocr_image(screen, (230, 105, 240, 120), cancel)
        first_title = "".join(
            item["text"] for item in sorted(results, key=lambda item: item["box"][0])
        )
        try:
            return material_catalogue_order(first_title)
        except ValueError:
            self.record_recognition_failure(
                "material_first_card", screen, {"ocr": results}
            )
            raise

    def _locate_stamina_card(
        self, vision, screen, category, tier, target_card, cancel, log
    ):
        screen = self._switch_stamina_category(vision, screen, category, cancel, log)
        cards = STAMINA_CARDS[category]
        if category == "personas":
            cards = PERSONA_CARDS_BY_TIER[tier]
            if vision.selected_persona_tier(screen) != tier:
                self._click(*vision.PERSONA_TIER_POINTS[tier], cancel)
                screen = self._wait_for_screen(
                    lambda image: (
                        vision.is_stamina_screen(image)
                        and vision.selected_category(image) == "personas"
                        and vision.selected_persona_tier(image) == tier
                    ),
                    6,
                    cancel,
                )
                if screen is None:
                    raise RuntimeError(f"未能进入人格面具 {tier} 阶页面")
            log(f"已识别并进入人格面具 {tier} 阶")

        screen = self._rewind_stamina_page(vision, screen, cancel)
        if category == "materials":
            cards = self._material_order(screen, cancel)

        index = cards.index(target_card)
        page_offset = max(0, index - len(vision.CARD_CENTERS) + 1)
        for step in range(page_offset):
            if not vision.has_page_arrow(screen, "right"):
                raise RuntimeError(
                    f"未识别到目标卡片 {target_card}，且没有可用的右侧红色三角"
                )
            self._click(*vision.page_arrow_point("right"), cancel)
            log(f"当前页面未显示目标卡片，已点击右侧红色三角 {step + 1}/{page_offset}")
            self._wait_seconds(0.7, cancel)
            screen = self._screen(cancel)
            if not vision.is_stamina_screen(screen):
                raise RuntimeError("点击红色三角后离开了体力卡片目录")
        slot = index - page_offset
        center = vision.CARD_CENTERS[slot]
        log(
            f"已确认目标卡片目录位置：{STAMINA_CATEGORY_NAMES[category]} / "
            f"{target_card}，第 {index + 1} 项，当前页面第 {slot + 1} 位"
        )
        self._click(*center, cancel)
        return screen

    def _inspect_stamina_details(
        self, vision, category, tier, target_card, cancel, log
    ):
        if category == "personas":
            tertiary = self._wait_for_screen(vision.is_tertiary_screen, 8, cancel)
            if tertiary is None:
                raise RuntimeError("点击人格面具后未直接进入三级确认画面")
            log("人格面具没有二级确认画面，已直接进入三级确认画面")
        else:
            secondary = self._wait_for_screen(vision.is_secondary_screen, 8, cancel)
            if secondary is None:
                raise RuntimeError("点击卡片后未识别到最高等级二级确认画面")
            selected = vision.match_selected_level(secondary)
            self._click(*selected[0], cancel)
            log("已识别默认红色最高等级区域并点击，进入三级确认画面")
            tertiary = self._wait_for_screen(vision.is_tertiary_screen, 8, cancel)
            if tertiary is None:
                raise RuntimeError("点击最高等级区域后未进入三级确认画面")

        if vision.quick_clear_enabled(tertiary):
            self._click(*vision.quick_clear_point(), cancel)
            disabled = self._wait_for_screen(
                lambda image: (
                    vision.is_tertiary_screen(image)
                    and not vision.quick_clear_enabled(image)
                ),
                5,
                cancel,
            )
            if disabled is None:
                raise RuntimeError("点击快速通关后红色勾选仍未关闭")
            tertiary = disabled
            log("已识别快速通关红色勾选，并按默认设置将其关闭")
        else:
            log("快速通关当前未勾选，无需切换")

        cost = vision.read_stamina_cost(tertiary)
        if cost is None:
            raise RuntimeError("未能读取 READY 下方的单次体力消耗")
        rewards = vision.reward_icons(tertiary)
        if not rewards:
            raise RuntimeError("三级确认画面未识别到主要奖励图标")
        log(
            "已识别主要奖励图标："
            + "、".join(
                f"第 {index + 1} 个[{fingerprint}]" for index, _, fingerprint in rewards
            )
        )

        checked = 0
        for index, center, fingerprint in rewards:
            self._click(*center, cancel)
            detail = self._wait_for_screen(vision.is_reward_detail, 4, cancel)
            if detail is None:
                raise RuntimeError(f"点击第 {index + 1} 个奖励图标后未出现详情")
            checked += 1
            log(f"已点击并确认第 {index + 1} 个奖励图标详情 [{fingerprint}]")
            self._key(4, cancel)
            tertiary = self._wait_for_screen(vision.is_tertiary_screen, 5, cancel)
            if tertiary is None:
                raise RuntimeError("关闭奖励详情后未返回三级确认画面")

        persona_text = f"{tier}阶 / " if category == "personas" else ""
        log(
            f"详情核验完成：{STAMINA_CATEGORY_NAMES[category]} / "
            f"{persona_text}{target_card}，单次体力消耗 {cost}，"
            f"主要奖励图标 {checked} 个"
        )
        ready = vision.match_ready(tertiary)
        if ready is None:
            raise RuntimeError("三级确认画面未能在固定位置识别 READY")
        self._click(*ready[0], cancel)
        preparation = self._wait_for_screen(
            lambda image: self.screen_state(image) == ScreenState.BATTLE_PREPARATION,
            8,
            cancel,
        )
        if preparation is None:
            raise RuntimeError("点击 READY 后未识别到潜行出击战斗准备界面")
        self._wait_seconds(0.4, cancel)
        if self.screen_state(self._screen(cancel)) != ScreenState.BATTLE_PREPARATION:
            raise RuntimeError("战斗准备界面未稳定，停止后续点击")
        log("点击 READY 后已通过固定位置的潜行出击图标确认战斗准备界面")
        self._key(4, cancel)
        tertiary = self._wait_for_screen(
            lambda image: self.screen_state(image) == ScreenState.STAMINA_TERTIARY,
            6,
            cancel,
        )
        if tertiary is None:
            raise RuntimeError("从战斗准备界面按 ESC 后未返回三级确认画面")
        log("已按 ESC 从战斗准备界面返回三级确认画面；未点击潜行出击")
        self._key(4, cancel)
        log("已按 ESC 从三级确认画面回退一级")
        return cost

    def run_stamina_inventory(
        self,
        cancel,
        log,
        target_category="materials",
        persona_tier="I",
        target_card=None,
    ):
        """Locate one configured card and inspect details without starting it."""
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        if target_category not in STAMINA_CARDS:
            raise ValueError("未知体力消耗分类")
        if persona_tier not in PERSONA_CARDS_BY_TIER:
            raise ValueError("人格面具阶级必须为 I 到 VII")
        allowed_cards = (
            PERSONA_CARDS_BY_TIER[persona_tier]
            if target_category == "personas"
            else STAMINA_CARDS[target_category]
        )
        target_card = target_card or allowed_cards[0]
        if target_card not in allowed_cards:
            raise ValueError("目标卡片不属于所选体力消耗分类")

        vision = StaminaVision(BUILTIN_RESOURCE / "image")
        screen = self._enter_stamina_catalogue(vision, cancel, log)
        stamina = vision.read_stamina(screen)
        if stamina is None:
            raise RuntimeError("未能读取右上角当前体力值 x/240")
        current = vision.selected_category(screen)
        if current is None:
            raise RuntimeError("未能根据左侧蓝色区域识别当前体力分类")
        log(
            f"已读取当前体力 {stamina}/240，默认分类为{STAMINA_CATEGORY_NAMES[current]}"
        )

        for category in vision.CATEGORY_POINTS:
            screen = self._switch_stamina_category(
                vision, screen, category, cancel, log
            )
            log(
                f"已确认分类 {STAMINA_CATEGORY_NAMES[category]}："
                f"{len(STAMINA_CARDS[category])} 张卡片"
            )

        self._locate_stamina_card(
            vision, screen, target_category, persona_tier, target_card, cancel, log
        )
        self._inspect_stamina_details(
            vision, target_category, persona_tier, target_card, cancel, log
        )
        log("卡片详情与战斗准备界面核验完成；未点击潜行出击，不会消耗体力")
        final = self.ensure_main_menu(cancel, log)
        log("体力消耗详情核验已返回游戏主菜单")
        return final

    def _enter_stamina_battle_page(self, vision, category, tier, card, cancel, log):
        if category != "personas":
            secondary = self._wait_for_screen(vision.is_secondary_screen, 8, cancel)
            if secondary is None:
                raise RuntimeError(f"{card} 未进入等级选择页")
            selected = vision.match_selected_level(secondary)
            if selected is None:
                raise RuntimeError(f"{card} 未识别到红色最高等级")
            self._click(*selected[0], cancel)
        tertiary = self._wait_for_screen(vision.is_tertiary_screen, 8, cancel)
        if tertiary is None:
            raise RuntimeError(f"{card} 未进入三级确认页")
        title_results = self.ocr_image(tertiary, (520, 55, 510, 145), cancel)
        title = "".join(
            item["text"]
            for item in sorted(title_results, key=lambda item: item["box"][0])
        )
        candidates = (
            PERSONA_CARDS_BY_TIER[tier]
            if category == "personas"
            else tuple(name for name in STAMINA_CARDS[category] if name != "往日回溯")
        )
        if not stamina_title_matches(card, title, candidates):
            self.record_recognition_failure(
                "stamina_battle_title",
                tertiary,
                {"expected": card, "ocr": title_results},
            )
            raise RuntimeError(f"三级确认页标题与目标卡片不符：{card}")
        cost = vision.read_stamina_cost(tertiary)
        expected = stamina_task_cost({"category": category, "tier": tier, "card": card})
        if cost != expected:
            self.record_recognition_failure(
                "stamina_battle_cost",
                tertiary,
                {"card": card, "observed": cost, "expected": expected},
            )
            raise RuntimeError(f"{card} 单次体力消耗不匹配：{cost}")
        quick_state = vision.quick_clear_state(tertiary)
        log(f"三级确认 · {card} · 单次体力 {cost} · 快速通关状态 {quick_state}")
        if quick_state == 2:
            self._click(*vision.quick_clear_point(), cancel)
            tertiary = self._wait_for_screen(
                lambda frame: (
                    vision.is_tertiary_screen(frame)
                    and vision.quick_clear_state(frame) == 1
                ),
                5,
                cancel,
            )
            if tertiary is None:
                raise RuntimeError("未能关闭快速通关红色勾选")
            log("已关闭快速通关并复核为未勾选")
        return tertiary, cost

    def _enter_material_battle_page(self, vision, card, cancel, log):
        return self._enter_stamina_battle_page(
            vision, "materials", None, card, cancel, log
        )

    def _select_stamina_team(self, battle, team_name, cancel, log):
        preparation = self._screen(cancel)
        if self.screen_state(preparation) != ScreenState.BATTLE_PREPARATION:
            raise RuntimeError("选择队伍前未确认战斗准备界面")
        self._click(*battle.PRESET_ENTRY, cancel)
        panel = self._wait_for_screen(battle.is_preset, 6, cancel)
        if panel is None:
            raise RuntimeError("点击预设后未出现队伍列表")
        selected_name = None
        for page in range(12):
            if not team_name:
                selected_name, slot = "首个预设", 0
            else:
                slot = None
                for index, roi in enumerate(battle.PRESET_NAME_ROIS):
                    results = self.ocr_image(panel, roi, cancel)
                    if any(
                        item["score"] >= 0.75
                        and "".join(item["text"].split()).casefold()
                        == "".join(team_name.split()).casefold()
                        for item in results
                    ):
                        selected_name, slot = team_name, index
                        break
            if slot is not None:
                self._click(*battle.PRESET_ROW_POINTS[slot], cancel)
                self._wait_seconds(0.3, cancel)
                if not battle.is_preset(self._screen(cancel)):
                    raise RuntimeError("点击预设队伍后列表意外关闭")
                self._click(*battle.PRESET_BUTTON, cancel)
                preparation = self._wait_for_screen(
                    lambda frame: (
                        self.screen_state(frame) == ScreenState.BATTLE_PREPARATION
                    ),
                    6,
                    cancel,
                )
                if preparation is None:
                    raise RuntimeError("点击选择后未返回战斗准备界面")
                title = self.ocr_image(preparation, (1050, 12, 200, 70), cancel)
                if team_name and not any(
                    team_name.casefold() in item["text"].casefold()
                    for item in title
                    if item["score"] >= 0.75
                ):
                    raise RuntimeError(f"预设队伍名称未切换为 {team_name}")
                party = []
                for roi in (
                    (280, 557, 210, 75),
                    (510, 545, 225, 75),
                    (755, 528, 215, 75),
                    (980, 515, 240, 75),
                ):
                    results = self.ocr_image(preparation, roi, cancel)
                    names = [
                        item["text"]
                        for item in results
                        if item["score"] >= 0.75
                        and len(item["text"]) >= 2
                        and not item["text"].lower().startswith("lv")
                    ]
                    if len(names) != 1:
                        self.record_recognition_failure(
                            "stamina_battle_party",
                            preparation,
                            {"team": selected_name, "roi": roi, "ocr": results},
                        )
                        raise RuntimeError("未能确认四名出战角色")
                    party.append(names[0])
                log(f"已选择队伍 {selected_name}；四名出战角色：{'、'.join(party)}")
                return preparation
            before = panel[120:610, 720:1250]
            self._swipe(1050, 550, 1050, 230, 500, cancel)
            self._wait_seconds(0.7, cancel)
            panel = self._screen(cancel)
            if not battle.is_preset(panel):
                raise RuntimeError("滚动预设列表后离开队伍界面")
            if float(cv2.absdiff(before, panel[120:610, 720:1250]).mean()) < 1.2:
                break
            log(f"未找到预设队伍 {team_name}，继续检查第 {page + 2} 页")
        raise RuntimeError(f"未找到指定预设队伍：{team_name}")

    def _battle_auto_rotating(self, battle, cancel):
        previous = self._screen(cancel)
        for _ in range(6):
            self._wait_seconds(0.55, cancel)
            current = self._screen(cancel)
            if not battle.is_battle(current):
                return True  # a battle transition is already progressing
            if battle.auto_icon_changed(previous, current):
                return True
            previous = current
        return False

    def _ensure_battle_speed_and_auto(self, battle, cancel, log):
        for _ in range(3):
            image = self._screen(cancel)
            if not battle.is_battle(image):
                return
            multiplier = battle.speed_multiplier(image)
            if multiplier == 3:
                log("已识别战斗倍速 x3")
                break
            if multiplier not in (1, 2):
                self.record_recognition_failure(
                    "stamina_battle_speed",
                    image,
                    {"scores": battle.battle_icon_scores(image)},
                )
                raise RuntimeError("未能确认战斗倍速 x1/x2/x3")
            self._click(*battle.SPEED_POINT, cancel)
            self._wait_seconds(0.5, cancel)
            log(f"已识别倍速 x{multiplier}，点击切换下一档")
        else:
            raise RuntimeError("战斗倍速未能切换至 x3")
        if not self._battle_auto_rotating(battle, cancel):
            self._click(*battle.AUTO_POINT, cancel)
            log("自动战斗图标静止，已点击开启")
            if not self._battle_auto_rotating(battle, cancel):
                raise RuntimeError("点击后自动战斗图标仍未转动")
        else:
            log("自动战斗图标正在转动，保持自动战斗")

    def _wait_for_battle_claim(self, battle, cancel, log):
        deadline = time.monotonic() + 480
        last_auto_check = 0.0
        saw_battle = False
        while time.monotonic() < deadline:
            frame = self._screen(cancel)
            if battle.is_claim(frame):
                if not saw_battle:
                    log("战斗结束较快，首次稳定画面已是领奖次数页")
                return frame
            if battle.is_battle(frame):
                saw_battle = True
                if time.monotonic() - last_auto_check >= 25:
                    scores = battle.battle_icon_scores(frame)
                    log(
                        "战斗画面四图标："
                        + "、".join(
                            f"{name} {score:.2f}" for name, score in scores.items()
                        )
                    )
                    self._ensure_battle_speed_and_auto(battle, cancel, log)
                    last_auto_check = time.monotonic()
            self._wait_seconds(1.5, cancel)
        image = self._screen(cancel)
        self.record_recognition_failure("stamina_battle_timeout", image, {})
        raise RuntimeError("自动战斗 8 分钟内未进入领奖次数界面")

    def _claim_battle_rewards(self, vision, battle, claim, cost, max_runs, cancel, log):
        stamina = vision.read_stamina(claim)
        if stamina is None:
            raise RuntimeError("领奖次数页未能读取当前体力")
        if stamina < cost:
            log(f"领奖前体力 {stamina} 小于单次消耗 {cost}，不领取奖励")
            return None
        runs = min(5, max_runs, stamina // cost)
        for target in range(1, runs + 1):
            results = self.ocr_image(claim, (850, 515, 105, 80), cancel)
            observed = battle.claim_count(results)
            if observed != target:
                self.record_recognition_failure(
                    "stamina_claim_count",
                    claim,
                    {"expected": target, "ocr": results},
                )
                raise RuntimeError(f"领取次数未能确认：预期 {target}，实际 {observed}")
            if target < runs:
                self._click(*battle.CLAIM_PLUS, cancel)
                claim = self._wait_for_screen(battle.is_claim, 4, cancel)
                if claim is None:
                    raise RuntimeError("点击增加领奖次数后离开确认页")
        cost_results = self.ocr_image(claim, (1110, 630, 140, 62), cancel)
        numbers = [
            int(match.group(1))
            for item in cost_results
            if item["score"] >= 0.75
            and (match := re.search(r"(\d+)\s*$", item["text"]))
        ]
        if runs * cost not in numbers:
            self.record_recognition_failure(
                "stamina_claim_cost",
                claim,
                {"expected": runs * cost, "ocr": cost_results},
            )
            raise RuntimeError("领奖页面体力消耗与计划次数不一致")
        log(f"领奖次数 {runs}；当前体力 {stamina}/240；确认消耗 {runs * cost}")
        self._click(*battle.CLAIM_CONFIRM, cancel)
        deadline = time.monotonic() + 35
        skipped_animation = False
        while time.monotonic() < deadline:
            frame = self._screen(cancel)
            if battle.is_reward(frame):
                return frame, runs, stamina
            if not skipped_animation and battle.has_claim_skip(frame):
                self._click(*battle.CLAIM_SKIP, cancel)
                log("已识别并点击领奖动画跳过")
                skipped_animation = True
                self._wait_seconds(0.5, cancel)
                continue
            if battle.is_claim(frame):
                text = self.ocr_image(frame, (350, 180, 600, 350), cancel)
                if any(
                    "体力不足" in item["text"] and item["score"] >= 0.7 for item in text
                ):
                    log("系统提示体力不足，本次不领取奖励")
                    return None
            self._wait_seconds(0.8, cancel)
        image = self._screen(cancel)
        self.record_recognition_failure("stamina_reward_timeout", image, {})
        raise RuntimeError("点击领奖确认后未进入奖励结果页")

    def _record_battle_rewards(
        self, battle, reward, card, cancel, log, category="materials"
    ):
        results = self.ocr_image(reward, (224, 278, 340, 250), cancel)
        expected = (
            tuple(dict.fromkeys((*dict(MATERIAL_CARD_REWARDS)[card], "魂石")))
            if category == "materials"
            else tuple(
                item["text"].replace(" ", "")
                for item in results
                if item["score"] >= 0.75
                and 220 <= item["box"][0] <= 390
                and 280 <= item["box"][1] <= 525
                and not re.fullmatch(r"[xX×]\d+", item["text"])
            )
        )
        try:
            rows = battle.reward_rows(results, expected)
        except ValueError:
            self.record_recognition_failure(
                "stamina_reward_list",
                reward,
                {"card": card, "expected": expected, "ocr": results},
            )
            raise
        owned = {}
        drops = {}
        for name in rows:
            drop, point = rows[name]
            self._click(*point, cancel)
            popup = self._wait_for_screen(battle.is_reward_popup, 5, cancel)
            if popup is None:
                image = self._screen(cancel)
                self.record_recognition_failure(
                    "stamina_reward_popup",
                    image,
                    {"card": card, "item": name, "point": point},
                )
                raise RuntimeError(f"点击 {name} 奖励图标后未出现详情")
            detail = self.ocr_image(popup, (425, 210, 430, 105), cancel)
            try:
                quantity = (
                    parse_material_detail(detail, name)[0]
                    if category == "materials"
                    else battle.reward_popup_owned(detail, name)
                )
            except ValueError:
                self.record_recognition_failure(
                    "stamina_reward_owned",
                    popup,
                    {"card": card, "item": name, "ocr": detail},
                )
                raise
            owned[name], drops[name] = quantity, drop
            owned_text = f"，当前拥有 {quantity}" if quantity is not None else ""
            log(f"战斗奖励 · {name} ×{drop}{owned_text}")
            self._key(4, cancel)
            reward = self._wait_for_screen(battle.is_reward, 5, cancel)
            if reward is None:
                raise RuntimeError(f"关闭 {name} 奖励详情后未返回结果页")
        if category == "materials":
            if load_material_inventory() is None:
                log(
                    f"已核实 {card} 的材料持有数量；缺少材料识别记录，数量保存在战斗报告"
                )
            else:
                update_material_inventory(owned, card, drops)
                log(f"已核实并更新 {card} 的 {len(owned)} 种材料库存")
        else:
            log(f"已核实 {card} 的 {len(owned)} 种奖励持有数量，记录于战斗报告")
        return reward, owned, drops

    def _exit_reward_to_catalogue(
        self, vision, battle, reward, cancel, category="materials"
    ):
        if not battle.is_reward(reward):
            raise RuntimeError("离开奖励页前未重新确认奖励界面")
        self._click(*battle.REWARD_EXIT, cancel)
        tertiary = self._wait_for_screen(vision.is_tertiary_screen, 12, cancel)
        if tertiary is None:
            raise RuntimeError("点击退出后未返回关卡确认页")
        self._key(4, cancel)
        if category != "personas":
            secondary = self._wait_for_screen(vision.is_secondary_screen, 6, cancel)
            if secondary is None:
                raise RuntimeError("从关卡确认页未返回等级选择页")
            self._key(4, cancel)
        catalogue = self._wait_for_screen(
            lambda frame: (
                vision.is_stamina_screen(frame)
                and vision.selected_category(frame) == category
            ),
            8,
            cancel,
        )
        if catalogue is None:
            raise RuntimeError(
                f"领奖后未返回{STAMINA_CATEGORY_NAMES[category]}卡片目录"
            )
        return catalogue

    def run_stamina_spend(
        self,
        cancel,
        log,
        settings,
        *,
        max_battles=100,
        force_card=None,
    ):
        """Run inventory goals or ordered card tasks with verified claim batches."""
        if not self.controller or not self.controller.connected:
            raise RuntimeError("请先连接模拟器")
        if force_card is not None and force_card not in dict(MATERIAL_CARD_REWARDS):
            raise ValueError("测试卡片不属于养成材料")
        mode = settings.get("stamina_plan_mode", "inventory_keep")
        if mode not in ("inventory_keep", "task_list"):
            raise ValueError(f"未知体力消耗模式：{mode}")
        task_entries = (
            settings.get("stamina_task_entries", []) if mode == "task_list" else []
        )
        if mode == "task_list":
            validate_stamina_task_entries(task_entries)
            if not task_entries and force_card is None:
                raise ValueError("任务模式没有卡片，请先新增任务卡片")
            log(
                f"任务模式：{len(task_entries)} 张卡片，"
                f"{'循环执行' if settings.get('stamina_task_loop', False) else '按顺序执行'}"
            )
        else:
            material_balances(load_material_inventory())
        vision = StaminaVision(BUILTIN_RESOURCE / "image")
        battle = StaminaBattleVision(BUILTIN_RESOURCE / "image")
        screen = self._enter_stamina_catalogue(vision, cancel, log)
        if mode == "inventory_keep" or force_card is not None:
            screen = self._switch_stamina_category(
                vision, screen, "materials", cancel, log
            )
        rows = []
        completed = [0] * len(task_entries)
        cursor = 0
        folder = ROOT / "debug" / "stamina_battles"
        folder.mkdir(parents=True, exist_ok=True)
        report_path = folder / f"{datetime.now():%Y%m%d_%H%M%S}.json"

        def save_report():
            report_path.write_text(
                json.dumps(
                    {
                        "mode": mode,
                        "task_entries": task_entries,
                        "rows": rows,
                        "completed": completed,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

        save_report()
        for battle_index in range(max_battles):
            stamina = vision.read_stamina(screen)
            if stamina is None:
                raise RuntimeError("材料目录未能读取当前体力 x/240")
            log(f"当前体力 {stamina}/240")
            if mode == "inventory_keep" and stamina < settings["stamina_min_remaining"]:
                log("体力已低于设置阈值，本次消耗体力任务完成")
                break
            task_index = None
            if force_card is not None:
                card = force_card
                category, tier = "materials", None
                claim_limit = settings["stamina_claim_runs"]
            elif mode == "task_list":
                for index, pending in enumerate(task_entries, 1):
                    cost = stamina_task_cost(pending)
                    if (
                        completed[index - 1] < pending["planned_runs"]
                        and stamina // cost == 0
                    ):
                        log(
                            f"跳过任务 {index} · {pending['card']}："
                            f"当前体力 {stamina} ÷ 单次 {cost} 向下取整为 0"
                        )
                selection = next_stamina_task(
                    task_entries,
                    completed,
                    stamina,
                    loop=settings.get("stamina_task_loop", False),
                    cursor=cursor,
                )
                if selection is None:
                    log("任务模式没有可支付且未完成的卡片，本次消耗体力任务完成")
                    break
                task_index, claim_limit = selection
                entry = task_entries[task_index]
                category, tier, card = (entry["category"], entry["tier"], entry["card"])
                cost = stamina_task_cost(entry)
                log(
                    f"任务 {task_index + 1}/{len(task_entries)} · {card}："
                    f"当前体力 {stamina} ÷ 单次 {cost} = {stamina // cost} 次，"
                    f"本场计划领取 {claim_limit} 次，已完成 "
                    f"{completed[task_index]}/{entry['planned_runs']} 次"
                )
            else:
                category, tier = "materials", None
                claim_limit = settings["stamina_claim_runs"]
                inventory = load_material_inventory()
                balances = material_balances(inventory)
                advanced = settings["stamina_advanced_mode"]
                targets = settings[
                    "stamina_advanced_targets"
                    if advanced
                    else "stamina_material_targets"
                ]
                order = settings[
                    "stamina_advanced_order" if advanced else "stamina_material_order"
                ]
                plan = inventory_keep_plan(
                    balances,
                    targets,
                    order,
                    settings["stamina_auto_material_priority"],
                    advanced_mode=advanced,
                )
                card = next(
                    (
                        need.card
                        for need in plan
                        if stamina >= MATERIAL_STAMINA_COST_BY_CARD[need.card]
                    ),
                    None,
                )
                if card is None:
                    log("计划目标已满足，或当前体力不足以执行任何待刷卡片")
                    break
            expected_cost = stamina_task_cost(
                {
                    "category": category,
                    "tier": tier,
                    "card": card,
                }
            )
            if stamina < expected_cost:
                log(f"跳过 {card}：当前体力 {stamina} < 单次消耗 {expected_cost}")
                if force_card is not None:
                    break
                continue
            log(f"第 {battle_index + 1} 场 · 选择 {card}，预计单次消耗 {expected_cost}")
            self._locate_stamina_card(vision, screen, category, tier, card, cancel, log)
            tertiary, cost = self._enter_stamina_battle_page(
                vision, category, tier, card, cancel, log
            )
            if stamina < cost:
                raise RuntimeError(f"{card} 实测消耗超过当前体力，停止出击")
            ready = vision.match_ready(tertiary)
            if ready is None:
                raise RuntimeError("关卡确认页未识别到 READY")
            self._click(*ready[0], cancel)
            preparation = self._wait_for_screen(
                lambda frame: (
                    self.screen_state(frame) == ScreenState.BATTLE_PREPARATION
                ),
                8,
                cancel,
            )
            if preparation is None:
                current = self._screen(cancel)
                if vision.is_tertiary_screen(current):
                    retry = vision.match_ready(current)
                    log("READY 首次点击后仍在关卡确认页，重新识别并重试一次")
                    self._click(*retry[0], cancel)
                    preparation = self._wait_for_screen(
                        lambda frame: (
                            self.screen_state(frame) == ScreenState.BATTLE_PREPARATION
                        ),
                        8,
                        cancel,
                    )
            if preparation is None:
                self.record_recognition_failure(
                    "stamina_ready_transition",
                    self._screen(cancel),
                    {"card": card},
                )
                raise RuntimeError("点击 READY 后未进入战斗准备页")
            preparation = self._select_stamina_team(
                battle, settings["stamina_team_name"], cancel, log
            )
            sortie = cv2.imread(str(BUILTIN_RESOURCE / "image" / "stamina_sortie.png"))
            match = self._template_center(
                preparation, sortie, (990, 590, 280, 115), 0.84
            )
            if match is None:
                raise RuntimeError("战斗准备页未识别到潜行出击")
            self._click(match[0], match[1], cancel)
            log("已点击潜行出击，等待自动战斗结束")
            claim = self._wait_for_battle_claim(battle, cancel, log)
            claim_result = self._claim_battle_rewards(
                vision,
                battle,
                claim,
                cost,
                claim_limit,
                cancel,
                log,
            )
            if claim_result is None:
                log("体力不足，停止当前领奖并返回主界面")
                break
            reward, runs, before_claim = claim_result
            if task_index is not None:
                completed[task_index] += runs
                if settings.get("stamina_task_loop", False):
                    cursor = (task_index + 1) % len(task_entries)
            row = {
                "category": category,
                "tier": tier,
                "card": card,
                "task_index": task_index,
                "cost": cost,
                "runs": runs,
                "stamina_before_claim": before_claim,
                "claim_confirmed": True,
                "reward_verified": False,
            }
            rows.append(row)
            save_report()
            reward, owned, drops = self._record_battle_rewards(
                battle, reward, card, cancel, log, category=category
            )
            screen = self._exit_reward_to_catalogue(
                vision, battle, reward, cancel, category=category
            )
            after_claim = vision.read_stamina(screen)
            expected_after = before_claim - runs * cost
            if (
                after_claim is None
                or not expected_after <= after_claim <= expected_after + 3
            ):
                self.record_recognition_failure(
                    "stamina_after_claim",
                    screen,
                    {
                        "before": before_claim,
                        "runs": runs,
                        "cost": cost,
                        "observed": after_claim,
                    },
                )
                raise RuntimeError("领奖后目录体力与扣除量不一致")
            log(f"领奖后体力 {after_claim}/240，已核对单次消耗 × 领奖次数")
            if task_index is not None:
                log(
                    f"任务 {task_index + 1} · {card} 已完成 "
                    f"{completed[task_index]}/{task_entries[task_index]['planned_runs']} 次"
                )
            row.update(
                {
                    "stamina_after_claim": after_claim,
                    "drops": drops,
                    "owned": owned,
                    "reward_verified": True,
                }
            )
            save_report()
            log(f"{card} 奖励处理完成，已返回卡片目录")
        else:
            if mode == "task_list" and all(
                completed[index] >= entry["planned_runs"]
                for index, entry in enumerate(task_entries)
            ):
                log("任务模式所有卡片均已达到计划回数")
            else:
                log(f"已达到每轮 {max_battles} 场的安全上限")
        self.ensure_main_menu(cancel, log)
        log(f"消耗体力任务完成：{len(rows)} 场，记录 {report_path}")
        return rows
