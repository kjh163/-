# 声速测量实验上位机

基于 PyQt5 的大学物理实验桌面应用，用于声速测量实验。通过串口与超声波收发装置通信，实时采集距离-声压数据，拟合余弦波形计算波长和声速，并提供 AI 智能分析助手和实验报告生成功能。

![声速测量工作区，显示实测波形和两张极值读数表](docs/assets/measurement-workspace.png)

## Windows 64 位单文件版

从微信、QQ 或压缩包收到软件时，先将 **声速测量实验.exe** 保存到桌面或下载文件夹，再双击打开。首次启动请等几秒。登录页可注册自己的账号，详见[使用说明](app/packaging/使用说明.txt)。

- **发给别人只需传这一个 EXE**。不需要安装 Python，也不用携带源码、模型或其他文件夹。启动时优先解包到 Windows 临时目录，如果无法写入，依次尝试当前用户的本地应用数据目录及 EXE 所在目录。正常退出后自动清理。请预留约 300 MB 可用空间。
- 账户、设置和助手会话默认保存在 `%LOCALAPPDATA%\声速测量实验`。该位置不可写时使用程序旁的「本机数据」。从旧版升级时，若原程序旁有「本机数据」，请关闭旧版并把这个文件夹和新版 EXE 放在一起。不要转发这个文件夹。
- 实验记录默认存入 Windows「文档」下的「声速测量实验」。若无法写入，改用本机数据目录下的「实验记录」。将鼠标停在「记录整组数据」上可查看实际路径。
- 单文件版支持采集、常规波形分析、极值读数、Excel、报告和助手。在线对话需要自行配置密钥。可选的 PyTorch 模型和旧版知识库仅供源码使用。

## 定位与离线模拟

- 安装依赖后双击根目录的“启动软件.bat”。脚本优先使用项目内的 `.venv`，否则使用 PATH 中的 Python。旧版 EXE 不会随源码更新。
- 没有硬件时运行 `python tools/sim_devices.py`，在模拟窗口连接 SIM-CART、SIM-TEMP 和 SIM-SIG。运行 `python tools/sim_devices.py --auto` 可自动验证采集、换向、温控、信号源、拟合和定位。两种模式都可从 tools 中相应的批处理启动。
- 普通测量兼容原 0x01 上报（9 字节，按时间、速度和修正系数估距）。0x02 上报为 13 字节，在原声压和时间后增加 4 字节小端有符号相对位移，每计数 0.1 mm。每次启动测量或定位时下位机须从零累计，连续换向时保留本轮位移。
- 定位前先核对物理位置、初始读数及位移换算，确认固件支持 0x04 和 0x02。目标为含初始读数的显示坐标，范围从初始读数至 500 mm。选择非零速度，输入目标后点“移动”。例如当前位置 60 mm、目标 120 mm 时发送 +600 计数。下行格式为 `AA 55 04 位移(4字节小端有符号) 速度 校验 0D`，校验取除校验位以外所有字节和的低 8 位。
- 定位不采集实验数据。到位后当前位置成为新起点，如需回到更低坐标，先重新核准初始读数。定位时仅接受 0x02 位置反馈，1.5 秒未收到则请求急停，不重设起点。断线时软件无法保证指令送达，请保留下位机限位和独立停机保护。

## 从源码启动和打包

从项目根目录运行以下命令。使用 Python 3.10 及以上版本，完整依赖见 [app/requirements.txt](app/requirements.txt)。

```powershell
python -m pip install -r app/requirements.txt
python run.py
```

在 Windows 64 位系统构建独立版需要 Python 3.12 及以上、Git 和 Visual Studio 的「使用 C++ 的桌面开发」组件。首次打包会下载并校验 PyInstaller 源码，在项目内编译支持临时目录回退的启动程序。生成的 `dist/声速测量实验.exe` 可单独复制和分发。

```powershell
python -m pip install pyinstaller==6.21.0
python app/packaging/build_windows.py
```

### 连接设备

左侧按设备分别选择串口，再点「连接」。已占用的端口会从其他下拉框中移除。程序每两秒更新端口列表，重新插入后需手动连接。

| 分区 | 通信方式 | 连接判据 |
|---|---|---|
| 小车连接 | 115200，上报 9 或 13 字节 | 打开串口显示「等待数据」，收到首个有效数据帧后显示「已连接」 |
| 温度控制 | YH6，19200，Modbus RTU，地址 1 | 读取当前温度并校验应答，按仪表分辨率 1 ℃ 解释 |
| 信号调节 | AT 信号源，9600 | 收到完整的 OK 应答 |

