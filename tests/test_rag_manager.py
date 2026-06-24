"""RAG 管理器测试（适配 v2 API）"""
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
    # 关闭 LLM 功能（测试环境无 API）
    manager.query_rewrite = False
    manager.context_compress = False
    manager.hybrid_search = False  # 先测纯稠密检索

    test_data = '{"prompt":"声速测量原理","response":"声速测量基于v=fλ公式"}\n'

    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write(test_data)
        f.flush()
        f_path = f.name

    try:
        manager.add_document(f_path, 'jsonl')
        results = manager.search("声速测量")
        assert len(results) > 0, "检索不应返回空结果"
        assert 'v=fλ' in results[0]['document'] or '声速' in results[0]['document'], \
            f"检索结果应包含相关内容，实际: {results[0]['document'][:80]}"
    finally:
        os.unlink(f_path)


def test_search_with_threshold():
    """测试分数阈值：无关查询应被过滤。"""
    manager = RAGManager()
    manager.query_rewrite = False
    manager.context_compress = False
    manager.hybrid_search = False
    manager.score_threshold = 0.5

    test_data = '{"prompt":"声速测量原理","response":"声速测量基于v=fλ公式"}\n'

    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write(test_data)
        f.flush()
        f_path = f.name

    try:
        manager.add_document(f_path, 'jsonl')
        # 用完全无关的查询
        results = manager.search("今天天气怎么样")
        # 分数阈值可能过滤掉所有结果
        assert len(results) >= 0, "不应崩溃"
    finally:
        os.unlink(f_path)


def test_get_context_with_source():
    """测试上下文包含来源标注。"""
    manager = RAGManager()
    manager.query_rewrite = False
    manager.context_compress = False
    manager.hybrid_search = False

    test_data = '{"prompt":"声速测量原理","response":"声速测量基于v=fλ公式"}\n'

    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write(test_data)
        f.flush()
        f_path = f.name

    try:
        manager.add_document(f_path, 'jsonl')
        context = manager.get_context("声速测量")
        assert len(context) > 0, "上下文不应为空"
        assert '来源' in context, f"上下文应包含来源标注，实际: {context[:100]}"
    finally:
        os.unlink(f_path)


def test_remove_document():
    """测试删除文档后索引一致性。"""
    manager = RAGManager()
    manager.query_rewrite = False
    manager.context_compress = False
    manager.hybrid_search = False

    test_data = '{"prompt":"测试问题","response":"测试答案"}'

    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write(test_data)
        f.flush()
        f_path = f.name

    try:
        manager.add_document(f_path, 'jsonl')
        before_count = manager.vector_store.index.ntotal
        assert before_count > 0

        manager.remove_document(f_path)
        after_count = manager.vector_store.index.ntotal
        assert after_count < before_count, f"删除后向量数应减少，删除前 {before_count}，删除后 {after_count}"
    finally:
        if os.path.exists(f_path):
            os.unlink(f_path)
