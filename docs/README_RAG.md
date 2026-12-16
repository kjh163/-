# RAG功能使用指南

本文的源码路径和命令以 `app/` 为起点，请先在项目根目录执行 `cd app`。

## 快速开始

1. 安装依赖：
   ```bash
   pip install -r requirements.txt
   ```

2. 启动程序：
   ```bash
   python run.py
   ```

3. 在AI面板中打开「知识库管理」，点击「一键加载文档」

## 支持的文档格式

- PDF文件 (.pdf)
- JSONL问答对 (.jsonl)

## 使用技巧

- 添加多个相关文档可以提高回答质量
- 使用"刷新索引"按钮更新知识库
- 系统会自动缓存嵌入向量，提高响应速度

## v2 新增功能

### 混合检索
结合稠密向量检索（FAISS）和稀疏关键词检索（BM25+jieba分词），
通过 RRF 融合提升召回率。

### 查询重写
自动将口语化问题（如"这个公式怎么算"）改写为规范检索查询，
提高检索命中率。需要 AI API 可用。

### 上下文压缩
检索到的长文本自动经 LLM 提取最相关的 1-2 句摘要，
控制上下文总长度在 1500 字符内，避免超出模型窗口。

### 来源引用
AI 回答会标注知识来源文件，方便验证信息准确性。

### 删除一致性
删除文档时同步清理 FAISS 向量索引和 BM25 索引，确保三处数据一致。

## 技术架构

- **向量数据库**: FAISS (本地部署)
- **嵌入模型**: BAAI/bge-small-zh-v1.5 (中文优化, 512维)
- **稀疏检索**: BM25 + jieba 分词
- **文档处理**: PyPDF2 + 自定义JSONL处理器
- **生成模型**: 百度千帆API (现有)

## 项目结构

```
├── run.py                    # 启动入口
├── requirements.txt          # 依赖
├── core/                     # 核心应用
│   ├── main_window.py        # 主窗口 UI
│   ├── serial_protocol.py    # 串口通信协议
│   ├── fitting_thread.py     # 拟合计算线程
│   └── ai_thread.py          # AI 对话线程
├── rag/                      # RAG 检索增强模块
│   ├── manager.py            # RAG 管理器（混合检索/查询重写/压缩/删除一致性）
│   ├── ui.py                 # RAG 管理 UI
│   ├── document_processor.py # 文档处理器（支持 overlap 分段）
│   ├── vector_store.py       # FAISS 向量存储（支持标记删除+压缩）
│   ├── embedding.py          # 本地嵌入服务（BGE 中文模型）
│   └── bm25.py               # BM25 稀疏检索 + RRF 融合
├── config/                   # 配置文件
│   ├── app.json              # 应用配置
│   ├── rag.json              # RAG 配置（含全部新参数）
│   ├── model_store.json      # 模型库
│   └── rag_documents.json    # RAG 文档注册表
├── data/                     # 运行时数据（缓存、索引）
├── dataset/                  # 训练数据集
├── test_data/                # 测试数据
├── tests/                    # 测试代码
│   ├── test_rag_manager.py   # RAG 单元测试
│   ├── rag_eval.py           # RAG 检索评估脚本
│   └── rag_eval_queries.json # 评估查询测试集
└── docs/                     # 文档
```

## 配置说明 (`config/rag.json`)

```json
{
  "rag": {
    "embedding_model": "BAAI/bge-small-zh-v1.5",
    "chunk_size": 500,
    "chunk_overlap": 80,
    "top_k": 5,
    "score_threshold": 0.35,
    "hybrid_search": true,
    "bm25_weight": 0.3,
    "query_rewrite": true,
    "context_compress": true,
    "max_context_chars": 1500
  }
}
```

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `embedding_model` | sentence-transformers 嵌入模型 | `BAAI/bge-small-zh-v1.5` |
| `chunk_size` | 文档分段大小（字符数） | 500 |
| `chunk_overlap` | 相邻分段重叠字符数 | 80 |
| `top_k` | 检索返回片段数 | 5 |
| `score_threshold` | 最低相似度阈值（低于此值的结果丢弃） | 0.35 |
| `hybrid_search` | 是否启用 BM25 混合检索 | true |
| `bm25_weight` | BM25 在 RRF 融合中的权重（0~1） | 0.3 |
| `query_rewrite` | 是否启用 LLM 查询重写 | true |
| `context_compress` | 是否启用 LLM 上下文压缩 | true |
| `max_context_chars` | 上下文最大字符数 | 1500 |

## 检索评估

运行评估脚本测量检索质量：

```bash
# 完整评估
python -m tests.rag_eval

# 快速模式（前5条）
python -m tests.rag_eval --quick

# 导出结果
python -m tests.rag_eval --output eval_report.json
```

## 模型切换注意事项

切换嵌入模型后，旧索引因维度不兼容会自动删除并重建。
如果已索引大量文档，下次启动时会自动从 `dataset/` 重建。
