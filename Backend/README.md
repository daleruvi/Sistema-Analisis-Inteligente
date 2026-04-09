# Backend RAG + Analytics

## Que hace el backend?

El backend recibe archivos, prepara colecciones, enruta las preguntas del usuario y devuelve respuestas.
Soporta dos modos de respuesta:

- RAG para contexto documental y explicaciones semanticas
- pandas para analisis de negocio deterministico

## Flujo principal

1. Subir documentos o datasets
2. Construir metadata de la coleccion y contexto semantico
3. Enrutar cada pregunta a RAG o pandas
4. Devolver respuesta, fuentes e insights

## Responsabilidades principales

- Exponer la API usada por el frontend
- Inspeccionar archivos CSV/XLSX y confirmar datasets
- Construir contexto semantico con FAISS
- Ejecutar consultas de negocio con pandas
- Generar insights y reportes ejecutivos

## Como funciona el enrutamiento

- Si el usuario pregunta por metricas, rankings, tendencias, comparaciones o anomalías, la solicitud va por la ruta pandas
- Si el usuario pregunta por definiciones, explicaciones o contexto basado en documentos, la solicitud va por la ruta RAG

Esto mantiene las respuestas analiticas deterministicas y evita usar el LLM para calculos de negocio.

## Servicios principales

- `routers/`: API endpoints
- `services/pandas_service.py`: structured analytics execution
- `services/generation_service.py`: answer generation for RAG
- `services/vector_store_service.py`: FAISS index management
- `services/report_service.py`: executive summaries
- `services/insights_service.py`: trends, anomalies, and correlations

## Ejecutar el backend

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
set GOOGLE_API_KEY=your_key
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

URL del backend:

- `http://localhost:8000`

## Endpoints principales

- `POST /api/v1/documents/load-from-url`
- `POST /api/v1/upload`
- `POST /api/v1/select-datasets`
- `POST /api/v1/select-dictionary`
- `POST /api/v1/generate-metadata`
- `POST /api/v1/datasets/metadata`
- `POST /api/v1/datasets/confirm`
- `POST /api/v1/ask`
- `POST /api/v1/reports/executive`
- `GET /api/v1/health`
