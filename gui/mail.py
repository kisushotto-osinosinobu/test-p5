"""Fixed-position recognition for the phone and mailbox at 1280x720."""

from pathlib import Path

import cv2
import numpy as np


class MailVision:
    PHONE_ICON_ROI = (735, 255, 850, 370)
    PHONE_MAIL_ROI = (745, 390, 855, 500)
    FAVORITES_ROI = (1130, 0, 1280, 110)
    CLAIM_ROI = (260, 595, 445, 670)
    ALERT_ROI = (370, 115, 440, 605)
    GET_ROI = (300, 100, 950, 450)

    def __init__(self, image_dir: Path):
        self.image_dir = Path(image_dir)
        self.bag = self._read("mail_phone_bag.png")
        self.park = self._read("mail_phone_park.png")
        self.mail_icon = self._read("mail_phone_icon.png")
        self.favorites = self._read("mail_favorites.png")
        self.claim_all = self._read("mail_claim_all.png")
        self.reward_alert = self._read("mail_reward_alert.png")
        self.reward_get = self._read("daily_reward_get.png")
        self.alert_variants = self._alert_variants(self.reward_alert)

    def _read(self, name: str) -> np.ndarray:
        image = cv2.imread(str(self.image_dir / name))
        if image is None:
            raise RuntimeError(f"无法读取邮件识别素材：{name}")
        return image

    @staticmethod
    def _neutral_black(image: np.ndarray) -> np.ndarray:
        """Ignore the phone wallpaper hue and keep neutral black icon strokes."""
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        return ((hsv[:, :, 2] < 95) & (hsv[:, :, 1] < 130)).astype(np.uint8) * 255

    @classmethod
    def _match(cls, image, template, roi, threshold, neutral_black=False):
        x0, y0, x1, y1 = roi
        search = image[y0:y1, x0:x1]
        if search.shape[0] < template.shape[0] or search.shape[1] < template.shape[1]:
            return None
        if neutral_black:
            search = cls._neutral_black(search)
            template = cls._neutral_black(template)
        result = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, position = cv2.minMaxLoc(result)
        if score < threshold:
            return None
        center = (
            x0 + position[0] + template.shape[1] // 2,
            y0 + position[1] + template.shape[0] // 2,
        )
        return center, float(score)

    @staticmethod
    def _alert_variants(template):
        variants = []
        for scale in (0.94, 1.0, 1.06):
            scaled = cv2.resize(template, None, fx=scale, fy=scale)
            height, width = scaled.shape[:2]
            center = ((width - 1) / 2, (height - 1) / 2)
            for angle in (-8, 0, 8):
                matrix = cv2.getRotationMatrix2D(center, angle, 1)
                variants.append(
                    cv2.warpAffine(
                        scaled,
                        matrix,
                        (width, height),
                        borderMode=cv2.BORDER_REPLICATE,
                    )
                )
        return variants

    def is_phone_page_one(self, image: np.ndarray) -> bool:
        return (
            self._match(image, self.bag, self.PHONE_ICON_ROI, 0.72, neutral_black=True)
            is not None
        )

    def is_phone_page_two(self, image: np.ndarray) -> bool:
        return (
            self._match(image, self.park, self.PHONE_ICON_ROI, 0.72, neutral_black=True)
            is not None
        )

    def match_phone_mail(self, image: np.ndarray):
        if not self.is_phone_page_two(image):
            return None
        return self._match(
            image,
            self.mail_icon,
            self.PHONE_MAIL_ROI,
            0.72,
            neutral_black=True,
        )

    def is_mailbox(self, image: np.ndarray) -> bool:
        return self._match(image, self.favorites, self.FAVORITES_ROI, 0.82) is not None

    def is_mailbox_ready(self, image: np.ndarray) -> bool:
        if not self.is_mailbox(image):
            return False
        background = cv2.cvtColor(image[400:460, 900:980], cv2.COLOR_BGR2GRAY)
        return float(np.mean(background)) >= 150

    def match_claim_all(self, image: np.ndarray):
        if not self.is_mailbox_ready(image):
            return None
        return self._match(image, self.claim_all, self.CLAIM_ROI, 0.82)

    def match_reward_alert(self, image: np.ndarray):
        if not self.is_mailbox_ready(image):
            return None
        best = None
        for variant in self.alert_variants:
            match = self._match(image, variant, self.ALERT_ROI, 0.72)
            if match is not None and (best is None or match[1] > best[1]):
                best = match
        return best

    def match_reward_get(self, image: np.ndarray):
        return self._match(image, self.reward_get, self.GET_ROI, 0.80)
