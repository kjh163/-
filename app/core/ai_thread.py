"""
AI 线程模块
集成 DeepSeek API（OpenAI 兼容接口）
"""

import base64
import json
import os
import threading
from pathlib import Path
from typing import Optional, Callable, List
from openai import OpenAI
from rag.manager import RAGManager

# DeepSeek API 配置（OpenAI 兼容接口）
# 密钥不写入仓库：优先读环境变量 DEEPSEEK_API_KEY，
# 其次读本地（已 gitignore 的）config/ai_key.txt。
BASE_URL = "https://api.deepseek.com"
MODEL_NAME = "deepseek-v4.1-flash"


def _load_api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    key_file = Path(__file__).resolve().parent.parent / "config" / "ai_key.txt"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    return ""


API_KEY = _load_api_key()


class AIThread:
    """AI 线程类"""

    def __init__(self):
        self.client: Optional[OpenAI] = None
        self.is_available = False
        self.conversation_history: List[dict] = []
        self.lock = threading.Lock()

        # RAG管理器（注入 LLM 调用能力，用于查询重写和上下文压缩）
        self.rag_manager = RAGManager(llm_call=self._llm_call_for_rag)

        # 回调函数
        self.on_token: Optional[Callable[[str], None]] = None
        self.on_complete: Optional[Callable[[str], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None
        self.on_plan_generated: Optional[Callable[[str], None]] = None

        # 初始化客户端
        self._init_client()

    def _init_client(self):
        """初始化 OpenAI 客户端"""
        try:
            self.client = OpenAI(base_url=BASE_URL, api_key=API_KEY)
            self.is_available = True

            # 设置系统提示词，成为声速测量实验专家
            system_prompt = """你是声速测量实验助手。回答要简洁直接，一两句话即可。每次对话开头会附赠当前实验状态。

## 操作指令
当用户要求执行操作时，回复末尾附加：
[PLAN_JSON]{"plan_name":"简述","steps":[{"action":"动作","params":{...},"delay":0.5,"description":"说明"}]}

可用 action:
- set_speed(speed:0-255) — 设置速度
- set_direction(dir:0=后退/1=前进) — 切换方向
- set_temperature(value:温度°C) — 设置温度
- set_frequency(value:频率kHz) — 设置频率
- set_correction(value:修正值) — 设置修正值
- set_init_reading(value:mm) — 设置初始读数(会归零当前位置)
- start_measurement — 开始测量
- stop_measurement — 停止测量
- estop — 急停
- reset — 复位
- find_min_point — 寻找极小值点
- prev_min_point — 上一个极小值点
- next_min_point — 下一个极小值点
- clear_data — 清空数据
- refresh_init — 恢复初始读数出厂设置
- generate_report — 生成实验报告
- delay(seconds:秒数) — 等待

多步计划示例：调温度→设频率→前进→开始测量→等5秒→停止
[PLAN_JSON]{"plan_name":"测温","steps":[{"action":"set_temperature","params":{"value":35},"delay":0.3,"description":"设置温度35°C"},{"action":"set_frequency","params":{"value":2.0},"delay":0.3,"description":"设置频率2kHz"},{"action":"set_direction","params":{"dir":1},"delay":0.3,"description":"前进"},{"action":"start_measurement","delay":0.5,"description":"开始测量"},{"action":"delay","params":{"seconds":5},"description":"测量5秒"},{"action":"stop_measurement","description":"停止"}]}

非操作问题不要生成 PLAN_JSON。

## 知识库
如果消息附带参考资料，直接引用其中的内容回答。不要标注来源标记，自然地融入回答即可。没有参考资料时用自己的知识。"""

            self.conversation_history = [{"role": "system", "content": system_prompt}]

        except ImportError:
            self.is_available = False
            if self.on_error:
                self.on_error("未安装 openai 库")
        except Exception as e:
            self.is_available = False
            if self.on_error:
                self.on_error(f"初始化失败: {str(e)}")

    def clear_history(self):
        """清空对话历史"""
        with self.lock:
            self.conversation_history.clear()

    def send_message(self, message: str, image_path: Optional[str] = None,
                     rag_context: str = "", use_rag: bool = True):
        """发送消息（流式输出）

        rag_context: 主线程预计算好的 RAG 上下文。RAG 检索（含 PyTorch/FAISS）
                     必须在主线程完成，否则 Windows 上 C 扩展会死锁/闪退。
        """
        if not self.is_available:
            if self.on_error:
                self.on_error("AI 服务不可用")
            return

        def _request():
            try:
                message_with_context = message
                if use_rag and rag_context:
                    message_with_context = f"{message}\n\n参考资料：\n{rag_context}"

                # 构建消息内容
                content = [{"type": "text", "text": message_with_context}]

                # 如果有图片，添加图片内容
                if image_path:
                    try:
                        with open(image_path, "rb") as f:
                            image_data = base64.b64encode(f.read()).decode()
                        # 根据图片扩展名确定类型
                        ext = image_path.lower().split(".")[-1]
                        mime_type = {
                            "jpg": "image/jpeg",
                            "jpeg": "image/jpeg",
                            "png": "image/png",
                            "gif": "image/gif",
                            "webp": "image/webp"
                        }.get(ext, "image/png")
                        content.append({
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime_type};base64,{image_data}"
                            }
                        })
                    except Exception as e:
                        if self.on_error:
                            self.on_error(f"图片读取失败: {str(e)}")
                        return

                # 添加到对话历史
                with self.lock:
                    self.conversation_history.append({
                        "role": "user",
                        "content": content
                    })

                # 流式请求参数（必须完全复制）
                response = self.client.chat.completions.create(
                    model=MODEL_NAME,
                    messages=self.conversation_history,
                    temperature=0.4,
                    top_p=0.8,
                    max_tokens=1024,
                    stream=True
                )

                full_response = ""
                for chunk in response:
                    try:
                        delta = chunk.choices[0].delta
                        if delta and delta.content:
                            token = delta.content
                            full_response += token
                            if self.on_token:
                                self.on_token(token)
                    except Exception:
                        continue

                # 添加助手回复到历史
                with self.lock:
                    self.conversation_history.append({
                        "role": "assistant",
                        "content": full_response
                    })

                if self.on_complete:
                    self.on_complete(full_response)

            except Exception as e:
                if self.on_error:
                    if "openai" in str(e).lower():
                        self.on_error("未安装 openai 库")
                    else:
                        self.on_error(f"API 调用失败: {str(e)}")

        thread = threading.Thread(target=_request, daemon=True)
        thread.start()

    def _llm_call_for_rag(self, system_prompt: str, user_prompt: str, max_tokens: int = 256) -> str:
        """供 RAGManager 和评分系统调用的轻量 LLM 接口。
        
        使用非流式调用，默认较小 token 限制。评分场景可传入 max_tokens=1024。
        """
        if not self.is_available or not self.client:
            return ""
        try:
            response = self.client.chat.completions.create(
                model=MODEL_NAME,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.1,
                top_p=0.9,
                max_tokens=max_tokens,
                stream=False
            )
            return response.choices[0].message.content or ""
        except Exception as e:
            print(f"[ai_thread] LLM call for RAG failed: {e}", file=sys.stderr, flush=True)
            return ""

    def generate_plan(self, command: str, data_context: str = ""):
        """生成操作计划"""
        if not self.is_available:
            if self.on_error:
                self.on_error("AI 服务不可用")
            return

        def _request():
            try:
                # 构建计划生成提示词
                context_section = f"\n\n当前实验数据:\n{data_context}" if data_context else ""

                plan_prompt = f"""你是一个声速测量实验的上位机控制系统。请根据以下用户指令和当前实验状态，生成一个 JSON 格式的操作计划。

用户指令: {command}{context_section}

请以 JSON 格式回复，包含以下字段：
{{
  "plan_name": "计划名称",
  "steps": [
    {{
      "action": "操作类型",
      "params": {{}},
      "delay": 0.5,
      "description": "操作描述"
    }}
  ]
}}

可用的操作类型：
- set_direction: 设置方向，params: {{"dir": 0或1}}（0=后退, 1=前进）
- set_speed: 设置速度，params: {{"speed": 0-255}}
- start_measurement: 开始测量（自动启动数据采集）
- stop_measurement: 停止测量
- estop: 急停（紧急停止电机）
- reset: 复位（电机回零）
- delay: 等待，params: {{"seconds": 秒数}}

delay 字段表示此步骤执行后的等待时间（秒），默认 0.5。

请根据当前实验数据状态，给出合理的操作建议。例如：
- 如果数据点不足，建议先调整位置再测量
- 如果声压波动大，建议降低速度
- 如果需要完整扫描，建议从头到尾匀速移动

请直接返回 JSON，不要有其他文字。"""

                # 非流式请求参数（必须完全复制）
                response = self.client.chat.completions.create(
                    model=MODEL_NAME,
                    messages=[{"role": "user", "content": plan_prompt}],
                    temperature=0.2,
                    top_p=0.8,
                    max_tokens=1024,
                    stream=False
                )

                plan_text = response.choices[0].message.content or ""

                # 尝试解析 JSON
                try:
                    # 清理可能的 markdown 代码块标记
                    if "```json" in plan_text:
                        plan_text = plan_text.split("```json")[1]
                        plan_text = plan_text.split("```")[0]
                    elif "```" in plan_text:
                        plan_text = plan_text.split("```")[1]
                        plan_text = plan_text.split("```")[0]

                    plan = json.loads(plan_text.strip())

                    if self.on_plan_generated:
                        self.on_plan_generated(json.dumps(plan, ensure_ascii=False, indent=2))

                except json.JSONDecodeError:
                    if self.on_plan_generated:
                        self.on_plan_generated(plan_text)

            except Exception as e:
                if self.on_error:
                    if "openai" in str(e).lower():
                        self.on_error("未安装 openai 库")
                    else:
                        self.on_error(f"API 调用失败: {str(e)}")

        thread = threading.Thread(target=_request, daemon=True)
        thread.start()
