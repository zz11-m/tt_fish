# SPDX-License-Identifier: GPL-3.0-only
"""无截图的按键测试路径，使用虚拟时间和模拟输入接口。"""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fisher.config import DEFAULTS, hotkey_vk, load_config, save_config, validate_config
from fisher.runtime import Runtime
from fisher.windows import Windows


class InputSimulation:
    def __init__(self, *, duration=3.2, start="toggle", focus_at=None,
                 pause_at=None, command_at=None, fail=False, block=0, cfg=None):
        self.now = .001
        self.duration = duration
        self.focus_at, self.pause_at, self.command_at = focus_at, pause_at, command_at
        self.fail, self.block = fail, block
        self.events, self.messages = [], []
        self.cfg = dict(DEFAULTS, input_test_mode=True)
        self.cfg.update(cfg or {})
        sim = self

        class Stop:
            stopped = False
            def is_set(self): return self.stopped or sim.now >= sim.duration
            def set(self): self.stopped = True
            def wait(self, seconds): sim.advance(max(seconds, .00001))

        class Window(Windows):
            def __init__(self): self.owns_space = False
            def client_box(self, hwnd): return (0, 0, 500, 900)
            def foreground_matches(self, hwnd):
                return sim.focus_at is None or sim.now < sim.focus_at
            def key_down(self, key):
                return (key == hotkey_vk(sim.cfg["pause_hotkey"]) and
                        sim.pause_at is not None and sim.now >= sim.pause_at)
            def _send(self, up=False):
                if sim.fail and not up:
                    raise OSError("模拟系统输入失败")
                sim.events.append((sim.now, "up" if up else "down"))
                if not up:
                    sim.advance(sim.block)

        self.window = Window()
        # 无选区也应能测试按键，窗口和前台检查继续有效。
        self.runtime = Runtime(self.window, 1, None, self.cfg)
        self.runtime.stop = Stop()
        original_emit = self.runtime.emit
        def emit(kind, data):
            self.messages.append((kind, data))
            original_emit(kind, data)
        self.runtime.emit = emit
        if start:
            self.runtime.command(start)

    def advance(self, seconds):
        self.now += seconds
        if self.command_at is not None and self.now >= self.command_at:
            self.runtime.command("pause")
            self.command_at = None

    def run(self):
        with ExitStack() as stack:
            stack.enter_context(patch("fisher.runtime.time.perf_counter", side_effect=lambda: self.now))
            stack.enter_context(patch("fisher.windows.time.sleep", side_effect=self.advance))
            # 即使构建标志被改变，这条路径也不得初始化采集或图像处理。
            stack.enter_context(patch("fisher.runtime.TRIAL_BUILD", True))
            forbidden = []
            for target in ("mss.mss", "Detector", "Controller", "TrialRecorder",
                           "load_profile", "annotate", "write_image", "cv2.VideoWriter"):
                mocked = stack.enter_context(patch("fisher.runtime." + target,
                                                  side_effect=AssertionError(target)))
                forbidden.append(mocked)
            self.runtime.run()
            for mocked in forbidden:
                mocked.assert_not_called()
        return self

    @property
    def presses(self):
        return [at for at, kind in self.events if kind == "down"]


class InputTestModeTests(unittest.TestCase):
    def test_default_off_and_incompatible_observation_rejected(self):
        self.assertFalse(DEFAULTS["input_test_mode"])
        self.assertFalse(validate_config({})["input_test_mode"])
        for value in (1, "true", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_config(dict(DEFAULTS, input_test_mode=value))
        with self.assertRaisesRegex(ValueError, "不能同时"):
            validate_config(dict(DEFAULTS, input_test_mode=True, dry_run=True))

    def test_saved_settings_do_not_reenable_input_test(self):
        cfg = dict(DEFAULTS, input_test_mode=True, capture_every_n_frames=12)
        with tempfile.TemporaryDirectory() as tmp, patch("fisher.config.DATA_ROOT", Path(tmp)):
            save_config(cfg)
            loaded = load_config(Path(tmp) / "config.json")
            self.assertFalse(loaded["input_test_mode"])
            self.assertEqual(loaded["capture_every_n_frames"], 12)
        self.assertTrue(cfg["input_test_mode"])

    def test_preparation_without_start_sends_nothing_and_captures_nothing(self):
        sim = InputSimulation(start=None).run()
        self.assertEqual(sim.presses, [])
        self.assertIsNone(sim.runtime.latest)

    def test_sends_once_per_second_without_crop_and_reports_count(self):
        sim = InputSimulation().run()
        self.assertEqual(len(sim.presses), 4)
        self.assertTrue(all(b - a >= 1 for a, b in zip(sim.presses, sim.presses[1:])))
        self.assertEqual(sim.runtime.test_sent_count, 4)
        self.assertEqual([kind for _, kind in sim.events], ["down", "up"] * 4)
        self.assertFalse(sim.window.owns_space)
        feedback = [data for kind, data in sim.messages if kind == "input_test"]
        self.assertTrue(any(data["sent"] >= 1 for data in feedback))
        self.assertIsNone(sim.runtime.controller)

    def test_countdown_waits_three_seconds(self):
        sim = InputSimulation(start="arm", duration=4.3).run()
        self.assertEqual(len(sim.presses), 2)
        self.assertGreaterEqual(sim.presses[0], 3)

    def test_custom_emergency_key_cancels_countdown(self):
        sim = InputSimulation(start="arm", duration=4.3, pause_at=.5,
                              cfg={"toggle_hotkey": "F6", "pause_hotkey": "F7"}).run()
        self.assertEqual(sim.presses, [])

    def test_focus_loss_pauses_without_more_presses(self):
        sim = InputSimulation(focus_at=.5).run()
        self.assertEqual(len(sim.presses), 1)
        self.assertIn("失去前台", sim.runtime.pause_reason)

    def test_pause_during_hold_releases_immediately(self):
        for fields in ({"pause_at": .01}, {"focus_at": .01}, {"command_at": .01}):
            with self.subTest(fields=fields):
                sim = InputSimulation(**fields).run()
                self.assertEqual(len(sim.presses), 1)
                self.assertEqual(sim.events[1][1], "up")
                self.assertLess(sim.events[1][0] - sim.events[0][0], .02)
                self.assertFalse(sim.window.owns_space)

    def test_send_failure_is_reported_without_retry_or_count(self):
        sim = InputSimulation(fail=True).run()
        self.assertEqual(sim.presses, [])
        self.assertEqual(sim.runtime.test_sent_count, 0)
        self.assertIn("发送失败", sim.runtime.pause_reason)
        self.assertIn("发送失败", sim.runtime.test_status)

    def test_input_call_stall_does_not_catch_up_presses(self):
        sim = InputSimulation(block=2, duration=5.3).run()
        self.assertEqual(len(sim.presses), 2)
        self.assertGreaterEqual(sim.presses[1] - sim.presses[0], 3)
        self.assertFalse(sim.window.owns_space)

    def test_record_and_snapshot_commands_do_not_capture(self):
        sim = InputSimulation(duration=1.2)
        sim.runtime.command("snapshot")
        sim.runtime.command("record")
        sim.run()
        self.assertTrue(any("不提供截图" in str(data) for kind, data in sim.messages if kind == "notice"))
        self.assertIsNone(sim.runtime.recorder)

    def test_stopping_during_hold_releases_space(self):
        sim = InputSimulation(duration=.01).run()
        self.assertEqual([kind for _, kind in sim.events], ["down", "up"])
        self.assertFalse(sim.window.owns_space)
        self.assertFalse(sim.runtime.active)
        self.assertEqual(sim.messages[-1][0], "finished")
