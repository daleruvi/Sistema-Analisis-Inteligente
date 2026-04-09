"""Unit tests for the hybrid MVP services."""

import shutil
from pathlib import Path

import pandas as pd
from langchain_core.documents import Document

from app.models.analytics import ResolvedMetric, ResolvedSemanticQuery
from app.services.chunking_service import ChunkingService
from app.services.analytics_service import AnalyticsService
from app.services.data_loader_service import DataLoaderService
from app.services.dictionary_mapping_service import DictionaryMappingService
from app.services.insights_service import InsightsService
from app.services.pandas_service import PandasService
from app.services.semantic_catalog_service import SemanticCatalogService
from app.services.vector_store_service import VectorStoreService


def test_chunking_service_splits_large_documents():
    """Recursive chunking should split long documents into multiple chunks."""
    service = ChunkingService()
    source_doc = Document(
        page_content="Linea de prueba. " * 300,
        metadata={"source_file": "sample.pdf", "chunk_type": "pdf"},
    )

    chunks = service.split_documents([source_doc])

    assert len(chunks) > 1
    assert all(chunk.metadata["source_file"] == "sample.pdf" for chunk in chunks)


def test_vector_store_service_builds_and_loads_collection(monkeypatch):
    """A collection should be persisted and loaded from a single FAISS folder."""

    class FakeEmbeddings:
        def __init__(self):
            self.embeddings_model = object()

        def embed_documents(self, texts):
            return [[float(index + 1), float(index + 2)] for index, _ in enumerate(texts)]

    captured = {}

    class DummyVectorStore:
        def __init__(self):
            self.index = type("Idx", (), {"ntotal": 2})()

        def save_local(self, path):
            output_dir = Path(path)
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "index.faiss").write_text("faiss", encoding="utf-8")
            (output_dir / "index.pkl").write_text("meta", encoding="utf-8")

    def fake_from_embeddings(text_embeddings, embedding, metadatas):
        captured["text_embeddings"] = text_embeddings
        captured["metadatas"] = metadatas
        return DummyVectorStore()

    def fake_load_local(path, embedding_model, allow_dangerous_deserialization=True):
        return {"path": path, "embedding_model": embedding_model}

    monkeypatch.setattr("app.services.vector_store_service.FAISS.from_embeddings", fake_from_embeddings)
    monkeypatch.setattr("app.services.vector_store_service.FAISS.load_local", fake_load_local)

    root_path = Path("tests/.tmp/vector_store_case")
    shutil.rmtree(root_path, ignore_errors=True)

    service = VectorStoreService(embedding_service=FakeEmbeddings(), root_path=str(root_path))
    chunks = [
        Document(page_content="uno", metadata={"source_file": "a.pdf"}),
        Document(page_content="dos", metadata={"source_file": "b.csv"}),
    ]

    try:
        built = service.build("demo", chunks)
        loaded = service.load("demo")
    finally:
        shutil.rmtree(root_path, ignore_errors=True)

    assert built.index.ntotal == 2
    assert len(captured["text_embeddings"]) == 2
    assert Path(loaded["path"]).name == "demo"


def test_pandas_service_loads_csv_and_xlsx_sheets(monkeypatch):
    """Tabular files should be loaded into cache keyed by dataset_id."""
    root_path = Path("tests/.tmp/pandas_case")
    metadata_root = root_path / "metadata"
    shutil.rmtree(root_path, ignore_errors=True)
    collection_dir = root_path / "demo"
    collection_dir.mkdir(parents=True, exist_ok=True)
    (collection_dir / "ventas.csv").write_text("dummy", encoding="utf-8")
    (collection_dir / "reporte.xlsx").write_text("dummy", encoding="utf-8")

    monkeypatch.setattr(
        "app.services.pandas_service.DOCS_ROOT",
        root_path,
    )
    monkeypatch.setattr(
        "app.services.semantic_catalog_service.DOCS_ROOT",
        root_path,
    )
    monkeypatch.setattr(
        "app.services.semantic_catalog_service.METADATA_ROOT",
        metadata_root,
    )
    monkeypatch.setattr(
        "app.services.pandas_service.pd.read_csv",
        lambda path: pd.DataFrame({"ventas": [10, 20]}),
    )
    monkeypatch.setattr(
        "app.services.pandas_service.pd.read_excel",
        lambda path, sheet_name=None: {
            "Enero": pd.DataFrame({"mes": ["enero"], "valor": [100]}),
            "Febrero": pd.DataFrame({"mes": ["febrero"], "valor": [120]}),
        },
    )
    monkeypatch.setattr(
        "app.services.semantic_catalog_service.pd.read_csv",
        lambda path: pd.DataFrame({"ventas": [10, 20]}),
    )
    monkeypatch.setattr(
        "app.services.semantic_catalog_service.pd.read_excel",
        lambda path, sheet_name=None: {
            "Enero": pd.DataFrame({"mes": ["enero"], "valor": [100]}),
            "Febrero": pd.DataFrame({"mes": ["febrero"], "valor": [120]}),
        },
    )

    catalog_service = SemanticCatalogService(collection_name="demo")
    catalog_service.rebuild_from_files([collection_dir / "ventas.csv", collection_dir / "reporte.xlsx"])

    service = PandasService(collection_name="demo")
    service.invalidate_collection("demo")
    dataframes = service.get_dataframes("demo")

    shutil.rmtree(root_path, ignore_errors=True)

    assert "demo__ventas" in dataframes
    assert "demo__reporte__enero" in dataframes
    assert "demo__reporte__febrero" in dataframes


