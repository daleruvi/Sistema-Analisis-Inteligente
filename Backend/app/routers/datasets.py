"""Interactive dataset selection, metadata drafting and confirmation endpoints."""

import os
import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException

from app.models.dataset_onboarding import (
    ConfirmDatasetsRequest,
    ConfirmDatasetsResponse,
    DatasetMetadataRequest,
    DatasetMetadataResponse,
    GenerateMetadataRequest,
    GenerateMetadataResponse,
    SelectDictionaryRequest,
    SelectDictionaryResponse,
    SelectDatasetsRequest,
    SelectDatasetsResponse,
)
from app.services.chunking_service import ChunkingService
from app.services.dictionary_mapping_service import DictionaryMappingService
from app.services.document_parser_service import DocumentParserService
from app.services.embedding_service import EmbeddingService
from app.services.metadata_structuring_service import MetadataStructuringService
from app.services.pandas_service import PandasService
from app.services.semantic_catalog_service import DOCS_ROOT, SemanticCatalogService
from app.services.staging_service import StagingService
from app.services.vector_store_service import VectorStoreService
from app.services.workbook_inspection_service import WorkbookInspectionService

router = APIRouter(prefix="/api/v1", tags=["Dataset Onboarding"])


def _copy_staged_file_to_collection(staged_file_path: Path, final_file_path: Path) -> None:
    """Copy staged files safely across local and container-mounted filesystems."""
    try:
        shutil.copy2(staged_file_path, final_file_path)
    except PermissionError:
        shutil.copyfile(staged_file_path, final_file_path)


