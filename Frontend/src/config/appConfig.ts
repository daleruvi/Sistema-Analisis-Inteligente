const DEFAULT_BACKEND_URL = "http://127.0.0.1:8000";

const normalizeBaseUrl = (value?: string): string => {
  if (typeof value === "undefined") {
    return DEFAULT_BACKEND_URL;
  }

  const normalized = value.trim();
  if (!normalized || normalized === "/") {
    return "";
  }

  return normalized.replace(/\/+$/, "");
};

const BACKEND_URL = normalizeBaseUrl(import.meta.env.VITE_BACKEND_URL);

export const APP_CONFIG = {
  PROJECT_NAME: "Analista de Operaciones con IA",
  GROUP_NUMBER: null as string | null,
  STUDENT_NAMES: null as string | null,
  DESCRIPTION:
    "Sube tus archivos, deja que la app los entienda y luego haz preguntas en lenguaje simple para comparar resultados, ver cambios y encontrar oportunidades.",
  INITIAL_BOT_MESSAGE:
    "Hola. Estoy aqui para ayudarte a entender tus datos.\n\nPrimero ve a la pestana **Documentos** y sube tus archivos. Cuando esten listos, podras hacer preguntas como:\n\n- Que zonas van mejor esta semana?\n- Donde esta bajando el desempeno?\n- Que pais tiene mejor resultado promedio?",
  INPUT_PLACEHOLDER: "Ej: Que zonas tienen mejor desempeno esta semana?",
  BACKEND_URL,
  ASK_ENDPOINT: "/api/v1/ask",
  EXECUTIVE_REPORT_ENDPOINT: "/api/v1/reports/executive",
  CONTEXT_UPLOAD_ENDPOINT: "/api/v1/documents/load-from-url",
  DATA_UPLOAD_ENDPOINT: "/api/v1/upload",
  SELECT_DATASETS_ENDPOINT: "/api/v1/select-datasets",
  SELECT_DICTIONARY_ENDPOINT: "/api/v1/select-dictionary",
  GENERATE_METADATA_ENDPOINT: "/api/v1/generate-metadata",
  DATASET_METADATA_ENDPOINT: "/api/v1/datasets/metadata",
  CONFIRM_DATASETS_ENDPOINT: "/api/v1/datasets/confirm",
};

export const getFullTitle = (): string => {
  let title = APP_CONFIG.PROJECT_NAME;

  if (APP_CONFIG.GROUP_NUMBER) {
    title += ` - ${APP_CONFIG.GROUP_NUMBER}`;
  }

  if (APP_CONFIG.STUDENT_NAMES) {
    title += ` - ${APP_CONFIG.STUDENT_NAMES}`;
  }

  return title;
};

const buildApiUrl = (path: string): string => `${APP_CONFIG.BACKEND_URL}${path}`;

export const getAskUrl = (): string => buildApiUrl(APP_CONFIG.ASK_ENDPOINT);
export const getExecutiveReportUrl = (): string =>
  buildApiUrl(APP_CONFIG.EXECUTIVE_REPORT_ENDPOINT);

export const getContextUploadUrl = (): string =>
  buildApiUrl(APP_CONFIG.CONTEXT_UPLOAD_ENDPOINT);

export const getDataUploadUrl = (): string =>
  buildApiUrl(APP_CONFIG.DATA_UPLOAD_ENDPOINT);

export const getSelectDatasetsUrl = (): string =>
  buildApiUrl(APP_CONFIG.SELECT_DATASETS_ENDPOINT);

export const getSelectDictionaryUrl = (): string =>
  buildApiUrl(APP_CONFIG.SELECT_DICTIONARY_ENDPOINT);

export const getGenerateMetadataUrl = (): string =>
  buildApiUrl(APP_CONFIG.GENERATE_METADATA_ENDPOINT);

export const getDatasetMetadataUrl = (): string =>
  buildApiUrl(APP_CONFIG.DATASET_METADATA_ENDPOINT);

export const getConfirmDatasetsUrl = (): string =>
  buildApiUrl(APP_CONFIG.CONFIRM_DATASETS_ENDPOINT);

export const createAskRequest = (question: string, collection: string, conversationId?: string) => ({
  question,
  collection,
  conversation_id: conversationId ?? null,
});
