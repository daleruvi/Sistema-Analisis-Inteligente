"""Domain-specific analytical data loader for the Rappi operations workbook."""

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from app.services.semantic_catalog_service import DOCS_ROOT, METADATA_ROOT

WEEK_COLUMN_PATTERN = re.compile(r"^(L(?P<index>\d+)W)(?:_[A-Z0-9]+)?$", flags=re.IGNORECASE)
REQUIRED_SHEETS = ("RAW_INPUT_METRICS", "RAW_ORDERS", "RAW_SUMMARY")
METRIC_DIMENSIONS = ("COUNTRY", "CITY", "ZONE", "ZONE_TYPE", "ZONE_PRIORITIZATION", "METRIC")
ORDER_DIMENSIONS = ("COUNTRY", "CITY", "ZONE", "METRIC")
ANALYTICS_DATASET_SUFFIX = "analytics_merged"


def _normalize_text(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    normalized = "".join(character for character in normalized if not unicodedata.combining(character))
    normalized = normalized.lower().strip()
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def _slugify(value: Any) -> str:
    normalized = _normalize_text(value)
    return normalized.replace(" ", "_") or "analytics"


class DataLoaderService:
    """Load, normalize and merge the analytical workbook into a deterministic runtime schema."""

    def __init__(
        self,
        collection_name: str,
        docs_root: Optional[Path] = None,
        metadata_root: Optional[Path] = None,
    ) -> None:
        self.collection_name = (collection_name or "").strip()
        if not self.collection_name:
            raise ValueError("collection_name es requerido para DataLoaderService.")
        self.docs_root = Path(docs_root or DOCS_ROOT)
        self.metadata_root = Path(metadata_root or METADATA_ROOT)

    def load_collection_context(self) -> Optional[dict[str, Any]]:
        """Return an analytical runtime context when the collection contains the prototype workbook."""
        workbook_path = self._find_supported_workbook()
        if workbook_path is None:
            return None

        workbook = pd.read_excel(workbook_path, sheet_name=None)
        metrics_df = self._clean_dataframe(workbook["RAW_INPUT_METRICS"])
        orders_df = self._clean_dataframe(workbook["RAW_ORDERS"])
        summary_df = self._clean_dataframe(workbook["RAW_SUMMARY"])

        metrics_long = self._normalize_metrics(metrics_df)
        orders_long = self._normalize_orders(orders_df, metrics_df)
        analytics_df = self._build_analytics_dataframe(metrics_long, orders_long)

        dataset_id = f"{_slugify(self.collection_name)}__{ANALYTICS_DATASET_SUFFIX}"
        dataset_payload = self._build_dataset_payload(dataset_id=dataset_id, workbook_path=workbook_path)
        metric_definitions = self._build_metric_definitions(analytics_df, summary_df)
        dictionary_payload = self._build_dictionary_payload(
            dataset_id=dataset_id,
            analytics_df=analytics_df,
            summary_df=summary_df,
            metric_definitions=metric_definitions,
        )
        semantic_dataset_ids = self._load_semantic_dataset_ids(workbook_path) or [dataset_id]

        return {
            "dataframes": {dataset_id: analytics_df},
            "dictionaries": {dataset_id: dictionary_payload},
            "datasets": {dataset_id: dataset_payload},
            "analytics_context": {
                "dataset_id": dataset_id,
                "semantic_dataset_ids": semantic_dataset_ids,
                "workbook_path": str(workbook_path),
                "file_name": workbook_path.name,
                "metrics_long_df": metrics_long,
                "orders_long_df": orders_long,
                "merged_dataframe": analytics_df,
                "metric_definitions": metric_definitions,
                "metric_catalog": {
                    _normalize_text(metric["label"]): metric for metric in metric_definitions
                },
                "dictionary_row_map": self._build_summary_row_map(summary_df),
                "week_column": "WEEK",
                "week_index_column": "WEEK_INDEX",
                "value_column": "VALUE",
                "order_value_column": "ORDER_VALUE",
            },
        }

    def _find_supported_workbook(self) -> Optional[Path]:
        collection_dir = self.docs_root / self.collection_name
        if not collection_dir.exists():
            return None

        for workbook_path in sorted(collection_dir.glob("*.xlsx"), key=lambda item: item.name.lower()):
            try:
                sheet_names = set(pd.ExcelFile(workbook_path).sheet_names)
            except Exception:
                continue
            if all(sheet_name in sheet_names for sheet_name in REQUIRED_SHEETS):
                return workbook_path
        return None

    def _clean_dataframe(self, dataframe: pd.DataFrame) -> pd.DataFrame:
        cleaned = dataframe.copy()
        cleaned.columns = [self._canonical_column_name(column) for column in cleaned.columns]
        cleaned = cleaned.drop_duplicates().reset_index(drop=True)
        for column in cleaned.columns:
            if pd.api.types.is_object_dtype(cleaned[column]) or pd.api.types.is_string_dtype(cleaned[column]):
                cleaned[column] = cleaned[column].fillna("").astype(str).str.strip()
        return cleaned

    @staticmethod
    def _canonical_column_name(column_name: Any) -> str:
        text = unicodedata.normalize("NFKD", str(column_name or ""))
        text = "".join(character for character in text if not unicodedata.combining(character))
        text = text.upper().strip()
        text = re.sub(r"[^A-Z0-9]+", "_", text)
        return re.sub(r"_+", "_", text).strip("_")

    def _normalize_metrics(self, dataframe: pd.DataFrame) -> pd.DataFrame:
        week_columns = self._detect_week_columns(dataframe.columns)
        id_columns = [column for column in dataframe.columns if column not in week_columns]
        metrics_long = dataframe.melt(
            id_vars=id_columns,
            value_vars=week_columns,
            var_name="SOURCE_WEEK_COLUMN",
            value_name="VALUE",
        )
        metrics_long["WEEK"] = metrics_long["SOURCE_WEEK_COLUMN"].map(self._extract_week_label)
        metrics_long["WEEK_INDEX"] = metrics_long["WEEK"].map(self._week_index)
        metrics_long["VALUE"] = pd.to_numeric(metrics_long["VALUE"], errors="coerce")
        metrics_long = metrics_long.dropna(subset=["VALUE"]).reset_index(drop=True)
        metrics_long["SOURCE_DATASET"] = "RAW_INPUT_METRICS"
        metrics_long["ORDER_VALUE"] = pd.NA
        ordered_weeks = self._ordered_weeks(metrics_long["WEEK"].dropna().unique().tolist())
        metrics_long["WEEK"] = pd.Categorical(metrics_long["WEEK"], categories=ordered_weeks, ordered=True)
        return metrics_long

    def _normalize_orders(self, dataframe: pd.DataFrame, metrics_df: pd.DataFrame) -> pd.DataFrame:
        week_columns = self._detect_week_columns(dataframe.columns)
        id_columns = [column for column in dataframe.columns if column not in week_columns]
        orders_long = dataframe.melt(
            id_vars=id_columns,
            value_vars=week_columns,
            var_name="SOURCE_WEEK_COLUMN",
            value_name="ORDER_VALUE",
        )
        orders_long["WEEK"] = orders_long["SOURCE_WEEK_COLUMN"].map(self._extract_week_label)
        orders_long["WEEK_INDEX"] = orders_long["WEEK"].map(self._week_index)
        orders_long["ORDER_VALUE"] = pd.to_numeric(orders_long["ORDER_VALUE"], errors="coerce")
        orders_long = orders_long.dropna(subset=["ORDER_VALUE"]).reset_index(drop=True)
        orders_long["SOURCE_DATASET"] = "RAW_ORDERS"

        zone_lookup = (
            metrics_df[["COUNTRY", "CITY", "ZONE", "ZONE_TYPE", "ZONE_PRIORITIZATION"]]
            .drop_duplicates()
            .reset_index(drop=True)
        )
        orders_long = orders_long.merge(zone_lookup, on=["COUNTRY", "CITY", "ZONE"], how="left")
        ordered_weeks = self._ordered_weeks(orders_long["WEEK"].dropna().unique().tolist())
        orders_long["WEEK"] = pd.Categorical(orders_long["WEEK"], categories=ordered_weeks, ordered=True)
        return orders_long

    def _build_analytics_dataframe(self, metrics_long: pd.DataFrame, orders_long: pd.DataFrame) -> pd.DataFrame:
        order_lookup = orders_long[["COUNTRY", "CITY", "ZONE", "WEEK", "ORDER_VALUE"]].drop_duplicates()
        metric_rows = metrics_long.merge(
            order_lookup,
            on=["COUNTRY", "CITY", "ZONE", "WEEK"],
            how="left",
            suffixes=("", "_LOOKUP"),
        )
        metric_rows["ORDER_VALUE"] = metric_rows["ORDER_VALUE_LOOKUP"].combine_first(metric_rows["ORDER_VALUE"])
        metric_rows = metric_rows.drop(columns=["ORDER_VALUE_LOOKUP"])

        order_rows = orders_long.copy()
        order_rows["METRIC"] = "Orders"
        order_rows["VALUE"] = order_rows["ORDER_VALUE"]

        ordered_weeks = self._ordered_weeks(
            sorted(
                {
                    *metric_rows["WEEK"].astype(str).tolist(),
                    *order_rows["WEEK"].astype(str).tolist(),
                }
            )
        )
        combined = pd.concat(
            [
                metric_rows[
                    [
                        "COUNTRY",
                        "CITY",
                        "ZONE",
                        "ZONE_TYPE",
                        "ZONE_PRIORITIZATION",
                        "METRIC",
                        "WEEK",
                        "WEEK_INDEX",
                        "VALUE",
                        "ORDER_VALUE",
                        "SOURCE_DATASET",
                    ]
                ],
                order_rows[
                    [
                        "COUNTRY",
                        "CITY",
                        "ZONE",
                        "ZONE_TYPE",
                        "ZONE_PRIORITIZATION",
                        "METRIC",
                        "WEEK",
                        "WEEK_INDEX",
                        "VALUE",
                        "ORDER_VALUE",
                        "SOURCE_DATASET",
                    ]
                ],
            ],
            ignore_index=True,
        )
        combined["WEEK"] = pd.Categorical(combined["WEEK"].astype(str), categories=ordered_weeks, ordered=True)
        combined = combined.sort_values(
            by=["COUNTRY", "CITY", "ZONE", "METRIC", "WEEK_INDEX"],
            ascending=[True, True, True, True, False],
        ).reset_index(drop=True)
        return combined

    def _build_metric_definitions(self, analytics_df: pd.DataFrame, summary_df: pd.DataFrame) -> list[dict[str, Any]]:
        metric_row = self._build_summary_row_map(summary_df).get("METRIC", {})
        metric_description = str(metric_row.get("DESCRIPTION_INFERRED") or "").strip()
        metric_examples = [
            example.strip()
            for example in str(metric_row.get("EXAMPLES") or "").split(",")
            if example.strip()
        ]
        example_lookup = {_normalize_text(example): example for example in metric_examples}

        definitions = []
        for metric_name in sorted(set(analytics_df["METRIC"].dropna().astype(str))):
            source_dataset = "RAW_ORDERS" if _normalize_text(metric_name) == "orders" else "RAW_INPUT_METRICS"
            base_description = metric_description or "Business metric available in the analytical workbook."
            if _normalize_text(metric_name) in example_lookup:
                description = f"{metric_name}. {base_description}"
            elif source_dataset == "RAW_ORDERS":
                description = f"{metric_name}. Weekly order volume from the RAW_ORDERS sheet."
            else:
                description = f"{metric_name}. Metric value stored in the workbook METRIC field."

            definitions.append(
                {
                    "metric_id": _slugify(metric_name),
                    "label": metric_name,
                    "description": description,
                    "aggregation": "mean",
                    "source_column": "VALUE",
                    "output_type": "float",
                    "format": "number",
                    "aliases": [metric_name],
                    "source_dataset": source_dataset,
                }
            )

        return definitions

    def _build_dictionary_payload(
        self,
        dataset_id: str,
        analytics_df: pd.DataFrame,
        summary_df: pd.DataFrame,
        metric_definitions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        summary_row_map = self._build_summary_row_map(summary_df)
        columns: list[dict[str, Any]] = []

        for column_name in [
            "COUNTRY",
            "CITY",
            "ZONE",
            "ZONE_TYPE",
            "ZONE_PRIORITIZATION",
            "METRIC",
            "WEEK",
            "WEEK_INDEX",
            "VALUE",
            "ORDER_VALUE",
            "SOURCE_DATASET",
        ]:
            columns.append(
                self._build_column_definition(
                    column_name=column_name,
                    dataframe=analytics_df,
                    summary_row_map=summary_row_map,
                )
            )

        return {
            "dictionary_id": f"dict__{dataset_id}",
            "dataset_id": dataset_id,
            "columns": columns,
            "metrics": metric_definitions,
        }

    def _build_column_definition(
        self,
        column_name: str,
        dataframe: pd.DataFrame,
        summary_row_map: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        summary_row = summary_row_map.get(column_name, {})
        role = "measure" if column_name in {"VALUE", "ORDER_VALUE", "WEEK_INDEX"} else "dimension"
        if column_name == "METRIC":
            role = "semantic"
        if column_name == "WEEK":
            role = "time"
        description = str(summary_row.get("DESCRIPTION_INFERRED") or "").strip()
        examples = [
            str(value).strip()
            for value in dataframe[column_name].dropna().astype(str).head(5).tolist()
            if str(value).strip()
        ]

        if not description:
            if column_name == "WEEK":
                description = "Canonical analytical week label in L#W format."
            elif column_name == "WEEK_INDEX":
                description = "Week offset where 0 is the most recent week."
            elif column_name == "VALUE":
                description = "Normalized analytical value for the selected metric and week."
            elif column_name == "ORDER_VALUE":
                description = "Weekly order volume associated with the zone and week."
            elif column_name == "SOURCE_DATASET":
                description = "Workbook sheet that originated the normalized row."
            else:
                description = f"Column '{column_name}' in the analytical dataset."

        return {
            "column_id": column_name,
            "data_type": self._infer_dtype(dataframe[column_name]),
            "role": role,
            "description": description,
            "aliases": [column_name],
            "examples": examples,
        }

    def _build_dataset_payload(self, dataset_id: str, workbook_path: Path) -> dict[str, Any]:
        return {
            "dataset_id": dataset_id,
            "dictionary_id": f"dict__{dataset_id}",
            "asset_id": f"asset__{_slugify(self.collection_name)}__analytics_workbook",
            "collection_id": _slugify(self.collection_name),
            "file_name": workbook_path.name,
            "sheet_name": "ANALYTICS_MERGED",
            "file_type": workbook_path.suffix.lower().lstrip("."),
            "storage_path": str(workbook_path),
            "pandas_key": dataset_id,
            "description": "Analytical merged dataset built from RAW_INPUT_METRICS, RAW_ORDERS and RAW_SUMMARY.",
            "grain": "una fila por pais, ciudad, zona, metrica y semana",
            "primary_dimensions": ["COUNTRY", "CITY", "ZONE"],
        }

    def _load_semantic_dataset_ids(self, workbook_path: Path) -> list[str]:
        metadata_dir = self.metadata_root / self.collection_name
        if not metadata_dir.exists():
            return []

        dataset_ids: list[str] = []
        for metadata_file in sorted(metadata_dir.glob("*.json")):
            try:
                payload = json.loads(metadata_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            dataset = payload.get("dataset") or {}
            if str(dataset.get("file_name") or "").strip() == workbook_path.name:
                dataset_id = str(dataset.get("dataset_id") or "").strip()
                if dataset_id:
                    dataset_ids.append(dataset_id)
        return dataset_ids

    @staticmethod
    def _build_summary_row_map(summary_df: pd.DataFrame) -> dict[str, dict[str, Any]]:
        row_map: dict[str, dict[str, Any]] = {}
        if "COLUMN" not in summary_df.columns:
            return row_map
        for row in summary_df.to_dict(orient="records"):
            column_name = str(row.get("COLUMN") or "").strip().upper()
            if column_name:
                row_map[column_name] = row
        return row_map

    @staticmethod
    def _detect_week_columns(columns: Any) -> list[str]:
        return [str(column) for column in columns if WEEK_COLUMN_PATTERN.match(str(column or ""))]

    @staticmethod
    def _extract_week_label(column_name: Any) -> str:
        match = WEEK_COLUMN_PATTERN.match(str(column_name or ""))
        if not match:
            return str(column_name or "")
        return match.group(1).upper()

    @staticmethod
    def _week_index(week_label: Any) -> Optional[int]:
        match = re.match(r"L(\d+)W", str(week_label or "").upper())
        if not match:
            return None
        return int(match.group(1))

    def _ordered_weeks(self, weeks: list[str]) -> list[str]:
        unique_weeks = {str(week).upper() for week in weeks if str(week).strip() and str(week).upper() != "NAN"}
        return sorted(unique_weeks, key=lambda item: self._week_index(item) or 0, reverse=True)

    @staticmethod
    def _infer_dtype(series: pd.Series) -> str:
        if pd.api.types.is_integer_dtype(series):
            return "int"
        if pd.api.types.is_float_dtype(series):
            return "float"
        if pd.api.types.is_bool_dtype(series):
            return "bool"
        if pd.api.types.is_datetime64_any_dtype(series):
            return "datetime"
        return "string"
