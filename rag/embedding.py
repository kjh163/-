import os
import sys
import numpy as np

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'huggingface_cache')

# 强制离线模式 + Windows 兼容性设置
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HOME'] = CACHE_DIR
os.environ['TRANSFORMERS_OFFLINE'] = '1'
os.environ['HF_DATASETS_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_PROGRESS_BARS'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['HF_HUB_DISABLE_SYMLINKS_WARNING'] = '1'
os.environ['HF_HUB_DISABLE_FILE_LOCKING'] = '1'
os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] = '1'
# 禁用 GPU
os.environ['CUDA_VISIBLE_DEVICES'] = ''
# 防止 OpenMP 多线程冲突
os.environ['OMP_NUM_THREADS'] = '1'
os.environ['MKL_NUM_THREADS'] = '1'
os.environ['OPENBLAS_NUM_THREADS'] = '1'

print("[embedding.py] 模块已加载", file=sys.stderr, flush=True)

MODEL_NAME = 'sentence-transformers/all-MiniLM-L6-v2'


class LocalEmbeddingService:
    def __init__(self):
        self.model = None
        self.tokenizer = None

    @staticmethod
    def _resolve_model_path():
        """直接定位本地缓存的模型 snapshot 目录，不走 HF 缓存解析"""
        hub_dir = os.path.join(CACHE_DIR, 'hub', 'models--sentence-transformers--all-MiniLM-L6-v2')
        snapshots_dir = os.path.join(hub_dir, 'snapshots')
        if os.path.isdir(snapshots_dir):
            entries = os.listdir(snapshots_dir)
            if entries:
                return os.path.join(snapshots_dir, entries[0])
        # fallback: 尝试使用模型名让 HF 解析
        return MODEL_NAME

    def _load_model(self):
        if self.model is not None:
            return
        print("[embedding] 开始加载模型...", file=sys.stderr, flush=True)

        print("[embedding] 导入 torch...", file=sys.stderr, flush=True)
        import torch
        print("[embedding] torch 导入完成", file=sys.stderr, flush=True)
        torch.set_num_threads(1)
        torch.set_num_interop_threads(1)

        print("[embedding] 导入 transformers...", file=sys.stderr, flush=True)
        from transformers import AutoTokenizer, AutoModel
        print("[embedding] transformers 导入完成", file=sys.stderr, flush=True)

        model_path = self._resolve_model_path()
        print(f"[embedding] 模型路径: {model_path}", file=sys.stderr, flush=True)

        print("[embedding] 加载 tokenizer...", file=sys.stderr, flush=True)
        self.tokenizer = AutoTokenizer.from_pretrained(model_path)
        print("[embedding] tokenizer 加载完成", file=sys.stderr, flush=True)

        print("[embedding] 加载模型 (cpu)...", file=sys.stderr, flush=True)
        self.model = AutoModel.from_pretrained(model_path)
        self.model.eval()
        self.model.to('cpu')
        print("[embedding] 模型加载完成", file=sys.stderr, flush=True)

    def _mean_pooling(self, model_output, attention_mask):
        """对 token embeddings 做 mean pooling"""
        import torch
        token_embeddings = model_output[0]
        input_mask_expanded = attention_mask.unsqueeze(-1).expand(token_embeddings.size()).float()
        return torch.sum(token_embeddings * input_mask_expanded, 1) / torch.clamp(
            input_mask_expanded.sum(1), min=1e-9
        )

    def _encode(self, texts: list) -> np.ndarray:
        import torch
        encoded = self.tokenizer(
            texts,
            padding=True,
            truncation=True,
            max_length=256,
            return_tensors='pt',
        )
        with torch.no_grad():
            model_output = self.model(**encoded)
        embeddings = self._mean_pooling(model_output, encoded['attention_mask'])
        # L2 归一化，与 SentenceTransformer 行为一致
        embeddings = torch.nn.functional.normalize(embeddings, p=2, dim=1)
        return embeddings.cpu().numpy().astype('float32')

    def get_embedding(self, text: str) -> np.ndarray:
        self._load_model()
        return self._encode([text])[0]

    def get_embeddings(self, texts: list) -> np.ndarray:
        self._load_model()
        return self._encode(texts)
