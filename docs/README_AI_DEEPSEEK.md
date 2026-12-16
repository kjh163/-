# DeepSeek AI 实验助手：接入说明与论文素材

本文的源码路径和命令以 `app/` 为起点，请先在项目根目录执行 `cd app`。

本文档对应 `core/ai_assistant.py` 及其配套模块，说明如何把 DeepSeek 的 OpenAI 兼容接口接入声速测量上位机，以及如何把这一部分整理成论文中的“方法 / 系统实现 / 实验评估”章节。

## 1. 目标与边界

**目标**：让 AI 成为实验的“观察者 + 规划者”，而不是实时控制器。

- 观察：读取当前串口/信号源状态、温度、频率、幅值、位移、曲线抽样、拟合结果和最近数据组。
- 解释：分析波形质量、误差来源、下一步操作、实验小结。
- 规划：输出结构化 `[PLAN_JSON]`，由上位机校验后执行。
- 可追溯：每次问答、计划、执行步骤写入 JSONL 日志，便于论文复现。

**边界**：

- AI 不直接生成十六进制串口帧，也不直接写串口。
- 涉及电机运动/测量的计划必须经过人工确认。
- 无串口时拒绝“开始测量”；500 mm 软件限位在 `ai_set_direction` 中仍然生效。
- 实时闭环（PID、循迹、急停）不经过大模型，仍由本地代码完成。

## 2. 总体架构

```text
┌─────────────────────────────┐
│ 主窗口 PreviewWindow         │
│  · 串口/信号源/温控/拟合状态  │
│  · ai_* 动作适配方法          │
└──────────────┬──────────────┘
               │ build_context()
┌──────────────▼──────────────┐
│ ai_context.py                │
│  实验快照 → 中文提示词        │
└──────────────┬──────────────┘
               │ messages
┌──────────────▼──────────────┐
│ deepseek_client.py           │
│  DeepSeek OpenAI 兼容接口    │
│  deepseek-v4.1-flash / 流式 │
└──────────────┬──────────────┘
               │ 自然语言 + [PLAN_JSON]
┌──────────────▼──────────────┐
│ ai_plan.py                   │
│  提取 → 白名单校验 → 计划表   │
└──────────────┬──────────────┘
               │ 人工确认
┌──────────────▼──────────────┐
│ PlanExecutor（QTimer）        │
│  set_speed / set_direction …  │
└──────────────┬──────────────┘
               │ ai_* 方法
┌──────────────▼──────────────┐
│ 串口协议 / 信号源 / 温控      │
└─────────────────────────────┘
```

这种分层的关键点是：**大模型只输出意图（JSON），不输出字节流**。协议帧仍由 `build_tx_frame()` 构造，校验和、字节序、限位都由本地代码保证。

## 3. DeepSeek API 接入

### 3.1 端点与模型

- Base URL：`https://api.deepseek.com/v1`
- 对话端点：`POST /chat/completions`
- 默认模型：`deepseek-v4.1-flash`（可在设置中改为 `deepseek-chat` 或 `deepseek-reasoner`）
- 鉴权：`Authorization: Bearer $DEEPSEEK_API_KEY`

请求体示例：

```json
{
  "model": "deepseek-v4.1-flash",
  "messages": [
    {"role": "system", "content": "你是声速测量实验助手……"},
    {"role": "user", "content": "分析当前波形"}
  ],
  "temperature": 0.3,
  "max_tokens": 1200
}
```

### 3.2 配置方式

方式一（推荐，不落盘）：

```powershell
$env:DEEPSEEK_API_KEY = "sk-你的DeepSeekKey"
python run.py
```

也可以在助手窗口点击「连接 AI」，填写自己的 Key 并保存。未配置时可用「核对读数」完成本地计算。
如果暂时不填，可勾选“不再提示，稍后在「AI 设置」中填写”，下次打开不会重复弹窗；之后从助手右上角「AI 设置」补填。
设置窗口也支持填 Key / Base URL / 模型，保存到 `config/deepseek.json`（已加入 `.gitignore`）。

