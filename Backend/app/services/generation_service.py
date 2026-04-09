"""Generation service for the simplified MVP RAG pipeline."""

import os
import re
from typing import Any, Dict, List

from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from langsmith import traceable


class GenerationService:
    """Generate the final answer from retrieved chunks."""

    def __init__(
        self,
        model: str = "gemini-2.5-flash",
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.prompt = ChatPromptTemplate.from_template(
            (
                "Responde en espanol usando solo el contexto recuperado.\n"
                "Si el contexto no alcanza, dilo explicitamente.\n\n"
                "Pregunta: {question}\n\n"
                "Contexto:\n{context}\n\n"
                "Respuesta:"
            )
        )
        self._llm = None

    def _get_llm(self):
        """Instantiate Gemini lazily so local tests can use fallback mode."""
        if self._llm is not None:
            return self._llm

        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            return None

        try:
            self._llm = ChatGoogleGenerativeAI(
                model=self.model,
                temperature=self.temperature,
                max_output_tokens=self.max_tokens,
                api_key=api_key,
            )
        except Exception:
            self._llm = None

        return self._llm

    @staticmethod
    def _fallback_answer(context_list: List[str]) -> str:
        """Return a deterministic answer when the LLM is unavailable."""
        if not context_list:
            return "No tengo informacion suficiente en la base de conocimiento para responder."

        text = " ".join(item.strip() for item in context_list if item and item.strip())
        if not text:
            return "No tengo informacion suficiente en la base de conocimiento para responder."

        sentences = re.split(r"(?<=[.!?])\s+", text)
        return " ".join(sentence for sentence in sentences[:2] if sentence).strip() or text[:300]

    @traceable(name="generate_analytic_answer")
    def generate_analytic_response(
        self,
        question: str,
        analytic_answer: str,
        retrieved_docs: List[Document],
    ) -> Dict[str, Any]:
        """Blend a pandas result with semantic context when it is useful."""
        context_list = [doc.page_content for doc in retrieved_docs or []]
        sources = [(doc.metadata or {}).get("source_file", "unknown") for doc in retrieved_docs or []]
        context_text = "\n\n".join(context_list)

        if not context_text.strip():
            return {"answer": analytic_answer, "sources": [], "context": []}

        answer = ""
        llm = self._get_llm()
        if llm is not None:
            prompt = ChatPromptTemplate.from_template(
                (
                    "Responde en espanol combinando el resultado analitico con el contexto semantico.\n"
                    "No cambies los valores numericos del resultado analitico.\n"
                    "Usa el contexto solo para explicar metricas, columnas o significado de negocio cuando aporte valor.\n"
                    "Si el contexto no agrega nada, devuelve el resultado analitico de forma clara.\n\n"
                    "Pregunta: {question}\n\n"
                    "Resultado analitico:\n{analytic_answer}\n\n"
                    "Contexto semantico:\n{context}\n\n"
                    "Respuesta final:"
                )
            )
            try:
                chain = prompt | llm
                response = chain.invoke(
                    {
                        "question": question,
                        "analytic_answer": analytic_answer,
                        "context": context_text,
                    }
                )
                answer = (getattr(response, "content", None) or str(response) or "").strip()
            except Exception:
                answer = ""

        if not answer:
            semantic_summary = self._fallback_answer(context_list)
            answer = f"{analytic_answer}\n\nContexto semantico relevante:\n{semantic_summary}"

        return {"answer": answer, "sources": sources, "context": context_list}

    @traceable(name="generate_answer")
    def generate_response(self, question: str, retrieved_docs: List[Document]) -> Dict[str, Any]:
        """Generate the final answer and return minimal tracing metadata."""
        context_list = [doc.page_content for doc in retrieved_docs or []]
        sources = [(doc.metadata or {}).get("source_file", "unknown") for doc in retrieved_docs or []]
        context_text = "\n\n".join(context_list)

        answer = ""
        llm = self._get_llm()
        if context_text.strip() and llm is not None:
            try:
                chain = self.prompt | llm
                response = chain.invoke({"question": question, "context": context_text})
                answer = (getattr(response, "content", None) or str(response) or "").strip()
            except Exception:
                answer = ""

        if not answer:
            answer = self._fallback_answer(context_list)

        return {"answer": answer, "sources": sources, "context": context_list}
