"""离线测试：计划校验、上下文、DeepSeek客户端、助手窗口。

运行：
    python -m unittest tests.test_ai_offline -v
不需要真实 API Key；网络部分用本机 mock HTTP 服务。
"""

from __future__ import annotations

import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ai_context import build_context, format_context
from core.ai_plan import extract_plan, validate_plan
from core.deepseek_client import DeepSeekClient, DeepSeekConfig, DeepSeekError


class _FakeSpin:
    def __init__(self, value):
        self._value = value

    def value(self):
        return self._value


class _FakeLine:
    def __init__(self, text):
        self._text = text

    def text(self):
        return self._text


class _FakeCombo:
    def currentText(self):
        return "COM3"


class _FakeSerial:
    is_connected = False


class _FakeSignal:
    is_connected = False


class _FakeMain:
    def __init__(self):
        self.temp_input = _FakeSpin(30.0)
        self.temp_current_input = _FakeLine("29.6")
        self.sig_freq_input = _FakeSpin(1.6)
        self.sig_amp_input = _FakeSpin(20.0)
        self.speed_input = _FakeSpin(120)
        self._dir_value = 1
        self.serial_protocol = _FakeSerial()
        self.signal_generator = _FakeSignal()
        self.port_combo = _FakeCombo()
        self._last_distance_cm = 12.3
        self.distance_data = [10.0, 12.0, 14.0]
        self.voice_data = [-20.0, -12.0, -18.0]
        self.fit_result = {
            "wavelength": 21.5,
            "frequency_hz": 1600.0,
            "max_voltage": -10.0,
            "min_voltage": -25.0,
            "source": "model",
        }
        self._data_groups = [
            {"temp": 30, "freq_khz": 1.6, "wavelength": 43.0,
             "v_exp": 344.0, "v_theory": 349.5, "error": 1.57}
        ]
        self._min_points_list = [1.0, 2.0, 3.0]
        self.is_measuring = False

    def _display_mm(self):
        return 123.0


class PlanTests(unittest.TestCase):
    def test_valid_plan(self):
        clean, errors = validate_plan({
            "plan_name": "测 35 度",
            "steps": [
                {"action": "set_temperature", "params": {"value": 35}, "delay": 2},
                {"action": "start_measurement", "delay": 5},
                {"action": "stop_measurement"},
            ],
        })
        self.assertEqual(errors, [])
        self.assertIsNotNone(clean)
        self.assertEqual(clean["steps"][0]["params"]["value"], 35.0)
        self.assertEqual(clean["total_delay"], 7.0)

    def test_reject_out_of_range(self):
        clean, errors = validate_plan({
            "plan_name": "bad",
            "steps": [{"action": "set_speed", "params": {"speed": 999}}],
        })
        self.assertIsNone(clean)
        self.assertTrue(any("超出范围" in e for e in errors))

    def test_missing_stop(self):
        plan, errors = validate_plan({"steps": [{"action": "start_measurement"}]})
        self.assertIsNone(plan)
        self.assertIn("停止", errors[0])

    def test_reject_unknown_action(self):
        clean, errors = validate_plan({
            "plan_name": "bad",
            "steps": [{"action": "open_serial", "params": {}}],
        })
        self.assertIsNone(clean)
        self.assertTrue(any("白名单" in e for e in errors))

    def test_extract_plan(self):
        text = (
            "先升温再测量。\n[PLAN_JSON]"
            '{"plan_name":"升温测量","steps":[{"action":"set_temperature",'
            '"params":{"value":35},"delay":1}]}'
        )
        plan, errors, raw = extract_plan(text)
        self.assertEqual(errors, [])
        self.assertIsNotNone(plan)
        self.assertIn("升温测量", raw)

    def test_extract_none(self):
        plan, errors, raw = extract_plan("这是一段普通回答。")
        self.assertIsNone(plan)
        self.assertEqual(errors, [])
        self.assertEqual(raw, "")


class ContextTests(unittest.TestCase):
    def test_build_context(self):
        ctx = build_context(_FakeMain())
        self.assertEqual(ctx["temperature_target_c"], 30.0)
        self.assertEqual(ctx["frequency_khz"], 1.6)
        self.assertEqual(ctx["point_count"], 3)
        self.assertAlmostEqual(ctx["fit"]["v_fit_mps"], 344.0, places=1)
        self.assertIn("声速", format_context(ctx))

    def test_context_digest_handles_bad_main(self):
        ctx = build_context(SimpleNamespace())
        self.assertEqual(ctx["point_count"], 0)
        self.assertIn("实验快照", format_context(ctx))


class ConfigTests(unittest.TestCase):
    def test_default_model(self):
        self.assertEqual(DeepSeekConfig().model, "deepseek-v4.1-flash")

    def test_needs_key_prompt(self):
        self.assertTrue(DeepSeekConfig(api_key="").needs_key_prompt)
        self.assertFalse(DeepSeekConfig(api_key="sk-test").needs_key_prompt)
        self.assertFalse(
            DeepSeekConfig(api_key="", prompt_dismissed=True).needs_key_prompt
        )

    def test_prompt_flag_roundtrip(self):
        path = Path("config") / "_test_deepseek_config.json"
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        DeepSeekConfig(api_key="", prompt_dismissed=True).save(path)
        loaded = DeepSeekConfig.load(path)
        self.assertTrue(loaded.prompt_dismissed)
        self.assertFalse(loaded.needs_key_prompt)


