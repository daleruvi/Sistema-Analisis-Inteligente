# Frontend

## Para que sirve el frontend?

Esta interfaz es la forma principal en que los usuarios interactuan con el sistema.
Les permite subir archivos, preparar colecciones, hacer preguntas y revisar respuestas en un flujo simple.

## Que puede hacer el usuario aqui?

- Subir documentos de apoyo
- Subir archivos CSV o Excel
- Confirmar datasets antes del analisis
- Hacer preguntas de negocio en lenguaje natural
- Ver respuestas, fuentes e insights generados

## Flujo de uso

1. Crear o elegir una coleccion
2. Subir documentos y datasets
3. Confirmar los datos a analizar
4. Hacer preguntas en el chat
5. Revisar insights y resumenes ejecutivos

## Pantallas principales

- Flujo de carga para documentos y datos tabulares
- Chat para preguntas en lenguaje natural
- Notificaciones para el estado del procesamiento
- Vista de resumen para reportes ejecutivos

## Ejecutar el frontend

```bash
npm install
npm run dev
```

URL del frontend:

- `http://localhost:3000`

## Conexion con el backend

Por defecto el frontend llama al backend en:

- `http://127.0.0.1:8000`

Puedes cambiarlo con:

- `VITE_BACKEND_URL`

Cuando se ejecuta con Docker Compose, el frontend usa el mismo origen y redirige las solicitudes de API a traves de Nginx.
