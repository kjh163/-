"""AI 实验计划的解析、校验与顺序执行。

LLM 只能输出“白名单动作”，不能直接拼串口帧。所有计划先经过本模块
做参数范围/步数/总时长校验，再由用户在界面上确认后才执行。
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Optional, Tuple

from PyQt5.QtCore import QObject, QTimer, pyqtSignal

MAX_STEPS = 20
MAX_TOTAL_SECONDS = 180.0
MAX_DELAY_PER_STEP = 60.0

# action: (中文名, 参数规格)
# 参数规格: {name: (type, min, max)}
ACTION_SPECS: Dict[str, Dict[str, Any]] = {
    "set_speed": {
        "label": "设置速度",
        "params": {"speed": (int, 0, 255)},
    },
    "set_direction": {
        "label": "设置方向",
        "params": {"dir": (int, 0, 1)},
    },
    "set_temperature": {
        "label": "设置温度",
        "params": {"value": (float, 0.0, 100.0)},
    },
    "set_frequency": {
        "label": "设置频率",
        "params": {"value": (float, 0.001, 100000.0)},
    },
    "start_measurement": {
        "label": "开始测量",
        "params": {},
    },
    "stop_measurement": {
        "label": "停止测量",
        "params": {},
    },
    "estop": {
        "label": "急停",
        "params": {},
    },
    "delay": {
        "label": "等待",
        "params": {"seconds": (float, 0.0, 60.0)},
    },
}

MOTION_ACTIONS = {"start_measurement", "stop_measurement", "estop"}


def _as_number(value: Any, kind: type) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(out):
        return None
    if kind is int:
        if abs(out - round(out)) > 1e-9:
            return None
        return int(round(out))
    return out


def _coerce_params(action: str, params: Any) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    errors: List[str] = []
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return None, [f"{ACTION_SPECS[action]['label']}：params 必须是对象"]

    spec = ACTION_SPECS[action]["params"]
    clean: Dict[str, Any] = {}
    for key, (kind, low, high) in spec.items():
        if key not in params:
            errors.append(f"{ACTION_SPECS[action]['label']}：缺少参数 {key}")
            continue
        val = _as_number(params.get(key), kind)
        if val is None:
            errors.append(
                f"{ACTION_SPECS[action]['label']}：{key} 必须是"
                f"{'整数' if kind is int else '数字'}"
            )
            continue
        if val < low or val > high:
            errors.append(
                f"{ACTION_SPECS[action]['label']}：{key}={val} 超出范围 [{low}, {high}]"
            )
            continue
        clean[key] = kind(val)

    # 兼容模型偶尔把 dir 写成 direction
    if action == "set_direction" and "dir" not in clean and "direction" in params:
        val = _as_number(params.get("direction"), int)
        if val in (0, 1):
            clean["dir"] = int(val)
            errors = [e for e in errors if "缺少参数 dir" not in e]
    return clean, errors


def validate_plan(raw: Any) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """校验并归一化计划。返回 (clean_plan | None, errors)。"""
    errors: List[str] = []
    if not isinstance(raw, dict):
        return None, ["计划根节点必须是 JSON 对象"]

    name = str(raw.get("plan_name", "") or "").strip() or "未命名实验计划"
    if len(name) > 80:
        name = name[:80]
    summary = str(raw.get("summary", "") or "").strip()[:300]

    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, list) or not steps_raw:
        return None, ["计划必须包含非空 steps 数组"]
    if len(steps_raw) > MAX_STEPS:
        return None, [f"计划最多 {MAX_STEPS} 步，当前 {len(steps_raw)} 步"]

    clean_steps: List[Dict[str, Any]] = []
    total_delay = 0.0
    for i, step in enumerate(steps_raw, start=1):
        if not isinstance(step, dict):
            errors.append(f"第 {i} 步不是对象")
            continue
        action = str(step.get("action", "") or "").strip()
        if action not in ACTION_SPECS:
            errors.append(f"第 {i} 步动作“{action or '空'}”不在白名单内")
            continue
        params, param_errors = _coerce_params(action, step.get("params"))
        errors.extend(f"第 {i} 步：{e}" for e in param_errors)
        if params is None:
            continue

        delay = 0.0
        if step.get("delay") is not None:
            val = _as_number(step.get("delay"), float)
            if val is None or val < 0 or val > MAX_DELAY_PER_STEP:
                errors.append(
                    f"第 {i} 步：delay 必须是 0–{MAX_DELAY_PER_STEP:.0f} 秒"
                )
            else:
                delay = float(val)
        if action == "delay":
            delay = max(delay, float(params.get("seconds", 0.0)))
        total_delay += delay

        clean_steps.append(
            {
                "index": i,
                "action": action,
                "params": params,
                "delay": round(delay, 2),
                "description": str(step.get("description", "") or "").strip()[:120],
            }
        )

    if errors:
        return None, errors
    if not clean_steps:
        return None, ["计划没有可执行步骤"]
    measuring = False
    for step in clean_steps:
        if step["action"] == "start_measurement":
            if measuring:
                return None, ["请先停止上一次测量，再开始下一次。"]
            measuring = True
        elif step["action"] in ("stop_measurement", "estop"):
            measuring = False
    if measuring:
        return None, ["测量计划缺少停止步骤，请补充后再执行。"]
    if total_delay > MAX_TOTAL_SECONDS:
        return None, [
            f"计划总等待 {total_delay:.1f}s 超过上限 {MAX_TOTAL_SECONDS:.0f}s，"
            "请拆成更短的步骤。"
        ]

    return {
        "plan_name": name,
        "summary": summary,
        "steps": clean_steps,
        "total_delay": round(total_delay, 1),
    }, []


def extract_plan(text: str) -> Tuple[Optional[Dict[str, Any]], List[str], str]:
    """从模型回复中提取 [PLAN_JSON] 或 ```json 计划。

    返回 (clean_plan | None, errors, raw_json_text)。
    没有计划时返回 (None, [], "")。
    """
    text = text or ""
    candidates: List[str] = []
    marker = "[PLAN_JSON]"
    pos = text.find(marker)
    if pos >= 0:
        candidates.append(text[pos + len(marker):])

    if not candidates:
        # 兼容模型把计划包在 ```json 代码块里的情况
        fence = "```json"
        start = text.find(fence)
        if start >= 0:
            candidates.append(text[start + len(fence):].split("```", 1)[0])

    for candidate in candidates:
        brace = candidate.find("{")
        if brace < 0:
            continue
        raw_json = candidate[brace:]
        try:
            obj, end = json.JSONDecoder().raw_decode(raw_json)
        except ValueError:
            continue
        raw_json = raw_json[:end]
        clean, errors = validate_plan(obj)
        return clean, errors, raw_json
    return None, [], ""


