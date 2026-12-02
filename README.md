# 声速测量实验上位机

基于 PyQt5 的大学物理实验桌面应用，用于声速测量实验。通过串口与超声波收发装置通信，实时采集距离-声压数据，拟合余弦波形计算波长和声速，并提供 AI 智能分析助手和实验报告生成功能。

## 环境要求

- Python 3.10+
- PyTorch（可选，启用条件 CNN 波形拟合）
- 依赖见 `requirements.txt`

```bash
pip install -r requirements.txt
```

## 快速启动

```bash
python run.py
```

## 项目结构

```
D:\3/
├── run.py                    # 入口：登录 → 主窗口
├── requirements.txt          # Python 依赖
├── README.md                 # 本文件
│
├── core/                     # 核心模块
│   ├── main_window.py        # 主窗口 UI（串口/波形图/控制面板/AI助手）
│   ├── fitting_thread.py     # 余弦波形拟合（峰谷检测+周期估算+模板匹配）
│   ├── ai_thread.py          # AI 对话线程（百度千帆 + 本地 RAG）
│   ├── serial_protocol.py    # 串口通信协议（9字节帧）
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
├── docs/                     # 【文档】
│   └── superpowers/          # 开发计划与设计文档
│       ├── plans/            # 实施计划
│       └── specs/            # 设计规范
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

### 2. AI 智能分析助手

- 基于百度千帆大模型 + 本地 RAG 知识库
- 支持自然语言指令控制实验设备
- 自动生成实验操作计划
- 实验智能分析：波形评估、操作建议

### 3. 实验报告与评分

- 7 标签页完整报告：学生信息/原理/器材/数据/结果/结论/评分
- 自动评分系统（6 条扣分规则）：
  1. 初始读数错误 -5分/次
  2. 波形与标准不匹配 -5分
  3. 极小值点偏离 >10mm -5分
  4. 声速误差 >1m/s -5分
  5. 温度/频率变更 <5次 → 不及格
  6. 未刷新恢复出厂设置 -20分
- 综合分析区：拟合数据 + 操作评分 + 改进建议

### 4. 实验数据处理（按频率出六幅图）

- **入口**：顶栏「实验数据处理」按钮，点开独立一页
- **数据来源**：主界面「记录整组数据」/「导入数据组」累积的数据组（含温度、频率、实验声速）
- **输出 6 幅图**（每个频率 2 幅，如 2.0 / 2.5 / 3.0 kHz 共 6 幅），同一页**放大单列**显示、可上下滚动：
  - **温度-声速图**：横轴温度(℃)、纵轴实验声速(m/s)，散点 + 线性拟合（附拟合方程与 R²）
  - **频率-声速图**：横轴频率(kHz)、纵轴实验声速(m/s)，该频率各温度的点 + 平均值参考线
- 支持「导出全部图片(PNG)」，一键把 6 幅图保存到指定文件夹

### 5. 极小值点自动定位

- **寻找极小值点**：从拟合曲线找所有谷底，自动定位最近的一个，重复测量 3 次
- **上一个/下一个**：控制小车自动移动到相邻极小值点（物理移动，到达后自动急停）
- 读数自动填入右侧「极小值点读数」输入框（mm = 距离cm × 10 + 初始读数）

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

将 PDF 或 JSONL 文件放入 `dataset/` 目录，程序启动时自动加载并索引。无需手动操作。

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
cd D:\3
git add -A
git commit -m "描述你的修改"
git push origin master:main
```
# -
# -
# -
