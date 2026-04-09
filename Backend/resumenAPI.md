# API Hybrid MVP

## 1. Health

`GET /api/v1/health`

Respuesta:

```json
{
  "status": "healthy",
  "success": true,
  "timestamp": "2026-04-08T10:00:00",
  "service": "API"
}
```

## 2. Upload

`POST /api/v1/documents/load-from-url`

Request `multipart/form-data`:

- `collection_name`: texto
- `files`: uno o más archivos (`pdf`, `png`, `jpg`, `jpeg`, `csv`, `xlsx`)

Comportamiento:

- PDF, imagen, CSV y XLSX entran al pipeline RAG
- CSV y XLSX también se cargan al cache de pandas por colección

Respuesta:

```json
{
  "success": true,
  "message": "Documentos cargados e indexados correctamente",
  "collection_name": "demo_collection",
  "files_indexed": [
    {
      "filename": "sample.pdf",
      "file_type": "pdf",
      "chunks_created": 3
    }
  ],
  "files_rejected": [],
  "total_chunks": 3,
  "total_embeddings": 3,
  "vector_store_path": "faiss_index/demo_collection"
}
```

## 3. Ask

`POST /api/v1/ask`

Request:

```json
{
  "question": "Cual es el promedio de ventas?",
  "collection": "demo_collection"
}
```

Respuesta RAG:

```json
{
  "question": "Resume el documento",
  "final_query": "Resume el documento",
  "source": "rag",
  "answer": "Respuesta generada",
  "collection": "demo_collection",
  "files_consulted": ["sample.pdf"],
  "context_docs": [
    {
      "file_name": "sample.pdf",
      "page_number": 1,
      "chunk_type": "pdf",
      "priority": "high",
      "snippet": "Primeros 200 caracteres",
      "content": "Contenido del chunk"
    }
  ],
  "data_used": null,
  "response_time_sec": 0.42
}
```

Respuesta pandas:

```json
{
  "question": "Cual es el promedio de ventas?",
  "final_query": "Cual es el promedio de ventas?",
  "source": "pandas",
  "answer": "Resultado analitico usando ventas.csv:\npromedio\n125.0",
  "collection": "demo_collection",
  "files_consulted": [],
  "context_docs": [],
  "data_used": ["ventas.csv"],
  "response_time_sec": 0.18
}
```
