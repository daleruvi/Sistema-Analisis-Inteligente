"""Retrieval service for the simplified MVP RAG pipeline."""

from typing import List

from langchain_core.documents import Document
from langchain_community.vectorstores import FAISS
from langsmith import traceable

DEFAULT_TOP_K = 4


class RetrievalService:
    """Run plain top-k similarity search over a FAISS index."""

    def __init__(self, vectorstore: FAISS, top_k: int = DEFAULT_TOP_K) -> None:
        self.vectorstore = vectorstore
        self.top_k = top_k

    @traceable(name="retrieve_documents")
    def retrieve_documents(self, query: str) -> List[Document]:
        """Return the most similar chunks for a question."""
        if not query or not query.strip():
            return []
        return self.vectorstore.similarity_search(query, k=self.top_k)