@router.post("/select-datasets", response_model=SelectDatasetsResponse)
async def select_datasets(payload: SelectDatasetsRequest) -> dict:
    """Let the user choose which staged sheets become datasets."""
    staging_service = StagingService()
    try:
        manifest = staging_service.load_manifest(payload.file_id)
        file_path = staging_service.get_file_path(payload.file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    inspection_service = WorkbookInspectionService(collection_name=manifest["collection_name"])
    try:
        datasets = inspection_service.select_datasets(file_path=file_path, selected_sheets=payload.selected_sheets)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    manifest = staging_service.update_selected_datasets(payload.file_id, datasets)
    return {
        "file_id": payload.file_id,
        "status": manifest["status"],
        "datasets": datasets,
    }


@router.post("/datasets/metadata", response_model=DatasetMetadataResponse)
async def save_dataset_metadata(payload: DatasetMetadataRequest) -> dict:
    """Draft structured metadata for a selected dataset."""
    staging_service = StagingService()
    try:
        manifest = staging_service.load_manifest(payload.file_id)
        file_path = staging_service.get_file_path(payload.file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    dataset_state = manifest.get("datasets", {}).get(payload.dataset_id)
    if not dataset_state:
        raise HTTPException(status_code=404, detail=f"El dataset '{payload.dataset_id}' no fue seleccionado.")

    if payload.metadata_source == "generated":
        generated_dictionary = staging_service.get_generated_metadata(payload.file_id, payload.dataset_id)
        if not generated_dictionary:
            raise HTTPException(
                status_code=404,
                detail=f"No existe metadata generada para el dataset '{payload.dataset_id}'.",
            )
        mapping_result = staging_service.get_dataset_mapping(payload.file_id, payload.dataset_id) or {}
        staging_service.save_dataset_dictionary(payload.file_id, payload.dataset_id, generated_dictionary)
        return {
            "file_id": payload.file_id,
            "dataset_id": payload.dataset_id,
            "status": "metadata_drafted",
            "dictionary": generated_dictionary,
            "warnings": mapping_result.get("warnings", []),
        }

    structuring_service = MetadataStructuringService(collection_name=manifest["collection_name"])
    try:
        dictionary = structuring_service.build_dictionary(
            file_path=file_path,
            dataset_id=payload.dataset_id,
            metadata_input=payload.metadata_input,
            sheet_name=dataset_state.get("sheet_name"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    staging_service.save_dataset_dictionary(payload.file_id, payload.dataset_id, dictionary)
    return {
        "file_id": payload.file_id,
        "dataset_id": payload.dataset_id,
        "status": "metadata_drafted",
        "dictionary": dictionary,
        "warnings": [],
    }


@router.post("/select-dictionary", response_model=SelectDictionaryResponse)
async def select_dictionary(payload: SelectDictionaryRequest) -> dict:
    """Select an XLSX sheet as semantic dictionary source."""
    staging_service = StagingService()
    try:
        manifest = staging_service.load_manifest(payload.file_id)
        file_path = staging_service.get_file_path(payload.file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    mapping_service = DictionaryMappingService(collection_name=manifest["collection_name"])
    try:
        inspection = mapping_service.inspect_dictionary_sheet(file_path, payload.dictionary_sheet)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    manifest = staging_service.save_dictionary_sheet(
        payload.file_id,
        payload.dictionary_sheet,
        inspection["preview"],
        inspection["suggested_structure"],
    )
    return {
        "file_id": payload.file_id,
        "status": manifest["status"],
        "dictionary_sheet": payload.dictionary_sheet,
        "preview": inspection["preview"],
        "total_rows": inspection["total_rows"],
        "columns_detected": inspection["columns_detected"],
        "suggested_structure": inspection["suggested_structure"],
    }


@router.post("/generate-metadata", response_model=GenerateMetadataResponse)
async def generate_metadata(payload: GenerateMetadataRequest) -> dict:
    """Generate dataset dictionaries from a selected dictionary sheet."""
    staging_service = StagingService()
    try:
        manifest = staging_service.load_manifest(payload.file_id)
        file_path = staging_service.get_file_path(payload.file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not payload.dataset_ids:
        raise HTTPException(status_code=400, detail="Debes indicar al menos un dataset para generar metadata.")

    selected_dataset_map = manifest.get("datasets", {})
    missing_dataset_ids = [dataset_id for dataset_id in payload.dataset_ids if dataset_id not in selected_dataset_map]
    if missing_dataset_ids:
        raise HTTPException(
            status_code=400,
            detail=f"Los datasets no pertenecen al onboarding activo: {', '.join(missing_dataset_ids)}",
        )

    mapping_service = DictionaryMappingService(collection_name=manifest["collection_name"])
    try:
        results = mapping_service.generate_metadata_for_datasets(
            file_path=file_path,
            dictionary_sheet=payload.dictionary_sheet,
            datasets=[selected_dataset_map[dataset_id] for dataset_id in payload.dataset_ids],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    for result in results:
        staging_service.save_generated_metadata(
            payload.file_id,
            result["dataset_id"],
            result["dictionary"],
            result,
        )

    return {
        "file_id": payload.file_id,
        "dictionary_sheet": payload.dictionary_sheet,
        "status": "metadata_generated",
        "datasets": results,
    }


@router.post("/datasets/confirm", response_model=ConfirmDatasetsResponse)
async def confirm_datasets(payload: ConfirmDatasetsRequest) -> dict:
    """Persist selected datasets, load them in pandas and rebuild semantic FAISS."""
    staging_service = StagingService()
    try:
        manifest = staging_service.load_manifest(payload.file_id)
        staged_file_path = staging_service.get_file_path(payload.file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not payload.dataset_ids:
        raise HTTPException(status_code=400, detail="Debes confirmar al menos un dataset.")

    selected_dataset_map = manifest.get("datasets", {})
    missing_dataset_ids = [dataset_id for dataset_id in payload.dataset_ids if dataset_id not in selected_dataset_map]
    if missing_dataset_ids:
        raise HTTPException(
            status_code=400,
            detail=f"Los datasets no pertenecen al onboarding activo: {', '.join(missing_dataset_ids)}",
        )

    collection_name = manifest["collection_name"]
    collection_dir = Path(DOCS_ROOT) / collection_name
    collection_dir.mkdir(parents=True, exist_ok=True)
    final_file_path = collection_dir / manifest["file_name"]
    _copy_staged_file_to_collection(staged_file_path, final_file_path)

    catalog_service = SemanticCatalogService(collection_name=collection_name)
    existing_catalog = catalog_service.load_collection_catalog()
    file_name = manifest["file_name"]
    for dataset_id, existing_payload in existing_catalog.items():
        dataset_info = existing_payload.get("dataset") or {}
        if dataset_info.get("file_name") == file_name and dataset_id not in payload.dataset_ids:
            catalog_service.delete_dataset_payload(dataset_id)

    metadata_saved: list[str] = []
    for dataset_id in payload.dataset_ids:
        dataset_state = selected_dataset_map[dataset_id]
        dictionary = dataset_state.get("dictionary") or staging_service.get_generated_metadata(payload.file_id, dataset_id)
        if not dictionary:
            raise HTTPException(
                status_code=400,
                detail=f"Falta definir metadata para el dataset '{dataset_id}'.",
            )

        if final_file_path.suffix.lower() == ".csv":
            import pandas as pd

            dataframe = pd.read_csv(final_file_path)
            sheet_name = None
        else:
            import pandas as pd

            workbook = pd.read_excel(final_file_path, sheet_name=None)
            sheet_name = dataset_state.get("sheet_name")
            if sheet_name not in workbook:
                raise HTTPException(
                    status_code=400,
                    detail=f"La hoja '{sheet_name}' ya no existe en el archivo confirmado.",
                )
            dataframe = workbook[sheet_name]

        payload_data = catalog_service.create_dataset_payload(
            file_path=final_file_path,
            dataframe=dataframe,
            sheet_name=sheet_name,
            dictionary_override=dictionary,
        )
        metadata_path = catalog_service.save_dataset_payload(payload_data)
        metadata_saved.append(str(metadata_path))

    parser_service = DocumentParserService(collection_name=collection_name)
    supported_files = [
        path
        for path in collection_dir.iterdir()
        if path.is_file() and path.suffix.lower().lstrip(".") in {"pdf", "png", "jpg", "jpeg", "md", "csv", "xlsx"}
    ]
    parsed_documents, parsing_errors = parser_service.parse_files(supported_files)
    if parsing_errors:
        raise HTTPException(status_code=400, detail="; ".join(parsing_errors))
    if not parsed_documents:
        raise HTTPException(status_code=400, detail="No se generaron documentos semanticos para indexar.")

    chunking_service = ChunkingService()
    chunks = chunking_service.split_documents(parsed_documents)
    if not chunks:
        raise HTTPException(status_code=400, detail="No se generaron chunks para indexar.")

    embedding_service = EmbeddingService()
    vector_store_service = VectorStoreService(embedding_service=embedding_service)
    vectorstore = vector_store_service.build(collection_name=collection_name, chunks=chunks)

    pandas_service = PandasService(collection_name=collection_name)
    pandas_service.invalidate_collection()
    pandas_service.get_dataframes()

    return {
        "success": True,
        "collection_name": collection_name,
        "datasets_confirmed": payload.dataset_ids,
        "metadata_saved": metadata_saved,
        "files_indexed": sorted({path.name for path in supported_files}),
        "total_semantic_docs": len(parsed_documents),
        "total_embeddings": vectorstore.index.ntotal,
    }