def test_semantic_catalog_migrates_metricas_column_and_generates_documents():
    """Metric definitions stored in a 'metricas' column should move into the dictionary."""
    root_path = Path("tests/.tmp/semantic_catalog_case")
    shutil.rmtree(root_path, ignore_errors=True)
    collection_dir = root_path / "demo"
    collection_dir.mkdir(parents=True, exist_ok=True)
    csv_path = collection_dir / "ventas.csv"
    csv_path.write_text("dummy", encoding="utf-8")

    service = SemanticCatalogService(
        collection_name="demo",
        docs_root=root_path,
        metadata_root=root_path / "metadata",
    )

    original_read_csv = pd.read_csv
    pd.read_csv = lambda path: pd.DataFrame(
        {
            "ciudad": ["Bogota"],
            "ventas": [100],
            "metricas": [
                '[{"metric_id":"ventas_totales","aggregation":"sum","source_column":"ventas","aliases":["total ventas"]}]'
            ],
        }
    )

    try:
        catalog = service.rebuild_from_files([csv_path])
        documents = service.build_documents_for_asset(csv_path)
    finally:
        pd.read_csv = original_read_csv
        shutil.rmtree(root_path, ignore_errors=True)

    payload = catalog["demo__ventas"]
    metric_ids = [metric["metric_id"] for metric in payload["dictionary"]["metrics"]]

    assert "ventas_totales" in metric_ids
    assert documents
    assert documents[0].metadata["chunk_type"] == "dataset_dictionary"
    assert "Los calculos numericos se resuelven en pandas" in documents[0].page_content


def test_semantic_catalog_keeps_metric_column_when_values_are_business_labels():
    """A METRIC column with plain business labels should remain in the runtime dataframe."""
    dataframe = pd.DataFrame(
        {
            "COUNTRY": ["UY"],
            "METRIC": ["Gross Profit UE"],
            "L0W_VALUE": [0.290181],
        }
    )

    cleaned, migrated_metrics = SemanticCatalogService.extract_metric_definitions(dataframe)
    normalized = SemanticCatalogService.normalize_runtime_dataframe(dataframe)

    assert migrated_metrics == []
    assert list(cleaned.columns) == ["COUNTRY", "METRIC", "L0W_VALUE"]
    assert list(normalized.columns) == ["COUNTRY", "METRIC", "L0W_VALUE"]


def test_dictionary_mapping_service_parses_sheet_and_matches_columns():
    """Dictionary sheets should produce matched columns and metrics per dataset."""
    root_path = Path("tests/.tmp/dictionary_mapping_case")
    shutil.rmtree(root_path, ignore_errors=True)
    workbook_path = root_path / "archivo.xlsx"
    root_path.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(workbook_path) as writer:
        pd.DataFrame(
            {
                "Column": ["CITY", "SALES", "DATE"],
                "Type": ["string", "float", "datetime"],
                "Description": ["Ciudad", "Valor monetario", "Fecha"],
                "Examples": ["Bogota", "100", "2026-01-01"],
                "METRIC": ["", "Gross Profit UE", ""],
            }
        ).to_excel(writer, sheet_name="Diccionario", index=False)
        pd.DataFrame({"city": ["Bogota"], "sales": [100], "extra_field": ["x"]}).to_excel(
            writer,
            sheet_name="Datos",
            index=False,
        )

    service = DictionaryMappingService(collection_name="demo")
    try:
        inspection = service.inspect_dictionary_sheet(workbook_path, "Diccionario")
        results = service.generate_metadata_for_datasets(
            file_path=workbook_path,
            dictionary_sheet="Diccionario",
            datasets=[{"dataset_id": "demo__archivo__datos", "sheet_name": "Datos"}],
        )
    finally:
        shutil.rmtree(root_path, ignore_errors=True)

    assert inspection["suggested_structure"]["column_field"] == "Column"
    assert results[0]["matched_columns"] == ["city", "sales"]
    assert "DATE" in results[0]["unmatched_columns"]
    assert results[0]["metrics_detected"] == ["gross_profit_ue"]
    assert any("extra_field" in warning for warning in results[0]["warnings"])


