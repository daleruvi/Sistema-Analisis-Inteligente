"""Executive report endpoint backed by deterministic insights."""

from typing import Any

from fastapi import APIRouter, HTTPException

from app.models.report import ExecutiveReportRequest, ExecutiveReportResponse
from app.services.pandas_service import PandasService
from app.services.report_service import ReportService

router = APIRouter(prefix="/api/v1/reports", tags=["Reports"])


@router.post("/executive", response_model=ExecutiveReportResponse)
async def generate_executive_report(payload: ExecutiveReportRequest) -> dict[str, Any]:
    collection = (payload.collection or "").strip()
    if not collection:
        raise HTTPException(status_code=400, detail="La coleccion es requerida y no puede estar vacia")

    pandas_service = PandasService(collection_name=collection)
    try:
        execution_df = pandas_service.get_execution_dataframe()
        dataset_metadata = pandas_service.get_dataset_metadata()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"No se pudo cargar la coleccion para reporte: {exc}") from exc

    if execution_df.empty:
        raise HTTPException(status_code=404, detail="No hay datos tabulares disponibles para generar el reporte.")

    insights = pandas_service.insights_service.generate_collection_insights(
        dataframe=execution_df,
        analytics_service=pandas_service.analytics_service,
    )
    report_service = ReportService()
    report = report_service.generate_executive_report(
        insights=insights,
        context={
            "collection": collection,
            "dataset_ids": list(dataset_metadata.keys()),
            "row_count": int(len(execution_df)),
            "metric_count": int(execution_df["METRIC"].nunique()) if "METRIC" in execution_df.columns else 0,
        },
    )
    markdown = report_service.render_markdown(report)

    return {
        "collection": collection,
        "report": report.model_dump(),
        "markdown": markdown,
    }
