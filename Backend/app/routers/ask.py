"""Ask endpoint backed by a hybrid RAG + analytics pipeline."""

import json
import time
from typing import Any

from fastapi import APIRouter, HTTPException

from app.models.ask import AskRequest, AskResponse
from app.services.conversation_service import ConversationStore
from app.services.embedding_service import EmbeddingService
from app.services.generation_service import GenerationService
from app.services.pandas_service import PandasService
from app.services.retrieval_service import RetrievalService
from app.services.vector_store_service import VectorStoreService

router = APIRouter(prefix="/api/v1", tags=["Ask"])
conversation_store = ConversationStore()


def _build_context_docs(retrieved_docs: list[Any]) -> tuple[list[str], list[dict], list[str], list[str], list[str]]:
    """Serialize retrieved docs into API-friendly context metadata."""
    files_consulted: list[str] = []
    context_docs: list[dict] = []
    dataset_ids: list[str] = []
    used_columns: list[str] = []
    used_metrics: list[str] = []
    seen_files: set[str] = set()
    seen_datasets: set[str] = set()
    seen_columns: set[str] = set()
    seen_metrics: set[str] = set()

    for index, doc in enumerate(retrieved_docs):
        metadata = doc.metadata or {}
        file_name = metadata.get("source_file", "unknown")
        dataset_id = metadata.get("dataset_id")
        dictionary_id = metadata.get("dictionary_id")
        asset_id = metadata.get("asset_id")

        if file_name not in seen_files:
            seen_files.add(file_name)
            files_consulted.append(file_name)
        if dataset_id and dataset_id not in seen_datasets:
            seen_datasets.add(dataset_id)
            dataset_ids.append(dataset_id)

        if metadata.get("chunk_type") == "dataset_dictionary":
            for column_name in metadata.get("column_ids", []) or []:
                if column_name not in seen_columns:
                    seen_columns.add(column_name)
                    used_columns.append(column_name)
            for metric_id in metadata.get("metric_ids", []) or []:
                if metric_id not in seen_metrics:
                    seen_metrics.add(metric_id)
                    used_metrics.append(metric_id)

        context_docs.append(
            {
                "file_name": file_name,
                "page_number": metadata.get("page_number"),
                "chunk_type": metadata.get("chunk_type", "text"),
                "dataset_id": dataset_id,
                "dictionary_id": dictionary_id,
                "asset_id": asset_id,
                "priority": "high" if index == 0 else "medium",
                "snippet": doc.page_content[:200],
                "content": doc.page_content,
            }
        )

    return files_consulted, context_docs, dataset_ids, used_columns, used_metrics


def _run_rag_pipeline(question: str, collection: str, start_time: float) -> dict[str, Any]:
    """Run the standard RAG retrieval + generation path."""
    try:
        embedding_service = EmbeddingService()
        vector_store_service = VectorStoreService(embedding_service=embedding_service)
        vectorstore = vector_store_service.load(collection)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"No se pudo cargar la coleccion: {exc}") from exc

    retrieval_service = RetrievalService(vectorstore=vectorstore)
    generation_service = GenerationService()

    retrieved_docs = retrieval_service.retrieve_documents(question)
    generation_result = generation_service.generate_response(question, retrieved_docs)

    files_consulted, context_docs, dataset_ids, used_columns, used_metrics = _build_context_docs(retrieved_docs)

    return {
        "question": question,
        "final_query": question,
        "source": "rag",
        "answer": generation_result["answer"],
        "collection": collection,
        "dataset_ids": dataset_ids,
        "used_columns": used_columns,
        "used_metrics": used_metrics,
        "files_consulted": files_consulted,
        "context_docs": context_docs,
        "insights": [],
        "data_used": None,
        "response_time_sec": round(time.time() - start_time, 3),
    }


def _build_conversation_payload(
    *,
    original_question: str,
    resolved_question: str,
    collection: str,
    source: str,
    parsed_query: Any,
    result: dict[str, Any],
) -> dict[str, Any]:
    return {
        "question": original_question,
        "resolved_question": resolved_question,
        "collection": collection,
        "source": source,
        "parsed_query": parsed_query,
        "result": {
            "used_metrics": result.get("used_metrics", []),
            "dataset_ids": result.get("dataset_ids", []),
            "result_preview": result.get("result_preview"),
            "entities": ConversationStore.extract_entities_from_result_preview(result.get("result_preview")),
        },
    }


def _build_pandas_error_response(
    *,
    question: str,
    resolved_question: str,
    collection: str,
    start_time: float,
    detail: str,
) -> dict[str, Any]:
    message = "No pude interpretar la consulta analítica con suficiente precisión."
    clean_detail = (detail or "").strip()
    if clean_detail:
        message = f"{message} Detalle: {clean_detail}"

    return {
        "question": question,
        "final_query": json.dumps({"question": resolved_question}, ensure_ascii=False),
        "source": "pandas",
        "answer": message,
        "collection": collection,
        "dataset_ids": [],
        "used_columns": [],
        "used_metrics": [],
        "files_consulted": [],
        "context_docs": [],
        "insights": [],
        "data_used": [],
        "response_time_sec": round(time.time() - start_time, 3),
    }