优先级为 `DEEPSEEK_API_KEY` > `config/deepseek.json` > `config/deepseek_key.txt`。旧的 `config/qwen.json` 不再读取。
`config/deepseek.json` 里的 `prompt_dismissed` 记录用户是否选择过“不再提示”。

### 3.3 为什么不用 openai SDK

`deepseek_client.py` 只用 Python 标准库 `urllib.request`，原因：

- 项目目标运行环境（Python 3.10/3.13）不一定装 `openai`；
- 减少依赖，打包体积小；
- 请求/响应结构简单，便于在论文中说明“模型只负责生成文本与 JSON”。

## 4. 实验上下文注入

`build_context(main)` 生成的字段（节选）：

```json
{
  "serial_connected": true,
  "signal_connected": true,
  "is_measuring": false,
  "temperature_target_c": 35.0,
  "temperature_current_c": 34.6,
  "frequency_khz": 2.0,
  "amplitude_vpp": 20.0,
  "speed": 120,
  "direction": "前进",
  "position_mm": 123.4,
  "point_count": 68,
  "curve_samples": [{"x_mm": 0.0, "voice_db": -18.2}, "…"],
  "fit": {
    "wavelength_cm": 17.2,
    "v_fit_mps": 344.0,
    "v_theory_mps": 349.5,
    "error_percent": 1.57,
    "source": "model"
  },
  "recent_groups": ["…"]
}
```

提示词里明确要求：

- 只基于快照回答，不编造未测量的数据；
- 区分“测量值 / 拟合值 / 理论值”；
- 误差分析按影响大小排序；
- 需要控制设备时输出 `[PLAN_JSON]`，不要输出十六进制帧。

## 5. 计划协议与安全

### 5.1 动作白名单

| action | 参数 | 说明 |
|---|---|---|
| `set_speed` | `speed` 0–255 | 速度档位 |
| `set_direction` | `dir` 0/1 | 0 后退，1 前进 |
| `set_temperature` | `value` 0–100 ℃ | 填写目标温度，手动下发整数设定值 |
| `set_frequency` | `value` 0.001–100000 kHz | 填写频率，AT 信号源手动下发上限为 65.535 kHz |
| `start_measurement` | — | 需要串口已连接 |
| `stop_measurement` | — | 停止并保留数据 |
| `estop` | — | 急停，后续步骤取消 |
| `delay` | `seconds` 0–180 | 等待 |

校验规则：最多 20 步、总等待 ≤180 s、参数范围检查、动作必须在白名单内。任何一条不通过，整份计划被拦截，不执行。

### 5.2 计划示例

```json
{
  "plan_name": "升温到 35℃ 并测量",
  "summary": "先升温稳定，再启动测量 5 秒",
  "steps": [
    {"action": "set_temperature", "params": {"value": 35}, "delay": 3, "description": "升温"},
    {"action": "start_measurement", "params": {}, "delay": 5, "description": "测量"},
    {"action": "stop_measurement", "params": {}, "delay": 0, "description": "停止"}
  ]
}
```

### 5.3 执行安全

1. 解析出计划后先显示计划表，不自动执行；
2. 用户点“确认并执行”后弹出二次确认，列出前 10 步和运动风险；
3. 含 `start_measurement` 时检查串口连接；
4. 任一步抛异常 → 记录失败 → 若已开始测量则自动急停；
5. 执行中可“放弃计划”，窗口关闭也会取消并急停；
6. AI 不接触原始帧，500 mm 限位、校验和、急停帧仍由原有代码保证。

## 6. 日志与可复现性

每次打开助手创建一个会话文件：

```text
data/ai_sessions/session_20261209_213000.jsonl
```

记录事件：

- `session_start` / `session_end`
- `config_loaded` / `config_changed`（Key 只记录掩码）
- `user_message`（含上下文快照、模型、轮数）
- `assistant_message`（含原文、usage、计划、校验错误）
- `plan_generated` / `plan_approved` / `plan_rejected`
- `plan_step_started` / `plan_step_finished`
- `plan_finished`

