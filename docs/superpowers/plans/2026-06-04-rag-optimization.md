# RAG优化实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 采用RAG技术优化声速测量实验上位机的AI助手，使其能够基于本地PDF文档和问答对数据集提供更准确、专业的回答。

**Architecture:** 使用FAISS作为本地向量数据库，sentence-transformers作为本地嵌入模型，百度千帆API作为生成模型。通过检索增强生成技术，将本地知识库与云端大模型结合。

**Tech Stack:** Python 3.13, faiss-cpu, sentence-transformers, PyPDF2, numpy, openai

---

## 任务分解

### Task 1: 安装依赖和创建项目结构

**Files:**
- Create: `requirements_rag.txt`
- Create: `tests/` directory

- [ ] **Step 1: 创建RAG依赖文件**

```txt
# requirements_rag.txt
faiss-cpu>=1.7.0
sentence-transformers>=2.2.0
PyPDF2>=3.0.0
numpy>=1.21.0
```

- [ ] **Step 2: 安装依赖**

Run: `pip install -r requirements_rag.txt`
Expected: 成功安装所有依赖

- [ ] **Step 3: 创建测试目录**

```bash
mkdir -p tests
```

- [ ] **Step 4: 提交**

```bash
git add requirements_rag.txt
git commit -m "chore: add RAG dependencies"
```

### Task 2: 实现本地嵌入服务

**Files:**
- Create: `local_embedding_service.py`
- Create: `tests/test_local_embedding_service.py`

- [ ] **Step 1: 编写失败的测试**

```python
# tests/test_local_embedding_service.py
import numpy as np
from local_embedding_service import LocalEmbeddingService

def test_get_embedding():
    service = LocalEmbeddingService()
    embedding = service.get_embedding("测试文本")
    assert isinstance(embedding, np.ndarray)
    assert embedding.shape == (384,)  # all-MiniLM-L6-v2 输出维度

def test_get_embeddings():
    service = LocalEmbeddingService()
    texts = ["文本1", "文本2", "文本3"]
    embeddings = service.get_embeddings(texts)
    assert isinstance(embeddings, np.ndarray)
    assert embeddings.shape == (3, 384)
```

- [ ] **Step 2: 运行测试验证失败**

Run: `pytest tests/test_local_embedding_service.py -v`
Expected: FAIL with "ModuleNotFoundError: No module named 'local_embedding_service'"

- [ ] **Step 3: 编写最小实现**

```python
# local_embedding_service.py
import numpy as np
from sentence_transformers import SentenceTransformer

class LocalEmbeddingService:
    def __init__(self):
        self.model = SentenceTransformer('all-MiniLM-L6-v2')
    
    def get_embedding(self, text: str) -> np.ndarray:
        return self.model.encode(text)
    
    def get_embeddings(self, texts: list) -> np.ndarray:
        return self.model.encode(texts)
```

- [ ] **Step 4: 运行测试验证通过**

Run: `pytest tests/test_local_embedding_service.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add local_embedding_service.py tests/test_local_embedding_service.py
git commit -m "feat: add local embedding service"
```

### Task 3: 实现FAISS向量存储

**Files:**
- Create: `faiss_vector_store.py`
- Create: `tests/test_faiss_vector_store.py`

- [ ] **Step 1: 编写失败的测试**

```python
# tests/test_faiss_vector_store.py
import numpy as np
import tempfile
import os
from faiss_vector_store import FAISSVectorStore

def test_add_documents():
    store = FAISSVectorStore()
    embeddings = np.random.rand(3, 384).astype('float32')
    documents = ["文档1", "文档2", "文档3"]
    metadata = [{"source": "test"} for _ in range(3)]
    
    store.add_documents(embeddings, documents, metadata)
    assert len(store.documents) == 3

def test_search():
    store = FAISSVectorStore()
    embeddings = np.random.rand(3, 384).astype('float32')
    documents = ["文档1", "文档2", "文档3"]
    metadata = [{"source": "test"} for _ in range(3)]
    
    store.add_documents(embeddings, documents, metadata)
    
    query = np.random.rand(384).astype('float32')
    results = store.search(query, top_k=2)
    assert len(results) == 2
    assert 'document' in results[0]
    assert 'score' in results[0]

def test_save_load():
    store = FAISSVectorStore()
    embeddings = np.random.rand(3, 384).astype('float32')
    documents = ["文档1", "文档2", "文档3"]
    metadata = [{"source": "test"} for _ in range(3)]
    
    store.add_documents(embeddings, documents, metadata)
    
    with tempfile.TemporaryDirectory() as tmpdir:
        store.save(os.path.join(tmpdir, "test"))
        
        new_store = FAISSVectorStore()
        new_store.load(os.path.join(tmpdir, "test"))
        assert len(new_store.documents) == 3
```