@router.post("/ask", response_model=AskResponse)
async def ask(payload: AskRequest) -> dict:
    """Answer either through pandas analytics or the RAG pipeline."""
    question = (payload.question or "").strip()
    collection = (payload.collection or "").strip()
    conversation_id = (payload.conversation_id or "").strip() or None

    if not question:
        raise HTTPException(status_code=400, detail="La pregunta es requerida y no puede estar vacia")
    if not collection:
        raise HTTPException(status_code=400, detail="La coleccion es requerida y no puede estar vacia")

    start_time = time.time()
    pandas_service = PandasService(collection_name=collection)
    conversation_state = conversation_store.get(conversation_id)
    resolved_question = conversation_store.resolve_context(question, conversation_state)

    try:
        route = pandas_service.classify_question(resolved_question)
    except FileNotFoundError:
        route = "rag"

    if route == "semantic_lookup":
        rag_response = _run_rag_pipeline(question=resolved_question, collection=collection, start_time=start_time)
        rag_response["question"] = question
        conversation_store.save(
            conversation_id,
            _build_conversation_payload(
                original_question=question,
                resolved_question=resolved_question,
                collection=collection,
                source="rag",
                parsed_query=None,
                result={
                    "used_metrics": rag_response.get("used_metrics", []),
                    "dataset_ids": rag_response.get("dataset_ids", []),
                    "result_preview": None,
                },
            ),
        )
        return rag_response

    if route == "pandas":
        try:
            pandas_result = pandas_service.run_query(resolved_question)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            pandas_error_response = _build_pandas_error_response(
                question=question,
                resolved_question=resolved_question,
                collection=collection,
                start_time=start_time,
                detail=str(exc),
            )
            conversation_store.save(
                conversation_id,
                _build_conversation_payload(
                    original_question=question,
                    resolved_question=resolved_question,
                    collection=collection,
                    source="pandas",
                    parsed_query=None,
                    result={
                        "used_metrics": [],
                        "dataset_ids": [],
                        "result_preview": None,
                    },
                ),
            )
            return pandas_error_response
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"No se pudo ejecutar el analisis: {exc}") from exc

        semantic_files: list[str] = []
        semantic_context_docs: list[dict] = []
        semantic_dataset_ids: list[str] = []
        semantic_columns: list[str] = []
        semantic_metrics: list[str] = []
        final_answer = pandas_result["answer"]

        try:
            embedding_service = EmbeddingService()
            vector_store_service = VectorStoreService(embedding_service=embedding_service)
            vectorstore = vector_store_service.load(collection)
            retrieval_service = RetrievalService(vectorstore=vectorstore)
            generation_service = GenerationService()
            retrieved_docs = retrieval_service.retrieve_documents(resolved_question)

            target_dataset_ids = set(
                pandas_result.get("semantic_dataset_ids")
                or pandas_result.get("dataset_ids")
                or pandas_result.get("data_used")
                or []
            )
            semantic_docs = []
            for doc in retrieved_docs:
                metadata = doc.metadata or {}
                if metadata.get("chunk_type") != "dataset_dictionary":
                    continue
                dataset_id = metadata.get("dataset_id")
                if not target_dataset_ids or dataset_id in target_dataset_ids:
                    semantic_docs.append(doc)

            if semantic_docs:
                generation_result = generation_service.generate_analytic_response(
                    question=resolved_question,
                    analytic_answer=pandas_result["answer"],
                    retrieved_docs=semantic_docs,
                )
                final_answer = generation_result["answer"]
                (
                    semantic_files,
                    semantic_context_docs,
                    semantic_dataset_ids,
                    semantic_columns,
                    semantic_metrics,
                ) = _build_context_docs(semantic_docs)
        except Exception:
            semantic_files = []
            semantic_context_docs = []
            semantic_dataset_ids = []
            semantic_columns = []
            semantic_metrics = []

        dataset_ids = list(pandas_result.get("dataset_ids", []) or pandas_result.get("data_used", []))
        used_columns = list(pandas_result.get("used_columns", []))
        used_metrics = list(pandas_result.get("used_metrics", []))

        for dataset_id in semantic_dataset_ids:
            if dataset_id not in dataset_ids:
                dataset_ids.append(dataset_id)
        for column_name in semantic_columns:
            if column_name not in used_columns:
                used_columns.append(column_name)
        for metric_id in semantic_metrics:
            if metric_id not in used_metrics:
                used_metrics.append(metric_id)

        files_consulted = list(pandas_result.get("files_consulted", []))
        for file_name in semantic_files:
            if file_name not in files_consulted:
                files_consulted.append(file_name)

        response = {
            "question": question,
            "final_query": json.dumps(
                pandas_result.get("parsed_query") or {"question": resolved_question},
                ensure_ascii=False,
            ),
            "source": "pandas",
            "answer": final_answer,
            "collection": collection,
            "dataset_ids": dataset_ids,
            "used_columns": used_columns,
            "used_metrics": used_metrics,
            "files_consulted": files_consulted,
            "context_docs": semantic_context_docs,
            "insights": pandas_result.get("insights", []),
            "data_used": pandas_result["data_used"],
            "response_time_sec": round(time.time() - start_time, 3),
        }
        conversation_store.save(
            conversation_id,
            _build_conversation_payload(
                original_question=question,
                resolved_question=resolved_question,
                collection=collection,
                source="pandas",
                parsed_query=pandas_result.get("parsed_query"),
                result={
                    "used_metrics": used_metrics,
                    "dataset_ids": dataset_ids,
                    "result_preview": pandas_result.get("result_preview"),
                },
            ),
        )
        return response

    rag_response = _run_rag_pipeline(question=resolved_question, collection=collection, start_time=start_time)
    rag_response["question"] = question
    conversation_store.save(
        conversation_id,
        _build_conversation_payload(
            original_question=question,
            resolved_question=resolved_question,
            collection=collection,
            source="rag",
            parsed_query=None,
            result={
                "used_metrics": rag_response.get("used_metrics", []),
                "dataset_ids": rag_response.get("dataset_ids", []),
                "result_preview": None,
            },
        ),
    )
    return rag_response
