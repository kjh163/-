import os
import tempfile
from rag.document_processor import DocumentProcessor


def test_process_jsonl():
    processor = DocumentProcessor()
    test_data = '{"prompt":"问题","response":"答案"}\n'

    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write(test_data)
        f.flush()
        f_path = f.name

    try:
        result = processor.process_jsonl(f_path)
        assert len(result) == 1
        assert result[0]['type'] == 'qa'
        assert '问题' in result[0]['content']
    finally:
        os.unlink(f_path)


def test_split_text():
    processor = DocumentProcessor()
    text = "这是一段测试文本，用于验证文本分割功能。" * 20
    chunks = processor._split_text(text, chunk_size=100)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 100
