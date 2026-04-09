"""Vector store service for the simplified MVP RAG backend."""

import shutil
from pathlib import Path
from typing import List

from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langsmith import traceable

from app.services.embedding_service import EmbeddingService


class VectorStoreService:
    """Create and load one FAISS index per collection."""

    def __init__(self, embedding_service: EmbeddingService, root_path: str = "./faiss_index") -> None:
        self.embedding_service = embedding_service
        self.root_path = Path(root_path)

    def get_collection_path(self, collection_name: str) -> Path:
        """Return the FAISS folder for a collection."""
        return self.root_path / collection_name

    @traceable(name="build_vector_store")
    def build(self, collection_name: str, chunks: List[Document]) -> FAISS:
        """Build and persist a FAISS index for a collection."""
        if not chunks:
            raise ValueError("No hay chunks para indexar.")

        collection_path = self.get_collection_path(collection_name)
        shutil.rmtree(collection_path, ignore_errors=True)
        collection_path.mkdir(parents=True, exist_ok=True)

        texts = [chunk.page_content for chunk in chunks]
        metadatas = [chunk.metadata or {} for chunk in chunks]
        vectors = self.embedding_service.embed_documents(texts)

        vectorstore = FAISS.from_embeddings(
            text_embeddings=list(zip(texts, vectors)),
            embedding=self.embedding_service.embeddings_model,
            metadatas=metadatas,
        )
        vectorstore.save_local(str(collection_path))
        return vectorstore

    def load(self, collection_name: str) -> FAISS:
        """Load an existing collection index from disk."""
        collection_path = self.get_collection_path(collection_name)
        if not collection_path.exists():
            raise FileNotFoundError(f"La coleccion '{collection_name}' no existe.")

        index_file = collection_path / "index.faiss"
        metadata_file = collection_path / "index.pkl"
        if not index_file.exists() or not metadata_file.exists():
            raise FileNotFoundError(f"La coleccion '{collection_name}' no tiene un indice FAISS valido.")

        return FAISS.load_local(
            str(collection_path),
            self.embedding_service.embeddings_model,
            allow_dangerous_deserialization=True,
        )