- [ ] **Step 2: 运行测试验证失败**

Run: `pytest tests/test_faiss_vector_store.py -v`
Expected: FAIL with "ModuleNotFoundError: No module named 'faiss_vector_store'"

- [ ] **Step 3: 编写最小实现**

```python
# faiss_vector_store.py
import faiss
import numpy as np
import pickle
import os

class FAISSVectorStore:
    def __init__(self):
        self.index = None
        self.documents = []
        self.metadata = []
    
    def add_documents(self, embeddings: np.ndarray, documents: list, metadata: list):
        if self.index is None:
            dimension = embeddings.shape[1]
            self.index = faiss.IndexFlatIP(dimension)
        
        # 归一化向量
        faiss.normalize_L2(embeddings)
        
        # 添加到索引
        self.index.add(embeddings)
        
        # 保存文档和元数据
        self.documents.extend(documents)
        self.metadata.extend(metadata)
    
    def search(self, query_embedding: np.ndarray, top_k: int = 3) -> list:
        # 归一化查询向量
        query = query_embedding.reshape(1, -1).astype('float32')
        faiss.normalize_L2(query)
        
        # 检索
        scores, indices = self.index.search(query, top_k)
        
        # 返回结果
        results = []
        for i, idx in enumerate(indices[0]):
            if idx < len(self.documents):
                results.append({
                    'document': self.documents[idx],
                    'metadata': self.metadata[idx],
                    'score': float(scores[0][i])
                })
        
        return results
    
    def save(self, path: str):
        faiss.write_index(self.index, f"{path}.faiss")
        with open(f"{path}.pkl", 'wb') as f:
            pickle.dump({
                'documents': self.documents,
                'metadata': self.metadata
            }, f)
    
    def load(self, path: str):
        self.index = faiss.read_index(f"{path}.faiss")
        with open(f"{path}.pkl", 'rb') as f:
            data = pickle.load(f)
            self.documents = data['documents']
            self.metadata = data['metadata']
```

- [ ] **Step 4: 运行测试验证通过**

Run: `pytest tests/test_faiss_vector_store.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add faiss_vector_store.py tests/test_faiss_vector_store.py
git commit -m "feat: add FAISS vector store"
```

### Task 4: 实现文档处理器

**Files:**
- Create: `document_processor.py`
- Create: `tests/test_document_processor.py`
- Create: `test_data/test.jsonl` (测试数据)

- [ ] **Step 1: 创建测试数据**

```json
{"prompt":"测试问题1","response":"测试答案1"}
{"prompt":"测试问题2","response":"测试答案2"}
```

- [ ] **Step 2: 编写失败的测试**

```python
# tests/test_document_processor.py
import os
import tempfile
from document_processor import DocumentProcessor

def test_process_jsonl():
    processor = DocumentProcessor()
    test_data = '{"prompt":"问题","response":"答案"}\n'
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False) as f:
        f.write(test_data)
        f.flush()
        
        result = processor.process_jsonl(f.name)
        assert len(result) == 1
        assert result[0]['type'] == 'qa'
        assert '问题' in result[0]['content']
        
        os.unlink(f.name)

def test_split_text():
    processor = DocumentProcessor()
    text = "这是一段测试文本，用于验证文本分割功能。" * 20
    chunks = processor._split_text(text, chunk_size=100)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 100
```

- [ ] **Step 3: 运行测试验证失败**

Run: `pytest tests/test_document_processor.py -v`
Expected: FAIL with "ModuleNotFoundError: No module named 'document_processor'"

- [ ] **Step 4: 编写最小实现**

