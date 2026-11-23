# SPDX-License-Identifier: GPL-3.0-only
"""在局部控件明确可见时校正小幅位置与横纵缩放差异。"""
import cv2
import numpy as np

from .templates import W, H


class LayoutMatcher:
    def __init__(self, templates, threshold):
        self.templates = templates
        self.threshold = max(.82, threshold)
        self.scaled = {}

    @staticmethod
    def apply(image, matrix):
        return cv2.warpAffine(image, matrix, (W, H), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_CONSTANT)

    def variants(self, name):
        if name not in self.scaled:
            image = self.templates[name][0]
            height, width = image.shape[:2]
            self.scaled[name] = []
            for sx in (.90, .95, 1.0, 1.05, 1.10):
                for sy in (.90, .95, 1.0, 1.05, 1.10):
                    tw, th = round(width * sx), round(height * sy)
                    template = cv2.resize(image, (tw, th), interpolation=cv2.INTER_AREA)
                    gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
                    self.scaled[name].append((template, gray, tw / width, th / height))
        return self.scaled[name]

    def candidates(self, image):
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        lower = hsv[425:565, 100:238]
        green = np.mean((lower[:, :, 0] >= 32) & (lower[:, :, 0] <= 85) &
                        (lower[:, :, 1] > 95) & (lower[:, :, 2] > 115))
        purple = np.mean((lower[:, :, 0] >= 120) & (lower[:, :, 0] <= 167) &
                         (lower[:, :, 1] > 90) & (lower[:, :, 2] > 110))
        names = []
        if green > .05:
            names.append(("idle", {"IDLE"}))
        if purple > .08:
            names.append(("purple", {"BITE", "TIMING"}))
        if not names and np.mean(lower[:, :, 1] < 55) > .4:
            names.append(("wait", {"WAIT"}))
        if green > .10 and np.mean(hsv[130:430, :65, 2] < 80) > .65:
            names.extend((name, {"RESULT"}) for name in
                         ("claim_title", "claim_title_traditional"))
        candidates = []
        for name, states in names:
            _, (x1, y1, x2, y2), _ = self.templates[name]
            # 仍在原控件附近搜索；不扫描整个桌面，也不推断已被截掉的游戏主体。
            left, top = max(0, x1 - 28), max(0, y1 - 32)
            roi = image[top:min(H, y2 + 32), left:min(W, x2 + 28)]
            gray_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            for template, gray, sx, sy in self.variants(name):
                result = cv2.matchTemplate(gray_roi, gray, cv2.TM_CCOEFF_NORMED)
                _, coarse, _, (x, y) = cv2.minMaxLoc(result)
                if coarse < .72:
                    continue
                th, tw = template.shape[:2]
                confidence = float(cv2.matchTemplate(roi[y:y+th, x:x+tw], template,
                                                     cv2.TM_CCOEFF_NORMED)[0, 0])
                if confidence < self.threshold:
                    continue
                dx, dy = x + left - sx * x1, y + top - sy * y1
                if abs(dx) > 28 or abs(dy) > 38:
                    continue
                matrix = np.array([[1 / sx, 0, -dx / sx],
                                   [0, 1 / sy, -dy / sy]], dtype=np.float32)
                candidates.append((confidence, matrix, states))
        candidates.sort(key=lambda row: row[0], reverse=True)
        # 少量高分候选复核即可；失败时仍返回未知画面。
        return [(matrix, states) for _, matrix, states in candidates[:4]]
