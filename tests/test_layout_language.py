# SPDX-License-Identifier: GPL-3.0-only
"""简繁体控件、不同选区比例及连续阶段的离线回归。"""
import unittest

import cv2
import numpy as np

from fisher.config import DEFAULTS, ROOT
from fisher.controller import Controller
from fisher.vision import Detector, read_image
from fixtures import make_frame


def traditional_claim():
    frame = make_frame("CLAIM")
    frame[60:118, 75:261] = read_image(ROOT / "tests/assets/claim_title_traditional.png")
    frame[505:555, 87:250] = read_image(ROOT / "tests/assets/claim_button_traditional.png")
    return frame


def rod_frame(color):
    frame = np.full((598, 336, 3), 30, np.uint8)
    frame[440:523, 115:220] = read_image(ROOT / f"tests/assets/idle_{color}.png")
    return frame


class LayoutLanguageTests(unittest.TestCase):
    def detector(self):
        return Detector(ROOT / "assets/templates")

    def test_traditional_title_and_caption(self):
        obs, _ = self.detector().detect(traditional_claim())
        self.assertEqual((obs.state, obs.variant), ("RESULT", "claim"))

    def test_both_rod_colors_cast_after_confirmation(self):
        for color in ("orange", "purple"):
            with self.subTest(color=color):
                detector, controller = self.detector(), Controller(DEFAULTS)
                obs, _ = detector.detect(rod_frame(color))
                self.assertEqual(obs.state, "IDLE")
                controller.step(obs, 0)
                controller.step(obs, .1)
                self.assertEqual(controller.step(obs, .5).action, "CAST")

    def test_same_layout_survives_aspect_and_jpeg_changes(self):
        scenes = [(traditional_claim(), "RESULT"), (rod_frame("orange"), "IDLE"),
                  (rod_frame("purple"), "IDLE")]
        for size in ((270, 480), (300, 600), (400, 600), (560, 997)):
            for quality in (70, 90):
                for frame, expected in scenes:
                    with self.subTest(size=size, quality=quality, expected=expected):
                        resized = cv2.resize(frame, size)
                        ok, data = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, quality])
                        self.assertTrue(ok)
                        obs, _ = self.detector().detect(cv2.imdecode(data, cv2.IMREAD_COLOR))
                        self.assertEqual(obs.state, expected)

    def test_alignment_applies_to_entire_fishing_sequence(self):
        for sx, sy, dx, dy in ((1, 1, 0, 14), (.94, 1, 0, 0),
                               (.94, .98, 0, 14), (1.03, 1.05, -5, -10)):
            detector = self.detector()
            matrix = np.float32([[sx, 0, dx], [0, sy, dy]])
            for state in ("IDLE", "WAIT", "BITE", "TIMING", "RESULT", "CLAIM", "IDLE"):
                with self.subTest(transform=(sx, sy, dx, dy), state=state):
                    frame = rod_frame("orange") if state == "IDLE" else make_frame(state)
                    shifted = cv2.warpAffine(frame, matrix, (336, 598))
                    obs, _ = detector.detect(shifted)
                    self.assertEqual(obs.state, "RESULT" if state == "CLAIM" else state)
                    if state == "TIMING":
                        self.assertAlmostEqual(obs.marker, 102.5, delta=6)
                        self.assertAlmostEqual(obs.target[0], 172, delta=6)
                        self.assertAlmostEqual(obs.target[1], 244, delta=6)

    def test_missing_traditional_title_or_caption_stays_unknown(self):
        for rows, cols in ((slice(60, 118), slice(75, 261)),
                           (slice(512, 540), slice(125, 205))):
            with self.subTest(rows=rows, cols=cols):
                frame = traditional_claim()
                frame[rows, cols] = (30, 210, 135)
                self.assertEqual(self.detector().detect(frame)[0].state, "UNKNOWN")

    def test_cached_alignment_does_not_press_unknown_overlay(self):
        detector = self.detector()
        matrix = np.float32([[1, 0, 0], [0, 1, 14]])
        idle = cv2.warpAffine(rod_frame("orange"), matrix, (336, 598))
        obs, _ = detector.detect(idle)
        self.assertEqual(obs.state, "IDLE")
        controller = Controller(DEFAULTS)
        controller.step(obs, 0)
        controller.step(obs, .1)
        for frame in (np.full_like(idle, 30), np.full_like(idle, 255)):
            unknown, _ = detector.detect(frame)
            self.assertEqual(unknown.state, "UNKNOWN")
            self.assertIsNone(controller.step(unknown, 1).action)

    def test_input_size_change_does_not_reuse_old_alignment(self):
        detector = self.detector()
        frame = cv2.warpAffine(rod_frame("orange"), np.float32([[1, 0, 0], [0, 1, 14]]), (336, 598))
        self.assertEqual(detector.detect(frame)[0].state, "IDLE")
        standard = cv2.resize(make_frame("TIMING"), (560, 997))
        obs, _ = detector.detect(standard)
        self.assertEqual(obs.state, "TIMING")
        self.assertAlmostEqual(obs.marker, 102.5, delta=1)

    def test_traditional_result_retries_and_returns_to_orange_rod(self):
        detector, controller = self.detector(), Controller(DEFAULTS)
        result, _ = detector.detect(traditional_claim())
        controller.step(result, 0)
        controller.step(result, .1)
        self.assertIsNone(controller.step(result, 3).action)
        self.assertEqual(controller.step(result, 3.1).action, "CLOSE")
        controller.commit("CLOSE", 3.1)
        due = controller.next_result_press_at
        self.assertEqual(controller.step(result, due).action, "CLOSE")
        controller.commit("CLOSE", due)
        idle, _ = detector.detect(rod_frame("orange"))
        controller.step(idle, due + .1)
        controller.step(idle, due + .2)
        self.assertEqual(controller.step(idle, due + .7).action, "CAST")