def test_dictionary_mapping_service_keeps_metric_row_and_value_rows():
    """Dictionary rows like METRIC and L8W_VALUE should remain visible and mappable."""
    root_path = Path("tests/.tmp/dictionary_mapping_metric_row_case")
    shutil.rmtree(root_path, ignore_errors=True)
    workbook_path = root_path / "metric_catalog.xlsx"
    root_path.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(workbook_path) as writer:
        pd.DataFrame(
            {
                "Column": ["COUNTRY", "METRIC", "L8W_VALUE", "L7W_VALUE"],
                "Type": ["string", "string", "float", "float"],
                "Examples": [
                    "UY, PE, MX, BR",
                    "Gross Profit UE, % Order Loss",
                    "0.614042, 0.343601",
                    "0.108043, -0.230287",
                ],
                "Description": [
                    "Two-letter country code",
                    "Metric being measured",
                    "Metric value of 8 weeks ago",
                    "Metric value of 7 weeks ago",
                ],
            }
        ).to_excel(writer, sheet_name="Diccionario", index=False)
        pd.DataFrame(
            {
                "country": ["UY"],
                "metric": ["Gross Profit UE"],
                "l8w_value": [0.614042],
                "l7w_value": [0.108043],
            }
        ).to_excel(writer, sheet_name="Datos", index=False)

    service = DictionaryMappingService(collection_name="demo")
    try:
        inspection = service.inspect_dictionary_sheet(workbook_path, "Diccionario")
        results = service.generate_metadata_for_datasets(
            file_path=workbook_path,
            dictionary_sheet="Diccionario",
            datasets=[{"dataset_id": "demo__metric_catalog__datos", "sheet_name": "Datos"}],
        )
    finally:
        shutil.rmtree(root_path, ignore_errors=True)

    assert inspection["total_rows"] == 4
    assert len(inspection["preview"]) == 4
    assert inspection["preview"][1]["column_name"] == "METRIC"
    assert results[0]["matched_columns"] == ["country", "metric", "l8w_value", "l7w_value"]
    assert results[0]["metrics_detected"] == ["gross_profit_ue", "order_loss"]
    assert any("catalogo de metricas" in warning.lower() for warning in results[0]["warnings"])


def test_dictionary_mapping_service_matches_lnw_variants_by_base_prefix():
    """Columns like L8W_VALUE should map to L8W_ROLL or L8W using the shared L#W stem."""
    root_path = Path("tests/.tmp/dictionary_mapping_lnw_case")
    shutil.rmtree(root_path, ignore_errors=True)
    workbook_path = root_path / "lnw_mapping.xlsx"
    root_path.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(workbook_path) as writer:
        pd.DataFrame(
            {
                "Column": ["COUNTRY", "L8W_VALUE", "L7W_VALUE", "L0W_VALUE"],
                "Type": ["string", "float", "float", "float"],
                "Description": [
                    "Country code",
                    "Metric value of 8 weeks ago",
                    "Metric value of 7 weeks ago",
                    "Metric value of the most recent week",
                ],
                "Examples": ["UY", "0.61", "0.10", "0.29"],
            }
        ).to_excel(writer, sheet_name="Diccionario", index=False)
        pd.DataFrame(
            {
                "country": ["UY"],
                "l8w_roll": [0.614042],
                "l7w": [0.108043],
                "l0w_roll": [0.290181],
            }
        ).to_excel(writer, sheet_name="Datos", index=False)

    service = DictionaryMappingService(collection_name="demo")
    try:
        results = service.generate_metadata_for_datasets(
            file_path=workbook_path,
            dictionary_sheet="Diccionario",
            datasets=[{"dataset_id": "demo__lnw_mapping__datos", "sheet_name": "Datos"}],
        )
    finally:
        shutil.rmtree(root_path, ignore_errors=True)

    mapped_columns = [column["column_id"] for column in results[0]["dictionary"]["columns"]]

    assert mapped_columns == ["country", "l8w_roll", "l7w", "l0w_roll"]
    assert results[0]["unmatched_columns"] == []
    assert any("L8W_VALUE" in warning and "L8W" in warning for warning in results[0]["warnings"])


