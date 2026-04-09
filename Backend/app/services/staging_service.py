"""Temporary staging service for interactive dataset onboarding."""

import json
import os
import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

STAGING_ROOT = Path(os.getenv("STAGING_DIR", "./staging"))


class StagingService:
    """Persist onboarding state before final confirmation."""

    def __init__(self, root_path: Path | None = None) -> None:
        self.root_path = Path(root_path or STAGING_ROOT)

    def create_upload(self, collection_name: str, file_name: str, content: bytes) -> dict[str, Any]:
        file_id = f"upl_{uuid4().hex[:12]}"
        upload_dir = self.root_path / file_id
        upload_dir.mkdir(parents=True, exist_ok=True)

        original_name = Path(file_name or "uploaded_file").name
        staged_path = upload_dir / original_name
        staged_path.write_bytes(content)

        manifest = {
            "file_id": file_id,
            "collection_name": collection_name,
            "file_name": original_name,
            "file_type": staged_path.suffix.lower().lstrip("."),
            "status": "uploaded",
            "available_sheets": [],
            "selected_sheets": [],
            "dictionary_sheet": None,
            "dictionary_preview": [],
            "dictionary_structure": None,
            "generated_metadata": {},
            "dataset_mappings": {},
            "datasets": {},
        }
        self.save_manifest(file_id, manifest)
        return manifest

    def get_upload_dir(self, file_id: str) -> Path:
        return self.root_path / file_id

    def get_manifest_path(self, file_id: str) -> Path:
        return self.get_upload_dir(file_id) / "manifest.json"

    def load_manifest(self, file_id: str) -> dict[str, Any]:
        manifest_path = self.get_manifest_path(file_id)
        if not manifest_path.exists():
            raise FileNotFoundError(f"No existe onboarding activo para file_id '{file_id}'.")
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    def save_manifest(self, file_id: str, manifest: dict[str, Any]) -> None:
        upload_dir = self.get_upload_dir(file_id)
        upload_dir.mkdir(parents=True, exist_ok=True)
        self.get_manifest_path(file_id).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_file_path(self, file_id: str) -> Path:
        manifest = self.load_manifest(file_id)
        staged_path = self.get_upload_dir(file_id) / manifest["file_name"]
        if not staged_path.exists():
            raise FileNotFoundError(f"El archivo staged para '{file_id}' no existe.")
        return staged_path

    def update_available_sheets(self, file_id: str, available_sheets: list[dict[str, Any]]) -> dict[str, Any]:
        manifest = self.load_manifest(file_id)
        manifest["available_sheets"] = available_sheets
        self.save_manifest(file_id, manifest)
        return manifest

    def update_selected_datasets(self, file_id: str, datasets: list[dict[str, Any]]) -> dict[str, Any]:
        manifest = self.load_manifest(file_id)
        manifest["selected_sheets"] = [dataset.get("sheet_name") for dataset in datasets if dataset.get("sheet_name")]
        dataset_map = {
            dataset["dataset_id"]: {
                "dataset_id": dataset["dataset_id"],
                "sheet_name": dataset.get("sheet_name"),
                "columns_detected": dataset.get("columns_detected") or [],
                "metric_column_detected": bool(dataset.get("metric_column_detected")),
                "dictionary": None,
            }
            for dataset in datasets
        }
        manifest["datasets"] = dataset_map
        manifest["status"] = "datasets_selected"
        self.save_manifest(file_id, manifest)
        return manifest

    def save_dictionary_sheet(
        self,
        file_id: str,
        sheet_name: str,
        preview: list[dict[str, Any]],
        structure: dict[str, Any],
    ) -> dict[str, Any]:
        manifest = self.load_manifest(file_id)
        manifest["dictionary_sheet"] = sheet_name
        manifest["dictionary_preview"] = preview
        manifest["dictionary_structure"] = structure
        manifest["status"] = "dictionary_selected"
        self.save_manifest(file_id, manifest)
        return manifest

    def save_generated_metadata(
        self,
        file_id: str,
        dataset_id: str,
        dictionary: dict[str, Any],
        mapping_result: dict[str, Any],
    ) -> dict[str, Any]:
        manifest = self.load_manifest(file_id)
        if dataset_id not in manifest.get("datasets", {}):
            raise ValueError(f"El dataset '{dataset_id}' no fue seleccionado para el archivo '{file_id}'.")

        manifest.setdefault("generated_metadata", {})[dataset_id] = dictionary
        manifest.setdefault("dataset_mappings", {})[dataset_id] = mapping_result
        manifest["status"] = "metadata_generated"
        self.save_manifest(file_id, manifest)
        return manifest

    def get_generated_metadata(self, file_id: str, dataset_id: str) -> dict[str, Any] | None:
        manifest = self.load_manifest(file_id)
        return (manifest.get("generated_metadata") or {}).get(dataset_id)

    def get_dataset_mapping(self, file_id: str, dataset_id: str) -> dict[str, Any] | None:
        manifest = self.load_manifest(file_id)
        return (manifest.get("dataset_mappings") or {}).get(dataset_id)

    def save_dataset_dictionary(self, file_id: str, dataset_id: str, dictionary: dict[str, Any]) -> dict[str, Any]:
        manifest = self.load_manifest(file_id)
        if dataset_id not in manifest.get("datasets", {}):
            raise ValueError(f"El dataset '{dataset_id}' no fue seleccionado para el archivo '{file_id}'.")

        manifest["datasets"][dataset_id]["dictionary"] = dictionary
        manifest["status"] = "metadata_drafted"
        self.save_manifest(file_id, manifest)
        return manifest

    def clear(self, file_id: str) -> None:
        shutil.rmtree(self.get_upload_dir(file_id), ignore_errors=True)