「初始读数」单独设置起点，默认 60.0 mm。「恢复」将当前位置设为起点，保留历史读数。

连接、导入 CSV 和 AI 填写参数均不会改变设备设定。核对温控表分辨率、端口和参数后，点击对应的「下发」按钮设置目标温度或频率。幅值在信号源面板上调节，软件只记录数值。断开串口后仪表可继续按原设定运行。

登录阶段只加载界面和账户模块，首次绘制平滑曲线、查找极值、打开实验报告或执行模型预测时再加载相应依赖。

## 项目结构

```text
项目根目录/
├── 声速测量实验.exe           # 本地生成，单独分发
├── 本机数据/                 # 系统目录不可写时生成，仅限本机
├── run.py                    # 兼容原来的源码启动命令
├── README.md
├── docs/                     # 使用资料、标准数据图像与开发文档
└── app/                      # 源码、资源、依赖和测试
```

以下源码路径和模块命令均相对于 `app/` 目录。开发和测试时可先执行 `cd app`。

```text
app/
├── run.py                    # 登录和主窗口
├── requirements.txt          # Python 依赖
├── packaging/                # 打包配置、图标与使用说明
├── core/                     # 核心模块
│   ├── main_window.py        # 主窗口 UI（串口/波形图/控制面板/AI助手入口）
│   ├── measurements.py       # 波形读取、极值检测与数据组计算
│   ├── fitting_thread.py     # 余弦波形拟合（峰谷检测+周期估算+模板匹配）
│   ├── ai_assistant.py       # DeepSeek AI 实验助手对话框（新）
│   ├── deepseek_client.py    # DeepSeek OpenAI 兼容客户端（标准库）
│   ├── ai_context.py         # 实验状态 → 提示词上下文
│   ├── ai_plan.py            # PLAN_JSON 解析、白名单校验与执行器
│   ├── ai_logger.py          # AI 会话 JSONL 日志
│   ├── ai_thread.py          # 旧版 AI 线程（DeepSeek/RAG，未启用）
│   ├── serial_protocol.py    # 小车串口通信协议（测量、定位、急停）
│   ├── device_serial.py      # 温控表和信号源的独立串口通信
│   ├── login_dialog.py       # 登录对话框
│   ├── user_manager.py       # 用户管理（SHA256 密码）
│   ├── theme.py              # 深色主题样式表
│   └── eval.py               # 评估（预留）
│
├── instrument/               # 【信号源后台服务】（无 Qt 依赖，可嵌入）
│   ├── rigol.py              # RIGOL DG800 驱动（pyvisa/VISA + SCPI）
│   ├── service.py            # 无窗口后台服务（TCP + JSON 行协议）
│   ├── client.py             # 线程安全的本地客户端
│   ├── launcher.py           # 程序内无窗口启动/复用（ensure_service 等）
│   └── __main__.py           # 入口：python -m instrument
│
├── collect/                  # 【原始实验数据】
│   ├── *.csv                 # 36 个 CSV 文件，记录距离(cm)/声压(dB)/时间(s)
│   │                         # 命名规则: {序号}-{行程}s-{温度}t-{频率}khz-{电压}v.csv
│   │                         #   例: 2-60s-30t-2khz-20v.csv
│   │                         #   含义: #2, 行程60mm, 30°C, 2.0kHz, 20V
│   │                         # 覆盖: 1.0~3.0kHz, 30~50°C, 多种行程
│   └── *.png                 # 测试可视化结果图
│
├── config/                   # 【配置与模型文件】
│   ├── app.json              # 应用配置（修正值 0.00857）
│   ├── users.json            # 用户账号密码（SHA256）
│   ├── auto_login.json       # 自动登录状态
│   ├── rag.json              # RAG 设置（嵌入模型/分段大小/TopK）
│   ├── rag_documents.json    # RAG 已索引文档列表
│   ├── fit_model.json        # 频率-周期校准模型
│   ├── conditional_cnn.pt    # 条件 CNN 模型（温度+频率→波形形状）
│   ├── conditional_cnn_meta.json
│   ├── halfwave_cnn.pt       # 旧版 CNN 半波拟合模型
│   ├── halfwave_dataset.json # CNN 训练数据集
│   └── wave_template_*.json  # 各频率波形模板（1.0/1.5/2.0/2.5/3.0 kHz）
│                              #   100 点归一化上升半周期 (0→1)
│
├── waveform_model/           # 【波形建模模块】
│   ├── manager.py            # 波形模型管理器（频率+温度→波形参数）
│   ├── cnn_fitter.py         # 1D-CNN 半波拟合器
│   ├── conditional_cnn.py    # 条件 CNN（温度+频率→半波形状）
│   ├── data_pipeline.py      # 数据预处理（谷底检测/折叠/镜像/插值）
│   ├── build_dataset.py      # 从 collect/*.csv 构建训练数据集
│   └── ui.py                 # 波形模型管理界面
│
├── experiment_report/        # 【实验报告模块】
│   ├── __init__.py
│   └── ui.py                 # 多标签页报告对话框（学生信息/原理/器材/数据/结果/结论/评分）
│
├── rag/                      # 【RAG 检索增强生成模块】
│   ├── manager.py            # RAG 管理器（搜索/添加文档/重建索引）
│   ├── embedding.py          # 本地嵌入服务（sentence-transformers）
│   ├── vector_store.py       # FAISS 向量存储
│   ├── document_processor.py # 文档解析（PDF/JSONL）
│   └── ui.py                 # RAG 管理界面
│
├── dataset/                  # 【知识库数据集】
│   └── sft_data.jsonl        # 声速测量理论 QA 对（理想气体公式/驻波法/相位法等）
│
├── data/                     # 【运行时数据】
│   ├── huggingface_cache/    # HuggingFace 模型离线缓存
│   ├── pip_cache/            # Pip 包缓存
│   ├── rag_index.faiss       # FAISS 向量索引
│   ├── rag_index.pkl         # 文档块元数据
│   └── rag_index.cache.pkl   # 嵌入缓存
│
├── tests/                    # 【测试脚本】
│   ├── test_fit_accuracy*.py # 拟合精度测试
│   ├── test_interpolation.py # 频率插值测试
│   ├── test_bulk_interp.py   # 全频段批量插值测试
│   ├── test_random_crop.py   # 随机裁剪鲁棒性测试
│   ├── test_short_segment.py # 短数据段外推测试
│   ├── visualize_fit.py      # 拟合效果可视化
│   ├── visualize_interp.py   # 插值效果可视化
│   └── test_document_processor.py / test_faiss_vector_store.py / ...
│
├── test_data/                # 【测试数据】
│   ├── test.jsonl            # RAG 文档处理测试数据
│   └── fit_accuracy_v2.json  # 拟合精度基准结果
│
├── login_assets/             # 【登录界面素材】（图片资源）
└── models/                   # 【模型存储】（预留）
```

