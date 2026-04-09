export interface IndexedFile {
  filename: string;
  file_type: string;
  chunks_created: number;
}

export interface RejectedFile {
  filename: string;
  reason: string;
}

export interface LoadDocumentsResponse {
  success: boolean;
  message: string;
  collection_name: string;
  files_indexed: IndexedFile[];
  files_rejected: RejectedFile[];
  total_chunks: number;
  total_embeddings: number;
  vector_store_path: string;
  parsing_errors?: string[] | null;
}

export interface ProposedDataset {
  dataset_id: string;
  sheet_name?: string | null;
  columns_detected: string[];
  metric_column_detected: boolean;
}

export interface AvailableSheet {
  sheet_name: string;
  rows: number;
  columns: string[];
  metric_column_detected: boolean;
  sheet_role: "dataset_candidate" | "dictionary_candidate" | string;
}

export interface UploadDiscoveryResponse {
  file_id: string;
  collection_name: string;
  file_name: string;
  file_type: "csv" | "xlsx" | string;
  status: string;
  available_sheets: AvailableSheet[];
  proposed_datasets: ProposedDataset[];
}

export interface SelectDatasetsResponse {
  file_id: string;
  status: string;
  datasets: ProposedDataset[];
}

export interface DictionaryColumn {
  column_id: string;
  data_type: string;
  role: string;
  description: string;
  aliases: string[];
  examples?: string[];
}

export interface DictionaryMetric {
  metric_id: string;
  label: string;
  description: string;
  aggregation: string;
  source_column: string;
  output_type: string;
  format: string;
  aliases: string[];
}

export interface DatasetDictionary {
  dictionary_id: string;
  dataset_id: string;
  columns: DictionaryColumn[];
  metrics: DictionaryMetric[];
}

export interface DatasetMetadataResponse {
  file_id: string;
  dataset_id: string;
  status: string;
  dictionary: DatasetDictionary;
  warnings: string[];
}

export interface SelectDictionaryResponse {
  file_id: string;
  status: string;
  dictionary_sheet: string;
  total_rows: number;
  preview: Array<{
    column_name?: string;
    type?: string;
    description?: string;
    examples?: string;
    metric?: string;
  }>;
  columns_detected: string[];
  suggested_structure: Record<string, string>;
}

export interface DatasetMappingResult {
  dataset_id: string;
  matched_columns: string[];
  unmatched_columns: string[];
  metrics_detected: string[];
  warnings: string[];
  dictionary: DatasetDictionary;
}

export interface GenerateMetadataResponse {
  file_id: string;
  dictionary_sheet: string;
  status: string;
  datasets: DatasetMappingResult[];
}

export interface ConfirmDatasetsResponse {
  success: boolean;
  collection_name: string;
  datasets_confirmed: string[];
  metadata_saved: string[];
  files_indexed: string[];
  total_semantic_docs: number;
  total_embeddings: number;
}

export interface AskContextDoc {
  file_name?: string | null;
  page_number?: number | null;
  chunk_type?: string | null;
  dataset_id?: string | null;
  dictionary_id?: string | null;
  asset_id?: string | null;
  priority?: string | null;
  snippet?: string | null;
  content?: string | null;
}

export interface Insight {
  category: "anomaly" | "trend" | "correlation" | string;
  title: string;
  description: string;
  evidence: Record<string, unknown>;
  severity: "high" | "medium" | "low" | string;
  recommendation: string;
}

export interface AskResponse {
  question: string;
  final_query: string;
  source: "rag" | "pandas";
  answer: string;
  collection: string;
  dataset_ids: string[];
  used_columns: string[];
  used_metrics: string[];
  files_consulted: string[];
  context_docs: AskContextDoc[];
  insights: Insight[];
  data_used?: string[] | null;
  response_time_sec: number;
}

export interface ExecutiveReport {
  summary: string[];
  insights_by_category: Record<string, Insight[]>;
  recommendations: string[];
  metadata: Record<string, unknown>;
}

export interface ExecutiveReportResponse {
  collection: string;
  report: ExecutiveReport;
  markdown: string;
}

export interface ActiveCollection {
  collection_name: string;
  last_context_upload?: LoadDocumentsResponse | null;
  last_dataset_confirm?: ConfirmDatasetsResponse | null;
}