def test_pandas_service_executes_deterministic_business_queries(monkeypatch):
    """The analytics engine should answer ranking, aggregation, trend, comparison and multi-metric queries without code generation."""
    root_path = Path("tests/.tmp/deterministic_analytics_case")
    docs_root = root_path / "docs"
    metadata_root = root_path / "metadata"
    shutil.rmtree(root_path, ignore_errors=True)
    collection_dir = docs_root / "demo"
    collection_dir.mkdir(parents=True, exist_ok=True)
    csv_path = collection_dir / "summary.csv"

    dataframe = pd.DataFrame(
        [
            {
                "COUNTRY": "MX",
                "CITY": "Mexico City",
                "ZONE": "Centro",
                "ZONE_TYPE": "Wealthy",
                "METRIC": "Lead Penetration",
                "L8W_VALUE": 0.40,
                "L7W_VALUE": 0.45,
                "L6W_VALUE": 0.50,
                "L5W_VALUE": 0.55,
                "L4W_VALUE": 0.60,
                "L3W_VALUE": 0.65,
                "L2W_VALUE": 0.70,
                "L1W_VALUE": 0.75,
                "L0W_VALUE": 0.78,
            },
            {
                "COUNTRY": "MX",
                "CITY": "Guadalajara",
                "ZONE": "Norte",
                "ZONE_TYPE": "Non Wealthy",
                "METRIC": "Lead Penetration",
                "L8W_VALUE": 0.20,
                "L7W_VALUE": 0.25,
                "L6W_VALUE": 0.30,
                "L5W_VALUE": 0.32,
                "L4W_VALUE": 0.34,
                "L3W_VALUE": 0.36,
                "L2W_VALUE": 0.40,
                "L1W_VALUE": 0.42,
                "L0W_VALUE": 0.45,
            },
            {
                "COUNTRY": "CO",
                "CITY": "Bogotá",
                "ZONE": "Chapinero",
                "ZONE_TYPE": "Wealthy",
                "METRIC": "Lead Penetration",
                "L8W_VALUE": 0.45,
                "L7W_VALUE": 0.50,
                "L6W_VALUE": 0.52,
                "L5W_VALUE": 0.56,
                "L4W_VALUE": 0.60,
                "L3W_VALUE": 0.64,
                "L2W_VALUE": 0.66,
                "L1W_VALUE": 0.68,
                "L0W_VALUE": 0.70,
            },
            {
                "COUNTRY": "CO",
                "CITY": "Bogotá",
                "ZONE": "Kennedy",
                "ZONE_TYPE": "Non Wealthy",
                "METRIC": "Lead Penetration",
                "L8W_VALUE": 0.18,
                "L7W_VALUE": 0.20,
                "L6W_VALUE": 0.22,
                "L5W_VALUE": 0.24,
                "L4W_VALUE": 0.27,
                "L3W_VALUE": 0.30,
                "L2W_VALUE": 0.32,
                "L1W_VALUE": 0.33,
                "L0W_VALUE": 0.35,
            },
            {
                "COUNTRY": "MX",
                "CITY": "Mexico City",
                "ZONE": "Centro",
                "ZONE_TYPE": "Wealthy",
                "METRIC": "Perfect Order",
                "L8W_VALUE": 0.90,
                "L7W_VALUE": 0.88,
                "L6W_VALUE": 0.85,
                "L5W_VALUE": 0.82,
                "L4W_VALUE": 0.80,
                "L3W_VALUE": 0.78,
                "L2W_VALUE": 0.75,
                "L1W_VALUE": 0.72,
                "L0W_VALUE": 0.70,
            },
            {
                "COUNTRY": "MX",
                "CITY": "Guadalajara",
                "ZONE": "Norte",
                "ZONE_TYPE": "Non Wealthy",
                "METRIC": "Perfect Order",
                "L8W_VALUE": 0.70,
                "L7W_VALUE": 0.73,
                "L6W_VALUE": 0.75,
                "L5W_VALUE": 0.77,
                "L4W_VALUE": 0.79,
                "L3W_VALUE": 0.81,
                "L2W_VALUE": 0.83,
                "L1W_VALUE": 0.84,
                "L0W_VALUE": 0.85,
            },
            {
                "COUNTRY": "CO",
                "CITY": "Bogotá",
                "ZONE": "Chapinero",
                "ZONE_TYPE": "Wealthy",
                "METRIC": "Perfect Order",
                "L8W_VALUE": 0.88,
                "L7W_VALUE": 0.86,
                "L6W_VALUE": 0.84,
                "L5W_VALUE": 0.82,
                "L4W_VALUE": 0.80,
                "L3W_VALUE": 0.79,
                "L2W_VALUE": 0.78,
                "L1W_VALUE": 0.77,
                "L0W_VALUE": 0.76,
            },
            {
                "COUNTRY": "CO",
                "CITY": "Bogotá",
                "ZONE": "Kennedy",
                "ZONE_TYPE": "Non Wealthy",
                "METRIC": "Perfect Order",
                "L8W_VALUE": 0.60,
                "L7W_VALUE": 0.61,
                "L6W_VALUE": 0.62,
                "L5W_VALUE": 0.63,
                "L4W_VALUE": 0.64,
                "L3W_VALUE": 0.64,
                "L2W_VALUE": 0.65,
                "L1W_VALUE": 0.65,
                "L0W_VALUE": 0.65,
            },
            {
                "COUNTRY": "CO",
                "CITY": "Bogotá",
                "ZONE": "Chapinero",
                "ZONE_TYPE": "Wealthy",
                "METRIC": "Orders",
                "L8W_VALUE": 100,
                "L7W_VALUE": 110,
                "L6W_VALUE": 120,
                "L5W_VALUE": 130,
                "L4W_VALUE": 140,
                "L3W_VALUE": 150,
                "L2W_VALUE": 160,
                "L1W_VALUE": 170,
                "L0W_VALUE": 180,
            },
            {
                "COUNTRY": "CO",
                "CITY": "Bogotá",
                "ZONE": "Kennedy",
                "ZONE_TYPE": "Non Wealthy",
                "METRIC": "Orders",
                "L8W_VALUE": 80,
                "L7W_VALUE": 85,
                "L6W_VALUE": 90,
                "L5W_VALUE": 95,
                "L4W_VALUE": 100,
                "L3W_VALUE": 105,
                "L2W_VALUE": 110,
                "L1W_VALUE": 115,
                "L0W_VALUE": 120,
            },
        ]
    )
    dataframe.to_csv(csv_path, index=False)

    monkeypatch.setattr("app.services.pandas_service.DOCS_ROOT", docs_root)
    monkeypatch.setattr("app.services.semantic_catalog_service.DOCS_ROOT", docs_root)
    monkeypatch.setattr("app.services.semantic_catalog_service.METADATA_ROOT", metadata_root)

    catalog_service = SemanticCatalogService(collection_name="demo", docs_root=docs_root, metadata_root=metadata_root)
    dictionary_override = {
        "columns": [
            {"column_id": "COUNTRY", "data_type": "string", "role": "dimension", "description": "Country code", "aliases": ["country", "pais"]},
            {"column_id": "CITY", "data_type": "string", "role": "dimension", "description": "City name", "aliases": ["city", "ciudad"]},
            {"column_id": "ZONE", "data_type": "string", "role": "dimension", "description": "Operational zone", "aliases": ["zone", "zona"]},
            {"column_id": "ZONE_TYPE", "data_type": "string", "role": "dimension", "description": "Zone segment", "aliases": ["zone type", "segmento"]},
            {"column_id": "METRIC", "data_type": "string", "role": "dimension", "description": "Business metric", "aliases": ["metric", "metrica"]},
            {"column_id": "L8W_VALUE", "data_type": "float", "role": "measure", "description": "Value 8 weeks ago", "aliases": ["L8W"]},
            {"column_id": "L7W_VALUE", "data_type": "float", "role": "measure", "description": "Value 7 weeks ago", "aliases": ["L7W"]},
            {"column_id": "L6W_VALUE", "data_type": "float", "role": "measure", "description": "Value 6 weeks ago", "aliases": ["L6W"]},
            {"column_id": "L5W_VALUE", "data_type": "float", "role": "measure", "description": "Value 5 weeks ago", "aliases": ["L5W"]},
            {"column_id": "L4W_VALUE", "data_type": "float", "role": "measure", "description": "Value 4 weeks ago", "aliases": ["L4W"]},
            {"column_id": "L3W_VALUE", "data_type": "float", "role": "measure", "description": "Value 3 weeks ago", "aliases": ["L3W"]},
            {"column_id": "L2W_VALUE", "data_type": "float", "role": "measure", "description": "Value 2 weeks ago", "aliases": ["L2W"]},
            {"column_id": "L1W_VALUE", "data_type": "float", "role": "measure", "description": "Value 1 week ago", "aliases": ["L1W"]},
            {"column_id": "L0W_VALUE", "data_type": "float", "role": "measure", "description": "Current week value", "aliases": ["L0W"]},
        ],
        "metrics": [],
    }
    payload = catalog_service.create_dataset_payload(
        file_path=csv_path,
        dataframe=dataframe,
        dictionary_override=dictionary_override,
    )
    catalog_service.save_dataset_payload(payload)

    service = PandasService(collection_name="demo")
    service.invalidate_collection("demo")

    ranking = service.run_query("Top 5 zonas por Lead Penetration en L1W")
    natural_ranking = service.run_query("Cuales son las 5 zonas con mayor % Lead Penetration esta semana?")
    average = service.run_query("Promedio de Lead Penetration por país")
    trend = service.run_query("Tendencia de Orders en Bogotá últimas 8 semanas")
    multi_metric = service.run_query("Zonas con alto Lead Penetration pero bajo Perfect Order")
    comparison = service.run_query("Compara Perfect Order entre Wealthy y Non Wealthy en México")

    shutil.rmtree(root_path, ignore_errors=True)

    assert ranking["dataset_ids"] == ["demo__summary"]
    assert ranking["used_metrics"] == ["Lead Penetration"]
    assert "Centro" in ranking["result_preview"]
    assert "0.75" in ranking["result_preview"]

    assert natural_ranking["used_metrics"] == ["Lead Penetration"]
    assert "Centro" in natural_ranking["result_preview"]
    assert "Chapinero" in natural_ranking["result_preview"]

    assert average["used_columns"] == ["METRIC", "VALUE", "COUNTRY"]
    assert "MX" in average["result_preview"]
    assert "CO" in average["result_preview"]

    assert trend["used_metrics"] == ["Orders"]
    assert "WEEK" in trend["result_preview"]
    assert "L8W" in trend["result_preview"]
    assert "L0W" in trend["result_preview"]

    assert "Centro" in multi_metric["result_preview"]
    assert "Lead Penetration" in multi_metric["answer"]
    assert "Perfect Order" in multi_metric["answer"]

    assert comparison["used_metrics"] == ["Perfect Order"]
    assert "Wealthy" in comparison["result_preview"]
    assert "Non Wealthy" in comparison["result_preview"]