class _DeepSeekHandler(BaseHTTPRequestHandler):
    mode = "ok"

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        if self.mode == "stream":
            chunks = [{"choices": [{"delta": {"content": text}}]} for text in ["测量", "完成"]]
            body = "".join(f"data: {json.dumps(event)}\n\n" for event in chunks)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()
            self.wfile.write((body + "data: [DONE]\n\n").encode())
            return
        if self.mode == "401":
            body = json.dumps({"error": {"message": "invalid api key"}}).encode()
            self.send_response(401)
        else:
            body = json.dumps({
                "id": "req-1",
                "model": "deepseek-chat",
                "choices": [{"message": {"content": "你好，实验正常。"}}],
                "usage": {"total_tokens": 12},
            }, ensure_ascii=False).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class DeepSeekClientTests(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), _DeepSeekHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_chat_ok(self):
        _DeepSeekHandler.mode = "ok"
        cfg = DeepSeekConfig(api_key="sk-test", base_url=self.base, model="deepseek-chat")
        text, meta = DeepSeekClient(cfg).chat([{"role": "user", "content": "hi"}])
        self.assertIn("实验正常", text)
        self.assertEqual(meta["usage"]["total_tokens"], 12)

    def test_stream(self):
        _DeepSeekHandler.mode = "stream"
        cfg = DeepSeekConfig(api_key="sk-test", base_url=self.base)
        parts = []
        text, _ = DeepSeekClient(cfg).chat([{"role": "user", "content": "hi"}], on_delta=parts.append)
        self.assertEqual(text, "测量完成")
        self.assertEqual(parts, ["测量", "完成"])

    def test_chat_401(self):
        _DeepSeekHandler.mode = "401"
        cfg = DeepSeekConfig(api_key="sk-bad", base_url=self.base, model="deepseek-chat")
        with self.assertRaises(DeepSeekError) as cm:
            DeepSeekClient(cfg).chat([{"role": "user", "content": "hi"}])
        self.assertIn("API Key", str(cm.exception))

    def test_missing_key(self):
        cfg = DeepSeekConfig(api_key="", base_url=self.base)
        with self.assertRaises(DeepSeekError) as cm:
            DeepSeekClient(cfg).chat([{"role": "user", "content": "hi"}])
        self.assertIn("未配置", str(cm.exception))


class GuiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_stream_cancel_retry_and_plan_rendering(self):
        from core.ai_assistant import AIAssistantDialog
        from PyQt5.QtTest import QTest
        from unittest.mock import patch
        gate = threading.Event()
        answer = '建议降低速度。\\n[PLAN_JSON]{"steps":[{"action":"set_speed","params":{"speed":60}}]}'

        def respond(messages, on_delta):
            on_delta("正在整理")
            gate.wait(2)
            return answer, {}

        with patch("core.ai_assistant.AISessionLogger", side_effect=OSError), \
                patch.object(DeepSeekConfig, "load", return_value=DeepSeekConfig(api_key="unused")), \
                patch.object(DeepSeekClient, "chat", side_effect=respond):
            dlg = AIAssistantDialog(_FakeMain())
            self.addCleanup(dlg.close)
            dlg.show()
            dlg.shortcuts[0].click()
            self.assertFalse(dlg._busy)
            dlg.send_btn.click()
            QTest.qWait(160)
            self.assertIn("正在整理", dlg.chat_view.toPlainText())
            dlg.send_btn.click()
            self.assertFalse(dlg._busy)
            self.assertFalse(dlg._history)
            self.assertTrue(dlg.input.toPlainText())
            gate.set()
            with patch.object(DeepSeekClient, "chat", side_effect=DeepSeekError("模拟断网")):
                dlg.send_btn.click()
                QTest.qWait(160)
                self.assertTrue(dlg.retry_btn.isVisible())
                self.assertFalse(dlg._history)
            dlg.input.setPlainText("下一条草稿")
            dlg.retry_btn.click()
            QTest.qWait(160)
            self.assertEqual(dlg.input.toPlainText(), "下一条草稿")
            self.assertNotIn("PLAN_JSON", dlg.chat_view.toPlainText())
            self.assertTrue(dlg.plan_box.isVisible())
            self.assertEqual(dlg.plan_table.rowCount(), 1)
            self.assertEqual(len(dlg._history), 2)
            dlg.new_btn.click()
            self.assertFalse(dlg.plan_box.isVisible())
            self.assertFalse(dlg._history)

    def test_assistant_window_plan_card(self):
        from core.ai_assistant import AIAssistantDialog
        dlg = AIAssistantDialog(_FakeMain())
        try:
            plan, errors = validate_plan({
                "plan_name": "冒烟测试",
                "steps": [{"action": "set_speed", "params": {"speed": 100}}],
            })
            self.assertFalse(errors)
            dlg._show_plan(plan, "{}")
            self.assertFalse(dlg.plan_box.isHidden())
            self.assertEqual(dlg.plan_table.rowCount(), 1)
            self.assertEqual(dlg.plan_table.item(0, 1).text(), "设置速度")
        finally:
            dlg.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
