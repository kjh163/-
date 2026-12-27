import os
import sys
import json
import pickle
import hashlib
import threading
import numpy as np
from typing import List, Dict, Optional, Callable

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config", "rag_documents.json")
INDEX_PATH = os.path.join(BASE_DIR, "data", "rag_index")
BM25_INDEX_PATH = os.path.join(BASE_DIR, "data", "rag_bm25.pkl")

print("[manager.py] 模块已加载", file=sys.stderr, flush=True)


def _normalize_path(p: str) -> str:
    """规范化路径用于比较（处理大小写、符号链接等差异）。"""
    try:
        return os.path.normcase(os.path.realpath(p))
    except Exception:
        return os.path.normcase(os.path.abspath(p))


def _load_rag_config() -> dict:
    try:
        cfg_path = os.path.join(BASE_DIR, "config", "rag.json")
        with open(cfg_path, 'r', encoding='utf-8') as f:
            return json.load(f).get("rag", {})
    except Exception:
        return {}


class RAGManager:
    def __init__(self, llm_call: Optional[Callable[[str, str], str]] = None):
        """初始化 RAG 管理器。
        
        Args:
            llm_call: 可选的 LLM 调用函数，签名为 (system_prompt, user_prompt) -> str。
                      用于查询重写和上下文压缩。
        """
        cfg = _load_rag_config()

        self.embedding_service = None
        self.vector_store = None
        self.bm25_retriever = None
        self.document_processor = None
        self.cache = {}
        self._initialized = False
        self.doc_registry = []
        self._loaded_index = False

        # ── 配置参数 ──
        self.top_k = cfg.get("top_k", 5)
        self.score_threshold = cfg.get("score_threshold", 0.35)
        self.hybrid_search = cfg.get("hybrid_search", True)
        self.bm25_weight = cfg.get("bm25_weight", 0.3)  # BM25 在 RRF 中的权重
        self.query_rewrite = cfg.get("query_rewrite", True)
        self.context_compress = cfg.get("context_compress", True)
        self.max_context_chars = cfg.get("max_context_chars", 1500)

        # LLM 调用
        self._llm_call = llm_call
        # 查询重写缓存：hash(query) → rewritten_query
        self._rewrite_cache: Dict[str, str] = {}

        self._load_registry()

    def set_llm_call(self, llm_call: Callable[[str, str], str]):
        """设置 LLM 调用函数（用于查询重写和上下文压缩）。"""
        self._llm_call = llm_call

    # ═══════════════════════════════════════════════
    # 注册表管理
    # ═══════════════════════════════════════════════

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

    # ═══════════════════════════════════════════════
    # 初始化
    # ═══════════════════════════════════════════════

    def _init_components(self):
        if not self._initialized:
            print("[manager] 初始化组件...", file=sys.stderr, flush=True)
            from .embedding import LocalEmbeddingService
            from .vector_store import FAISSVectorStore
            from .document_processor import DocumentProcessor
            from .bm25 import BM25Retriever
            self.embedding_service = LocalEmbeddingService()
            self.vector_store = FAISSVectorStore()
            self.document_processor = DocumentProcessor()
            self.bm25_retriever = BM25Retriever()
            self._initialized = True
            print("[manager] 组件创建完成", file=sys.stderr, flush=True)

            # 后台预热模型
            print("[manager] 后台加载嵌入模型...", file=sys.stderr, flush=True)
            try:
                self.embedding_service._load_model()
                print("[manager] 嵌入模型就绪", file=sys.stderr, flush=True)
            except Exception as e:
                print(f"[manager] 模型加载失败（RAG 不可用）: {e}", file=sys.stderr, flush=True)

            if not self._loaded_index:
                print("[manager] 加载已有索引...", file=sys.stderr, flush=True)
                self._load_index()
                self._load_bm25_index()
                print("[manager] 索引加载完成", file=sys.stderr, flush=True)

    def _save_index(self):
        os.makedirs(os.path.dirname(INDEX_PATH), exist_ok=True)
        self.vector_store.save(INDEX_PATH)
        with open(INDEX_PATH + ".cache.pkl", 'wb') as f:
            pickle.dump(self.cache, f)
        self._save_bm25_index()

    def _load_index(self):
        self._loaded_index = True
        faiss_file = INDEX_PATH + ".faiss"
        pkl_file = INDEX_PATH + ".pkl"
        cache_file = INDEX_PATH + ".cache.pkl"
        if os.path.exists(faiss_file) and os.path.exists(pkl_file):
            try:
                self.vector_store.load(INDEX_PATH)
                # 验证维度兼容性：如果索引维度与当前模型不匹配，删除并重建
                from .embedding import LocalEmbeddingService
                expected_dim = 512  # BGE-small-zh-v1.5 的维度
                actual_dim = self.vector_store.index.d if self.vector_store.index else 0
                if actual_dim != expected_dim and actual_dim > 0:
                    print(f"[manager] 索引维度不匹配 ({actual_dim} vs {expected_dim})，"
                          f"模型已更换，自动重建索引", file=sys.stderr, flush=True)
                    from .vector_store import FAISSVectorStore as FVS
                    from .bm25 import BM25Retriever as BMR
                    self.vector_store = FVS()
                    self.bm25_retriever = BMR()
                    self.cache.clear()
                    # 删除旧索引文件
                    for suffix in ['.faiss', '.pkl', '.cache.pkl']:
                        try:
                            os.remove(INDEX_PATH + suffix)
                        except OSError:
                            pass
                    try:
                        os.remove(BM25_INDEX_PATH)
                    except OSError:
                        pass
                    return
                if os.path.exists(cache_file):
                    with open(cache_file, 'rb') as f:
                        self.cache = pickle.load(f)
            except Exception as e:
                print(f"[manager] 索引加载失败: {e}", file=sys.stderr, flush=True)
                pass

    def _save_bm25_index(self):
        if self.bm25_retriever and self.bm25_retriever._built:
            self.bm25_retriever.save(BM25_INDEX_PATH)

    def _load_bm25_index(self):
        if os.path.exists(BM25_INDEX_PATH) and self.bm25_retriever:
            try:
                self.bm25_retriever.load(BM25_INDEX_PATH)
            except Exception:
                pass

    # ═══════════════════════════════════════════════
    # 文档管理
    # ═══════════════════════════════════════════════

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

        # 缓存命中检查 + 批量编码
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
            batch_embeddings = self.embedding_service.get_embeddings(uncached_texts, is_query=False)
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
                'path': doc.get('path', ''),
                'type': doc.get('type', ''),
                'page': doc.get('page', 0)
            })

        print("[manager]   添加到 FAISS 索引...", file=sys.stderr, flush=True)
        self.vector_store.add_documents(embeddings, texts, metadata)

        # 重建 BM25 索引（增量添加简单重建）
        print("[manager]   重建 BM25 索引...", file=sys.stderr, flush=True)
        self.bm25_retriever.index(self.vector_store.documents)

        abs_path = os.path.abspath(doc_path)
        norm_path = _normalize_path(abs_path)
        if not any(_normalize_path(d['path']) == norm_path for d in self.doc_registry):
            self.doc_registry.append({'path': abs_path, 'type': doc_type})
            self._save_registry()

        if save:
            print("[manager]   保存索引...", file=sys.stderr, flush=True)
            self._save_index()

        return len(documents)

    def reload_all(self):
        """重新加载所有已注册的文档（全量重建索引）。"""
        self._init_components()
        # 清空现有索引
        from .vector_store import FAISSVectorStore as FVS
        from .bm25 import BM25Retriever as BMR
        self.vector_store = FVS()
        self.bm25_retriever = BMR()
        self.cache.clear()

        # 去重（registry 可能因历史原因有重复路径）
        seen = set()
        unique_entries = []
        for entry in self.doc_registry:
            key = _normalize_path(entry['path'])
            if key not in seen:
                seen.add(key)
                unique_entries.append(entry)

        total = 0
        valid_docs = []
        for entry in unique_entries:
            if os.path.exists(entry['path']):
                try:
                    count = self.add_document(entry['path'], entry['type'], save=False)
                    total += count
                    valid_docs.append(entry)
                except Exception as e:
                    print(f"[manager] 重新加载失败 {entry['path']}: {e}", file=sys.stderr, flush=True)
        self.doc_registry = valid_docs
        self._save_registry()
        self._save_index()
        return total

    def remove_document(self, doc_path: str):
        """从注册表和向量索引中移除文档。
        
        标记删除 + 压缩索引，确保 FAISS 和 BM25 索引一致。
        """
        abs_path = os.path.abspath(doc_path)
        source_name = os.path.basename(abs_path)

        # 1. 从注册表移除
        self.doc_registry = [d for d in self.doc_registry if d['path'] != abs_path]
        self._save_registry()

        # 2. 从 FAISS 索引标记删除
        if self.vector_store and self.vector_store.index is not None:
            removed = self.vector_store.remove_by_source(source_name)
            # 3. 压缩索引（真正清理向量）
            if removed > 0:
                self.vector_store.compact()
                # 重建 BM25
                if self.bm25_retriever:
                    self.bm25_retriever.index(self.vector_store.documents)
                self._save_index()
                print(f"[manager] 已移除文档 {source_name}: {removed} 个片段，索引已压缩", file=sys.stderr, flush=True)

    # ═══════════════════════════════════════════════
    # 检索
    # ═══════════════════════════════════════════════

    def _rewrite_query(self, query: str) -> str:
        """查询重写：将口语化问题改写成更适合检索的规范查询。"""
        if not self._llm_call or not self.query_rewrite:
            return query

        # 缓存检查
        cache_key = hashlib.md5(query.encode()).hexdigest()
        if cache_key in self._rewrite_cache:
            return self._rewrite_cache[cache_key]

        try:
            system_prompt = (
                "你是一个搜索查询优化助手。将用户的口语化问题改写为适合知识库检索的关键词查询。"
                "规则：\n"
                "1. 提取核心概念和术语\n"
                "2. 去除口语化词（如'怎么'、'为什么'、'帮我'等）\n"
                "3. 如果原问题已经很规范，直接返回原句\n"
                "4. 只返回改写后的查询，不要解释"
            )
            rewritten = self._llm_call(system_prompt, query).strip()
            if rewritten and len(rewritten) > 0:
                self._rewrite_cache[cache_key] = rewritten
                print(f"[manager] 查询重写: {query[:40]}... → {rewritten[:40]}...", file=sys.stderr, flush=True)
                return rewritten
        except Exception as e:
            print(f"[manager] 查询重写失败: {e}", file=sys.stderr, flush=True)
        return query

    def _compress_context(self, query: str, chunks: List[Dict]) -> List[str]:
        """上下文压缩：对每个 chunk 用 LLM 提取与 query 最相关的一句话摘要。
        
        返回压缩后的文本列表（不超过 max_context_chars）。
        """
        if not self._llm_call or not self.context_compress or not chunks:
            return [c['document'] for c in chunks]

        compressed = []
        total_chars = 0

        for chunk in chunks:
            text = chunk['document']
            # 短文本直接保留
            if len(text) <= 200:
                compressed.append(text)
                total_chars += len(text)
                continue

            try:
                system_prompt = (
                    "从以下知识片段中提取与用户问题最相关的 1-2 句话。"
                    "只返回提取的句子，不要添加任何解释。"
                )
                user_prompt = f"用户问题：{query}\n\n知识片段：{text}"
                summary = self._llm_call(system_prompt, user_prompt).strip()
                if summary and len(summary) > 10:
                    compressed.append(summary)
                    total_chars += len(summary)
                else:
                    compressed.append(text[:300])
                    total_chars += min(len(text), 300)
            except Exception:
                compressed.append(text[:300])
                total_chars += min(len(text), 300)

            if total_chars >= self.max_context_chars:
                break

        return compressed

    def search(self, query: str, top_k: int = None,
               score_threshold: float = None) -> list:
        """执行检索（支持混合检索 + 查询重写）。
        
        Returns:
            [{'document': str, 'metadata': dict, 'score': float, 'source': str}, ...]
        """
        try:
            if not self._initialized or self.vector_store is None or self.vector_store.index is None:
                return []

            k = top_k if top_k is not None else self.top_k
            threshold = score_threshold if score_threshold is not None else self.score_threshold

            # 查询重写
            search_query = self._rewrite_query(query)

            # 1. 稠密检索
            query_embedding = self.embedding_service.get_embedding(search_query, is_query=True)
            query_embedding = query_embedding.astype('float32')
            dense_results = self.vector_store.search(query_embedding, k * 2, threshold)

            # 2. 混合检索
            if self.hybrid_search and self.bm25_retriever and self.bm25_retriever._built:
                sparse_results = self.bm25_retriever.search(search_query, k * 2)
                from .bm25 import rrf_fusion
                results = rrf_fusion(
                    dense_results, sparse_results,
                    dense_weight=1.0 - self.bm25_weight,
                    top_k=k
                )
            else:
                results = dense_results[:k]

            # 3. 统一添加 source 字段
            for r in results:
                meta = r.get('metadata', {})
                r['source'] = meta.get('source', '')

            return results

        except Exception as e:
            print(f"[manager] 检索失败: {e}", file=sys.stderr, flush=True)
            return []

    def get_context(self, query: str, top_k: int = None) -> str:
        """获取用于增强生成的上下文（带来源引用和可选压缩）。
        
        Returns:
            格式化的上下文字符串，每段标注来源。
        """
        try:
            if not self._initialized or self.vector_store is None or self.vector_store.index is None:
                return ""

            k = top_k if top_k is not None else self.top_k
            results = self.search(query, k)

            if not results:
                return ""

            # 如果最高分仍低于阈值，说明知识库中没有相关信息，返回空
            max_score = max(r.get('score', 0) for r in results)
            if max_score < self.score_threshold:
                return ""

            # 上下文压缩
            if self.context_compress and self._llm_call:
                compressed_texts = self._compress_context(query, results)
            else:
                compressed_texts = [r['document'] for r in results]

            # 格式化输出（简洁，不标注编号）
            context_parts = []
            for result, text in zip(results, compressed_texts):
                source = os.path.basename(result.get("source") or "") or "未记录"
                context_parts.append(f"来源　{source}\n{text}")

            return "\n\n".join(context_parts)

        except Exception as e:
            print(f"[manager] 获取上下文失败: {e}", file=sys.stderr, flush=True)
            return ""
