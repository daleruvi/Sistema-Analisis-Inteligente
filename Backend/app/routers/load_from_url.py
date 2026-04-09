"""Multipart upload endpoint for semantic context documents only."""

import os
import re
from pathlib import Path
from typing import List

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.models.load_documents import LoadDocumentsResponse, ProcessedFile, RejectedFile
from app.services.chunking_service import ChunkingService
from app.services.document_parser_service import DocumentParserService
from app.services.embedding_service import EmbeddingService
from app.services.vector_store_service import VectorStoreService

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])

DOCS_ROOT = Path(os.getenv("DOWNLOAD_DIR", "./docs"))
CONTEXT_ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "md"}
INDEXABLE_EXTENSIONS = CONTEXT_ALLOWED_EXTENSIONS | {"csv", "xlsx"}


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


@router.post("/load-from-url", response_model=LoadDocumentsResponse)
async def load_from_url(
    collection_name: str = Form(...),
    files: List[UploadFile] = File(...),
) -> dict:
    """Upload non-tabular context files and rebuild the semantic FAISS index."""
    collection_name = _validate_collection_name(collection_name)
    if not files:
        raise HTTPException(status_code=400, detail="Debes enviar al menos un archivo")

    collection_dir = DOCS_ROOT / collection_name
    collection_dir.mkdir(parents=True, exist_ok=True)

    accepted_paths: List[Path] = []
    rejected_files: List[RejectedFile] = []

    for upload in files:
        filename = Path(upload.filename or "").name
        extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if extension in {"csv", "xlsx"}:
            raise HTTPException(
                status_code=400,
                detail="Los archivos CSV y XLSX deben cargarse con el flujo interactivo: /api/v1/upload",
            )
        if extension not in CONTEXT_ALLOWED_EXTENSIONS:
            rejected_files.append(
                RejectedFile(filename=filename or "unknown", reason="extension_no_soportada")
            )
            continue

        target_path = collection_dir / filename
        content = await upload.read()
        if not content:
            rejected_files.append(RejectedFile(filename=filename, reason="archivo_vacio"))
            continue

        target_path.write_bytes(content)
        accepted_paths.append(target_path)

    if not accepted_paths:
        raise HTTPException(status_code=400, detail="Ningun archivo valido fue cargado")

    parser_service = DocumentParserService(collection_name=collection_name)
    supported_paths = [
        path
        for path in collection_dir.iterdir()
        if path.is_file() and path.suffix.lower().lstrip(".") in INDEXABLE_EXTENSIONS
    ]
    parsed_documents, parsing_errors = parser_service.parse_files(supported_paths)

    if parsing_errors:
        raise HTTPException(status_code=400, detail="; ".join(parsing_errors))
    if not parsed_documents:
        raise HTTPException(status_code=400, detail="No se pudo extraer contenido util de los archivos")

    chunking_service = ChunkingService()
    chunks = chunking_service.split_documents(parsed_documents)
    if not chunks:
        raise HTTPException(status_code=400, detail="No se generaron chunks para indexar")

    embedding_service = EmbeddingService()
    vector_store_service = VectorStoreService(embedding_service=embedding_service)
    vectorstore = vector_store_service.build(collection_name=collection_name, chunks=chunks)

    chunk_counts: dict[str, int] = {}
    for chunk in chunks:
        source_file = (chunk.metadata or {}).get("source_file", "unknown")
        chunk_counts[source_file] = chunk_counts.get(source_file, 0) + 1

    files_indexed = [
        ProcessedFile(
            filename=path.name,
            file_type=path.suffix.lower().lstrip("."),
            chunks_created=chunk_counts.get(path.name, 0),
        )
        for path in accepted_paths
    ]

    return {
        "success": True,
        "message": "Documentos de contexto cargados e indexados correctamente",
        "collection_name": collection_name,
        "files_indexed": files_indexed,
        "files_rejected": rejected_files,
        "total_chunks": len(chunks),
        "total_embeddings": vectorstore.index.ntotal,
        "vector_store_path": str(vector_store_service.get_collection_path(collection_name)),
        "parsing_errors": None,
    }