## 核心功能

### 1. 实时波形采集与拟合

- 串口接收距离-声压数据，实时绘制曲线
- 自动检测峰谷，计算周期和波长
- 三层拟合回退链：**波形模板 → 条件CNN → 堆叠模板 → 余弦拟合**
- 支持任意频率插值（1.5~2.5kHz 范围内线性插值已知模板）
- 温度通过声速公式 `v = 331.3 + 0.606×T` 影响周期

### 2. AI 实验助手

- 顶栏「AI 实验助手」按钮打开独立对话框，不阻塞主界面启动
- 基于 DeepSeek `deepseek-v4.1-flash`（OpenAI 兼容接口），只需配置 API Key
- 左侧实时显示目标温度、实测温度、频率、采样点和极值数。「核对读数」直接根据两张表逐行计算，无需联网或密钥。
- 通过「连接 AI」或「AI 设置」配置服务。常用问题先填入输入框，发送时附上实验摘要和读数。支持流式回复、停止、重试和复制结果。
- 设备计划独立显示，必须先确认。未包含停止动作的测量计划会被拦截，温度和频率需要手动下发。

![实验助手本地核对读数](docs/assets/assistant.png)
- 自然语言分析：波形质量、误差来源、下一步操作、实验小结
- 生成 `[PLAN_JSON]` 控制计划，白名单动作 + 人工确认 + 失败自动急停；AI 不直接拼接十六进制帧
- 可选“执行计划”，按步骤调用主窗口 `ai_*` 适配方法；无串口时拒绝开始测量
- 会话日志写入 `data/ai_sessions/*.jsonl`（不含 API Key），可用于论文中的交互记录与可复现实验

