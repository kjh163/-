# 必须在 PyQt5 之前导入 onnxruntime，避免 DLL 冲突
# Python 3.14 改变了 DLL 加载顺序，PyQt5 加载的 Qt DLL 会干扰 onnxruntime
try:
    import onnxruntime  # noqa: F401
except ImportError:
    pass

from .manager import RAGManager
from .ui import RAGManagerUI
from .document_processor import DocumentProcessor
from .vector_store import FAISSVectorStore
from .embedding import LocalEmbeddingService
from .bm25 import BM25Retriever, rrf_fusion
