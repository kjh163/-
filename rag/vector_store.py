import faiss
import numpy as np
import pickle


class FAISSVectorStore:
    def __init__(self):
        self.index = None
        self.documents = []
        self.metadata = []

    def add_documents(self, embeddings: np.ndarray, documents: list, metadata: list):
        if self.index is None:
            dimension = embeddings.shape[1]
            self.index = faiss.IndexFlatIP(dimension)

        faiss.normalize_L2(embeddings)
        self.index.add(embeddings)
        self.documents.extend(documents)
        self.metadata.extend(metadata)

    def search(self, query_embedding: np.ndarray, top_k: int = 3) -> list:
        query = np.array(query_embedding, dtype='float32').reshape(1, -1).copy()
        faiss.normalize_L2(query)

        scores, indices = self.index.search(query, top_k)

        results = []
        for i, idx in enumerate(indices[0]):
            if 0 <= idx < len(self.documents):
                results.append({
                    'document': self.documents[idx],
                    'metadata': self.metadata[idx],
                    'score': float(scores[0][i])
                })

        return results

    def save(self, path: str):
        faiss.write_index(self.index, f"{path}.faiss")
        with open(f"{path}.pkl", 'wb') as f:
            pickle.dump({
                'documents': self.documents,
                'metadata': self.metadata
            }, f)

    def load(self, path: str):
        self.index = faiss.read_index(f"{path}.faiss")
        with open(f"{path}.pkl", 'rb') as f:
            data = pickle.load(f)
            self.documents = data['documents']
            self.metadata = data['metadata']
