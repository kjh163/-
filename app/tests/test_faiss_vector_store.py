import numpy as np
import tempfile
import os
from rag.vector_store import FAISSVectorStore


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