def plan_rows(plan: Optional[Dict[str, Any]]) -> List[List[str]]:
    """给界面表格用的行。"""
    rows: List[List[str]] = []
    if not plan:
        return rows
    for step in plan.get("steps", []):
        action = step.get("action", "")
        label = ACTION_SPECS.get(action, {}).get("label", action)
        params = step.get("params", {})
        if action == "set_speed":
            param_text = f"speed={params.get('speed')}"
        elif action == "set_direction":
            param_text = "前进" if params.get("dir") == 1 else "后退"
        elif action == "set_temperature":
            param_text = f"{params.get('value')} ℃"
        elif action == "set_frequency":
            param_text = f"{params.get('value')} kHz"
        elif action == "delay":
            param_text = f"{step.get('delay', 0)} s"
        else:
            param_text = "—"
        rows.append(
            [
                str(step.get("index", len(rows) + 1)),
                label,
                param_text,
                step.get("description", "") or "—",
            ]
        )
    return rows


def plan_contains_motion(plan: Optional[Dict[str, Any]]) -> bool:
    if not plan:
        return False
    return any(s.get("action") in MOTION_ACTIONS for s in plan.get("steps", []))


class PlanExecutor(QObject):
    """QTimer 驱动的顺序执行器。所有动作都调用主窗口的 ai_* 适配方法。"""

    step_started = pyqtSignal(int, str, str)   # index, 中文动作, 参数描述
    step_finished = pyqtSignal(int, bool, str)  # index, ok, 说明
    finished = pyqtSignal(bool, str)           # ok, 总结

    def __init__(self, main: Any, plan: Dict[str, Any], parent: Optional[QObject] = None):
        super().__init__(parent)
        self.main = main
        self.plan = plan
        self._index = 0
        self._cancelled = False
        self._measuring_started = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._run_next)

    def start(self) -> None:
        if not self.plan or not self.plan.get("steps"):
            self.finished.emit(False, "计划为空，未执行。")
            return
        self._index = 0
        self._cancelled = False
        self._measuring_started = False
        QTimer.singleShot(0, self._run_next)

    def stop(self, reason: str = "用户取消") -> None:
        if self._cancelled:
            return
        self._cancelled = True
        self._timer.stop()
        if self._measuring_started:
            self._safe_estop()
        self.finished.emit(False, reason)

    # ── 内部 ────────────────────────────────────────────────────
    def _safe_estop(self) -> None:
        try:
            estop = getattr(self.main, "ai_estop", None)
            if callable(estop):
                estop()
        except Exception:
            pass

    def _run_next(self) -> None:
        if self._cancelled:
            return
        steps = self.plan.get("steps", [])
        if self._index >= len(steps):
            self.finished.emit(True, f"计划执行完成，共 {len(steps)} 步。")
            return

        step = steps[self._index]
        action = step.get("action", "")
        label = ACTION_SPECS.get(action, {}).get("label", action)
        param_text = ""
        try:
            param_text = json.dumps(step.get("params", {}), ensure_ascii=False)
        except Exception:
            param_text = str(step.get("params", {}))
        self.step_started.emit(step.get("index", self._index + 1), label, param_text)

        try:
            detail = self._apply(action, step.get("params", {}))
        except Exception as exc:
            self._cancelled = True
            self._timer.stop()
            if self._measuring_started:
                self._safe_estop()
            self.step_finished.emit(step.get("index", self._index + 1), False, str(exc))
            self.finished.emit(False, f"第 {self._index + 1} 步失败：{exc}")
            return

        self.step_finished.emit(step.get("index", self._index + 1), True, detail)
        if action == "estop":
            self.finished.emit(True, "急停已执行，后续步骤取消。")
            return

        self._index += 1
        delay = float(step.get("delay", 0.0) or 0.0)
        if delay < 0:
            delay = 0.0
        self._timer.start(max(0, int(delay * 1000)))

    def _apply(self, action: str, params: Dict[str, Any]) -> str:
        main = self.main
        if action == "set_speed":
            method = getattr(main, "ai_set_speed", None)
            if not callable(method):
                raise RuntimeError("主窗口未提供 ai_set_speed")
            method(params["speed"])
            return f"速度设为 {params['speed']}"

        if action == "set_direction":
            method = getattr(main, "ai_set_direction", None)
            if not callable(method):
                raise RuntimeError("主窗口未提供 ai_set_direction")
            method(params["dir"])
            return "方向设为前进" if params["dir"] == 1 else "方向设为后退"

        if action == "set_temperature":
            method = getattr(main, "ai_set_temperature", None)
            if not callable(method):
                raise RuntimeError("主窗口未提供 ai_set_temperature")
            method(params["value"])
            return f"已填入目标温度 {params['value']} ℃，需手动下发"

        if action == "set_frequency":
            method = getattr(main, "ai_set_frequency", None)
            if not callable(method):
                raise RuntimeError("主窗口未提供 ai_set_frequency")
            method(params["value"])
            return f"已填入频率 {params['value']} kHz，需手动下发"

        if action == "start_measurement":
            method = getattr(main, "ai_start_measurement", None)
            if not callable(method):
                raise RuntimeError("主窗口未提供 ai_start_measurement")
            method()
            self._measuring_started = True
            return "已开始测量"

        if action == "stop_measurement":
            method = getattr(main, "ai_stop_measurement", None)
            if not callable(method):
                raise RuntimeError("主窗口未提供 ai_stop_measurement")
            method()
            self._measuring_started = False
            return "已停止测量"

        if action == "estop":
            method = getattr(main, "ai_estop", None)
            if not callable(method):
                raise RuntimeError("主窗口未提供 ai_estop")
            method()
            self._measuring_started = False
            return "已执行急停"

        if action == "delay":
            return f"等待 {params.get('seconds', 0)} 秒"

        raise RuntimeError(f"未知动作：{action}")
