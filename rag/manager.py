import os
import sys
import json
import pickle
import threading
import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config", "rag_documents.json")
INDEX_PATH = os.path.join(BASE_DIR, "data", "rag_index")

print("[manager.py] 模块已加载", file=sys.stderr, flush=True)


class RAGManager:
    def __init__(self):
        self.embedding_service = None
        self.vector_store = None
        self.document_processor = None
        self.cache = {}
        self._initialized = False
        self.doc_registry = []
        self._loaded_index = False
        self._load_registry()

    def _load_registry(self):
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                    self.doc_registry = json.load(f)
            except Exception:
                self.doc_registry = []

    def _save_registry(self):
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(self.doc_registry, f, ensure_ascii=False, indent=2)

    def _init_components(self):
        if not self._initialized:
            print("[manager] 初始化组件...", file=sys.stderr, flush=True)
            from .embedding import LocalEmbeddingService
            from .vector_store import FAISSVectorStore
            from .document_processor import DocumentProcessor
            self.embedding_service = LocalEmbeddingService()
            self.vector_store = FAISSVectorStore()
            self.document_processor = DocumentProcessor()
            self._initialized = True
            print("[manager] 组件创建完成", file=sys.stderr, flush=True)
            # 在后台线程提前加载模型 + 跑一次预热推理，
            # 这样主线程后续调用 encode 不会卡 UI，也不会因跨线程状态崩溃
            print("[manager] 后台加载嵌入模型...", file=sys.stderr, flush=True)
            try:
                self.embedding_service._load_model()
                print("[manager] 嵌入模型就绪", file=sys.stderr, flush=True)
            except Exception as e:
                print(f"[manager] 模型加载失败（RAG 不可用）: {e}", file=sys.stderr, flush=True)
            if not self._loaded_index:
                print("[manager] 加载已有索引...", file=sys.stderr, flush=True)
                self._load_index()
                print("[manager] 索引加载完成", file=sys.stderr, flush=True)

    def _save_index(self):
        os.makedirs(os.path.dirname(INDEX_PATH), exist_ok=True)
        self.vector_store.save(INDEX_PATH)
        with open(INDEX_PATH + ".cache.pkl", 'wb') as f:
            pickle.dump(self.cache, f)

    def _load_index(self):
        self._loaded_index = True
        faiss_file = INDEX_PATH + ".faiss"
        pkl_file = INDEX_PATH + ".pkl"
        cache_file = INDEX_PATH + ".cache.pkl"
        if os.path.exists(faiss_file) and os.path.exists(pkl_file):
            try:
                self.vector_store.load(INDEX_PATH)
                if os.path.exists(cache_file):
                    with open(cache_file, 'rb') as f:
                        self.cache = pickle.load(f)
            except Exception:
                pass

    def add_document(self, doc_path: str, doc_type: str, save: bool = True) -> int:
        print(f"[manager] add_document: {os.path.basename(doc_path)} type={doc_type}", file=sys.stderr, flush=True)
        self._init_components()
        if doc_type == 'pdf':
            print("[manager]   处理 PDF...", file=sys.stderr, flush=True)
            documents = self.document_processor.process_pdf(doc_path)
        elif doc_type == 'jsonl':
            print("[manager]   处理 JSONL...", file=sys.stderr, flush=True)
            documents = self.document_processor.process_jsonl(doc_path)
        else:
            raise ValueError(f"不支持的文档类型: {doc_type}")

        print(f"[manager]   文档分段: {len(documents)} 个片段", file=sys.stderr, flush=True)
        texts = [doc['content'] for doc in documents]

        # 区分已缓存和未缓存的文本，未缓存的批量编码以提速
        uncached_texts = []
        uncached_indices = []
        embeddings = [None] * len(texts)
        for i, text in enumerate(texts):
            if text in self.cache:
                embeddings[i] = self.cache[text]
            else:
                uncached_texts.append(text)
                uncached_indices.append(i)

        if uncached_texts:
            batch_embeddings = self.embedding_service.get_embeddings(uncached_texts)
            for j, idx in enumerate(uncached_indices):
                emb = batch_embeddings[j]
                self.cache[texts[idx]] = emb
                embeddings[idx] = emb

        print(f"[manager]   嵌入完成: {len(texts)} 个向量 (缓存命中 {len(texts) - len(uncached_texts)}, 批量编码 {len(uncached_texts)})", file=sys.stderr, flush=True)

        embeddings = np.array(embeddings).astype('float32')

        metadata = []
        for doc in documents:
            metadata.append({
                'source': doc.get('source', ''),
                'type': doc.get('type', ''),
                'page': doc.get('page', 0)
            })

        print("[manager]   添加到 FAISS 索引...", file=sys.stderr, flush=True)
        self.vector_store.add_documents(embeddings, texts, metadata)

        abs_path = os.path.abspath(doc_path)
        if not any(d['path'] == abs_path for d in self.doc_registry):
            self.doc_registry.append({'path': abs_path, 'type': doc_type})
            self._save_registry()

        if save:
            print("[manager]   保存索引...", file=sys.stderr, flush=True)
            self._save_index()

        return len(documents)

    def reload_all(self):
        """重新加载所有已注册的文档"""
        self._init_components()
        total = 0
        valid_docs = []
        for entry in self.doc_registry:
            if os.path.exists(entry['path']):
                try:
                    count = self.add_document(entry['path'], entry['type'])
                    total += count
                    valid_docs.append(entry)
                except Exception:
                    pass
            else:
                valid_docs.append(entry)
        self.doc_registry = valid_docs
        self._save_registry()
        return total

    def remove_document(self, doc_path: str):
        """从注册表中移除文档（不重建索引）"""
        abs_path = os.path.abspath(doc_path)
        self.doc_registry = [d for d in self.doc_registry if d['path'] != abs_path]
        self._save_registry()

    def search(self, query: str, top_k: int = 3) -> list:
        try:
            if not self._initialized or self.vector_store is None or self.vector_store.index is None:
                return []
            actual_k = min(top_k, self.vector_store.index.ntotal)
            if actual_k <= 0:
                return []
            query_embedding = self.embedding_service.get_embedding(query)
            query_embedding = query_embedding.astype('float32')
            return self.vector_store.search(query_embedding, actual_k)
        except Exception:
            return []

    def get_context(self, query: str, top_k: int = 3) -> str:
        try:
            if not self._initialized or self.vector_store is None or self.vector_store.index is None:
                return ""
            results = self.search(query, top_k)
            context_parts = []
            for result in results:
                context_parts.append(result['document'])
            return "\n\n".join(context_parts)
        except Exception:
            return ""
