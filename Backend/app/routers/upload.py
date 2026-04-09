"""Interactive upload discovery endpoint for tabular onboarding."""

import re
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.models.dataset_onboarding import UploadDiscoveryResponse
from app.services.staging_service import StagingService
from app.services.workbook_inspection_service import WorkbookInspectionService

router = APIRouter(prefix="/api/v1", tags=["Dataset Onboarding"])

ALLOWED_EXTENSIONS = {"csv", "xlsx"}


def _validate_collection_name(collection_name: str) -> str:
    value = (collection_name or "").strip()
    if not value:
        raise HTTPException(status_code=400, detail="collection_name es requerido")
    if not re.match(r"^[a-zA-Z0-9_-]+$", value):
        raise HTTPException(
            status_code=400,
            detail="collection_name solo puede contener letras, numeros, guiones y guiones bajos",
        )
    return value


@router.post("/upload", response_model=UploadDiscoveryResponse)
async def upload(
    collection_name: str = Form(...),
    file: UploadFile = File(...),
) -> dict:
    """Store a CSV/XLSX in staging and return its discoverable structure."""
    collection_name = _validate_collection_name(collection_name)
    filename = Path(file.filename or "").name
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Solo se soportan archivos CSV y XLSX en este endpoint.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="El archivo no puede estar vacio.")

    staging_service = StagingService()
    manifest = staging_service.create_upload(collection_name=collection_name, file_name=filename, content=content)
    file_path = staging_service.get_file_path(manifest["file_id"])

    inspection_service = WorkbookInspectionService(collection_name=collection_name)
    inspection = inspection_service.inspect_upload(file_path)
    manifest = staging_service.update_available_sheets(manifest["file_id"], inspection["available_sheets"])

    return {
        "file_id": manifest["file_id"],
        "collection_name": manifest["collection_name"],
        "file_name": manifest["file_name"],
        "file_type": manifest["file_type"],
        "status": manifest["status"],
        "available_sheets": inspection["available_sheets"],
        "proposed_datasets": inspection["proposed_datasets"],
    }