这些日志可以直接用于论文中的“交互轮数、计划通过率、人工干预次数、端到端延迟”等指标。

## 7. 论文写法建议

### 7.1 研究问题

> 在声速测量这类需要硬件操作、且存在安全边界的物理实验中，LLM 应放在控制回路的什么位置，才能在提升实验效率的同时保证可解释性与安全性？

### 7.2 方法章节结构

1. **系统总体架构**：实时控制层（串口/信号源/温控）+ 认知层（LLM）+ 安全层（白名单/确认/急停）。
2. **状态表示**：实验快照 schema，为什么只注入抽样曲线而不是全量数据（token 成本/隐私/实时性）。
3. **工具调用**：`[PLAN_JSON]` 协议、动作白名单、参数约束、计划执行器。
4. **安全机制**：人工确认、串口前置条件、失败急停、限位保护。
5. **可追溯性**：JSONL 日志与可复现实验配置。

### 7.3 实验评估指标

| 指标 | 定义 | 采集方式 |
|---|---|---|
| 计划有效率 | 通过 `validate_plan` 的计划 / 总生成计划 | 日志 `plan_errors` |
| 任务成功率 | 人工判定完成实验目标的比例 | 实验记录 |
| 端到端延迟 | 发送问题到收到回答的 ms | `meta.latency_ms` |
| Token 成本 | 每次请求 prompt/completion tokens | `usage` |
| 人工干预次数 | 用户修改/放弃计划的次数 | `plan_rejected` / 编辑记录 |
| 安全性 | 越界/未连接/无确认执行次数（应为 0） | 日志 + 代码审计 |
| 解释质量 | 教师按 1–5 分评分（准确性/完整性/可操作性） | 问卷 |

### 7.4 消融实验

- **无上下文**：只给系统提示词，不给实验快照 → 观察回答是否空泛/编造。
- **有上下文、无计划校验**：允许模型直接给动作 → 观察越界/危险计划比例。
- **有上下文 + 校验 + 人工确认**：完整系统 → 计划有效率、任务成功率、干预次数。
- **模型对比**：`deepseek-v4.1-flash` 与 `deepseek-chat` / `deepseek-reasoner` 的延迟/成本/质量。
- **提示词对比**：是否要求“先分析再给计划”、是否要求“引用具体数值”。

### 7.5 可写的贡献点

1. 提出“实时控制层 / 认知层 / 安全层”三层解耦的 LLM 实验助手架构。
2. 设计面向物理实验的状态快照与 `[PLAN_JSON]` 工具协议，使 LLM 不直接接触硬件字节流。
3. 给出可复现的日志与评估指标，验证 LLM 在实验教学中的可用性与边界。
4. 讨论“LLM 作为实验规划者而非实时控制器”的设计原则。

### 7.6 局限性

- 单校、小样本、特定实验装置，外部效度有限；
- 模型输出存在随机性，需要多次重复取均值；
- 语音/视觉等多模态信息尚未接入；
- 计划执行依赖串口/信号源真实连接，离线只能验证解析与安全逻辑。

## 8. 运行与测试

```powershell
# 启动
python run.py

# 离线测试（不需要 Key；用 miniconda 的 Python 3.13）
$env:QT_QPA_PLATFORM = "offscreen"
D:\DevTools\miniconda3\python.exe tests\test_ai_offline.py
```

测试覆盖：计划校验/提取、上下文构建、DeepSeek 客户端 200/401/缺 Key、助手窗口计划表冒烟。

## 9. 文件清单

| 文件 | 作用 |
|---|---|
| `core/deepseek_client.py` | DeepSeek 配置、HTTP 客户端、错误映射 |
| `core/ai_context.py` | 实验快照构建与提示词格式化 |
| `core/ai_plan.py` | 计划解析、白名单校验、QTimer 执行器 |
| `core/ai_logger.py` | JSONL 会话日志 |
| `core/ai_assistant.py` | AI 助手对话框、设置、聊天、计划卡片 |
| `core/main_window.py` | 顶栏入口与 `ai_*` 动作适配 |
| `tests/test_ai_offline.py` | 离线测试 |