def test_pandas_service_normalizes_week_columns_without_breaking_categorical_fillna():
    """Wide-to-long normalization should keep WEEK categorical without failing on missing text fields."""
    service = PandasService(collection_name="demo")
    dataframe = pd.DataFrame(
        {
            "COUNTRY": ["CO", None],
            "CITY": ["Bogota", "Medellin"],
            "METRIC": ["Orders", "Orders"],
            "L1W_VALUE": [170, 120],
            "L0W_VALUE": [180, 130],
        }
    )

    normalized = service._normalize_for_analytics(dataframe, dictionary={})

    assert len(normalized) == 4
    assert str(normalized["WEEK"].dtype) == "category"
    assert list(normalized["WEEK"].cat.categories) == ["L1W", "L0W"]
    assert normalized.loc[normalized["CITY"] == "Medellin", "COUNTRY"].iloc[0] == ""


def test_data_loader_service_and_pandas_service_support_rappi_workbook_queries(monkeypatch):
    """The notebook workbook should load into a canonical analytical engine with deterministic operations."""
    root_path = Path("tests/.tmp/rappi_workbook_case")
    docs_root = root_path / "docs"
    metadata_root = root_path / "metadata"
    collection_dir = docs_root / "operaciones_rappi"
    shutil.rmtree(root_path, ignore_errors=True)
    collection_dir.mkdir(parents=True, exist_ok=True)
    workbook_path = collection_dir / "rappi_ops.xlsx"

    metrics_df = pd.DataFrame(
        [
            {
                "COUNTRY": "CO",
                "CITY": "Bogota",
                "ZONE": "Chapinero",
                "ZONE_TYPE": "Wealthy",
                "ZONE_PRIORITIZATION": "Prioritized",
                "METRIC": "Lead Penetration",
                "L2W_ROLL": 0.58,
                "L1W_ROLL": 0.63,
                "L0W_ROLL": 0.71,
            },
            {
                "COUNTRY": "CO",
                "CITY": "Bogota",
                "ZONE": "Kennedy",
                "ZONE_TYPE": "Non Wealthy",
                "ZONE_PRIORITIZATION": "High Priority",
                "METRIC": "Lead Penetration",
                "L2W_ROLL": 0.28,
                "L1W_ROLL": 0.34,
                "L0W_ROLL": 0.31,
            },
            {
                "COUNTRY": "MX",
                "CITY": "Mexico City",
                "ZONE": "Polanco",
                "ZONE_TYPE": "Wealthy",
                "ZONE_PRIORITIZATION": "Prioritized",
                "METRIC": "Lead Penetration",
                "L2W_ROLL": 0.62,
                "L1W_ROLL": 0.67,
                "L0W_ROLL": 0.74,
            },
            {
                "COUNTRY": "MX",
                "CITY": "Guadalajara",
                "ZONE": "Oblatos",
                "ZONE_TYPE": "Non Wealthy",
                "ZONE_PRIORITIZATION": "Not Prioritized",
                "METRIC": "Lead Penetration",
                "L2W_ROLL": 0.26,
                "L1W_ROLL": 0.29,
                "L0W_ROLL": 0.33,
            },
            {
                "COUNTRY": "CO",
                "CITY": "Bogota",
                "ZONE": "Chapinero",
                "ZONE_TYPE": "Wealthy",
                "ZONE_PRIORITIZATION": "Prioritized",
                "METRIC": "Perfect Order",
                "L2W_ROLL": 0.88,
                "L1W_ROLL": 0.84,
                "L0W_ROLL": 0.79,
            },
            {
                "COUNTRY": "CO",
                "CITY": "Bogota",
                "ZONE": "Kennedy",
                "ZONE_TYPE": "Non Wealthy",
                "ZONE_PRIORITIZATION": "High Priority",
                "METRIC": "Perfect Order",
                "L2W_ROLL": 0.73,
                "L1W_ROLL": 0.72,
                "L0W_ROLL": 0.57,
            },
            {
                "COUNTRY": "MX",
                "CITY": "Mexico City",
                "ZONE": "Polanco",
                "ZONE_TYPE": "Wealthy",
                "ZONE_PRIORITIZATION": "Prioritized",
                "METRIC": "Perfect Order",
                "L2W_ROLL": 0.91,
                "L1W_ROLL": 0.87,
                "L0W_ROLL": 0.83,
            },
            {
                "COUNTRY": "MX",
                "CITY": "Guadalajara",
                "ZONE": "Oblatos",
                "ZONE_TYPE": "Non Wealthy",
                "ZONE_PRIORITIZATION": "Not Prioritized",
                "METRIC": "Perfect Order",
                "L2W_ROLL": 0.69,
                "L1W_ROLL": 0.67,
                "L0W_ROLL": 0.61,
            },
        ]
    )
    orders_df = pd.DataFrame(
        [
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Chapinero", "METRIC": "Orders", "L2W": 150, "L1W": 165, "L0W": 180},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Kennedy", "METRIC": "Orders", "L2W": 110, "L1W": 118, "L0W": 121},
            {"COUNTRY": "MX", "CITY": "Mexico City", "ZONE": "Polanco", "METRIC": "Orders", "L2W": 190, "L1W": 200, "L0W": 214},
            {"COUNTRY": "MX", "CITY": "Guadalajara", "ZONE": "Oblatos", "METRIC": "Orders", "L2W": 90, "L1W": 95, "L0W": 101},
        ]
    )
    summary_df = pd.DataFrame(
        {
            "Column": [
                "COUNTRY",
                "CITY",
                "ZONE",
                "ZONE_TYPE",
                "ZONE_PRIORITIZATION",
                "METRIC",
                "L2W_VALUE",
                "L1W_VALUE",
                "L0W_VALUE",
            ],
            "Type": ["string", "string", "string", "string", "string", "string", "float", "float", "float"],
            "Examples": [
                "CO, MX",
                "Bogota, Mexico City",
                "Chapinero, Polanco",
                "Wealthy, Non Wealthy",
                "Prioritized, High Priority",
                "Lead Penetration, Perfect Order",
                "0.58, 0.28",
                "0.63, 0.34",
                "0.71, 0.31",
            ],
            "Description (inferred)": [
                "Country code",
                "City name",
                "Operational zone",
                "Zone segment",
                "Zone prioritization label",
                "Metric being measured on this row",
                "Metric value 2 weeks ago",
                "Metric value 1 week ago",
                "Metric value of the most recent week",
            ],
        }
    )

    with pd.ExcelWriter(workbook_path) as writer:
        metrics_df.to_excel(writer, sheet_name="RAW_INPUT_METRICS", index=False)
        orders_df.to_excel(writer, sheet_name="RAW_ORDERS", index=False)
        summary_df.to_excel(writer, sheet_name="RAW_SUMMARY", index=False)

    monkeypatch.setattr("app.services.pandas_service.DOCS_ROOT", docs_root)
    monkeypatch.setattr("app.services.data_loader_service.DOCS_ROOT", docs_root)
    monkeypatch.setattr("app.services.data_loader_service.METADATA_ROOT", metadata_root)

    loader = DataLoaderService(collection_name="operaciones_rappi")
    context = loader.load_collection_context()
    assert context is not None

    merged_df = context["analytics_context"]["merged_dataframe"]
    assert set(["WEEK", "WEEK_INDEX", "VALUE", "ORDER_VALUE"]).issubset(merged_df.columns)
    assert "Orders" in set(merged_df["METRIC"])
    assert list(merged_df["WEEK"].cat.categories) == ["L2W", "L1W", "L0W"]

    service = PandasService(collection_name="operaciones_rappi")
    service.invalidate_collection("operaciones_rappi")

    ranking = service.run_query("Top 5 zonas por Lead Penetration")
    comparison = service.run_query("Compara Lead Penetration entre Wealthy y Non Wealthy")
    trend = service.run_query("Tendencia de Orders en Chapinero")
    anomalies = service.run_query("Detecta anomalías")
    correlations = service.run_query("Correlaciones entre métricas")

    shutil.rmtree(root_path, ignore_errors=True)

    assert ranking["used_metrics"] == ["Lead Penetration"]
    assert "Polanco" in ranking["result_preview"]
    assert "Chapinero" in ranking["result_preview"]

    assert "Wealthy" in comparison["result_preview"]
    assert "Non Wealthy" in comparison["result_preview"]

    assert trend["used_metrics"] == ["Orders"]
    assert "L2W" in trend["result_preview"]
    assert "L0W" in trend["result_preview"]

    assert "CHANGE_RATIO" in anomalies["result_preview"]
    assert "Kennedy" in anomalies["result_preview"]

    assert "Lead Penetration" in correlations["result_preview"]
    assert "Perfect Order" in correlations["result_preview"]