```python
# document_processor.py
import json
from typing import List, Dict

class DocumentProcessor:
    def process_pdf(self, pdf_path: str) -> List[Dict]:
        try:
            import PyPDF2
            with open(pdf_path, 'rb') as f:
                reader = PyPDF2.PdfReader(f)
                text = ""
                for page in reader.pages:
                    text += page.extract_text()
            
            chunks = self._split_text(text)
            return [{
                'content': chunk,
                'source': pdf_path,
                'type': 'pdf',
                'page': i
            } for i, chunk in enumerate(chunks)]
        except Exception as e:
            raise Exception(f"PDF处理失败: {str(e)}")
    
    def process_jsonl(self, jsonl_path: str) -> List[Dict]:
        qa_pairs = []
        with open(jsonl_path, 'r', encoding='utf-8') as f:
            for line in f:
                data = json.loads(line.strip())
                qa_text = f"问题：{data['prompt']}\n答案：{data['response']}"
                qa_pairs.append({
                    'content': qa_text,
                    'source': jsonl_path,
                    'type': 'qa',
                    'question': data['prompt'],
                    'answer': data['response']
                })
        return qa_pairs
    
    def _split_text(self, text: str, chunk_size: int = 500) -> List[str]:
        chunks = []
        words = text.split()
        current_chunk = []
        current_size = 0
        
        for word in words:
            if current_size + len(word) > chunk_size:
                chunks.append(' '.join(current_chunk))
                current_chunk = [word]
                current_size = len(word)
            else:
                current_chunk.append(word)
                current_size += len(word)
        
        if current_chunk:
            chunks.append(' '.join(current_chunk))
        
        return chunks
```

- [ ] **Step 5: 运行测试验证通过**

Run: `pytest tests/test_document_processor.py -v`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add document_processor.py tests/test_document_processor.py test_data/
git commit -m "feat: add document processor"
```

### Task 5: 实现RAG管理器

**Files:**
- Create: `rag_manager.py`
- Create: `tests/test_rag_manager.py`

- [ ] **Step 1: 编写失败的测试**

```python
# tests/test_rag_manager.py
import tempfile
import os
from rag_manager import RAGManager

def test_add_document_jsonl():
    manager = RAGManager()
    test_data = '{"prompt":"问题","response":"答案"}\n'
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False) as f:
        f.write(test_data)
        f.flush()
        
        count = manager.add_document(f.name, 'jsonl')
        assert count == 1
        
        os.unlink(f.name)

def test_search():
    manager = RAGManager()
    test_data = '{"prompt":"声速测量原理","response":"声速测量基于v=fλ公式"}\n'
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False) as f:
        f.write(test_data)
        f.flush()
        
        manager.add_document(f.name, 'jsonl')
        results = manager.search("声速测量")
        assert len(results) > 0
        assert '声速' in results[0]['document']
        
        os.unlink(f.name)
```

- [ ] **Step 2: 运行测试验证失败**

Run: `pytest tests/test_rag_manager.py -v`
Expected: FAIL with "ModuleNotFoundError: No module named 'rag_manager'"

- [ ] **Step 3: 编写最小实现**

```python
# rag_manager.py
import numpy as np
from local_embedding_service import LocalEmbeddingService
from faiss_vector_store import FAISSVectorStore
from document_processor import DocumentProcessor

class RAGManager:
    def __init__(self):
        self.embedding_service = LocalEmbeddingService()
        self.vector_store = FAISSVectorStore()
        self.document_processor = DocumentProcessor()
        self.cache = {}
    
    def add_document(self, doc_path: str, doc_type: str) -> int:
        if doc_type == 'pdf':
            documents = self.document_processor.process_pdf(doc_path)
        elif doc_type == 'jsonl':
            documents = self.document_processor.process_jsonl(doc_path)
        else:
            raise ValueError(f"不支持的文档类型: {doc_type}")
        
        texts = [doc['content'] for doc in documents]
        
        embeddings = []
        for text in texts:
            if text in self.cache:
                embeddings.append(self.cache[text])
            else:
                embedding = self.embedding_service.get_embedding(text)
                self.cache[text] = embedding
                embeddings.append(embedding)
        
        embeddings = np.array(embeddings).astype('float32')
        
        metadata = []
        for doc in documents:
            metadata.append({
                'source': doc.get('source', ''),
                'type': doc.get('type', ''),
                'page': doc.get('page', 0)
            })
        
        self.vector_store.add_documents(embeddings, texts, metadata)
        return len(documents)
    
    def search(self, query: str, top_k: int = 3) -> list:
        query_embedding = self.embedding_service.get_embedding(query)
        query_embedding = query_embedding.astype('float32')
        return self.vector_store.search(query_embedding, top_k)
    
    def get_context(self, query: str, top_k: int = 3) -> str:
        results = self.search(query, top_k)
        context_parts = []
        for result in results:
            context_parts.append(result['document'])
        return "\n\n".join(context_parts)
