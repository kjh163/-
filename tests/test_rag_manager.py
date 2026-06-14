import tempfile
import os
from rag.manager import RAGManager


def test_add_document_jsonl():
    manager = RAGManager()
    test_data = '{"prompt":"问题","response":"答案"}\n'

    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write(test_data)
        f.flush()
        f_path = f.name

    try:
        count = manager.add_document(f_path, 'jsonl')
        assert count == 1
    finally:
        os.unlink(f_path)


def test_search():
    manager = RAGManager()
    test_data = '{"prompt":"声速测量原理","response":"声速测量基于v=fλ公式"}\n'

    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write(test_data)
        f.flush()
        f_path = f.name

    try:
        manager.add_document(f_path, 'jsonl')
        results = manager.search("声速测量")
        assert len(results) > 0
        assert '声速' in results[0]['document']
    finally:
        os.unlink(f_path)
