import faiss
import numpy as np
import pickle
from typing import List, Dict, Optional


class FAISSVectorStore:
    def __init__(self):
        self.index = None
        self.documents: List[str] = []
        self.metadata: List[Dict] = []

    def add_documents(self, embeddings: np.ndarray, documents: list, metadata: list):
        if self.index is None:
            dimension = embeddings.shape[1]
            self.index = faiss.IndexFlatIP(dimension)

        faiss.normalize_L2(embeddings)
        self.index.add(embeddings)
        self.documents.extend(documents)
        self.metadata.extend(metadata)

    def search(self, query_embedding: np.ndarray, top_k: int = 3,
               score_threshold: float = 0.0) -> list:
        query = np.array(query_embedding, dtype='float32').reshape(1, -1).copy()
        faiss.normalize_L2(query)

        if self.index is None or self.index.ntotal == 0:
            return []

        actual_k = min(top_k, self.index.ntotal)
        scores, indices = self.index.search(query, actual_k)

        results = []
        for i, idx in enumerate(indices[0]):
            if 0 <= idx < len(self.documents):
                score = float(scores[0][i])
                if score_threshold > 0 and score < score_threshold:
                    continue
                results.append({
                    'document': self.documents[idx],
                    'metadata': self.metadata[idx],
                    'score': score
                })

        return results

    def remove_by_source(self, source: str) -> int:
        """按 source 字段标记删除文档块（FAISS 不支持直接删除，需重建）。
        
        返回移除的文档块数量。实际向量仍留在索引中，
        但文档和元数据被清空为占位符，检索时会跳过。
        """
        removed = 0
        for i in range(len(self.documents)):
            meta = self.metadata[i]
            if (meta.get('source') == source or meta.get('path', '').endswith(source)):
                self.documents[i] = ''
                self.metadata[i] = {'source': '', 'type': '_deleted', 'page': -1}
                removed += 1
        return removed

    def compact(self):
        """压缩索引：移除已标记删除的条目，重建 FAISS 索引。"""
        keep_indices = [
            i for i, meta in enumerate(self.metadata)
            if meta.get('type') != '_deleted'
        ]
        if len(keep_indices) == len(self.documents):
            return 0  # 没有需要清理的

        # 重建索引
        old_embeddings = self.index.reconstruct_n(0, self.index.ntotal)
        new_embeddings = old_embeddings[keep_indices]
        new_documents = [self.documents[i] for i in keep_indices]
        new_metadata = [self.metadata[i] for i in keep_indices]

        dimension = new_embeddings.shape[1]
        new_index = faiss.IndexFlatIP(dimension)
        faiss.normalize_L2(new_embeddings)
        new_index.add(new_embeddings)

        removed_count = self.index.ntotal - len(keep_indices)
        self.index = new_index
        self.documents = new_documents
        self.metadata = new_metadata
        return removed_count

    def save(self, path: str):
        # Windows 的 FAISS 文件接口无法打开部分中文路径，保留原索引格式。
        faiss.serialize_index(self.index).tofile(f"{path}.faiss")
        with open(f"{path}.pkl", 'wb') as f:
            pickle.dump({
                'documents': self.documents,
                'metadata': self.metadata
            }, f)

    def load(self, path: str):
        self.index = faiss.deserialize_index(np.fromfile(f"{path}.faiss", dtype=np.uint8))
        with open(f"{path}.pkl", 'rb') as f:
            data = pickle.load(f)
            self.documents = data['documents']
            self.metadata = data['metadata']
