"""DeepSeek（OpenAI 兼容）接口客户端。

只依赖 Python 标准库，避免给实验上位机增加额外安装负担。
默认使用 DeepSeek 的 OpenAI 兼容端点：
    https://api.deepseek.com/v1/chat/completions

API Key 读取优先级：
    1. 环境变量 DEEPSEEK_API_KEY
    2. config/deepseek.json
    3. config/deepseek_key.txt（只放一行 Key）
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-v4.1-flash"
DEFAULT_TEMPERATURE = 0.35
DEFAULT_MAX_TOKENS = 1400
DEFAULT_TIMEOUT = 60.0

from .storage import USER_ROOT as PROJECT_ROOT
CONFIG_PATH = PROJECT_ROOT / "config" / "deepseek.json"
LEGACY_KEY_PATH = PROJECT_ROOT / "config" / "deepseek_key.txt"

SUPPORTED_MODELS = [
    "deepseek-v4.1-flash",
    "deepseek-chat",
    "deepseek-reasoner",
]


class DeepSeekError(RuntimeError):
    """调用 DeepSeek 接口失败时抛出，message 可直接展示给用户。"""


class DeepSeekCancelled(DeepSeekError):
    """用户主动取消请求。"""


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def mask_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}…{key[-4:]}"


@dataclass
class DeepSeekConfig:
    """DeepSeek连接参数。source 只用于界面提示，不写入文件。"""

    api_key: str = ""
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    timeout: float = DEFAULT_TIMEOUT
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = DEFAULT_MAX_TOKENS
    prompt_dismissed: bool = False
    source: str = field(default="file", compare=False)

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "DeepSeekConfig":
        path = Path(path) if path is not None else CONFIG_PATH
        data = _read_json(path)
        key = str(data.get("api_key", "") or "").strip()
        source = "file"

        env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if env_key:
            key = env_key
            source = "env"
        elif not key and LEGACY_KEY_PATH.exists():
            try:
                key = LEGACY_KEY_PATH.read_text(encoding="utf-8").strip()
                if key:
                    source = "legacy_file"
            except OSError:
                pass

        base_url = str(data.get("base_url", "") or DEFAULT_BASE_URL).strip()
        model = str(data.get("model", "") or DEFAULT_MODEL).strip()
        try:
            timeout = float(data.get("timeout", DEFAULT_TIMEOUT))
        except (TypeError, ValueError):
            timeout = DEFAULT_TIMEOUT
        try:
            temperature = float(data.get("temperature", DEFAULT_TEMPERATURE))
        except (TypeError, ValueError):
            temperature = DEFAULT_TEMPERATURE
        try:
            max_tokens = int(data.get("max_tokens", DEFAULT_MAX_TOKENS))
        except (TypeError, ValueError):
            max_tokens = DEFAULT_MAX_TOKENS

        return cls(
            api_key=key,
            base_url=base_url.rstrip("/"),
            model=model,
            timeout=max(5.0, min(timeout, 300.0)),
            temperature=max(0.0, min(temperature, 1.5)),
            max_tokens=max(64, min(max_tokens, 8192)),
            prompt_dismissed=bool(data.get("prompt_dismissed", False)),
            source=source,
        )

    def save(self, path: Optional[Path] = None) -> None:
        path = Path(path) if path is not None else CONFIG_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "api_key": self.api_key,
            "base_url": self.base_url,
            "model": self.model,
            "timeout": self.timeout,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "prompt_dismissed": self.prompt_dismissed,
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    @property
    def needs_key_prompt(self) -> bool:
        """首次使用且未点过“不再提示”时，返回 True。"""
        return not self.api_key and not self.prompt_dismissed

    def public_dict(self) -> Dict[str, Any]:
        return {
            "base_url": self.base_url,
            "model": self.model,
            "timeout": self.timeout,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "key": mask_key(self.api_key),
            "key_source": self.source,
        }


class DeepSeekClient:
    """同步调用客户端。UI 层应把它放到后台线程里执行。"""

    def __init__(self, config: DeepSeekConfig):
        self.config = config
        self._cancel = threading.Event()

    # ── 生命周期 ────────────────────────────────────────────────
    def cancel(self) -> None:
        self._cancel.set()

    def _reset_cancel(self) -> None:
        self._cancel.clear()

    # ── 请求构造 ────────────────────────────────────────────────
    def _endpoint(self) -> str:
        base = (self.config.base_url or DEFAULT_BASE_URL).rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"

    def _payload(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        stream: bool = False,
    ) -> Dict[str, Any]:
        return {
            "model": self.config.model,
            "messages": messages,
            "temperature": (
                self.config.temperature if temperature is None else float(temperature)
            ),
            "max_tokens": int(
                self.config.max_tokens if max_tokens is None else max_tokens
            ),
            "stream": bool(stream),
        }

    def _http_error(self, exc: urllib.error.HTTPError) -> DeepSeekError:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        detail = ""
        try:
            data = json.loads(body)
            detail = (
                data.get("error", {}).get("message")
                or data.get("message")
                or ""
            )
        except Exception:
            detail = body.strip()[:300]

        if exc.code in (401, 403):
            msg = "API Key 无效或没有该模型的权限，请在“AI 设置”中检查 Key。"
        elif exc.code == 402:
            msg = "账户余额不足（402），请充值或更换 API Key。"
        elif exc.code == 429:
            msg = "请求过于频繁或额度不足（429），请稍后再试或检查账户额度。"
        elif exc.code == 404:
            msg = "接口地址或模型不存在（404），请检查 Base URL 与模型名。"
        elif exc.code == 400:
            msg = "请求参数被拒绝（400），请检查模型名/上下文长度。"
        else:
            msg = f"DeepSeek 接口返回 HTTP {exc.code}。"
        if detail:
            msg += f"\n服务端信息：{detail}"
        return DeepSeekError(msg)

    # ── 公开调用 ────────────────────────────────────────────────
    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        on_delta=None,
    ) -> Tuple[str, Dict[str, Any]]:
        """返回 (文本, 元信息)。失败抛 DeepSeekError。"""
        if not self.config.api_key:
            raise DeepSeekError("未配置 DeepSeek API Key。请点击“AI 设置”填写。")
        if not messages:
            raise DeepSeekError("消息为空。")

        self._reset_cancel()
        payload = self._payload(
            messages, temperature=temperature, max_tokens=max_tokens, stream=on_delta is not None
        )
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self._endpoint(),
            data=data,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "sound-speed-lab/1.0",
            },
        )

        started = time.time()
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                if on_delta and resp.headers.get_content_type() == "text/event-stream":
                    return self._read_stream(resp, started, on_delta)
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from exc
        except DeepSeekError:
            raise
        except (socket.timeout, TimeoutError) as exc:
            raise DeepSeekError(
                f"请求超时（{self.config.timeout:.0f}s）。网络不稳定或模型响应较慢。"
            ) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise DeepSeekError(f"无法连接 DeepSeek 接口：{reason}") from exc
        except ssl.SSLError as exc:
            raise DeepSeekError(f"TLS/证书错误：{exc}") from exc
        except Exception as exc:
            if self._cancel.is_set():
                raise DeepSeekCancelled("请求已取消。") from exc
            raise DeepSeekError(f"调用 DeepSeek 失败：{exc}") from exc

        if self._cancel.is_set():
            raise DeepSeekCancelled("请求已取消。")

        try:
            result = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError as exc:
            raise DeepSeekError("DeepSeek 返回了无法解析的内容（非 JSON）。") from exc

        choices = result.get("choices") or []
        if not choices:
            err = result.get("error") or {}
            raise DeepSeekError(
                "DeepSeek 没有返回候选结果。"
                + (f"\n服务端信息：{err.get('message')}" if err.get("message") else "")
            )

        message = choices[0].get("message") or {}
        content = message.get("content", "")
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict):
                    parts.append(str(part.get("text", "")))
                else:
                    parts.append(str(part))
            content = "".join(parts)
        content = str(content or "").strip()
        if not content:
            raise DeepSeekError("模型返回了空文本，请重试或换一个模型。")

        meta = {
            "model": result.get("model", self.config.model),
            "usage": result.get("usage") or {},
            "latency_ms": int((time.time() - started) * 1000),
            "request_id": result.get("id", ""),
        }
        return content, meta

    def _read_stream(self, response, started, on_delta):
        parts = []
        meta = {"model": self.config.model, "usage": {}}
        complete = False
        for line in response:
            if self._cancel.is_set():
                raise DeepSeekCancelled("请求已取消。")
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                complete = True
                break
            if not data:
                continue
            event = json.loads(data)
            if event.get("error"):
                raise DeepSeekError("生成中断，请检查服务状态后重试。")
            if event.get("usage"):
                meta["usage"] = event["usage"]
            if not event.get("choices"):
                continue
            choice = event["choices"][0]
            delta = (choice.get("delta") or {}).get("content")
            if delta:
                parts.append(delta)
                on_delta(delta)
            if choice.get("finish_reason") == "length":
                raise DeepSeekError("回复过长，建议缩小提问范围。")
        if not complete or not parts:
            raise DeepSeekError("未收到完整回复，请重试。")
        meta["latency_ms"] = int((time.time() - started) * 1000)
        return "".join(parts).strip(), meta

    def test_connection(self) -> Tuple[str, Dict[str, Any]]:
        """最小化连通性测试，不进入正式对话。"""
        return self.chat(
            [
                {
                    "role": "system",
                    "content": "你是接口连通性测试助手，只回复“OK”。",
                },
                {"role": "user", "content": "请回复 OK"},
            ],
            temperature=0.0,
            max_tokens=16,
        )
