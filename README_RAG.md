# RAG功能使用指南

## 快速开始

1. 安装依赖：
   ```bash
   pip install -r requirements.txt
   ```

2. 启动程序：
   ```bash
   python run.py
   ```

3. 在AI面板中添加知识库文档

## 支持的文档格式

- PDF文件 (.pdf)
- JSONL问答对 (.jsonl)

## 使用技巧

- 添加多个相关文档可以提高回答质量
- 使用"刷新索引"按钮更新知识库
- 系统会自动缓存嵌入向量，提高响应速度

## 技术架构

- **向量数据库**: FAISS (本地部署)
- **嵌入模型**: sentence-transformers (all-MiniLM-L6-v2)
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
│   ├── manager.py            # RAG 管理器
│   ├── ui.py                 # RAG 管理 UI
│   ├── document_processor.py # 文档处理器
│   ├── vector_store.py       # FAISS 向量存储
│   └── embedding.py          # 本地嵌入服务
├── config/                   # 配置文件
│   ├── app.json              # 应用配置
│   ├── rag.json              # RAG 配置
│   ├── model_store.json      # 模型库
│   └── rag_documents.json    # RAG 文档注册表
├── data/                     # 运行时数据（缓存、索引）
├── dataset/                  # 训练数据集
├── test_data/                # 测试数据
├── tests/                    # 测试代码
└── docs/                     # 文档
```
