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
os.environ['CUDA_VISIBLE_DEVICES'] = ''
os.environ['OMP_NUM_THREADS'] = '1'
os.environ['MKL_NUM_THREADS'] = '1'
os.environ['OPENBLAS_NUM_THREADS'] = '1'

print("[embedding.py] 模块已加载", file=sys.stderr, flush=True)

MODEL_NAME = 'sentence-transformers/all-MiniLM-L6-v2'


class LocalEmbeddingService:
    def __init__(self):
        self.model = None       # ONNX: ort.InferenceSession; PyTorch: AutoModel
        self.tokenizer = None   # transformers tokenizer (fallback)
        self._fast_tokenizer = None  # tokenizers.Tokenizer (fast path)
        self._use_onnx = False

    @staticmethod
    def _resolve_model_path():
        """定位本地缓存的模型 snapshot 目录"""
        hub_dir = os.path.join(CACHE_DIR, 'hub', 'models--sentence-transformers--all-MiniLM-L6-v2')
        snapshots_dir = os.path.join(hub_dir, 'snapshots')
        if os.path.isdir(snapshots_dir):
            entries = os.listdir(snapshots_dir)
            if entries:
                return os.path.join(snapshots_dir, entries[0])
        return MODEL_NAME

    def _load_model(self):
        if self.model is not None:
            return

        model_dir = self._resolve_model_path()
        onnx_path = os.path.join(os.path.dirname(model_dir), 'model.onnx')

        # 优先 ONNX Runtime（加载 ~1秒，推理快 2-3x）
        if os.path.exists(onnx_path):
            self._load_onnx(onnx_path, model_dir)
        else:
            self._load_pytorch(model_dir)

    def _load_onnx(self, onnx_path, model_dir):
        print("[embedding] 加载 ONNX 模型...", file=sys.stderr, flush=True)
        import onnxruntime as ort
        sess_options = ort.SessionOptions()
        sess_options.intra_op_num_threads = 1
        sess_options.inter_op_num_threads = 1
        self.model = ort.InferenceSession(onnx_path, sess_options, providers=['CPUExecutionProvider'])
        self._use_onnx = True

        # 用轻量 tokenizers 库加载，避免 import transformers（~12秒）
        print("[embedding] 加载 tokenizer (fast)...", file=sys.stderr, flush=True)
        from tokenizers import Tokenizer
        tokenizer_path = os.path.join(model_dir, 'tokenizer.json')
        if os.path.exists(tokenizer_path):
            self._fast_tokenizer = Tokenizer.from_file(tokenizer_path)
            self._fast_tokenizer.no_padding()  # 禁用默认 padding
        else:
            # 回退到 transformers（首次运行导出 ONNX 时会生成 tokenizer.json）
            from transformers import AutoTokenizer
            self.tokenizer = AutoTokenizer.from_pretrained(model_dir)
        print("[embedding] ONNX 模型就绪", file=sys.stderr, flush=True)

    def _load_pytorch(self, model_dir):
        print("[embedding] ONNX 未找到，回退 PyTorch...", file=sys.stderr, flush=True)
        import torch
        torch.set_num_threads(1)
        torch.set_num_interop_threads(1)

        from transformers import AutoTokenizer, AutoModel
        model_path = model_dir if os.path.isdir(model_dir) else MODEL_NAME
        self.tokenizer = AutoTokenizer.from_pretrained(model_path)
        self.model = AutoModel.from_pretrained(model_path)
        self.model.eval()
        self.model.to('cpu')
        self._use_onnx = False
        print("[embedding] PyTorch 模型就绪", file=sys.stderr, flush=True)

    def _mean_pooling_onnx(self, token_embeddings, attention_mask):
        """ONNX 输出的 mean pooling"""
        input_mask_expanded = np.expand_dims(attention_mask, -1).repeat(token_embeddings.shape[-1], axis=-1)
        return np.sum(token_embeddings * input_mask_expanded, axis=1) / np.clip(
            input_mask_expanded.sum(axis=1), 1e-9, None
        )

    def _mean_pooling_pt(self, model_output, attention_mask):
        import torch
        token_embeddings = model_output[0]
        input_mask_expanded = attention_mask.unsqueeze(-1).expand(token_embeddings.size()).float()
        return torch.sum(token_embeddings * input_mask_expanded, 1) / torch.clamp(
            input_mask_expanded.sum(1), min=1e-9
        )

    def _encode_onnx(self, texts):
        if isinstance(texts, str):
            texts = [texts]

        # 优先使用快速 tokenizer（避免 import transformers ~12秒）
        if hasattr(self, '_fast_tokenizer') and self._fast_tokenizer is not None:
            all_ids = [self._fast_tokenizer.encode(t, add_special_tokens=True).ids[:256] for t in texts]
            max_len = max(len(ids) for ids in all_ids) if all_ids else 0
            input_ids = np.zeros((len(all_ids), max_len), dtype=np.int64)
            attention_mask = np.zeros((len(all_ids), max_len), dtype=np.int64)
            for i, ids in enumerate(all_ids):
                input_ids[i, :len(ids)] = ids
                attention_mask[i, :len(ids)] = 1
        else:
            encoded = self.tokenizer(
                texts, padding=True, truncation=True, max_length=256, return_tensors='np'
            )
            input_ids = encoded['input_ids'].astype(np.int64)
            attention_mask = encoded['attention_mask'].astype(np.int64)

        outputs = self.model.run(None, {'input_ids': input_ids, 'attention_mask': attention_mask})
        embeddings = self._mean_pooling_onnx(outputs[0], attention_mask)
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        embeddings = embeddings / np.clip(norms, 1e-9, None)
        return embeddings.astype('float32')

    def _encode_pt(self, texts):
        import torch
        encoded = self.tokenizer(
            texts, padding=True, truncation=True, max_length=256, return_tensors='pt',
        )
        with torch.no_grad():
            model_output = self.model(**encoded)
        embeddings = self._mean_pooling_pt(model_output, encoded['attention_mask'])
        embeddings = torch.nn.functional.normalize(embeddings, p=2, dim=1)
        return embeddings.cpu().numpy().astype('float32')

    def get_embedding(self, text: str) -> np.ndarray:
        self._load_model()
        if self._use_onnx:
            emb = self._encode_onnx([text])
            return emb[0] if len(emb.shape) > 1 else emb
        return self._encode_pt([text])[0]

    def get_embeddings(self, texts: list) -> np.ndarray:
        self._load_model()
        if self._use_onnx:
            return self._encode_onnx(texts)
        return self._encode_pt(texts)
