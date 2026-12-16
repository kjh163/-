import json
import os
from typing import List, Dict


def _load_rag_config():
    """加载 RAG 配置"""
    config_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "config", "rag.json"
    )
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
            return cfg.get("rag", {})
    except Exception:
        return {}


class DocumentProcessor:
    def __init__(self):
        cfg = _load_rag_config()
        self.chunk_size = cfg.get("chunk_size", 500)
        self.chunk_overlap = cfg.get("chunk_overlap", 80)

    def process_pdf(self, pdf_path: str) -> List[Dict]:
        try:
            import PyPDF2
            with open(pdf_path, 'rb') as f:
                reader = PyPDF2.PdfReader(f)
                text = ""
                for page in reader.pages:
                    text += page.extract_text()

            chunks = self._split_text(text)
            return [{
                'content': chunk,
                'source': os.path.basename(pdf_path),
                'path': pdf_path,
                'type': 'pdf',
                'page': i
            } for i, chunk in enumerate(chunks)]
        except Exception as e:
            raise Exception(f"PDF处理失败: {str(e)}")

    def process_jsonl(self, jsonl_path: str) -> List[Dict]:
        qa_pairs = []
        with open(jsonl_path, 'r', encoding='utf-8') as f:
            for line in f:
                data = json.loads(line.strip())
                qa_text = f"问题：{data['prompt']}\n答案：{data['response']}"
                qa_pairs.append({
                    'content': qa_text,
                    'source': os.path.basename(jsonl_path),
                    'path': jsonl_path,
                    'type': 'qa',
                    'question': data['prompt'],
                    'answer': data['response']
                })
        return qa_pairs

    def _split_text(self, text: str, chunk_size: int = None, chunk_overlap: int = None) -> List[str]:
        """按句子边界切分文本，带重叠窗口。
        
        先按中文标点断句；达到 chunk_size 时输出一个 chunk，
        新 chunk 保留上一个 chunk 尾部 overlap 个字符的内容。
        """
        if chunk_size is None:
            chunk_size = self.chunk_size
        if chunk_overlap is None:
            chunk_overlap = self.chunk_overlap

        chunks = []
        current_chunk = ""
        sentences = text.replace('。', '。\n').replace('！', '！\n').replace('？', '？\n').replace('；', '；\n').split('\n')

        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(current_chunk) + len(sentence) > chunk_size:
                if current_chunk:
                    chunks.append(current_chunk)
                # 新 chunk 从上一 chunk 尾部 overlap 字符开始
                if chunk_overlap > 0 and current_chunk:
                    overlap_start = max(0, len(current_chunk) - chunk_overlap)
                    current_chunk = current_chunk[overlap_start:] + sentence
                else:
                    current_chunk = sentence
            else:
                current_chunk += sentence

        if current_chunk:
            chunks.append(current_chunk)

        return chunks
