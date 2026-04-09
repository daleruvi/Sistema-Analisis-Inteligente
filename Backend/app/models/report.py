"""Pydantic models for deterministic executive reports."""

from typing import Any, Dict, List

from pydantic import BaseModel, Field

from app.models.analytics import Insight


class ExecutiveReport(BaseModel):
    summary: List[str] = Field(default_factory=list)
    insights_by_category: Dict[str, List[Insight]] = Field(default_factory=dict)
    recommendations: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ExecutiveReportRequest(BaseModel):
    collection: str


class ExecutiveReportResponse(BaseModel):
    collection: str
    report: ExecutiveReport
    markdown: str
