"""Pydantic models for the hybrid RAG + analytics ask endpoint."""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from app.models.analytics import Insight


class AskRequest(BaseModel):
    """Minimal request contract for the hybrid ask endpoint."""

    question: str
    collection: str
    conversation_id: Optional[str] = None


class FuenteContexto(BaseModel):
    """Returned chunk metadata used to answer a RAG question."""

    file_name: Optional[str] = None
    page_number: Optional[int] = None
    chunk_type: Optional[str] = None
    dataset_id: Optional[str] = None
    dictionary_id: Optional[str] = None
    asset_id: Optional[str] = None
    priority: Optional[str] = None
    snippet: Optional[str] = None
    content: Optional[str] = None


class AskResponse(BaseModel):
    """Response contract for the hybrid ask endpoint."""

    question: str
    final_query: str
    source: Literal["rag", "pandas"]
    answer: str
    collection: str
    dataset_ids: List[str] = Field(default_factory=list)
    used_columns: List[str] = Field(default_factory=list)
    used_metrics: List[str] = Field(default_factory=list)
    files_consulted: List[str] = Field(default_factory=list)
    context_docs: List[FuenteContexto] = Field(default_factory=list)
    insights: List[Insight] = Field(default_factory=list)
    data_used: Optional[List[str]] = None
    response_time_sec: float
