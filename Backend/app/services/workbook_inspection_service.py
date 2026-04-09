"""Inspection helpers for staged CSV/XLSX files."""

from pathlib import Path
from typing import Any

import pandas as pd

from app.services.semantic_catalog_service import SemanticCatalogService


class WorkbookInspectionService:
    """Detect sheets, columns and provisional dataset identifiers."""

    def __init__(self, collection_name: str) -> None:
        self.catalog_service = SemanticCatalogService(collection_name=collection_name)

    def inspect_upload(self, file_path: Path) -> dict[str, Any]:
        extension = file_path.suffix.lower().lstrip(".")
        if extension == "csv":
            dataframe = pd.read_csv(file_path)
            columns = [str(column) for column in dataframe.columns]
            metric_column = SemanticCatalogService.detect_reserved_metric_column(columns)
            proposed_dataset = {
                "dataset_id": self.catalog_service.build_dataset_id(file_path),
                "sheet_name": None,
                "columns_detected": columns,
                "metric_column_detected": bool(metric_column),
            }
            return {
                "available_sheets": [],
                "proposed_datasets": [proposed_dataset],
            }

        if extension == "xlsx":
            workbook = pd.read_excel(file_path, sheet_name=None)
            available_sheets: list[dict[str, Any]] = []
            for sheet_name, dataframe in workbook.items():
                columns = [str(column) for column in dataframe.columns]
                sheet_role = self._infer_sheet_role(columns)
                available_sheets.append(
                    {
                        "sheet_name": sheet_name,
                        "rows": int(len(dataframe)),
                        "columns": columns,
                        "metric_column_detected": bool(
                            SemanticCatalogService.detect_reserved_metric_column(columns)
                        ),
                        "sheet_role": sheet_role,
                    }
                )
            return {"available_sheets": available_sheets, "proposed_datasets": []}

        raise ValueError("Solo se soportan archivos CSV y XLSX en el flujo interactivo.")

    def select_datasets(self, file_path: Path, selected_sheets: list[str]) -> list[dict[str, Any]]:
        extension = file_path.suffix.lower().lstrip(".")
        if extension == "csv":
            dataframe = pd.read_csv(file_path)
            columns = [str(column) for column in dataframe.columns]
            return [
                {
                    "dataset_id": self.catalog_service.build_dataset_id(file_path),
                    "sheet_name": None,
                    "columns_detected": columns,
                    "metric_column_detected": bool(
                        SemanticCatalogService.detect_reserved_metric_column(columns)
                    ),
                }
            ]

        workbook = pd.read_excel(file_path, sheet_name=None)
        missing_sheets = [sheet for sheet in selected_sheets if sheet not in workbook]
        if missing_sheets:
            raise ValueError(f"Las hojas seleccionadas no existen: {', '.join(missing_sheets)}")

        datasets: list[dict[str, Any]] = []
        for sheet_name in selected_sheets:
            dataframe = workbook[sheet_name]
            columns = [str(column) for column in dataframe.columns]
            datasets.append(
                {
                    "dataset_id": self.catalog_service.build_dataset_id(file_path, sheet_name),
                    "sheet_name": sheet_name,
                    "columns_detected": columns,
                    "metric_column_detected": bool(
                        SemanticCatalogService.detect_reserved_metric_column(columns)
                    ),
                }
            )
        return datasets

    @staticmethod
    def _infer_sheet_role(columns: list[str]) -> str:
        normalized = {
            str(column).strip().lower().replace(" ", "_").replace("-", "_") for column in columns
        }
        dictionary_markers = {"column", "column_name", "field", "type", "data_type", "description", "examples"}
        if normalized & dictionary_markers:
            return "dictionary_candidate"
        if SemanticCatalogService.detect_reserved_metric_column(columns):
            return "dictionary_candidate"
        return "dataset_candidate"