**配置 API Key（二选一）**

```powershell
# 方式一：环境变量（推荐，不落盘）
$env:DEEPSEEK_API_KEY = "sk-你的DeepSeekKey"
python run.py
```

或在 AI 助手窗口点「AI 设置」，填写 Key、Base URL、模型；保存到 `config/deepseek.json`（已加入 .gitignore）。
默认 Base URL：`https://api.deepseek.com/v1`；默认模型：`deepseek-v4.1-flash`。

> 旧的 `config/qwen.json` 不再读取，请改用 `DEEPSEEK_API_KEY` 或 `config/deepseek.json`。

> 旧版 `core/ai_thread.py` 的 DeepSeek/RAG 链路未接入主界面，保留仅作参考；新功能不依赖 RAG、PyTorch 或 openai 包。

### 3. 实验报告与评分

- 7 标签页完整报告：学生信息/原理/器材/数据/结果/结论/评分
- 报告按实验目的与原理（20 分）、器材认识（20 分）、实验数据（20 分）、实验结果（25 分）、实验结论与分析（15 分）计算总分。打开报告只预填实际参数和可计算的结果，评分并导出时重新核算。
- 操作规范另计 100 分，扣分明细在实验分析中单独列出。
  1. 初始读数错误 -5分/次
  2. 波形与标准不匹配 -5分
  3. 极小值点偏离 >10mm -5分
  4. 声速误差 >1m/s -5分
  5. 温度/频率变更 <5次 → 不及格
  6. 未使用「初始读数」中的「恢复」按钮恢复初始读数 -20分
- 综合分析区：拟合数据 + 操作评分 + 改进建议

### 4. 实验数据处理（按频率出六幅图）

- **入口**：顶栏「实验数据处理」按钮，点开独立一页
- **数据来源**：主界面「记录整组数据」/「导入数据组」累积的数据组（含温度、频率、实验声速）
- **输出 6 幅图**（每个频率 2 幅，如 2.0 / 2.5 / 3.0 kHz 共 6 幅），同一页**放大单列**显示、可上下滚动：
  - **温度-声速图**：横轴温度(℃)、纵轴实验声速(m/s)，散点 + 线性拟合（附拟合方程与 R²）
  - **频率-声速图**：横轴频率(kHz)、纵轴实验声速(m/s)，该频率各温度的点 + 平均值参考线
- 支持「导出全部图片(PNG)」，一键把 6 幅图保存到指定文件夹

### 5. 极小值与极大值读数

- 图中圆点代表原始采样值。连线按采样顺序使用保形三次插值（PCHIP），仅改善显示，极值检测、波长、声速和导出仍使用原始数据。
- 导入波形后可点「显示全部」跳过回放。回放结束、停止测量或中途急停时，曲线用蓝色 ▼ 标出极小值，琥珀色 ▲ 标出极大值。
- 两表同一行对应同一次测量，各按位置从小到大取前 4 个点，单位为 mm（距离 cm × 10 + 初始读数）。不足 4 个时保留空白。双击可修改，平均值按列计算并忽略空白。
- 最多保留 6 次测量，填满后不覆盖。鼠标停在行标题上可查看温度和频率。新波形会保留此前的读数，「清空波形与读数」会清空两表，已保存的数据组保留。
- 「记录整组数据」保存相同实验条件下的平均读数到 `data/experiment_data.xlsx`。波长按相邻极小值平均间距的两倍计算，极大值独立保存。
- 「处理数据组」可逐行计算，也可查看已记录或导入的数据组。导出的 CSV 含两类极值，兼容原有仅含极小值的文件。报告内点「导入数据」可载入最新一组。

### 6. 用户管理

- 登录/注册/修改密码
- SHA256 密码哈希
- 自动登录（记住我）

### 7. 信号源后台服务（无窗口，可嵌入，替代 Ultra Sigma）

`instrument/` 是一个不依赖 Qt 的独立包，直接用 pyvisa/VISA + SCPI 控制 RIGOL
DG800 系列信号发生器（USB/USBTMC 或网口），并以**无窗口后台进程**常驻运行，
对外提供本地接口：

