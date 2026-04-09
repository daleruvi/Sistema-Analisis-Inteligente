"""Embedding service used by the simplified MVP RAG pipeline."""

import os
from typing import List

from langchain_google_genai import GoogleGenerativeAIEmbeddings

EMBEDDINGS_MODEL = "models/gemini-embedding-001"


class EmbeddingService:
    """Small wrapper around Gemini embeddings."""

    def __init__(self) -> None:
        self.model = EMBEDDINGS_MODEL
        self._embeddings_model = None

    @property
    def embeddings_model(self):
        """Instantiate Gemini embeddings only when they are needed."""
        if self._embeddings_model is not None:
            return self._embeddings_model

        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise ValueError(
                "GOOGLE_API_KEY es requerida para generar embeddings. "
                "Configura la variable de entorno antes de indexar documentos."
            )

        self._embeddings_model = GoogleGenerativeAIEmbeddings(model=self.model, google_api_key=api_key)
        return self._embeddings_model

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Embed a list of texts and return their vectors."""
        clean_texts = [str(text or "") for text in texts]
        if not clean_texts:
            raise ValueError("No hay textos para generar embeddings.")
        return self.embeddings_model.embed_documents(clean_texts)
