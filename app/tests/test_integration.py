import tempfile
import os
import time
from rag.manager import RAGManager


def test_full_workflow():
    manager = RAGManager()

    test_data = '{"prompt":"声速测量原理","response":"声速测量基于v=fλ公式"}\n'
    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write(test_data)
        f.flush()
        f_path = f.name

    try:
        count = manager.add_document(f_path, 'jsonl')
        assert count == 1

        results = manager.search("声速")
        assert len(results) > 0

        context = manager.get_context("声速测量")
        assert "声速" in context
    finally:
        os.unlink(f_path)


def test_search_performance():
    manager = RAGManager()

    test_data = '{"prompt":"声速测量原理","response":"声速测量基于v=fλ公式"}\n'
    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write(test_data)
        f.flush()
        f_path = f.name

    try:
        manager.add_document(f_path, 'jsonl')

        start = time.time()
        results = manager.search("声速测量原理")
        end = time.time()

        assert len(results) > 0
        assert (end - start) < 5.0
    finally:
        os.unlink(f_path)
