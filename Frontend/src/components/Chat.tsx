import React, { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import "highlight.js/styles/github.css";

import {
  APP_CONFIG,
  createAskRequest,
  getAskUrl,
  getExecutiveReportUrl,
  getFullTitle,
} from "../config/appConfig";
import { SUGGESTED_QUESTIONS } from "../config/suggestedQuestions";
import { useChatHistory, type ChatMessage } from "../hooks/useChatHistory";
import type { ActiveCollection, AskResponse, ExecutiveReportResponse, Insight } from "../types/rag";

type ChatProps = {
  activeCollection: ActiveCollection | null;
  onForgetCollection?: () => void;
};

export default function Chat({ activeCollection, onForgetCollection }: ChatProps) {
  const { messages, addMessage, clearHistory } = useChatHistory({
    role: "bot",
    text: APP_CONFIG.INITIAL_BOT_MESSAGE,
  });

  const [msg, setMsg] = useState("");
  const [loading, setLoading] = useState(false);
  const [reportLoading, setReportLoading] = useState(false);
  const [lastReport, setLastReport] = useState<ExecutiveReportResponse | null>(null);
  const messagesRef = useRef<HTMLDivElement>(null);
  const conversationIdRef = useRef<string>(createConversationId());

  const hasDocuments = Boolean(activeCollection?.last_context_upload?.files_indexed.length);
  const hasDataTables = Boolean(activeCollection?.last_dataset_confirm?.datasets_confirmed.length);

  const suggestedQuestions = useMemo(() => {
    if (!activeCollection || (!hasDocuments && !hasDataTables)) {
      return [];
    }

    return SUGGESTED_QUESTIONS;
  }, [activeCollection, hasDocuments, hasDataTables]);

  useEffect(() => {
    messagesRef.current?.scrollTo({ top: messagesRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, loading]);

  useEffect(() => {
    setLastReport(null);
    conversationIdRef.current = createConversationId();
  }, [activeCollection]);

  function handleClearConversation() {
    clearHistory();
    setLastReport(null);
    conversationIdRef.current = createConversationId();
  }

  async function submitQuestion(rawQuestion: string) {
    const question = rawQuestion.trim();
    if (!question) {
      return;
    }

    if (!activeCollection) {
      addMessage({
        role: "bot",
        text: "Antes de preguntar, ve a la pestana **Documentos** y sube tus archivos.",
      });
      return;
    }

    addMessage({ role: "user", text: question });
    setMsg("");
    setLoading(true);

    try {
      const response = await fetch(getAskUrl(), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify(
          createAskRequest(question, activeCollection.collection_name, conversationIdRef.current),
        ),
      });

      if (!response.ok) {
        const status = response.status;
        const errorText = await response.text();
        try {
          const payload = JSON.parse(errorText) as { detail?: string };
          const detail = payload.detail || errorText;
          if (status === 404 && detail.toLowerCase().includes("coleccion")) {
            onForgetCollection?.();
          }
          throw new Error(detail);
        } catch {
          if (status === 404 && errorText.toLowerCase().includes("coleccion")) {
            onForgetCollection?.();
          }
          throw new Error(errorText);
        }
      }

      const data = (await response.json()) as AskResponse;
      addMessage({ role: "bot", text: data.answer || "(Sin respuesta)" });
    } catch (error) {
      const rawMessage = error instanceof Error ? error.message : String(error);
      const message =
        rawMessage.includes("Failed to fetch") ||
        rawMessage.includes("ERR_CONNECTION_REFUSED") ||
        rawMessage.includes("ERR_NETWORK")
          ? "No pudimos conectarnos en este momento. Revisa que la aplicacion este encendida y vuelve a intentarlo."
          : rawMessage;

      addMessage({ role: "bot", text: message });
    } finally {
      setLoading(false);
    }
  }

  async function onSend(event: React.FormEvent) {
    event.preventDefault();
    await submitQuestion(msg);
  }

  async function handleSuggestedQuestionClick(question: string) {
    setMsg(question);
    await submitQuestion(question);
  }

  async function onGenerateReport() {
    if (!activeCollection) {
      return;
    }

    setReportLoading(true);
    try {
      const response = await fetch(getExecutiveReportUrl(), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({ collection: activeCollection.collection_name }),
      });

      if (!response.ok) {
        const errorText = await response.text();
        throw new Error(errorText || "No pudimos crear el resumen.");
      }

      const data = (await response.json()) as ExecutiveReportResponse;
      setLastReport(data);
      addMessage({
        role: "bot",
        text: `Ya esta listo tu **resumen ejecutivo** para **${data.collection}**.\n\n${data.markdown}`,
      });
    } catch (error) {
      const rawMessage = error instanceof Error ? error.message : String(error);
      addMessage({
        role: "bot",
        text: rawMessage || "No pudimos crear el resumen.",
      });
    } finally {
      setReportLoading(false);
    }
  }

  return (
    <div className="pb-6 pt-6 lg:pt-6">
      <div className="mb-6 text-center">
        <h1 className="mb-2 text-2xl font-bold text-primary-500 md:text-3xl lg:text-3xl">
          {getFullTitle()}
        </h1>
        <p className="text-base md:text-lg" style={{ color: "var(--text-secondary)" }}>
          {APP_CONFIG.DESCRIPTION}
        </p>
      </div>

      <div className="container mx-auto flex justify-center px-4">
        <div className="w-full max-w-6xl overflow-hidden rounded-xl border border-gray-200 bg-white shadow-lg">
          <div className="space-y-4 border-b border-gray-200 bg-white p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-gray-800">Haz preguntas sobre tus datos</h2>
              <div className="flex items-center gap-2">
                {activeCollection && (
                  <button
                    onClick={onForgetCollection}
                    className="rounded-lg px-2 py-1 text-xs text-gray-600 transition-colors duration-200 hover:bg-amber-50 hover:text-amber-700"
                    title="Cambiar archivos"
                  >
                    Cambiar archivos
                  </button>
                )}
                <button
                  onClick={handleClearConversation}
                  className="rounded-lg px-2 py-1 text-xs text-gray-600 transition-colors duration-200 hover:bg-red-50 hover:text-red-600"
                  title="Empezar una nueva conversacion"
                >
                  Nueva conversacion
                </button>
              </div>
            </div>

            {activeCollection ? (
              <div className="space-y-4 rounded-lg border bg-gray-50 p-4 text-sm text-gray-700">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-gray-900">
                    Analisis actual: {activeCollection.collection_name}
                  </span>
                  {hasDocuments && (
                    <span className="rounded-full bg-primary-100 px-2 py-1 text-xs font-medium text-primary-700">
                      {activeCollection.last_context_upload?.files_indexed.length} documentos listos
                    </span>
                  )}
                  {hasDataTables && (
                    <span className="rounded-full bg-emerald-100 px-2 py-1 text-xs font-medium text-emerald-700">
                      {activeCollection.last_dataset_confirm?.datasets_confirmed.length} tablas listas
                    </span>
                  )}
                </div>

                {activeCollection.last_context_upload && (
                  <div>
                    <strong className="mb-2 block text-gray-900">Documentos disponibles</strong>
                    <div className="flex flex-wrap gap-2">
                      {activeCollection.last_context_upload.files_indexed.map((file) => (
                        <span
                          key={`${file.filename}-${file.file_type}`}
                          className="rounded-full border bg-white px-2 py-1 text-xs text-gray-700"
                        >
                          {file.filename} - {file.file_type}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {activeCollection.last_dataset_confirm && (
                  <div>
                    <strong className="mb-2 block text-gray-900">Tablas disponibles</strong>
                    <div className="flex flex-wrap gap-2">
                      {activeCollection.last_dataset_confirm.datasets_confirmed.map((datasetId) => (
                        <span
                          key={datasetId}
                          className="rounded-full border bg-white px-2 py-1 text-xs text-gray-700"
                        >
                          {datasetId}
                        </span>
                      ))}
                    </div>
                    <p className="mt-2 text-xs text-gray-500">
                      {activeCollection.last_dataset_confirm.total_semantic_docs} elementos listos para responder preguntas
                    </p>
                  </div>
                )}

                {suggestedQuestions.length > 0 && (
                  <div>
                    <strong className="mb-2 block text-gray-900">Prueba con estas preguntas</strong>
                    <div className="flex flex-wrap gap-2">
                      {suggestedQuestions.map(({ category, question }) => (
                        <button
                          key={question}
                          type="button"
                          onClick={() => void handleSuggestedQuestionClick(question)}
                          disabled={loading}
                          className="inline-flex items-center gap-2 rounded-full border bg-white px-3 py-1.5 text-xs text-gray-700 hover:border-primary-300 hover:text-primary-700 disabled:cursor-not-allowed disabled:opacity-60"
                        >
                          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                            {category}
                          </span>
                          <span>{question}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {hasDataTables && (
                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      onClick={onGenerateReport}
                      disabled={reportLoading}
                      className="rounded-lg bg-primary-500 px-3 py-2 text-xs font-semibold text-white hover:bg-primary-600 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {reportLoading ? "Creando resumen..." : "Crear resumen ejecutivo"}
                    </button>
                    <span className="text-xs text-gray-500">
                      Recibe un resumen corto con los puntos mas importantes.
                    </span>
                  </div>
                )}
              </div>
            ) : (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
                Todavia no has subido archivos. Ve a la pestana <strong>Documentos</strong> para empezar.
              </div>
            )}
          </div>

          <div ref={messagesRef} className="h-[400px] space-y-3 overflow-y-auto bg-gray-50 p-4">
            {messages.map((message, index) => (
              <MessageBubble key={index} role={message.role} text={message.text} />
            ))}
            {loading && <MessageBubble role="bot" text="Estoy revisando tu pregunta..." />}
          </div>

          <form onSubmit={onSend} className="border-t border-gray-200 bg-white p-4">
            <div className="flex gap-3">
              <input
                value={msg}
                onChange={(event) => setMsg(event.target.value)}
                placeholder={APP_CONFIG.INPUT_PLACEHOLDER}
                autoComplete="off"
                className="flex-1 rounded-lg border border-gray-300 px-3 py-2 text-base focus:border-transparent focus:outline-none focus:ring-2 focus:ring-primary-500"
                style={{
                  backgroundColor: "var(--bg-card)",
                  color: "var(--text-primary)",
                }}
              />
              <button
                type="submit"
                disabled={loading || !msg.trim() || !activeCollection}
                className="rounded-lg bg-primary-500 px-6 py-2 text-base font-semibold text-white transition-all duration-300 hover:bg-primary-600 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {loading ? "Enviando..." : "Preguntar"}
              </button>
            </div>
          </form>

          {lastReport && (
            <div className="border-t border-gray-200 bg-white p-4">
              <div className="space-y-4 rounded-lg border bg-gray-50 p-4 text-sm text-gray-700">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-semibold text-gray-900">Resumen ejecutivo</h3>
                  <span className="rounded-full bg-emerald-100 px-2 py-1 text-xs font-medium text-emerald-700">
                    {lastReport.collection}
                  </span>
                </div>

                {lastReport.report.summary.length > 0 && (
                  <div>
                    <strong className="mb-2 block text-gray-900">Resumen</strong>
                    <ul className="list-disc space-y-1 pl-5">
                      {lastReport.report.summary.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {Object.entries(lastReport.report.insights_by_category).length > 0 && (
                  <div>
                    <strong className="mb-2 block text-gray-900">Hallazgos por tema</strong>
                    <div className="space-y-3">
                      {Object.entries(lastReport.report.insights_by_category).map(([category, insights]) => (
                        <div key={category}>
                          <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-500">
                            {category}
                          </p>
                          <div className="space-y-2">
                            {insights.map((insight, index) => (
                              <InsightCard
                                key={`${category}-${insight.title}-${index}`}
                                insight={insight}
                              />
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {lastReport.report.recommendations.length > 0 && (
                  <div>
                    <strong className="mb-2 block text-gray-900">Recomendaciones</strong>
                    <ul className="list-disc space-y-1 pl-5">
                      {lastReport.report.recommendations.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}

              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function createConversationId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `conv-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function InsightCard({ insight }: { insight: Insight }) {
  return (
    <div className="space-y-2 rounded border bg-white p-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-gray-900">{insight.title}</span>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] uppercase tracking-wide text-slate-700">
          {insight.category}
        </span>
        <span
          className={`rounded-full px-2 py-0.5 text-[11px] uppercase tracking-wide ${
            insight.severity === "high"
              ? "bg-red-100 text-red-700"
              : insight.severity === "medium"
                ? "bg-amber-100 text-amber-700"
                : "bg-emerald-100 text-emerald-700"
          }`}
        >
          {formatSeverityLabel(insight.severity)}
        </span>
      </div>
      <p>{insight.description}</p>
      <p>
        <strong>Que hacer:</strong> {insight.recommendation}
      </p>
    </div>
  );
}

function formatSeverityLabel(value: string): string {
  if (value === "high") return "alta";
  if (value === "medium") return "media";
  if (value === "low") return "baja";
  return value;
}

function MessageBubble({ role, text }: { role: ChatMessage["role"]; text: string }) {
  const isUser = role === "user";
  return (
    <div className={`flex gap-2 ${isUser ? "justify-end" : "justify-start"}`}>
      {!isUser && (
        <div className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full bg-primary-500 text-xs font-semibold text-white">
          IA
        </div>
      )}

      <div
        className={`max-w-md rounded-lg px-3 py-2 lg:max-w-xl ${
          isUser ? "bg-primary-500 text-white" : "border border-gray-200 bg-white text-gray-800"
        }`}
      >
        {isUser ? (
          <span className="text-sm">{text}</span>
        ) : (
          <div className="prose prose-sm max-w-none">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              rehypePlugins={[rehypeHighlight]}
              components={{
                a: (props) => (
                  <a
                    {...props}
                    target="_blank"
                    rel="noreferrer"
                    className="text-primary-600 hover:text-primary-700"
                  />
                ),
                p: (props) => <p {...props} className="mb-2 last:mb-0" />,
                ul: (props) => <ul {...props} className="mb-2 last:mb-0 pl-4" />,
                ol: (props) => <ol {...props} className="mb-2 last:mb-0 pl-4" />,
                li: (props) => <li {...props} className="mb-1" />,
                strong: (props) => <strong {...props} className="font-semibold" />,
                em: (props) => <em {...props} className="italic" />,
                code: (props) => {
                  const { className, children, ...rest } = props;
                  const isInline = !className;
                  return isInline ? (
                    <code
                      {...rest}
                      className="rounded bg-gray-100 px-1 py-0.5 font-mono text-xs text-gray-800"
                    >
                      {children}
                    </code>
                  ) : (
                    <code {...rest} className={className}>
                      {children}
                    </code>
                  );
                },
              }}
            >
              {text}
            </ReactMarkdown>
          </div>
        )}
      </div>

      {isUser && (
        <div className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full bg-gray-300 text-xs font-semibold text-gray-600">
          TU
        </div>
      )}
    </div>
  );
}
