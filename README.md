# Sistema de Analisis Inteligente para Operaciones Rappi

## Que es esto?

Este proyecto ayuda a equipos de operaciones a explorar datos de negocio con lenguaje natural.
Combina contexto documental, busqueda semantica y analitica deterministica para que los usuarios puedan subir archivos, hacer preguntas y obtener respuestas claras rapidamente.

## Que puede hacer?

- Hacer preguntas en lenguaje natural
- Analizar datasets en CSV y Excel
- Generar insights y resumenes ejecutivos
- Combinar contexto RAG con analitica estructurada

## Como funciona

`User -> Parser -> Planner -> Pandas -> Response + Insights`

Las preguntas que requieren calculos de negocio pasan por la ruta analitica.
Las preguntas que requieren definiciones o contexto documental pasan por la ruta RAG.

## Tech Stack

- React + Vite
- FastAPI
- pandas
- FAISS
- Gemini + LangChain

## Ejecutar el proyecto

### Opcion 1: Docker

```bash
docker compose up --build
```

Agrega `GOOGLE_API_KEY` en un archivo local `.env` antes de iniciar.

### Opcion 2: Local

Backend:

```bash
cd Backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
set GOOGLE_API_KEY=your_key
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Frontend:

```bash
cd Frontend
npm install
npm run dev
```

El frontend corre en `http://localhost:3000`
El backend corre en `http://localhost:8000`

## Preguntas de ejemplo

- `Top zonas por Lead Penetration`
- `Tendencia de Orders en Chapinero`
- `Compara Perfect Orders entre zonas Wealthy y Non Wealthy`
- `Que zonas tienen alto Lead Penetration pero bajo Perfect Orders?`
- `Genera un resumen ejecutivo de la coleccion activa`