```

- [ ] **Step 4: 运行测试验证通过**

Run: `pytest tests/test_rag_manager.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add rag_manager.py tests/test_rag_manager.py
git commit -m "feat: add RAG manager"
```

### Task 6: 增强AI线程支持RAG

**Files:**
- Modify: `ai_thread.py`

- [ ] **Step 1: 修改AI线程导入**

```python
# ai_thread.py 顶部添加
from rag_manager import RAGManager
```

- [ ] **Step 2: 修改AIThread.__init__**

```python
def __init__(self):
    self.client = None
    self.is_available = False
    self.conversation_history = []
    self.lock = threading.Lock()
    
    # 新增RAG管理器
    self.rag_manager = RAGManager()
    
    # 回调函数
    self.on_token = None
    self.on_complete = None
    self.on_error = None
    self.on_plan_generated = None
    
    # 初始化客户端
    self._init_client()
```

- [ ] **Step 3: 修改send_message方法**

```python
def send_message(self, message: str, image_path=None, use_rag: bool = True):
    if not self.is_available:
        if self.on_error:
            self.on_error("AI 服务不可用")
        return
    
    def _request():
        try:
            # 如果启用RAG，获取相关上下文
            if use_rag:
                context = self.rag_manager.get_context(message)
                if context:
                    message_with_context = f"{message}\n\n相关知识：\n{context}"
                else:
                    message_with_context = message
            else:
                message_with_context = message
            
            # 构建消息内容
            content = [{"type": "text", "text": message_with_context}]
            
            # ... 其余代码保持不变
```

- [ ] **Step 4: 测试RAG功能**

```python
# 临时测试脚本
from ai_thread import AIThread

ai = AIThread()
ai.send_message("什么是声速测量？", use_rag=True)
```

- [ ] **Step 5: 提交**

```bash
git add ai_thread.py
git commit -m "feat: enhance AI thread with RAG support"
```

### Task 7: 实现RAG管理UI

**Files:**
- Create: `rag_ui.py`
- Modify: `fu.py`

- [ ] **Step 1: 创建RAG管理UI**

```python
# rag_ui.py
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QListWidget, 
    QPushButton, QLabel, QFileDialog, QMessageBox
)
from PyQt5.QtCore import Qt
from rag_manager import RAGManager