def test_classify_question_distinguishes_semantic_lookup_from_analytics(monkeypatch):
    """Definition-like metric questions should not be routed to pandas execution."""
    monkeypatch.setattr(
        PandasService,
        "get_semantic_terms",
        lambda self, collection_name=None: {
            "metric_terms": {"perfect orders", "lead penetration"},
            "column_terms": {"zone"},
        },
    )

    service = PandasService(collection_name="demo")

    assert service.classify_question("Háblame sobre la métrica Perfect Orders") == "semantic_lookup"
    assert service.classify_question("Qué es Lead Penetration") == "semantic_lookup"
    assert service.classify_question("Top 5 zonas por Lead Penetration") == "pandas"
    assert service.classify_question("Cuales son las 5 zonas con mayor Lead Penetration esta semana") == "pandas"
    assert service.classify_question("Qué contiene el archivo") == "rag"


def test_insights_service_generates_anomaly_trend_and_correlation_insights():
    """The minimal insight engine should emit ranked deterministic insights from the execution scope."""
    dataframe = pd.DataFrame(
        [
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Chapinero", "METRIC": "Orders", "WEEK": "L2W", "WEEK_INDEX": 2, "VALUE": 140.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Chapinero", "METRIC": "Orders", "WEEK": "L1W", "WEEK_INDEX": 1, "VALUE": 100.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Chapinero", "METRIC": "Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 60.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Kennedy", "METRIC": "Orders", "WEEK": "L2W", "WEEK_INDEX": 2, "VALUE": 180.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Kennedy", "METRIC": "Orders", "WEEK": "L1W", "WEEK_INDEX": 1, "VALUE": 130.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Kennedy", "METRIC": "Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 80.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Polanco", "METRIC": "Orders", "WEEK": "L2W", "WEEK_INDEX": 2, "VALUE": 220.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Polanco", "METRIC": "Orders", "WEEK": "L1W", "WEEK_INDEX": 1, "VALUE": 170.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Polanco", "METRIC": "Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 120.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Chapinero", "METRIC": "Perfect Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 30.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Kennedy", "METRIC": "Perfect Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 40.0},
            {"COUNTRY": "CO", "CITY": "Bogota", "ZONE": "Polanco", "METRIC": "Perfect Orders", "WEEK": "L0W", "WEEK_INDEX": 0, "VALUE": 60.0},
        ]
    )

    resolved_query = ResolvedSemanticQuery(
        dataset_ids=["demo__analytics"],
        metric_column="METRIC",
        value_column="VALUE",
        week_column="WEEK",
        resolved_metrics=[ResolvedMetric(requested_term="Orders", resolved_value="Orders")],
        resolved_filters=[],
        resolved_time_weeks=[],
    )

    insights = InsightsService().generate_insights(
        dataframe=dataframe,
        resolved_query=resolved_query,
        analytics_service=AnalyticsService(),
    )

    categories = [insight.category for insight in insights]
    assert set(categories) == {"anomaly", "trend", "correlation"}

    anomaly = next(insight for insight in insights if insight.category == "anomaly")
    trend = next(insight for insight in insights if insight.category == "trend")
    correlation = next(insight for insight in insights if insight.category == "correlation")

    assert anomaly.severity == "high"
    assert anomaly.evidence["change_pct"] < 0
    assert trend.evidence["direction"] == "deterioro"
    assert abs(correlation.evidence["correlation"]) >= 0.5