- **启动**：`python -m instrument`（默认监听 `127.0.0.1:52700`，启动即自动扫描并连接）
- **接口**：TCP + JSON 行协议，每行一个请求/响应；调用方可用任意语言实现
- **调用**：`instrument/client.py` 的 `SignalServiceClient`（线程安全），或用脚本直接发 JSON

```python
from instrument.client import SignalServiceClient

with SignalServiceClient() as sg:          # 端口默认 52700
    sg.apply(freq_hz=2000, vpp=10.0, waveform="SIN")   # 波形+频率+幅值(+偏移+输出)
    print(sg.query("apply"))               # 查回波形/频率/幅值/偏移/相位
```

**后台无控制台 ＋ 在程序里直接操作**（`instrument/launcher.py`）：

```python
# 方式 A：从你的程序里“无窗口”拉起后台服务（pythonw + DETACHED_PROCESS），
#         首次调用自动启动，之后复用；拿到客户端即可用
from instrument.launcher import ensure_service
sg = ensure_service()                       # 无控制台窗口
sg.apply(freq_hz=2000, vpp=10.0)
# sg.shutdown()                             # 需要时停掉服务

# 方式 B：完全在进程内跑（无子进程、无控制台）
from instrument.launcher import start_threaded_service
from instrument.client import SignalServiceClient
start_threaded_service()
SignalServiceClient().apply(freq_hz=2000, vpp=10.0)
```

手动无窗口启动（不打开任何控制台）：`pythonw -m instrument --log-file %TEMP%\instrument_service.log`

命令一览：`ping / status / list / connect / disconnect / apply / set_frequency /
set_amplitude / set_waveform / set_offset / set_output / query / raw / shutdown`。
`raw` 可直接下发《DG800 编程手册》里的任意 SCPI（如 `{"cmd":"raw","args":{"query":"*IDN?"}}"）。

依赖：`pyvisa`（走 USB 需 VISA 运行时，如 NI-VISA）。驱动会自动优先使用
`%SystemRoot%\System32\nivisa64.dll`（NI-VISA 本体）——因为部分机器上 `visa64.dll`
是残缺的 IVI 路由器，会加载失败。

> 该后台服务与上位机的 PyQt「信号调节系统」面板相互独立：面板仍直连仪器，
> 后台服务供脚本 / 其他程序 / 常驻场景使用。同一台仪器同一时刻通常只能被一个
> 程序占用，二者二选一使用即可。

## 拟合精度

| 频率 | 平均 R² | 平均误差 |
|------|---------|----------|
| 1.5 kHz | 0.946 | 5.9 mm |
| 2.0 kHz | 0.842 | 8.6 mm |
| 2.5 kHz | 0.845 | 9.2 mm |
| 3.0 kHz | 0.664 | 12.9 mm |

> 1.5~2.5kHz 全频段插值平均 R² = 0.855，74% 测试 <10mm 误差

## RAG 知识库管理（面向管理员）

程序面向终端用户，RAG 知识库的后台管理通过文件操作完成，无需在程序界面操作。

### 添加文档

将 PDF 或 JSONL 文件放入 `dataset/` 目录，旧版 RAG 模块初始化时加载并索引。当前登录和测量界面不启动该模块。

#### JSONL 格式（QA 对）

每行一个 JSON 对象：
```json
{"prompt": "声速公式是什么？", "response": "v = 331.3 + 0.606 × T (m/s)"}
```

#### PDF 格式

支持中文 PDF，自动提取文本并按 500 字分段索引。

### 重建索引

如果修改了 `config/rag.json` 或替换了 `dataset/` 中的文件，删除以下缓存后重启即可自动重建：
```
data/rag_index.faiss
data/rag_index.pkl
data/rag_index.cache.pkl
```

### 配置说明 (`config/rag.json`)

```json
{
  "embedding_model": "all-MiniLM-L6-v2",
  "index_type": "IndexFlatIP",
  "chunk_size": 500,
  "top_k": 3
}
```

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `embedding_model` | sentence-transformers 嵌入模型 | `all-MiniLM-L6-v2` |
| `chunk_size` | 文档分段大小（字符数） | 500 |
| `top_k` | 检索返回片段数 | 3 |

### 离线使用

首次运行需联网下载嵌入模型（约 90MB），之后自动使用 `data/huggingface_cache/` 离线缓存。

## 上传到 GitHub

```bash
git status --short
git add -p
git diff --cached --stat
git commit -m "描述你的修改"
git push origin HEAD:main
```