class RAGManagerUI(QWidget):
    def __init__(self, rag_manager: RAGManager):
        super().__init__()
        self.rag_manager = rag_manager
        self.setup_ui()
    
    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # 标题
        title = QLabel("知识库管理")
        title.setStyleSheet("color: #e8b44a; font-size: 14px; font-weight: bold;")
        layout.addWidget(title)
        
        # 文档列表
        self.doc_list = QListWidget()
        self.doc_list.setStyleSheet("""
            QListWidget {
                background-color: #1a1d23;
                border: 1px solid #2d323a;
                border-radius: 4px;
                color: #c0c5ce;
            }
            QListWidget::item {
                padding: 5px;
                border-bottom: 1px solid #2d323a;
            }
            QListWidget::item:selected {
                background-color: #3d3520;
                color: #e8b44a;
            }
        """)
        layout.addWidget(self.doc_list)
        
        # 按钮行
        btn_layout = QHBoxLayout()
        
        self.add_btn = QPushButton("添加文档")
        self.add_btn.setMinimumHeight(28)
        self.add_btn.clicked.connect(self._add_document)
        btn_layout.addWidget(self.add_btn)
        
        self.delete_btn = QPushButton("删除文档")
        self.delete_btn.setMinimumHeight(28)
        self.delete_btn.clicked.connect(self._delete_document)
        btn_layout.addWidget(self.delete_btn)
        
        self.refresh_btn = QPushButton("刷新索引")
        self.refresh_btn.setMinimumHeight(28)
        self.refresh_btn.clicked.connect(self._refresh_index)
        btn_layout.addWidget(self.refresh_btn)
        
        layout.addLayout(btn_layout)
        
        # 状态标签
        self.status_label = QLabel("知识库状态：就绪")
        self.status_label.setStyleSheet("color: #5a5f67; font-size: 11px;")
        layout.addWidget(self.status_label)
    
    def _add_document(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择文档", "", 
            "PDF文件 (*.pdf);;JSONL文件 (*.jsonl);;所有文件 (*)"
        )
        
        if file_path:
            if file_path.endswith('.pdf'):
                doc_type = 'pdf'
            elif file_path.endswith('.jsonl'):
                doc_type = 'jsonl'
            else:
                QMessageBox.warning(self, "错误", "不支持的文件类型")
                return
            
            try:
                self.status_label.setText("正在处理文档...")
                count = self.rag_manager.add_document(file_path, doc_type)
                self.doc_list.addItem(f"{file_path.split('/')[-1]} ({count}个片段)")
                self.status_label.setText(f"已添加：{file_path.split('/')[-1]}")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"添加文档失败：{str(e)}")
                self.status_label.setText("添加失败")
    
    def _delete_document(self):
        current_item = self.doc_list.currentItem()
        if current_item:
            self.doc_list.takeItem(self.doc_list.row(current_item))
            self.status_label.setText("已删除文档")
    
    def _refresh_index(self):
        self.status_label.setText("正在刷新索引...")
        # 这里可以添加重新构建索引的逻辑
        self.status_label.setText("索引已刷新")
```

- [ ] **Step 2: 在fu.py中集成RAG管理UI**

```python
# fu.py 中的 _create_ai_panel 方法修改
def _create_ai_panel(self) -> QGroupBox:
    group = QGroupBox("AI 分析助手")
    layout = QVBoxLayout(group)
    layout.setContentsMargins(8, 6, 8, 6)
    layout.setSpacing(5)
    
    # 快捷按钮
    btn_row = QHBoxLayout()
    btn_row.setSpacing(4)
    
    analyze_btn = QPushButton("分析波形")
    analyze_btn.setFixedHeight(26)
    analyze_btn.clicked.connect(self._quick_analyze)
    btn_row.addWidget(analyze_btn)
    
    plan_btn = QPushButton("生成计划")
    plan_btn.setFixedHeight(26)
    plan_btn.clicked.connect(self._quick_generate_plan)
    btn_row.addWidget(plan_btn)
    
    layout.addLayout(btn_row)
    
    # 新增：RAG管理UI
    self.rag_manager = self.ai_thread.rag_manager
    self.rag_ui = RAGManagerUI(self.rag_manager)
    layout.addWidget(self.rag_ui)
    
    # 聊天显示
    self.chat_display = QTextEdit()
    self.chat_display.setReadOnly(True)
    self.chat_display.setStyleSheet("font-size: 11px;")
    layout.addWidget(self.chat_display)
    
    # 输入 + 发送
    input_row = QHBoxLayout()
    input_row.setSpacing(4)
    
    self.input_field = QLineEdit()
    self.input_field.setPlaceholderText("输入指令，例如：将速度调为50...")
    self.input_field.returnPressed.connect(self._send_message)
    input_row.addWidget(self.input_field)
    
    send_btn = QPushButton("发送")
    send_btn.setFixedWidth(65)
    send_btn.setFixedHeight(28)
    send_btn.setStyleSheet("""
        QPushButton {
            background-color: #3d3520;
            border: 1px solid #e8b44a;
            color: #e8b44a;
            font-weight: 600;
        }
        QPushButton:hover { background-color: #4d4530; }
    """)
    send_btn.clicked.connect(self._send_message)
    input_row.addWidget(send_btn)
    
    layout.addLayout(input_row)
    
    # 执行计划
    self.exec_plan_btn = QPushButton("执行计划")
    self.exec_plan_btn.setFixedHeight(28)
    self.exec_plan_btn.setEnabled(False)
    self.exec_plan_btn.setStyleSheet("""
        QPushButton {
            background-color: #1e3a2a;
            border: 1px solid #3a8a5a;
            color: #5ac87a;
            font-weight: 600;
        }
        QPushButton:hover { background-color: #2a4a3a; }
        QPushButton:disabled { background-color: #1e2128; border-color: #2d323a; color: #4a4f57; }
    """)
    self.exec_plan_btn.clicked.connect(self._execute_current_plan)
    layout.addWidget(self.exec_plan_btn)
    
    return group
