"""Document parsing service for the simplified MVP RAG backend."""

import base64
import mimetypes
import os
from pathlib import Path
from typing import List, Optional, Tuple

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langsmith import traceable
from pypdf import PdfReader

from app.services.semantic_catalog_service import SemanticCatalogService

ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "csv", "xlsx", "md"}
IMAGE_EXTENSIONS = {"png", "jpg", "jpeg"}

IMAGE_PROMPT = (
    "Describe con precision el contenido visible de la imagen. "
    "Incluye texto, tablas, etiquetas y valores visibles sin inventar informacion."
)


class DocumentParserService:
    """Parse supported file types into LangChain documents."""

    def __init__(
        self,
        vision_model_name: str = "gemini-2.5-flash",
        collection_name: Optional[str] = None,
    ) -> None:
        self.vision_model_name = vision_model_name
        self.collection_name = (collection_name or "").strip() or None
        self._vision_model = None

    def _get_vision_model(self):
        """Instantiate the multimodal model only when an image needs it."""
        if self._vision_model is not None:
            return self._vision_model

        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            return None

        try:
            self._vision_model = ChatGoogleGenerativeAI(
                model=self.vision_model_name,
                temperature=0.0,
                max_output_tokens=1024,
                api_key=api_key,
            )
        except Exception:
            self._vision_model = None

        return self._vision_model

    @traceable(name="parse_documents")
    def parse_files(self, file_paths: List[Path]) -> Tuple[List[Document], List[str]]:
        """Parse a list of paths and collect recoverable parsing errors."""
        documents: List[Document] = []
        errors: List[str] = []

        for file_path in file_paths:
            try:
                documents.extend(self.parse_file(file_path))
            except Exception as exc:
                errors.append(f"{file_path.name}: {exc}")

        return documents, errors

    def parse_file(self, file_path: Path) -> List[Document]:
        """Dispatch parsing based on the file extension."""
        extension = file_path.suffix.lower().lstrip(".")
        if extension == "pdf":
            return self._parse_pdf(file_path)
        if extension in IMAGE_EXTENSIONS:
            return [self._parse_image(file_path)]
        if extension == "csv":
            return self._parse_csv(file_path)
        if extension == "xlsx":
            return self._parse_xlsx(file_path)
        if extension == "md":
            return [self._parse_markdown(file_path)]
        raise ValueError(f"Tipo de archivo no soportado: {extension}")

    def _base_metadata(self, file_path: Path, chunk_type: str) -> dict:
        return {
            "source_file": file_path.name,
            "source_path": str(file_path),
            "chunk_type": chunk_type,
        }

    def _parse_pdf(self, file_path: Path) -> List[Document]:
        reader = PdfReader(str(file_path))
        documents: List[Document] = []

        for page_number, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if not text:
                continue

            metadata = self._base_metadata(file_path, "pdf")
            metadata["page_number"] = page_number
            documents.append(Document(page_content=text, metadata=metadata))

        return documents

    def _parse_image(self, file_path: Path) -> Document:
        mime_type = mimetypes.guess_type(file_path.name)[0] or "image/jpeg"
        encoded_image = base64.b64encode(file_path.read_bytes()).decode("utf-8")
        message = HumanMessage(
            content=[
                {"type": "text", "text": IMAGE_PROMPT},
                {"type": "image_url", "image_url": f"data:{mime_type};base64,{encoded_image}"},
            ]
        )

        description = ""
        model = self._get_vision_model()
        if model is not None:
            try:
                response = model.invoke([message])
                description = (getattr(response, "content", None) or "").strip()
            except Exception:
                description = ""

        if not description:
            description = "Imagen sin descripcion disponible."

        return Document(page_content=description, metadata=self._base_metadata(file_path, "image"))

    def _parse_markdown(self, file_path: Path) -> Document:
        content = file_path.read_text(encoding="utf-8").strip()
        if not content:
            raise ValueError("Markdown sin contenido util")
        return Document(page_content=content, metadata=self._base_metadata(file_path, "markdown"))

    def _parse_csv(self, file_path: Path) -> List[Document]:
        return self._parse_tabular_semantics(file_path)

    def _parse_xlsx(self, file_path: Path) -> List[Document]:
        return self._parse_tabular_semantics(file_path)

    def _parse_tabular_semantics(self, file_path: Path) -> List[Document]:
        if not self.collection_name:
            return []

        catalog_service = SemanticCatalogService(collection_name=self.collection_name)
        return catalog_service.build_documents_for_asset(file_path)
