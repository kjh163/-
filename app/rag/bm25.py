"""BM25 稀疏检索模块 —— 基于 jieba 分词的中文 BM25 检索。"""
import os
import sys
import pickle
import numpy as np
from typing import List, Dict, Tuple

print("[bm25.py] 模块已加载", file=sys.stderr, flush=True)


class BM25Retriever:
    """轻量 BM25 检索器，使用 jieba 分词 + 自实现 BM25。"""

    def __init__(self):
        self.documents: List[str] = []
        self._tokenized: List[List[str]] = []   # 每篇文档的分词结果
        self._doc_len: List[int] = []            # 每篇文档的词数
        self._avgdl: float = 0.0                 # 平均文档长度
        self._df: Dict[str, int] = {}            # 词 → 包含该词的文档数
        self._idf: Dict[str, float] = {}         # 词 → IDF 值
        self._k1: float = 1.5
        self._b: float = 0.75
        self._built: bool = False

    def _tokenize(self, text: str) -> List[str]:
        """jieba 分词（精确模式），过滤纯标点/空白。"""
        try:
            import jieba
        except ImportError:
            # 无 jieba 时退化为字符级 2-gram
            text = text.replace(' ', '')
            return [text[i:i+2] for i in range(max(0, len(text)-1))]
        tokens = jieba.lcut(text)
        return [t.strip() for t in tokens if t.strip() and not self._is_punct(t.strip())]

    @staticmethod
    def _is_punct(token: str) -> bool:
        """判断 token 是否为纯标点/空白。"""
        import unicodedata
        for ch in token:
            cat = unicodedata.category(ch)
            if cat[0] not in ('P', 'Z', 'C'):
                return False
        return True

    def index(self, documents: List[str]):
        """建立 BM25 索引。"""
        self.documents = list(documents)
        self._tokenized = [self._tokenize(doc) for doc in documents]
        self._doc_len = [len(tokens) for tokens in self._tokenized]
        self._avgdl = np.mean(self._doc_len) if self._doc_len else 0

        # 计算 DF (document frequency)
        self._df.clear()
        for tokens in self._tokenized:
            for token in set(tokens):
                self._df[token] = self._df.get(token, 0) + 1

        # 计算 IDF
        N = len(documents)
        self._idf = {
            token: np.log((N - df + 0.5) / (df + 0.5) + 1.0)
            for token, df in self._df.items()
        }
        self._built = True

    def search(self, query: str, top_k: int = 5) -> List[Dict]:
        """BM25 检索，返回带分数的结果列表。"""
        if not self._built:
            return []

        query_tokens = self._tokenize(query)
        scores = np.zeros(len(self.documents))

        for token in query_tokens:
            idf = self._idf.get(token, 0)
            if idf == 0:
                continue
            for i, doc_tokens in enumerate(self._tokenized):
                tf = doc_tokens.count(token)
                if tf == 0:
                    continue
                doc_len = self._doc_len[i]
                numerator = tf * (self._k1 + 1)
                denominator = tf + self._k1 * (1 - self._b + self._b * doc_len / self._avgdl)
                scores[i] += idf * numerator / denominator

        # 取 top_k
        if len(self.documents) <= top_k:
            top_indices = np.argsort(scores)[::-1]
        else:
            top_indices = np.argpartition(scores, -top_k)[-top_k:]
            top_indices = top_indices[np.argsort(scores[top_indices])[::-1]]

        results = []
        for idx in top_indices:
            if scores[idx] > 0:
                results.append({
                    'document': self.documents[idx],
                    'score': float(scores[idx]),
                    'index': int(idx)
                })
        return results

    def save(self, path: str):
        """保存 BM25 索引到磁盘。"""
        with open(path, 'wb') as f:
            pickle.dump({
                'documents': self.documents,
                '_tokenized': self._tokenized,
                '_doc_len': self._doc_len,
                '_avgdl': self._avgdl,
                '_df': self._df,
                '_idf': self._idf,
                '_built': self._built,
            }, f)

    def load(self, path: str):
        """从磁盘加载 BM25 索引。"""
        with open(path, 'rb') as f:
            data = pickle.load(f)
            self.documents = data['documents']
            self._tokenized = data['_tokenized']
            self._doc_len = data['_doc_len']
            self._avgdl = data['_avgdl']
            self._df = data['_df']
            self._idf = data['_idf']
            self._built = data.get('_built', True)


def rrf_fusion(dense_results: List[Dict], sparse_results: List[Dict],
               dense_weight: float = 0.7, top_k: int = 5, k: int = 60) -> List[Dict]:
    """RRF (Reciprocal Rank Fusion) 融合稠密和稀疏检索结果。
    
    Args:
        dense_results: 稠密检索结果 (FAISS)，每条含 'document' 和 'score'
        sparse_results: 稀疏检索结果 (BM25)，每条含 'document' 和 'score'
        dense_weight: 稠密检索权重 (0~1)，sparse 权重 = 1 - dense_weight
        top_k: 最终返回的结果数
        k: RRF 平滑参数（默认60）
    
    Returns:
        融合后的 top_k 结果列表
    """
    doc_scores: Dict[str, float] = {}
    doc_map: Dict[str, Dict] = {}  # text → full result entry

    # 稠密结果（score 已归一化，范围 -1~1 for IP，转为 0~1）
    for rank, item in enumerate(dense_results):
        text = item['document']
        # 将 cosine similarity (-1..1) 映射到 0..1
        norm_score = (item['score'] + 1) / 2.0
        rrf_score = 1.0 / (k + rank + 1)
        doc_scores[text] = doc_scores.get(text, 0) + dense_weight * rrf_score
        doc_map[text] = item

    # 稀疏结果
    for rank, item in enumerate(sparse_results):
        text = item['document']
        rrf_score = 1.0 / (k + rank + 1)
        doc_scores[text] = doc_scores.get(text, 0) + (1 - dense_weight) * rrf_score
        if text not in doc_map:
            doc_map[text] = item

    # 按融合分数排序
    sorted_texts = sorted(doc_scores, key=doc_scores.get, reverse=True)[:top_k]

    results = []
    for text in sorted_texts:
        entry = dict(doc_map[text])
        entry['fusion_score'] = doc_scores[text]
        results.append(entry)

    return results
