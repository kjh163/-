import json
from typing import List, Dict


class DocumentProcessor:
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
                'source': pdf_path,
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
                    'source': jsonl_path,
                    'type': 'qa',
                    'question': data['prompt'],
                    'answer': data['response']
                })
        return qa_pairs

    def _split_text(self, text: str, chunk_size: int = 500) -> List[str]:
        chunks = []
        current_chunk = ""
        sentences = text.replace('。', '。\n').replace('！', '！\n').replace('？', '？\n').split('\n')

        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(current_chunk) + len(sentence) > chunk_size:
                if current_chunk:
                    chunks.append(current_chunk)
                current_chunk = sentence
            else:
                current_chunk += sentence

        if current_chunk:
            chunks.append(current_chunk)

        return chunks
