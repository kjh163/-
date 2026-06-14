import numpy as np
from rag.embedding import LocalEmbeddingService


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
