"""Pydantic response models for the simplified upload endpoint."""

from typing import List, Optional

from pydantic import BaseModel


class ProcessedFile(BaseModel):
    """Information about a file successfully parsed and indexed."""

    filename: str
    file_type: str
    chunks_created: int


class RejectedFile(BaseModel):
    """Information about a file rejected during upload."""

    filename: str
    reason: str


class LoadDocumentsResponse(BaseModel):
    """Response for the synchronous multipart document upload endpoint."""

    success: bool
    message: str
    collection_name: str
    files_indexed: List[ProcessedFile]
    files_rejected: List[RejectedFile]
    total_chunks: int
    total_embeddings: int
    vector_store_path: str
    parsing_errors: Optional[List[str]] = None