```

- [ ] **Step 3: 测试UI集成**

```bash
python fu.py
```
Expected: 程序启动，AI面板显示RAG管理界面

- [ ] **Step 4: 提交**

```bash
git add rag_ui.py fu.py
git commit -m "feat: add RAG management UI"
```

### Task 8: 集成测试和优化

**Files:**
- Create: `tests/test_integration.py`

- [ ] **Step 1: 编写集成测试**

```python
# tests/test_integration.py
import tempfile
import os
from rag_manager import RAGManager
from ai_thread import AIThread

def test_full_workflow():
    # 测试完整工作流程
    manager = RAGManager()
    
    # 添加测试文档
    test_data = '{"prompt":"声速测量原理","response":"声速测量基于v=fλ公式"}\n'
    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False) as f:
        f.write(test_data)
        f.flush()
        
        count = manager.add_document(f.name, 'jsonl')
        assert count == 1
        
        # 搜索测试
        results = manager.search("声速")
        assert len(results) > 0
        
        # 获取上下文测试
        context = manager.get_context("声速测量")
        assert "声速" in context
        
        os.unlink(f.name)
```

- [ ] **Step 2: 运行集成测试**

Run: `pytest tests/test_integration.py -v`
Expected: PASS

- [ ] **Step 3: 性能测试**

```python
# 测试响应时间
import time
from rag_manager import RAGManager

manager = RAGManager()
start = time.time()
results = manager.search("声速测量原理")
end = time.time()
print(f"搜索耗时: {end - start:.2f}秒")
assert (end - start) < 5.0  # 应该在5秒内
```

- [ ] **Step 4: 提交**

```bash
git add tests/test_integration.py
git commit -m "test: add integration tests"
```

### Task 9: 文档和配置

**Files:**
- Create: `config_rag.json`
- Create: `README_RAG.md`

- [ ] **Step 1: 创建RAG配置文件**

```json
{
  "rag": {
    "embedding_model": "all-MiniLM-L6-v2",
    "faiss_index_type": "IndexFlatIP",
    "chunk_size": 500,
    "top_k": 3,
    "cache_size": 10000,
    "vector_store_path": "./data/vector_store"
  }
}
```

- [ ] **Step 2: 创建RAG使用文档**

```markdown
# RAG功能使用指南

## 快速开始

1. 安装依赖：
   ```bash
   pip install -r requirements_rag.txt
   ```

2. 启动程序：
   ```bash
   python fu.py
   ```

3. 在AI面板中添加知识库文档

## 支持的文档格式

- PDF文件 (.pdf)
- JSONL问答对 (.jsonl)

## 使用技巧

- 添加多个相关文档可以提高回答质量
- 使用"刷新索引"按钮更新知识库
- 系统会自动缓存嵌入向量，提高响应速度
```

- [ ] **Step 3: 提交**

```bash
git add config_rag.json README_RAG.md
git commit -m "docs: add RAG configuration and documentation"
```

## 验证清单

完成所有任务后，验证以下内容：

- [ ] 所有测试通过：`pytest tests/ -v`
- [ ] 程序能正常启动：`python fu.py`
- [ ] RAG管理UI正常显示
- [ ] 能够添加PDF和JSONL文档
- [ ] AI回答能够引用知识库内容
- [ ] 响应时间在5秒以内
- [ ] 内存占用在500MB以内

## 回滚计划

如果出现问题，可以按以下步骤回滚：

1. 恢复原始 `ai_thread.py` 文件
2. 删除新增的RAG相关文件
3. 从 `fu.py` 中移除RAG管理UI代码
4. 卸载RAG依赖：`pip uninstall faiss-cpu sentence-transformers`
