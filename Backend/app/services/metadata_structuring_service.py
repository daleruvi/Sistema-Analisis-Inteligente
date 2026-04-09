"""Convert user-provided metadata into structured dictionary JSON."""

import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from langchain_google_genai import ChatGoogleGenerativeAI

from app.services.semantic_catalog_service import SemanticCatalogService


class MetadataStructuringService:
    """Transform free text or table-like metadata into a validated dictionary."""

    def __init__(self, collection_name: str, model_name: str = "gemini-2.5-flash") -> None:
        self.catalog_service = SemanticCatalogService(collection_name=collection_name)
        self.model_name = model_name
        self._llm = None

    def build_dictionary(
        self,
        file_path: Path,
        dataset_id: str,
        metadata_input: Any,
        sheet_name: Optional[str] = None,
    ) -> dict[str, Any]:
        dataframe = self._load_dataset_dataframe(file_path=file_path, sheet_name=sheet_name)
        inferred_payload = self.catalog_service.create_dataset_payload(
            file_path=file_path,
            dataframe=dataframe,
            sheet_name=sheet_name,
        )
        parsed_dictionary = self._parse_metadata_input(metadata_input, inferred_payload)
        payload = self.catalog_service.create_dataset_payload(
            file_path=file_path,
            dataframe=dataframe,
            sheet_name=sheet_name,
            existing_payload=inferred_payload,
            dictionary_override=parsed_dictionary,
        )
        if payload["dataset"]["dataset_id"] != dataset_id:
            raise ValueError("El dataset_id no coincide con el dataset seleccionado.")
        self._validate_dictionary_against_dataset(payload)
        return payload["dictionary"]

    def _load_dataset_dataframe(self, file_path: Path, sheet_name: Optional[str]) -> pd.DataFrame:
        if file_path.suffix.lower() == ".csv":
            dataframe = pd.read_csv(file_path)
            return SemanticCatalogService.normalize_runtime_dataframe(dataframe)

        workbook = pd.read_excel(file_path, sheet_name=None)
        if not sheet_name or sheet_name not in workbook:
            raise ValueError(f"La hoja '{sheet_name}' no existe en el archivo {file_path.name}.")
        return SemanticCatalogService.normalize_runtime_dataframe(workbook[sheet_name])

    def _parse_metadata_input(self, metadata_input: Any, inferred_payload: dict[str, Any]) -> dict[str, Any]:
        if isinstance(metadata_input, dict):
            if "dictionary" in metadata_input and isinstance(metadata_input["dictionary"], dict):
                return metadata_input["dictionary"]
            return metadata_input

        if isinstance(metadata_input, list):
            return {"columns": metadata_input, "metrics": []}

        text = str(metadata_input or "").strip()
        if not text:
            return inferred_payload.get("dictionary") or {}

        try:
            return self._parse_metadata_text_deterministically(text, inferred_payload)
        except ValueError:
            return self._parse_metadata_text_with_llm(text, inferred_payload)

    @staticmethod
    def _normalize_text(value: Any) -> str:
        normalized = unicodedata.normalize("NFKD", str(value or ""))
        normalized = "".join(char for char in normalized if not unicodedata.combining(char))
        return normalized.lower().strip()

    def _parse_metadata_text_deterministically(
        self,
        text: str,
        inferred_payload: dict[str, Any],
    ) -> dict[str, Any]:
        inferred_dictionary = inferred_payload.get("dictionary") or {}
        inferred_columns = {
            str(column.get("column_id")): column for column in inferred_dictionary.get("columns") or []
        }
        parsed_columns: list[dict[str, Any]] = []
        parsed_metrics: list[dict[str, Any]] = []

        segments = [
            segment.strip()
            for segment in re.split(r"[\n;]+|,(?=(?:[^()]*\([^()]*\))*[^()]*$)", text)
            if segment.strip()
        ]
        if not segments:
            raise ValueError("No se pudo interpretar la metadata.")

        for segment in segments:
            if self._looks_like_metric_definition(segment):
                parsed_metrics.append(self._parse_metric_segment(segment))
                continue
            parsed_columns.append(self._parse_column_segment(segment, inferred_columns))

        return {"columns": parsed_columns, "metrics": parsed_metrics}

    def _parse_metadata_text_with_llm(
        self,
        text: str,
        inferred_payload: dict[str, Any],
    ) -> dict[str, Any]:
        llm = self._get_llm()
        if llm is None:
            raise ValueError(
                "No se pudo interpretar la metadata con reglas simples y GOOGLE_API_KEY no esta disponible."
            )

        inferred_dictionary = inferred_payload.get("dictionary") or {}
        allowed_columns = [column.get("column_id") for column in inferred_dictionary.get("columns") or []]
        prompt = f"""
Convierte la metadata libre de un dataset a JSON valido.
Responde SOLO JSON con esta estructura:
{{
  "columns": [{{"column_id": "...", "data_type": "...", "role": "...", "description": "...", "aliases": []}}],
  "metrics": [{{"metric_id": "...", "label": "...", "description": "...", "aggregation": "...", "source_column": "...", "output_type": "...", "format": "...", "aliases": []}}]
}}

Columnas reales permitidas:
{json.dumps(allowed_columns, ensure_ascii=False)}

Restricciones:
- usa SOLO columnas reales permitidas
- no inventes metricas con source_column inexistente
- una metrica debe incluir metric_id, aggregation y source_column
- si una columna no se describe explicitamente, omitela del output

Metadata libre:
{text}
""".strip()
        response = llm.invoke(prompt)
        raw_content = getattr(response, "content", None) or str(response)
        cleaned = raw_content.strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ValueError("El modelo no devolvio metadata JSON valida.") from exc

    def _looks_like_metric_definition(self, segment: str) -> bool:
        lowered = self._normalize_text(segment)
        return "metrica" in lowered or "=" in lowered

    def _parse_column_segment(self, segment: str, inferred_columns: dict[str, dict[str, Any]]) -> dict[str, Any]:
        parts = re.split(r":", segment, maxsplit=1)
        column_name = parts[0].strip()
        description = parts[1].strip() if len(parts) > 1 else ""
        if column_name not in inferred_columns:
            raise ValueError(f"La columna '{column_name}' no existe en el dataset.")

        inferred = inferred_columns[column_name]
        return {
            "column_id": column_name,
            "data_type": inferred.get("data_type", "string"),
            "role": inferred.get("role", "dimension"),
            "description": description or inferred.get("description") or "",
            "aliases": [],
        }

    def _parse_metric_segment(self, segment: str) -> dict[str, Any]:
        cleaned = re.sub(r"^(metrica|métrica)\s+", "", segment.strip(), flags=re.IGNORECASE)
        metric = self.catalog_service.parse_metric_payload(cleaned)[0]
        return metric

    def _get_llm(self):
        if self._llm is not None:
            return self._llm

        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            return None

        try:
            self._llm = ChatGoogleGenerativeAI(
                model=self.model_name,
                temperature=0.0,
                max_output_tokens=1024,
                api_key=api_key,
            )
        except Exception:
            self._llm = None

        return self._llm

    @staticmethod
    def _validate_dictionary_against_dataset(payload: dict[str, Any]) -> None:
        dictionary = payload.get("dictionary") or {}
        column_ids = {str(column.get("column_id")) for column in dictionary.get("columns") or []}
        for metric in dictionary.get("metrics") or []:
            source_column = str(metric.get("source_column") or "").strip()
            if source_column not in column_ids:
                raise ValueError(
                    f"La metrica '{metric.get('metric_id')}' referencia una columna inexistente: {source_column}"
                )
