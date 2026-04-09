"""Pydantic models for the interactive dataset onboarding flow."""

from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field


class ProposedDataset(BaseModel):
    dataset_id: str
    sheet_name: Optional[str] = None
    columns_detected: List[str] = Field(default_factory=list)
    metric_column_detected: bool = False


class AvailableSheet(BaseModel):
    sheet_name: str
    rows: int
    columns: List[str] = Field(default_factory=list)
    metric_column_detected: bool = False
    sheet_role: str = "dataset_candidate"


class UploadDiscoveryResponse(BaseModel):
    file_id: str
    collection_name: str
    file_name: str
    file_type: str
    status: str
    available_sheets: List[AvailableSheet] = Field(default_factory=list)
    proposed_datasets: List[ProposedDataset] = Field(default_factory=list)


class SelectDatasetsRequest(BaseModel):
    file_id: str
    selected_sheets: List[str] = Field(default_factory=list)


class SelectDatasetsResponse(BaseModel):
    file_id: str
    status: str
    datasets: List[ProposedDataset] = Field(default_factory=list)


class DatasetMetadataRequest(BaseModel):
    file_id: str
    dataset_id: str
    metadata_input: Any = None
    metadata_source: Literal["manual", "generated"] = "manual"


class DatasetMetadataResponse(BaseModel):
    file_id: str
    dataset_id: str
    status: str
    dictionary: dict[str, Any]
    warnings: List[str] = Field(default_factory=list)


class SelectDictionaryRequest(BaseModel):
    file_id: str
    dictionary_sheet: str


class SelectDictionaryResponse(BaseModel):
    file_id: str
    status: str
    dictionary_sheet: str
    preview: List[dict[str, Any]] = Field(default_factory=list)
    total_rows: int = 0
    columns_detected: List[str] = Field(default_factory=list)
    suggested_structure: dict[str, Any] = Field(default_factory=dict)


class GenerateMetadataRequest(BaseModel):
    file_id: str
    dictionary_sheet: str
    dataset_ids: List[str] = Field(default_factory=list)


class DatasetMappingResult(BaseModel):
    dataset_id: str
    matched_columns: List[str] = Field(default_factory=list)
    unmatched_columns: List[str] = Field(default_factory=list)
    metrics_detected: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    dictionary: dict[str, Any]


class GenerateMetadataResponse(BaseModel):
    file_id: str
    dictionary_sheet: str
    status: str
    datasets: List[DatasetMappingResult] = Field(default_factory=list)


class ConfirmDatasetsRequest(BaseModel):
    file_id: str
    dataset_ids: List[str] = Field(default_factory=list)


class ConfirmDatasetsResponse(BaseModel):
    success: bool
    collection_name: str
    datasets_confirmed: List[str] = Field(default_factory=list)
    metadata_saved: List[str] = Field(default_factory=list)
    files_indexed: List[str] = Field(default_factory=list)
    total_semantic_docs: int
    total_embeddings: int
