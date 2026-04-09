"""Basic endpoint tests for the hybrid MVP API."""

from io import BytesIO
from pathlib import Path

import pandas as pd

from fastapi.testclient import TestClient


def test_upload_endpoint_accepts_multipart_request(client: TestClient, monkeypatch):
    """The upload endpoint should exist and return JSON."""
    from app.routers import load_from_url as upload_router

    class DummyIndex:
        ntotal = 2

    class DummyVectorStore:
        index = DummyIndex()

    def fake_parse_files(self, paths):
        from langchain_core.documents import Document

        return (
            [Document(page_content="contenido de prueba", metadata={"source_file": paths[0].name, "chunk_type": "pdf"})],
            [],
        )

    monkeypatch.setattr(upload_router.DocumentParserService, "parse_files", fake_parse_files)
    monkeypatch.setattr(upload_router.VectorStoreService, "build", lambda self, collection_name, chunks: DummyVectorStore())

    response = client.post(
        "/api/v1/documents/load-from-url",
        data={"collection_name": "test_collection"},
        files={"files": ("sample.pdf", BytesIO(b"%PDF-1.4 fake"), "application/pdf")},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    payload = response.json()
    assert payload["success"] is True
    assert payload["collection_name"] == "test_collection"
    assert payload["total_embeddings"] == 2


def test_upload_endpoint_rejects_invalid_extension(client: TestClient):
    """Unsupported files should return a clear validation error."""
    response = client.post(
        "/api/v1/documents/load-from-url",
        data={"collection_name": "test_collection"},
        files={"files": ("sample.exe", BytesIO(b"bad"), "application/octet-stream")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Ningun archivo valido fue cargado"


def test_load_from_url_rejects_tabular_files(client: TestClient):
    """CSV/XLSX files must use the interactive onboarding flow."""
    response = client.post(
        "/api/v1/documents/load-from-url",
        data={"collection_name": "test_collection"},
        files={"files": ("ventas.csv", BytesIO(b"fecha,ventas\n2026-01-01,10"), "text/csv")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Los archivos CSV y XLSX deben cargarse con el flujo interactivo: /api/v1/upload"


def _legacy_ask_endpoint_routes_rag_questions(client: TestClient, monkeypatch):
    """Non-analytic questions should use the RAG path."""
    from app.routers import ask as ask_router
    from langchain_core.documents import Document

    class DummyVectorStore:
        pass

    monkeypatch.setattr(ask_router.VectorStoreService, "load", lambda self, collection: DummyVectorStore())
    monkeypatch.setattr(
        ask_router.RetrievalService,
        "retrieve_documents",
        lambda self, question: [
            Document(
                page_content="Este es el contenido recuperado.",
                metadata={"source_file": "sample.pdf", "chunk_type": "pdf", "page_number": 1},
            )
        ],
    )
    monkeypatch.setattr(
        ask_router.GenerationService,
        "generate_response",
        lambda self, question, docs: {"answer": "Respuesta de prueba", "sources": ["sample.pdf"], "context": []},
    )

    response = client.post("/api/v1/ask", json={"question": "Que contiene el archivo?", "collection": "demo"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "rag"
    assert payload["answer"] == "Respuesta de prueba"
    assert payload["files_consulted"] == ["sample.pdf"]
    assert "No pude interpretar la consulta analÃ­tica" in payload["answer"]
    assert payload["insights"] == []
    assert payload["data_used"] is None


def test_ask_endpoint_routes_analytic_questions_to_pandas(client: TestClient, monkeypatch):
    """Analytical questions should use the pandas path."""
    from app.routers import ask as ask_router

    monkeypatch.setattr(
        ask_router.PandasService,
        "run_query",
        lambda self, question: {
            "answer": "Resultado analitico usando ventas.csv:\nventas\n30",
            "data_used": ["ventas.csv"],
            "result_preview": "ventas\n30",
            "insights": [],
        },
    )

    response = client.post("/api/v1/ask", json={"question": "Cual es la suma de ventas?", "collection": "demo"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "pandas"
    assert payload["data_used"] == ["ventas.csv"]
    assert payload["insights"] == []
    assert payload["context_docs"] == []


def _legacy_ask_endpoint_routes_semantic_lookup_directly_to_rag(client: TestClient, monkeypatch):
    """Definition-like metric questions should bypass pandas and use RAG directly."""
    from app.routers import ask as ask_router
    from langchain_core.documents import Document

    class DummyVectorStore:
        pass

    monkeypatch.setattr(ask_router.PandasService, "classify_question", lambda self, question: "semantic_lookup")
    monkeypatch.setattr(
        ask_router.PandasService,
        "run_query",
        lambda self, question: (_ for _ in ()).throw(AssertionError("run_query no debe ejecutarse")),
    )
    monkeypatch.setattr(ask_router.VectorStoreService, "load", lambda self, collection: DummyVectorStore())
    monkeypatch.setattr(
        ask_router.RetrievalService,
        "retrieve_documents",
        lambda self, question: [
            Document(
                page_content="Perfect Orders mide la proporción de órdenes sin fallas.",
                metadata={"source_file": "diccionario.md", "chunk_type": "dataset_dictionary", "dataset_id": "demo__metrics"},
            )
        ],
    )
    monkeypatch.setattr(
        ask_router.GenerationService,
        "generate_response",
        lambda self, question, docs: {"answer": "Perfect Orders es una métrica de calidad operativa.", "sources": [], "context": []},
    )

    response = client.post(
        "/api/v1/ask",
        json={"question": "Háblame sobre la métrica Perfect Orders", "collection": "demo"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "pandas"
    assert payload["answer"] == "Perfect Orders es una métrica de calidad operativa."
    assert payload["insights"] == []


def _legacy_ask_endpoint_returns_honest_pandas_error_when_parse_fails(client: TestClient, monkeypatch):
    """Analytical parsing failures should remain on the pandas route with a clear message."""
    from app.routers import ask as ask_router
    from langchain_core.documents import Document

    class DummyVectorStore:
        pass

    monkeypatch.setattr(ask_router.PandasService, "classify_question", lambda self, question: "pandas")
    monkeypatch.setattr(ask_router.PandasService, "run_query", lambda self, question: (_ for _ in ()).throw(ValueError("missing metric")))
    monkeypatch.setattr(ask_router.VectorStoreService, "load", lambda self, collection: DummyVectorStore())
    monkeypatch.setattr(
        ask_router.RetrievalService,
        "retrieve_documents",
        lambda self, question: [
            Document(
                page_content="Perfect Orders mide entregas sin incidentes.",
                metadata={"source_file": "diccionario.md", "chunk_type": "dataset_dictionary"},
            )
        ],
    )
    monkeypatch.setattr(
        ask_router.GenerationService,
        "generate_response",
        lambda self, question, docs: {"answer": "Respuesta semántica de fallback", "sources": [], "context": []},
    )

    response = client.post(
        "/api/v1/ask",
        json={"question": "Háblame sobre la métrica Perfect Orders", "collection": "demo"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "rag"
    assert payload["answer"] == "Respuesta semántica de fallback"
    assert payload["insights"] == []


def test_ask_endpoint_routes_semantic_lookup_directly_to_rag(client: TestClient, monkeypatch):
    """Definition-like metric questions should bypass pandas and use RAG directly."""
    from app.routers import ask as ask_router
    from langchain_core.documents import Document

    class DummyVectorStore:
        pass

    monkeypatch.setattr(ask_router.PandasService, "classify_question", lambda self, question: "semantic_lookup")
    monkeypatch.setattr(
        ask_router.PandasService,
        "run_query",
        lambda self, question: (_ for _ in ()).throw(AssertionError("run_query no debe ejecutarse")),
    )
    monkeypatch.setattr(ask_router.VectorStoreService, "load", lambda self, collection: DummyVectorStore())
    monkeypatch.setattr(
        ask_router.RetrievalService,
        "retrieve_documents",
        lambda self, question: [
            Document(
                page_content="Perfect Orders mide la proporción de órdenes sin fallas.",
                metadata={"source_file": "diccionario.md", "chunk_type": "dataset_dictionary", "dataset_id": "demo__metrics"},
            )
        ],
    )
    monkeypatch.setattr(
        ask_router.GenerationService,
        "generate_response",
        lambda self, question, docs: {"answer": "Perfect Orders es una métrica de calidad operativa.", "sources": [], "context": []},
    )

    response = client.post(
        "/api/v1/ask",
        json={"question": "Háblame sobre la métrica Perfect Orders", "collection": "demo"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "rag"
    assert payload["answer"] == "Perfect Orders es una métrica de calidad operativa."
    assert payload["insights"] == []


def test_ask_endpoint_routes_rag_questions(client: TestClient, monkeypatch):
    """Non-analytic questions should use the RAG path."""
    from app.routers import ask as ask_router
    from langchain_core.documents import Document

    class DummyVectorStore:
        pass

    monkeypatch.setattr(ask_router.VectorStoreService, "load", lambda self, collection: DummyVectorStore())
    monkeypatch.setattr(
        ask_router.RetrievalService,
        "retrieve_documents",
        lambda self, question: [
            Document(
                page_content="Este es el contenido recuperado.",
                metadata={"source_file": "sample.pdf", "chunk_type": "pdf", "page_number": 1},
            )
        ],
    )
    monkeypatch.setattr(
        ask_router.GenerationService,
        "generate_response",
        lambda self, question, docs: {"answer": "Respuesta de prueba", "sources": ["sample.pdf"], "context": []},
    )

    response = client.post("/api/v1/ask", json={"question": "Que contiene el archivo?", "collection": "demo"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "rag"
    assert payload["answer"] == "Respuesta de prueba"
    assert payload["files_consulted"] == ["sample.pdf"]
    assert payload["insights"] == []
    assert payload["data_used"] is None


def test_ask_endpoint_returns_honest_pandas_error_when_parse_fails(client: TestClient, monkeypatch):
    """Analytical parsing failures should remain on the pandas route with a clear message."""
    from app.routers import ask as ask_router

    monkeypatch.setattr(ask_router.PandasService, "classify_question", lambda self, question: "pandas")
    monkeypatch.setattr(ask_router.PandasService, "run_query", lambda self, question: (_ for _ in ()).throw(ValueError("missing metric")))

    response = client.post(
        "/api/v1/ask",
        json={"question": "HÃ¡blame sobre la mÃ©trica Perfect Orders", "collection": "demo"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "pandas"
    assert "No pude interpretar la consulta anal" in payload["answer"]
    assert "missing metric" in payload["answer"]
    assert payload["insights"] == []


def test_ask_endpoint_routes_exact_complex_queries_to_pandas(client: TestClient, monkeypatch):
    """Exact capability-checklist questions should stay on the pandas route."""
    from app.routers import ask as ask_router
    from langchain_core.documents import Document

    class DummyVectorStore:
        pass

    monkeypatch.setattr(
        ask_router.PandasService,
        "get_semantic_terms",
        lambda self, collection_name=None: {
            "metric_terms": {"perfect orders", "lead penetration", "gross profit ue", "orders"},
            "column_terms": {"zone", "country", "zone type"},
        },
    )
    monkeypatch.setattr(
        ask_router.PandasService,
        "run_query",
        lambda self, question: {
            "answer": "Resultado analitico",
            "data_used": ["demo__analytics"],
            "dataset_ids": ["demo__analytics"],
            "used_columns": ["METRIC", "VALUE", "ZONE", "WEEK"],
            "used_metrics": ["Orders"],
            "files_consulted": ["analytics.xlsx"],
            "result_preview": "ZONE,ORDERS_GROWTH_PCT\nPolanco,21.6",
            "parsed_query": {
                "intent": "inference",
                "metrics": ["Orders"],
                "dimensions": ["zonas"],
                "filters": [],
                "time_range": {"mode": "range", "weeks": ["L5W", "L4W", "L3W", "L2W", "L1W", "L0W"]},
                "aggregation": "mean",
                "order": "desc",
                "limit": 5,
                "comparison_values": [],
                "metric_conditions": [],
            },
            "insights": [],
        },
    )
    monkeypatch.setattr(ask_router.VectorStoreService, "load", lambda self, collection: DummyVectorStore())
    monkeypatch.setattr(
        ask_router.RetrievalService,
        "retrieve_documents",
        lambda self, question: [
            Document(
                page_content="Contexto semantico de respaldo.",
                metadata={"source_file": "diccionario.md", "chunk_type": "dataset_dictionary"},
            )
        ],
    )
    monkeypatch.setattr(
        ask_router.GenerationService,
        "generate_analytic_response",
        lambda self, question, analytic_answer, retrieved_docs: {"answer": analytic_answer, "sources": [], "context": []},
    )

    exact_queries = [
        "¿Cuáles son las 5 zonas con mayor % Lead Penetration esta semana?",
        "Compara el Perfect Order entre zonas Wealthy y Non Wealthy en México",
        "Muestra la evolución de Gross Profit UE en Chapinero últimas 8 semanas",
        "¿Cuál es el promedio de Lead Penetration por país?",
        "¿Qué zonas tienen alto Lead Penetration pero bajo Perfect Order?",
        "¿Cuáles son las zonas que más crecen en órdenes en las últimas 5 semanas y qué podría explicar el crecimiento?",
    ]

    for query in exact_queries:
        response = client.post("/api/v1/ask", json={"question": query, "collection": "demo"})
        assert response.status_code == 200
        payload = response.json()
        assert payload["source"] == "pandas"


def test_ask_endpoint_resolves_followup_time_with_conversation_memory(client: TestClient, monkeypatch):
    """Follow-up time references should rebuild the previous analytical query."""
    from app.routers import ask as ask_router

    ask_router.conversation_store.clear("conv-time")
    captured_questions = []

    monkeypatch.setattr(ask_router.PandasService, "classify_question", lambda self, question: "pandas")

    def fake_run_query(self, question):
        captured_questions.append(question)
        return {
            "answer": "Resultado",
            "data_used": ["demo__summary"],
            "dataset_ids": ["demo__summary"],
            "used_columns": ["METRIC", "VALUE", "ZONE"],
            "used_metrics": ["Lead Penetration"],
            "files_consulted": ["summary.csv"],
            "result_preview": "ZONE,VALUE\nChapinero,0.75\nKennedy,0.65",
            "parsed_query": {
                "intent": "ranking",
                "metrics": ["Lead Penetration"],
                "dimensions": ["zonas"],
                "filters": [],
                "time_range": {"mode": "all", "weeks": []},
                "aggregation": "max",
                "order": "desc",
                "limit": 5,
                "comparison_values": [],
                "metric_conditions": [],
            },
            "insights": [],
        }

    monkeypatch.setattr(ask_router.PandasService, "run_query", fake_run_query)

    first = client.post(
        "/api/v1/ask",
        json={
            "question": "Top 5 zonas por Lead Penetration",
            "collection": "demo",
            "conversation_id": "conv-time",
        },
    )
    second = client.post(
        "/api/v1/ask",
        json={
            "question": "y en la ultima semana?",
            "collection": "demo",
            "conversation_id": "conv-time",
        },
    )

    ask_router.conversation_store.clear("conv-time")

    assert first.status_code == 200
    assert second.status_code == 200
    assert captured_questions[0] == "Top 5 zonas por Lead Penetration"
    assert captured_questions[1] == "Top 5 zonas por Lead Penetration en L0W"


def test_ask_endpoint_resolves_compare_previous_with_conversation_memory(client: TestClient, monkeypatch):
    """Follow-up compare references should use the top entities from the previous analytical result."""
    from app.routers import ask as ask_router

    ask_router.conversation_store.clear("conv-compare")
    captured_questions = []

    monkeypatch.setattr(ask_router.PandasService, "classify_question", lambda self, question: "pandas")

    def fake_run_query(self, question):
        captured_questions.append(question)
        return {
            "answer": "Resultado",
            "data_used": ["demo__summary"],
            "dataset_ids": ["demo__summary"],
            "used_columns": ["METRIC", "VALUE", "ZONE"],
            "used_metrics": ["Lead Penetration"],
            "files_consulted": ["summary.csv"],
            "result_preview": "ZONE,VALUE\nChapinero,0.75\nKennedy,0.65",
            "parsed_query": {
                "intent": "ranking",
                "metrics": ["Lead Penetration"],
                "dimensions": ["zonas"],
                "filters": [],
                "time_range": {"mode": "all", "weeks": []},
                "aggregation": "max",
                "order": "desc",
                "limit": 5,
                "comparison_values": [],
                "metric_conditions": [],
            },
            "insights": [],
        }

    monkeypatch.setattr(ask_router.PandasService, "run_query", fake_run_query)

    first = client.post(
        "/api/v1/ask",
        json={
            "question": "Top 5 zonas por Lead Penetration",
            "collection": "demo",
            "conversation_id": "conv-compare",
        },
    )
    second = client.post(
        "/api/v1/ask",
        json={
            "question": "comparala con la anterior",
            "collection": "demo",
            "conversation_id": "conv-compare",
        },
    )

    ask_router.conversation_store.clear("conv-compare")

    assert first.status_code == 200
    assert second.status_code == 200
    assert captured_questions[1] == "Compara Lead Penetration entre Chapinero y Kennedy"


def test_reports_endpoint_returns_structured_markdown_report(client: TestClient, monkeypatch):
    """The executive report endpoint should group deterministic insights and render markdown."""
    report_df = pd.DataFrame(
        [
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Chapinero", "METRIC": "Orders", "WEEK": "L2W", "WEEK_INDEX": 2, "VALUE": 140.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Chapinero", "METRIC": "Orders", "WEEK": "L1W", "WEEK_INDEX": 1, "VALUE": 100.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Chapinero", "METRIC": "Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 60.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Kennedy", "METRIC": "Orders", "WEEK": "L2W", "WEEK_INDEX": 2, "VALUE": 180.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Kennedy", "METRIC": "Orders", "WEEK": "L1W", "WEEK_INDEX": 1, "VALUE": 130.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Kennedy", "METRIC": "Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 80.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Chapinero", "METRIC": "Perfect Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 30.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Kennedy", "METRIC": "Perfect Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 45.0},
        ]
    )

    monkeypatch.setattr("app.routers.reports.PandasService.get_execution_dataframe", lambda self: report_df)
    monkeypatch.setattr("app.routers.reports.PandasService.get_dataset_metadata", lambda self: {"demo__summary": {}})

    response = client.post("/api/v1/reports/executive", json={"collection": "demo"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["collection"] == "demo"
    assert payload["report"]["summary"]
    assert "trend" in payload["report"]["insights_by_category"]
    assert payload["report"]["recommendations"]
    assert payload["markdown"].startswith("# Executive Report")


def test_ask_endpoint_missing_collection_returns_400(client: TestClient):
    """Collection is mandatory for the ask endpoint."""
    response = client.post("/api/v1/ask", json={"question": "hola", "collection": ""})
    assert response.status_code == 400


def test_removed_validate_endpoint_returns_404(client: TestClient):
    """The async validation endpoint should no longer exist."""
    response = client.get("/api/v1/documents/load-from-url/test-id")
    assert response.status_code == 404


def test_interactive_xlsx_onboarding_flow_with_dictionary_sheet(client: TestClient, monkeypatch):
    """Interactive onboarding should support dictionary-sheet mapping before confirmation."""
    root_path = Path("tests/.tmp/onboarding_flow_case")
    staging_root = root_path / "staging"
    docs_root = root_path / "docs"
    metadata_root = root_path / "metadata"

    import shutil

    shutil.rmtree(root_path, ignore_errors=True)
    staging_root.mkdir(parents=True, exist_ok=True)
    docs_root.mkdir(parents=True, exist_ok=True)
    metadata_root.mkdir(parents=True, exist_ok=True)

    workbook_path = root_path / "archivo.xlsx"
    with pd.ExcelWriter(workbook_path) as writer:
        pd.DataFrame({"fecha": ["2026-01-01"], "ciudad": ["Bogota"], "ventas": [100]}).to_excel(
            writer,
            sheet_name="Hoja1",
            index=False,
        )
        pd.DataFrame(
            {
                "Column": ["fecha", "ciudad", "ventas", "canal"],
                "Type": ["datetime", "string", "float", "string"],
                "Description": [
                    "Fecha de la venta",
                    "Ciudad de operacion",
                    "Valor monetario",
                    "Canal comercial",
                ],
                "Examples": ["2026-01-01", "Bogota", "100", "online"],
                "METRIC": ["", "", "Gross Profit UE", ""],
            }
        ).to_excel(
            writer,
            sheet_name="Diccionario",
            index=False,
        )
        pd.DataFrame(
            {
                "canal": ["online"],
                "ventas": [50],
                "METRIC": ['ticket_promedio = promedio de ventas'],
            }
        ).to_excel(writer, sheet_name="Hoja3", index=False)

    monkeypatch.setattr("app.services.staging_service.STAGING_ROOT", staging_root)
    monkeypatch.setattr("app.services.semantic_catalog_service.DOCS_ROOT", docs_root)
    monkeypatch.setattr("app.services.semantic_catalog_service.METADATA_ROOT", metadata_root)
    monkeypatch.setattr("app.services.pandas_service.DOCS_ROOT", docs_root)
    monkeypatch.setattr("app.routers.datasets.DOCS_ROOT", docs_root)

    class DummyIndex:
        ntotal = 2

    class DummyVectorStore:
        index = DummyIndex()

    monkeypatch.setattr(
        "app.routers.datasets.VectorStoreService.build",
        lambda self, collection_name, chunks: DummyVectorStore(),
    )

    with workbook_path.open("rb") as file_stream:
        upload_response = client.post(
            "/api/v1/upload",
            data={"collection_name": "demo_collection"},
            files={"file": ("archivo.xlsx", file_stream.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

    assert upload_response.status_code == 200
    upload_payload = upload_response.json()
    assert upload_payload["file_type"] == "xlsx"
    assert [sheet["sheet_name"] for sheet in upload_payload["available_sheets"]] == ["Hoja1", "Diccionario", "Hoja3"]
    assert any(
        sheet["sheet_name"] == "Diccionario" and sheet["sheet_role"] == "dictionary_candidate"
        for sheet in upload_payload["available_sheets"]
    )

    file_id = upload_payload["file_id"]
    selection_response = client.post(
        "/api/v1/select-datasets",
        json={"file_id": file_id, "selected_sheets": ["Hoja1", "Hoja3"]},
    )
    assert selection_response.status_code == 200
    selection_payload = selection_response.json()
    dataset_ids = [dataset["dataset_id"] for dataset in selection_payload["datasets"]]
    assert len(dataset_ids) == 2

    dictionary_selection = client.post(
        "/api/v1/select-dictionary",
        json={"file_id": file_id, "dictionary_sheet": "Diccionario"},
    )
    assert dictionary_selection.status_code == 200
    dictionary_payload = dictionary_selection.json()
    assert dictionary_payload["dictionary_sheet"] == "Diccionario"
    assert dictionary_payload["suggested_structure"]["column_field"] == "Column"

    generated_metadata = client.post(
        "/api/v1/generate-metadata",
        json={
            "file_id": file_id,
            "dictionary_sheet": "Diccionario",
            "dataset_ids": dataset_ids,
        },
    )
    assert generated_metadata.status_code == 200
    generated_payload = generated_metadata.json()
    assert len(generated_payload["datasets"]) == 2
    assert any(result["metrics_detected"] == ["gross_profit_ue"] for result in generated_payload["datasets"])
    assert any("canal" in " ".join(result["warnings"]).lower() for result in generated_payload["datasets"])

    metadata_1 = client.post(
        "/api/v1/datasets/metadata",
        json={
            "file_id": file_id,
            "dataset_id": dataset_ids[0],
            "metadata_source": "generated",
        },
    )
    assert metadata_1.status_code == 200
    assert metadata_1.json()["dictionary"]["metrics"][0]["metric_id"] == "gross_profit_ue"

    metadata_2 = client.post(
        "/api/v1/datasets/metadata",
        json={
            "file_id": file_id,
            "dataset_id": dataset_ids[1],
            "metadata_source": "generated",
        },
    )
    assert metadata_2.status_code == 200

    confirm_response = client.post(
        "/api/v1/datasets/confirm",
        json={"file_id": file_id, "dataset_ids": dataset_ids},
    )
    assert confirm_response.status_code == 200
    confirm_payload = confirm_response.json()
    assert confirm_payload["datasets_confirmed"] == dataset_ids
    assert confirm_payload["total_embeddings"] == 2
    assert (metadata_root / "demo_collection" / f"{dataset_ids[0]}.json").exists()
    assert (metadata_root / "demo_collection" / f"{dataset_ids[1]}.json").exists()

    metadata_file_1 = (metadata_root / "demo_collection" / f"{dataset_ids[0]}.json").read_text(encoding="utf-8")
    metadata_file_2 = (metadata_root / "demo_collection" / f"{dataset_ids[1]}.json").read_text(encoding="utf-8")
    assert "gross_profit_ue" in metadata_file_1
    assert "gross_profit_ue" in metadata_file_2
    assert "ticket_promedio" in metadata_file_2

    shutil.rmtree(root_path, ignore_errors=True)


def test_select_dictionary_returns_full_preview_for_metric_row_dictionary(client: TestClient, monkeypatch):
    """Dictionary preview should include every row, including METRIC and trailing value fields."""
    root_path = Path("tests/.tmp/dictionary_preview_case")
    staging_root = root_path / "staging"

    import shutil

    shutil.rmtree(root_path, ignore_errors=True)
    staging_root.mkdir(parents=True, exist_ok=True)

    workbook_path = root_path / "metric_catalog.xlsx"
    with pd.ExcelWriter(workbook_path) as writer:
        pd.DataFrame(
            {
                "Column": ["COUNTRY", "CITY", "METRIC", "L8W_VALUE", "L7W_VALUE", "L0W_VALUE"],
                "Type": ["string", "string", "string", "float", "float", "float"],
                "Examples": [
                    "UY, PE, MX, BR",
                    "Montevideo, Lima",
                    "Gross Profit UE, % Order Loss",
                    "0.614042, 0.343601",
                    "0.108043, -0.230287",
                    "0.290181, -0.70515",
                ],
                "Description": [
                    "Two-letter country code",
                    "City name",
                    "Metric being measured",
                    "Metric value of 8 weeks ago",
                    "Metric value of 7 weeks ago",
                    "Metric value from the most recent week",
                ],
            }
        ).to_excel(writer, sheet_name="Diccionario", index=False)
        pd.DataFrame({"city": ["Montevideo"], "metric": ["Gross Profit UE"], "l0w_value": [0.29]}).to_excel(
            writer,
            sheet_name="Datos",
            index=False,
        )

    monkeypatch.setattr("app.services.staging_service.STAGING_ROOT", staging_root)

    with workbook_path.open("rb") as file_stream:
        upload_response = client.post(
            "/api/v1/upload",
            data={"collection_name": "demo_collection"},
            files={"file": ("metric_catalog.xlsx", file_stream.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

    assert upload_response.status_code == 200
    file_id = upload_response.json()["file_id"]

    dictionary_selection = client.post(
        "/api/v1/select-dictionary",
        json={"file_id": file_id, "dictionary_sheet": "Diccionario"},
    )

    assert dictionary_selection.status_code == 200
    payload = dictionary_selection.json()
    assert payload["total_rows"] == 6
    assert len(payload["preview"]) == 6
    assert payload["suggested_structure"]["description_field"] == "Description"
    assert [row["column_name"] for row in payload["preview"]] == [
        "COUNTRY",
        "CITY",
        "METRIC",
        "L8W_VALUE",
        "L7W_VALUE",
        "L0W_VALUE",
    ]

    shutil.rmtree(root_path, ignore_errors=True)


def test_select_dictionary_detects_description_inferred_header(client: TestClient, monkeypatch):
    """Headers like 'Description (inferred)' should populate preview descriptions."""
    root_path = Path("tests/.tmp/dictionary_description_inferred_case")
    staging_root = root_path / "staging"

    import shutil

    shutil.rmtree(root_path, ignore_errors=True)


def test_confirm_datasets_falls_back_when_copy2_cannot_preserve_file_metadata(client: TestClient, monkeypatch):
    """Dataset confirmation should still work on container volumes where copy2 metadata ops are forbidden."""
    root_path = Path("tests/.tmp/confirm_copy_fallback_case")
    staging_root = root_path / "staging"
    docs_root = root_path / "docs"
    metadata_root = root_path / "metadata"

    import shutil

    shutil.rmtree(root_path, ignore_errors=True)
    staging_root.mkdir(parents=True, exist_ok=True)
    docs_root.mkdir(parents=True, exist_ok=True)
    metadata_root.mkdir(parents=True, exist_ok=True)

    workbook_path = root_path / "archivo.xlsx"
    with pd.ExcelWriter(workbook_path) as writer:
        pd.DataFrame({"fecha": ["2026-01-01"], "ciudad": ["Bogota"], "ventas": [100]}).to_excel(
            writer,
            sheet_name="Hoja1",
            index=False,
        )
        pd.DataFrame(
            {
                "Column": ["fecha", "ciudad", "ventas"],
                "Type": ["datetime", "string", "float"],
                "Description": ["Fecha de la venta", "Ciudad de operacion", "Valor monetario"],
                "Examples": ["2026-01-01", "Bogota", "100"],
            }
        ).to_excel(writer, sheet_name="Diccionario", index=False)

    monkeypatch.setattr("app.services.staging_service.STAGING_ROOT", staging_root)
    monkeypatch.setattr("app.services.semantic_catalog_service.DOCS_ROOT", docs_root)
    monkeypatch.setattr("app.services.semantic_catalog_service.METADATA_ROOT", metadata_root)
    monkeypatch.setattr("app.services.pandas_service.DOCS_ROOT", docs_root)
    monkeypatch.setattr("app.routers.datasets.DOCS_ROOT", docs_root)

    class DummyIndex:
        ntotal = 1

    class DummyVectorStore:
        index = DummyIndex()

    monkeypatch.setattr(
        "app.routers.datasets.VectorStoreService.build",
        lambda self, collection_name, chunks: DummyVectorStore(),
    )

    original_copyfile = shutil.copyfile

    def fake_copy2(src, dst, *args, **kwargs):
        raise PermissionError("Operation not permitted")

    monkeypatch.setattr("app.routers.datasets.shutil.copy2", fake_copy2)
    monkeypatch.setattr("app.routers.datasets.shutil.copyfile", original_copyfile)

    with workbook_path.open("rb") as file_stream:
        upload_response = client.post(
            "/api/v1/upload",
            data={"collection_name": "demo_collection"},
            files={"file": ("archivo.xlsx", file_stream.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

    assert upload_response.status_code == 200
    file_id = upload_response.json()["file_id"]

    selection_response = client.post(
        "/api/v1/select-datasets",
        json={"file_id": file_id, "selected_sheets": ["Hoja1"]},
    )
    assert selection_response.status_code == 200
    dataset_id = selection_response.json()["datasets"][0]["dataset_id"]

    dictionary_selection = client.post(
        "/api/v1/select-dictionary",
        json={"file_id": file_id, "dictionary_sheet": "Diccionario"},
    )
    assert dictionary_selection.status_code == 200

    generated_metadata = client.post(
        "/api/v1/generate-metadata",
        json={
            "file_id": file_id,
            "dictionary_sheet": "Diccionario",
            "dataset_ids": [dataset_id],
        },
    )
    assert generated_metadata.status_code == 200

    metadata_response = client.post(
        "/api/v1/datasets/metadata",
        json={
            "file_id": file_id,
            "dataset_id": dataset_id,
            "metadata_source": "generated",
        },
    )
    assert metadata_response.status_code == 200

    confirm_response = client.post(
        "/api/v1/datasets/confirm",
        json={"file_id": file_id, "dataset_ids": [dataset_id]},
    )

    assert confirm_response.status_code == 200
    assert (docs_root / "demo_collection" / "archivo.xlsx").exists()
    assert (metadata_root / "demo_collection" / f"{dataset_id}.json").exists()

    shutil.rmtree(root_path, ignore_errors=True)
    staging_root.mkdir(parents=True, exist_ok=True)

    workbook_path = root_path / "description_inferred.xlsx"
    with pd.ExcelWriter(workbook_path) as writer:
        pd.DataFrame(
            {
                "Column": ["COUNTRY", "L8W_VALUE"],
                "Type": ["string", "float"],
                "Examples": ["UY, PE", "0.614042, 0.343601"],
                "Description (inferred)": [
                    "Two-letter country code",
                    "Metric value of 8 weeks ago",
                ],
            }
        ).to_excel(writer, sheet_name="RAW_SUMMARY", index=False)

    monkeypatch.setattr("app.services.staging_service.STAGING_ROOT", staging_root)

    with workbook_path.open("rb") as file_stream:
        upload_response = client.post(
            "/api/v1/upload",
            data={"collection_name": "demo_collection"},
            files={"file": ("description_inferred.xlsx", file_stream.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

    assert upload_response.status_code == 200
    file_id = upload_response.json()["file_id"]

    dictionary_selection = client.post(
        "/api/v1/select-dictionary",
        json={"file_id": file_id, "dictionary_sheet": "RAW_SUMMARY"},
    )

    assert dictionary_selection.status_code == 200
    payload = dictionary_selection.json()
    assert payload["suggested_structure"]["description_field"] == "Description (inferred)"
    assert "metric_field" not in payload["suggested_structure"]
    assert payload["preview"][0]["description"] == "Two-letter country code"
    assert payload["preview"][1]["description"] == "Metric value of 8 weeks ago"

    shutil.rmtree(root_path, ignore_errors=True)
