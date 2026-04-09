"""Chunking service for the simplified MVP RAG pipeline."""

from typing import Any, Dict, List

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200


class ChunkingService:
    """Split already parsed documents into smaller searchable chunks."""

    def __init__(self) -> None:
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
            separators=["\n\n", "\n", ". ", " ", ""],
        )

    def split_documents(self, documents: List[Document]) -> List[Document]:
        """Return chunked documents with minimal metadata enrichment."""
        chunks: List[Document] = []

        for document in documents:
            split_chunks = self.splitter.split_documents([document])
            for index, chunk in enumerate(split_chunks):
                chunk.metadata.update(document.metadata or {})
                chunk.metadata.update(
                    {
                        "chunk_index": index,
                        "chunk_size": len(chunk.page_content),
                        "chunk_type": chunk.metadata.get("chunk_type", "text"),
                    }
                )
            chunks.extend(split_chunks)

        return chunks

    @staticmethod
    def get_chunking_statistics(chunks: List[Document]) -> Dict[str, Any]:
        """Return small chunking metrics used by the upload response."""
        if not chunks:
            return {
                "avg_chunk_size": 0,
                "min_chunk_size": 0,
                "max_chunk_size": 0,
                "total_chunks": 0,
                "total_characters_processed": 0,
            }

        sizes = [len(chunk.page_content) for chunk in chunks]
        return {
            "avg_chunk_size": sum(sizes) / len(sizes),
            "min_chunk_size": min(sizes),
            "max_chunk_size": max(sizes),
            "total_chunks": len(chunks),
            "total_characters_processed": sum(sizes),
        }
