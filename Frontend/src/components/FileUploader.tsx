import { useEffect, useMemo, useRef, useState } from "react";

import {
  getConfirmDatasetsUrl,
  getContextUploadUrl,
  getDataUploadUrl,
  getDatasetMetadataUrl,
  getGenerateMetadataUrl,
  getSelectDatasetsUrl,
  getSelectDictionaryUrl,
} from "../config/appConfig";
import { useNotifications } from "../contexts/NotificationContext";
import type {
  ActiveCollection,
  ConfirmDatasetsResponse,
  DatasetMappingResult,
  DatasetMetadataResponse,
  GenerateMetadataResponse,
  LoadDocumentsResponse,
  ProposedDataset,
  SelectDatasetsResponse,
  SelectDictionaryResponse,
  UploadDiscoveryResponse,
} from "../types/rag";

export type DatasetUploaderProps = {
  activeCollection?: ActiveCollection | null;
  onCollectionLoaded?: (collection: ActiveCollection) => void;
};

const COLLECTION_PATTERN = /^[a-zA-Z0-9_-]+$/;

function mergeActiveCollection(
  current: ActiveCollection | null,
  collectionName: string,
  patch: Partial<ActiveCollection>,
): ActiveCollection {
  const base =
    current && current.collection_name === collectionName
      ? current
      : { collection_name: collectionName, last_context_upload: null, last_dataset_confirm: null };

  return {
    collection_name: collectionName,
    last_context_upload: base.last_context_upload ?? null,
    last_dataset_confirm: base.last_dataset_confirm ?? null,
    ...patch,
  };
}

function buildMetadataTemplate(dataset: ProposedDataset): string {
  const columnLines = dataset.columns_detected.map((column) => `${column}: explica que significa ${column}`);
  if (dataset.metric_column_detected && dataset.columns_detected.length > 0) {
    columnLines.push(`indicador ${dataset.columns_detected[0]}_total = total de ${dataset.columns_detected[0]}`);
  }
  return columnLines.join(", ");
}

function buildMetadataDraftFromGenerated(result: DatasetMappingResult): string {
  const columnLines = result.dictionary.columns.map(
    (column) => `${column.column_id}: ${column.description || `explica que significa ${column.column_id}`}`,
  );
  const metricLines = result.dictionary.metrics.map(
    (metric) => `indicador ${metric.metric_id} = ${metric.aggregation} de ${metric.source_column}`,
  );
  return [...columnLines, ...metricLines].join(", ");
}

function buildMetadataDraftFromSavedDictionary(dictionary: DatasetMetadataResponse["dictionary"]): string {
  const columnLines = dictionary.columns.map(
    (column) => `${column.column_id}: ${column.description || `explica que significa ${column.column_id}`}`,
  );
  const metricLines = dictionary.metrics.map(
    (metric) => `indicador ${metric.metric_id} = ${metric.aggregation} de ${metric.source_column}`,
  );
  return [...columnLines, ...metricLines].join(", ");
}

function getErrorMessage(rawMessage: string): string {
  if (
    rawMessage.includes("Failed to fetch") ||
    rawMessage.includes("ERR_CONNECTION_REFUSED") ||
    rawMessage.includes("ERR_NETWORK")
  ) {
    return "No pudimos conectarnos en este momento. Revisa que la aplicacion este encendida y vuelve a intentarlo.";
  }
  return rawMessage;
}

async function parseJsonResponse<T>(response: Response): Promise<T> {
  const contentType = response.headers.get("content-type")?.toLowerCase() ?? "";

  if (!contentType.includes("application/json")) {
    const body = (await response.text()).trim();
    if (response.status === 413) {
      throw new Error(
        "El archivo es demasiado grande para el servidor del frontend. Sube un archivo mas pequeno o aumenta el limite de carga del proxy.",
      );
    }
    if (body.startsWith("<")) {
      throw new Error(
        "La aplicacion recibio una pagina HTML en vez de una respuesta de la API. Revisa que el backend este corriendo y que la ruta /api apunte al backend.",
      );
    }
    throw new Error(body || "La solicitud no devolvio un JSON valido.");
  }

  const payload = (await response.json()) as T & { detail?: string };
  if (!response.ok || ("detail" in payload && payload.detail)) {
    throw new Error(("detail" in payload && payload.detail) || "La solicitud no pudo completarse.");
  }
  return payload as T;
}

export default function DatasetUploader({
  activeCollection = null,
  onCollectionLoaded,
}: DatasetUploaderProps) {
  const { addNotification } = useNotifications();
  const [collectionName, setCollectionName] = useState(activeCollection?.collection_name ?? "");
  const [contextFiles, setContextFiles] = useState<File[]>([]);
  const [uploadingContext, setUploadingContext] = useState(false);
  const contextInputRef = useRef<HTMLInputElement>(null);
  const [dataFile, setDataFile] = useState<File | null>(null);
  const [discoveringUpload, setDiscoveringUpload] = useState(false);
  const [uploadDiscovery, setUploadDiscovery] = useState<UploadDiscoveryResponse | null>(null);
  const [selectedSheets, setSelectedSheets] = useState<string[]>([]);
  const [selectingDatasets, setSelectingDatasets] = useState(false);
  const [selectedDatasets, setSelectedDatasets] = useState<ProposedDataset[]>([]);
  const [selectedDictionarySheet, setSelectedDictionarySheet] = useState("");
  const [loadingDictionaryPreview, setLoadingDictionaryPreview] = useState(false);
  const [dictionaryPreview, setDictionaryPreview] = useState<SelectDictionaryResponse | null>(null);
  const [generatingMetadata, setGeneratingMetadata] = useState(false);
  const [generatedMappings, setGeneratedMappings] = useState<Record<string, DatasetMappingResult>>({});
  const [metadataDrafts, setMetadataDrafts] = useState<Record<string, string>>({});
  const [savedMetadata, setSavedMetadata] = useState<Record<string, DatasetMetadataResponse>>({});
  const [savingDatasetId, setSavingDatasetId] = useState<string | null>(null);
  const [confirmingDatasets, setConfirmingDatasets] = useState(false);
  const dataInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (activeCollection?.collection_name) {
      setCollectionName(activeCollection.collection_name);
    }
  }, [activeCollection]);

  const canAskWithCollection = useMemo(
    () =>
      Boolean(
        activeCollection &&
          activeCollection.collection_name &&
          (activeCollection.last_context_upload || activeCollection.last_dataset_confirm),
      ),
    [activeCollection],
  );

  const dictionaryCandidateSheets = useMemo(
    () => (uploadDiscovery?.available_sheets || []).filter((sheet) => sheet.sheet_role === "dictionary_candidate"),
    [uploadDiscovery],
  );

  const validateCollectionName = (): string | null => {
    if (!collectionName.trim()) return "Escribe un nombre para guardar este analisis.";
    if (!COLLECTION_PATTERN.test(collectionName.trim())) {
      return "Usa solo letras, numeros, guiones y guiones bajos.";
    }
    return null;
  };

  const resetTabularState = () => {
    setSelectedSheets([]);
    setSelectedDatasets([]);
    setSelectedDictionarySheet("");
    setDictionaryPreview(null);
    setGeneratedMappings({});
    setSavedMetadata({});
    setMetadataDrafts({});
  };

  const handleContextUpload = async () => {
    const collectionError = validateCollectionName();
    if (collectionError) {
      addNotification({ type: "error", title: "Revisa este dato", message: collectionError, autoClose: false });
      return;
    }
    if (!contextFiles.length) {
      addNotification({ type: "error", title: "Faltan archivos", message: "Selecciona al menos un documento antes de continuar.", autoClose: false });
      return;
    }
    const invalidFile = contextFiles.find((file) => {
      const filename = file.name.toLowerCase();
      return ![".pdf", ".png", ".jpg", ".jpeg", ".md"].some((ext) => filename.endsWith(ext));
    });
    if (invalidFile) {
      addNotification({ type: "error", title: "Archivo no compatible", message: `El archivo ${invalidFile.name} no se puede usar aqui.`, autoClose: false });
      return;
    }

    const formData = new FormData();
    formData.append("collection_name", collectionName.trim());
    for (const file of contextFiles) formData.append("files", file);

    setUploadingContext(true);
    try {
      const response = await fetch(getContextUploadUrl(), { method: "POST", body: formData });
      const payload = await parseJsonResponse<LoadDocumentsResponse>(response);
      addNotification({ type: "success", title: "Documentos listos", message: `Subimos ${payload.files_indexed.length} archivos en ${payload.collection_name}. Ya puedes usarlos en tus preguntas.`, autoClose: true, duration: 7000 });
      setContextFiles([]);
      if (contextInputRef.current) contextInputRef.current.value = "";
      onCollectionLoaded?.(mergeActiveCollection(activeCollection, payload.collection_name, { last_context_upload: payload }));
    } catch (error) {
      addNotification({ type: "error", title: "No pudimos subir los documentos", message: getErrorMessage(error instanceof Error ? error.message : String(error)), autoClose: false });
    } finally {
      setUploadingContext(false);
    }
  };

  const handleDataDiscovery = async () => {
    const collectionError = validateCollectionName();
    if (collectionError) {
      addNotification({ type: "error", title: "Revisa este dato", message: collectionError, autoClose: false });
      return;
    }
    if (!dataFile) {
      addNotification({ type: "error", title: "Falta el archivo", message: "Selecciona un archivo Excel o CSV para continuar.", autoClose: false });
      return;
    }
    const lowerName = dataFile.name.toLowerCase();
    if (!lowerName.endsWith(".csv") && !lowerName.endsWith(".xlsx")) {
      addNotification({ type: "error", title: "Archivo no compatible", message: "Por ahora solo puedes subir archivos CSV o XLSX.", autoClose: false });
      return;
    }

    const formData = new FormData();
    formData.append("collection_name", collectionName.trim());
    formData.append("file", dataFile);

    setDiscoveringUpload(true);
    try {
      const response = await fetch(getDataUploadUrl(), { method: "POST", body: formData });
      const payload = await parseJsonResponse<UploadDiscoveryResponse>(response);
      setUploadDiscovery(payload);
      resetTabularState();
      addNotification({
        type: "success",
        title: "Archivo revisado",
        message:
          payload.file_type === "xlsx"
            ? `Encontramos ${payload.available_sheets.length} hojas. Elige las que quieres analizar.`
            : "Tu archivo CSV ya esta listo para analizarse.",
        autoClose: true,
        duration: 7000,
      });
    } catch (error) {
      addNotification({ type: "error", title: "No pudimos revisar el archivo", message: getErrorMessage(error instanceof Error ? error.message : String(error)), autoClose: false });
    } finally {
      setDiscoveringUpload(false);
    }
  };

  const handleSelectDatasets = async () => {
    if (!uploadDiscovery) return;
    if (uploadDiscovery.file_type === "xlsx" && !selectedSheets.length) {
      addNotification({ type: "error", title: "Falta una seleccion", message: "Elige al menos una hoja antes de continuar.", autoClose: false });
      return;
    }

    setSelectingDatasets(true);
    try {
      const response = await fetch(getSelectDatasetsUrl(), {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          file_id: uploadDiscovery.file_id,
          selected_sheets: uploadDiscovery.file_type === "xlsx" ? selectedSheets : [],
        }),
      });
      const payload = await parseJsonResponse<SelectDatasetsResponse>(response);
      const nextDrafts: Record<string, string> = {};
      payload.datasets.forEach((dataset) => {
        nextDrafts[dataset.dataset_id] = metadataDrafts[dataset.dataset_id] || buildMetadataTemplate(dataset);
      });
      setSelectedDatasets(payload.datasets);
      setMetadataDrafts(nextDrafts);
      setSavedMetadata({});
      setGeneratedMappings({});
      setDictionaryPreview(null);
      setSelectedDictionarySheet("");
      addNotification({
        type: "success",
        title: "Tablas listas",
        message:
          dictionaryCandidateSheets.length > 0
            ? `Preparamos ${payload.datasets.length} tablas. Ahora puedes elegir una hoja que explique los nombres o seguir manualmente.`
            : `Preparamos ${payload.datasets.length} tablas para que las revises antes de preguntar.`,
        autoClose: true,
        duration: 7000,
      });
    } catch (error) {
      addNotification({ type: "error", title: "No pudimos preparar las tablas", message: getErrorMessage(error instanceof Error ? error.message : String(error)), autoClose: false });
    } finally {
      setSelectingDatasets(false);
    }
  };

  const handleSelectDictionary = async () => {
    if (!uploadDiscovery || !selectedDictionarySheet) return;

    setLoadingDictionaryPreview(true);
    try {
      const response = await fetch(getSelectDictionaryUrl(), {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ file_id: uploadDiscovery.file_id, dictionary_sheet: selectedDictionarySheet }),
      });
      const payload = await parseJsonResponse<SelectDictionaryResponse>(response);
      setDictionaryPreview(payload);
      addNotification({
        type: "success",
        title: "Hoja elegida",
        message: `Ya puedes revisar la hoja ${payload.dictionary_sheet}.`,
        autoClose: true,
        duration: 6000,
      });
    } catch (error) {
      addNotification({ type: "error", title: "No pudimos abrir esa hoja", message: getErrorMessage(error instanceof Error ? error.message : String(error)), autoClose: false });
    } finally {
      setLoadingDictionaryPreview(false);
    }
  };

  const handleGenerateMetadata = async () => {
    if (!uploadDiscovery || !selectedDatasets.length || !selectedDictionarySheet) return;

    setGeneratingMetadata(true);
    try {
      const response = await fetch(getGenerateMetadataUrl(), {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          file_id: uploadDiscovery.file_id,
          dictionary_sheet: selectedDictionarySheet,
          dataset_ids: selectedDatasets.map((dataset) => dataset.dataset_id),
        }),
      });
      const payload = await parseJsonResponse<GenerateMetadataResponse>(response);

      const nextMappings: Record<string, DatasetMappingResult> = {};
      const nextDrafts = { ...metadataDrafts };
      payload.datasets.forEach((result) => {
        nextMappings[result.dataset_id] = result;
        nextDrafts[result.dataset_id] =
          metadataDrafts[result.dataset_id]?.trim() || buildMetadataDraftFromGenerated(result);
      });

      setGeneratedMappings(nextMappings);
      setMetadataDrafts(nextDrafts);
      addNotification({
        type: "success",
        title: "Sugerencias listas",
        message: `Preparamos sugerencias para ${payload.datasets.length} tablas.`,
        autoClose: true,
        duration: 7000,
      });
    } catch (error) {
      addNotification({ type: "error", title: "No pudimos preparar las sugerencias", message: getErrorMessage(error instanceof Error ? error.message : String(error)), autoClose: false });
    } finally {
      setGeneratingMetadata(false);
    }
  };

  const handleSaveMetadata = async (datasetId: string, metadataSource: "manual" | "generated" = "manual") => {
    if (!uploadDiscovery) return;

    if (metadataSource === "manual") {
      const metadataInput = metadataDrafts[datasetId]?.trim();
      if (!metadataInput) {
        addNotification({ type: "error", title: "Falta la descripcion", message: `Escribe una descripcion para ${datasetId}.`, autoClose: false });
        return;
      }
    }

    setSavingDatasetId(datasetId);
    try {
      const body: Record<string, unknown> = {
        file_id: uploadDiscovery.file_id,
        dataset_id: datasetId,
        metadata_source: metadataSource,
      };
      if (metadataSource === "manual") body.metadata_input = metadataDrafts[datasetId];

      const response = await fetch(getDatasetMetadataUrl(), {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body),
      });
      const payload = await parseJsonResponse<DatasetMetadataResponse>(response);
      setSavedMetadata((current) => ({ ...current, [datasetId]: payload }));
      setMetadataDrafts((current) => ({
        ...current,
        [datasetId]:
          metadataSource === "generated"
            ? buildMetadataDraftFromSavedDictionary(payload.dictionary)
            : current[datasetId] ?? "",
      }));
      addNotification({
        type: "success",
        title: metadataSource === "generated" ? "Sugerencia aplicada" : "Descripcion guardada",
        message: `La informacion de ${datasetId} ya quedo lista.`,
        autoClose: true,
        duration: 6000,
      });
    } catch (error) {
      addNotification({ type: "error", title: "No pudimos guardar los cambios", message: getErrorMessage(error instanceof Error ? error.message : String(error)), autoClose: false });
    } finally {
      setSavingDatasetId(null);
    }
  };

  const handleApplyGeneratedToAll = async () => {
    const generatedDatasetIds = selectedDatasets
      .map((dataset) => dataset.dataset_id)
      .filter((datasetId) => Boolean(generatedMappings[datasetId]));
    for (const datasetId of generatedDatasetIds) {
      // eslint-disable-next-line no-await-in-loop
      await handleSaveMetadata(datasetId, "generated");
    }
  };

  const handleConfirmDatasets = async () => {
    if (!uploadDiscovery || !selectedDatasets.length) return;

    const missingMetadata = selectedDatasets
      .map((dataset) => dataset.dataset_id)
      .filter((datasetId) => !savedMetadata[datasetId]);

    if (missingMetadata.length) {
      addNotification({
        type: "error",
        title: "Todavia faltan datos",
        message: `Antes de continuar, revisa estas tablas: ${missingMetadata.join(", ")}`,
        autoClose: false,
      });
      return;
    }

    setConfirmingDatasets(true);
    try {
      const response = await fetch(getConfirmDatasetsUrl(), {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          file_id: uploadDiscovery.file_id,
          dataset_ids: selectedDatasets.map((dataset) => dataset.dataset_id),
        }),
      });
      const payload = await parseJsonResponse<ConfirmDatasetsResponse>(response);

      addNotification({
        type: "success",
        title: "Todo quedo listo",
        message: `Ya puedes usar ${payload.datasets_confirmed.length} tablas en ${payload.collection_name}.`,
        autoClose: true,
        duration: 8000,
      });

      onCollectionLoaded?.(
        mergeActiveCollection(activeCollection, payload.collection_name, {
          last_dataset_confirm: payload,
        }),
      );

      setUploadDiscovery(null);
      resetTabularState();
      setDataFile(null);
      if (dataInputRef.current) dataInputRef.current.value = "";
    } catch (error) {
      addNotification({ type: "error", title: "No pudimos dejar tus datos listos", message: getErrorMessage(error instanceof Error ? error.message : String(error)), autoClose: false });
    } finally {
      setConfirmingDatasets(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6">
      <div className="rounded-xl border bg-white p-6 shadow-md space-y-6">
        <div className="text-center">
          <h2 className="text-xl font-semibold">Sube tus datos y empieza a analizarlos con IA</h2>
          <p className="mt-2 text-sm text-gray-600">
            Aqui puedes subir documentos y archivos de datos. La app los organiza para que luego puedas hacer preguntas, comparar resultados y detectar cambios importantes.
          </p>
        </div>

        <div className="rounded-lg border bg-slate-50 p-4 space-y-3">
          <label className="block text-sm font-medium text-gray-700">Nombre de este analisis</label>
          <input
            type="text"
            value={collectionName}
            onChange={(event) => setCollectionName(event.target.value)}
            placeholder="Ej: ventas_colombia_2024"
            className="block w-full rounded border px-3 py-2 text-sm bg-white"
          />
          <p className="text-xs text-gray-500">
            Usa un nombre corto para reconocer esta carga despues.
          </p>
          {activeCollection && (
            <div className="rounded border border-primary-200 bg-primary-50 p-3 text-sm text-primary-900">
              Estas trabajando en: <strong>{activeCollection.collection_name}</strong>
              {canAskWithCollection && <span> y ya puedes hacer preguntas.</span>}
            </div>
          )}
        </div>

        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-lg border bg-white p-5 space-y-4">
            <div>
              <h3 className="text-base font-semibold text-gray-900">1. Sube documentos de apoyo</h3>
              <p className="mt-1 text-sm text-gray-600">
                Sube PDFs, imagenes o archivos de texto. La app los usara para entender mejor nombres, reglas y terminos de tu operacion.
              </p>
            </div>

            <input
              ref={contextInputRef}
              type="file"
              multiple
              accept=".pdf,.png,.jpg,.jpeg,.md"
              onChange={(event) => setContextFiles(Array.from(event.target.files ?? []))}
              className="block w-full rounded border px-3 py-2 text-sm bg-white"
            />

            {contextFiles.length > 0 && (
              <div className="rounded border bg-slate-50 p-3 text-sm text-gray-700">
                <p className="font-medium text-gray-900">Archivos seleccionados</p>
                <div className="mt-2 space-y-1">
                  {contextFiles.map((file) => (
                    <p key={`${file.name}-${file.size}`}>
                      {file.name} ({(file.size / 1024).toFixed(1)} KB)
                    </p>
                  ))}
                </div>
              </div>
            )}

            <button
              onClick={handleContextUpload}
              disabled={uploadingContext || !contextFiles.length || !collectionName.trim()}
              className="w-full rounded bg-primary-500 px-4 py-3 font-medium text-white transition-colors hover:bg-primary-600 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {uploadingContext ? "Subiendo documentos..." : "Subir documentos"}
            </button>

            {activeCollection?.last_context_upload && activeCollection.collection_name === collectionName.trim() && (
              <div className="rounded border bg-slate-50 p-3 text-sm text-gray-700 space-y-2">
                <p className="font-medium text-gray-900">Ultimos documentos subidos</p>
                <p>{activeCollection.last_context_upload.files_indexed.length} archivos listos</p>
                <p>Ya puedes usarlos en tus respuestas.</p>
              </div>
            )}
          </section>

          <section className="rounded-lg border bg-white p-5 space-y-4">
            <div>
              <h3 className="text-base font-semibold text-gray-900">2. Sube tu archivo de datos</h3>
              <p className="mt-1 text-sm text-gray-600">
                Sube un archivo Excel o CSV para que la app lo revise y lo deje listo para responder preguntas.
              </p>
            </div>

            <input
              ref={dataInputRef}
              type="file"
              accept=".csv,.xlsx"
              onChange={(event) => setDataFile(event.target.files?.[0] ?? null)}
              className="block w-full rounded border px-3 py-2 text-sm bg-white"
            />

            {dataFile && (
              <div className="rounded border bg-slate-50 p-3 text-sm text-gray-700">
                Archivo elegido: <strong>{dataFile.name}</strong>
              </div>
            )}

            <button
              onClick={handleDataDiscovery}
              disabled={discoveringUpload || !dataFile || !collectionName.trim()}
              className="w-full rounded bg-primary-500 px-4 py-3 font-medium text-white transition-colors hover:bg-primary-600 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {discoveringUpload ? "Revisando archivo..." : "Analizar archivo"}
            </button>

            {uploadDiscovery && (
              <div className="rounded border bg-slate-50 p-4 text-sm text-gray-700 space-y-4">
                <div>
                  <p className="font-medium text-gray-900">Archivo cargado</p>
                  <p>{uploadDiscovery.file_name}</p>
                </div>

                {uploadDiscovery.file_type === "xlsx" ? (
                  <div className="space-y-3">
                    <p className="font-medium text-gray-900">Elige las hojas que quieres analizar</p>
                    {uploadDiscovery.available_sheets.map((sheet) => (
                      <label key={sheet.sheet_name} className="flex items-start gap-3 rounded border bg-white p-3">
                        <input
                          type="checkbox"
                          checked={selectedSheets.includes(sheet.sheet_name)}
                          onChange={(event) => {
                            setSelectedSheets((current) =>
                              event.target.checked
                                ? [...current, sheet.sheet_name]
                                : current.filter((value) => value !== sheet.sheet_name),
                            );
                          }}
                          className="mt-1"
                        />
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <p className="font-medium text-gray-900">{sheet.sheet_name}</p>
                            <span
                              className={`rounded-full px-2 py-1 text-[11px] font-medium ${
                                sheet.sheet_role === "dictionary_candidate"
                                  ? "bg-amber-100 text-amber-800"
                                  : "bg-slate-100 text-slate-700"
                              }`}
                            >
                              {sheet.sheet_role === "dictionary_candidate" ? "Con definiciones" : "Para analizar"}
                            </span>
                          </div>
                          <p className="text-xs text-gray-600">
                            {sheet.rows} filas - {sheet.columns.length} columnas
                          </p>
                          <p className="text-xs text-gray-500">{sheet.columns.join(", ")}</p>
                          {sheet.metric_column_detected && (
                            <p className="mt-1 text-xs text-amber-700">
                              Encontramos una columna con nombres de indicadores.
                            </p>
                          )}
                        </div>
                      </label>
                    ))}
                  </div>
                ) : (
                  <div className="space-y-2">
                    <p className="font-medium text-gray-900">Tabla encontrada en tu CSV</p>
                    {uploadDiscovery.proposed_datasets.map((dataset) => (
                      <div key={dataset.dataset_id} className="rounded border bg-white p-3">
                        <p className="font-medium text-gray-900">{dataset.dataset_id}</p>
                        <p className="text-xs text-gray-500">{dataset.columns_detected.join(", ")}</p>
                      </div>
                    ))}
                  </div>
                )}

                <button
                  onClick={handleSelectDatasets}
                  disabled={selectingDatasets}
                  className="w-full rounded border px-4 py-2 text-sm font-medium text-slate-800 hover:bg-white disabled:opacity-50"
                >
                  {selectingDatasets ? "Preparando tablas..." : "Continuar"}
                </button>
              </div>
            )}
          </section>
        </div>

        {selectedDatasets.length > 0 && dictionaryCandidateSheets.length > 0 && (
          <div className="rounded-xl border bg-white p-5 space-y-4">
            <div>
              <h3 className="text-base font-semibold text-gray-900">3. Elige una hoja con definiciones</h3>
              <p className="mt-1 text-sm text-gray-600">
                Si tu Excel trae una hoja que explica columnas o indicadores, usala para que la app entienda mejor tu informacion.
              </p>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              {dictionaryCandidateSheets.map((sheet) => (
                <label key={sheet.sheet_name} className="rounded border bg-slate-50 p-3 flex gap-3 items-start">
                  <input
                    type="radio"
                    name="dictionary-sheet"
                    checked={selectedDictionarySheet === sheet.sheet_name}
                    onChange={() => setSelectedDictionarySheet(sheet.sheet_name)}
                    className="mt-1"
                  />
                  <div>
                    <p className="font-medium text-gray-900">{sheet.sheet_name}</p>
                    <p className="text-xs text-gray-600">{sheet.columns.join(", ")}</p>
                  </div>
                </label>
              ))}
            </div>

            <div className="flex flex-wrap gap-3">
              <button
                onClick={handleSelectDictionary}
                disabled={loadingDictionaryPreview || !selectedDictionarySheet}
                className="rounded border px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50 disabled:opacity-50"
              >
                {loadingDictionaryPreview ? "Abriendo vista previa..." : "Ver hoja de definiciones"}
              </button>

              <button
                onClick={handleGenerateMetadata}
                disabled={generatingMetadata || !selectedDictionarySheet || !dictionaryPreview}
                className="rounded bg-primary-500 px-4 py-2 text-sm font-medium text-white hover:bg-primary-600 disabled:opacity-50"
              >
                {generatingMetadata ? "Preparando definiciones..." : "Usar definiciones"}
              </button>
            </div>

            {dictionaryPreview && (
              <div className="rounded border bg-slate-50 p-4 space-y-3">
                <div>
                  <p className="font-medium text-gray-900">Vista previa de {dictionaryPreview.dictionary_sheet}</p>
                  <p className="text-xs text-gray-500">
                    {dictionaryPreview.total_rows} filas encontradas
                  </p>
                </div>

                {(() => {
                  const hasMetricField = Boolean(dictionaryPreview.suggested_structure.metric_field);

                  return (
                <div className="overflow-x-auto">
                  <table className="min-w-full text-xs bg-white border">
                    <thead className="bg-slate-100">
                      <tr>
                        <th className="border px-2 py-2 text-left">Nombre</th>
                        <th className="border px-2 py-2 text-left">Tipo</th>
                        <th className="border px-2 py-2 text-left">Que significa</th>
                        <th className="border px-2 py-2 text-left">Ejemplos</th>
                        {hasMetricField && <th className="border px-2 py-2 text-left">Indicador</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {dictionaryPreview.preview.map((row, index) => (
                        <tr key={`${row.column_name ?? "row"}-${index}`}>
                          <td className="border px-2 py-2">{row.column_name || "-"}</td>
                          <td className="border px-2 py-2">{row.type || "-"}</td>
                          <td className="border px-2 py-2">{row.description || "-"}</td>
                          <td className="border px-2 py-2">{row.examples || "-"}</td>
                          {hasMetricField && <td className="border px-2 py-2">{row.metric || "-"}</td>}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                  );
                })()}
              </div>
            )}
          </div>
        )}

        {selectedDatasets.length > 0 && (
          <div className="rounded-xl border bg-white p-5 space-y-4">
            <div>
              <h3 className="text-base font-semibold text-gray-900">4. Revisa como entendimos tus tablas</h3>
              <p className="mt-1 text-sm text-gray-600">
                Aqui puedes completar o corregir las definiciones de cada tabla para recibir respuestas mas claras.
              </p>
            </div>

            {Object.keys(generatedMappings).length > 0 && (
              <div className="rounded border border-primary-200 bg-primary-50 p-4 text-sm text-primary-900 space-y-3">
                <p className="font-medium">Sugerencias listas</p>
                <p>
                  Preparamos sugerencias para ayudarte a describir tus tablas mas rapido. Puedes usarlas tal como estan o ajustarlas.
                </p>
                <button
                  onClick={handleApplyGeneratedToAll}
                  disabled={Boolean(savingDatasetId)}
                  className="rounded bg-primary-500 px-4 py-2 text-sm font-medium text-white hover:bg-primary-600 disabled:opacity-50"
                >
                  Usar sugerencias en todas
                </button>
              </div>
            )}

            <div className="space-y-4">
              {selectedDatasets.map((dataset) => {
                const savedDraft = savedMetadata[dataset.dataset_id];
                const generatedMapping = generatedMappings[dataset.dataset_id];
                return (
                  <div key={dataset.dataset_id} className="rounded-lg border bg-slate-50 p-4 space-y-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-semibold text-gray-900">{dataset.dataset_id}</p>
                      {dataset.sheet_name && (
                        <span className="rounded-full bg-white border px-2 py-1 text-xs text-gray-700">
                          Archivo: {dataset.sheet_name}
                        </span>
                      )}
                      {savedDraft && (
                        <span className="rounded-full bg-emerald-100 px-2 py-1 text-xs font-medium text-emerald-700">
                          Descripcion guardada
                        </span>
                      )}
                      {generatedMapping && (
                        <span className="rounded-full bg-primary-100 px-2 py-1 text-xs font-medium text-primary-700">
                          Sugerencias listas
                        </span>
                      )}
                    </div>

                    <p className="text-xs text-gray-600">Columnas encontradas: {dataset.columns_detected.join(", ")}</p>

                    {generatedMapping && (
                      <div className="rounded border bg-white p-3 text-xs text-gray-700 space-y-2">
                        <p><strong>Coinciden:</strong> {generatedMapping.matched_columns.join(", ") || "ninguna"}</p>
                        <p><strong>Por revisar:</strong> {generatedMapping.unmatched_columns.join(", ") || "ninguna"}</p>
                        <p><strong>Indicadores encontrados:</strong> {generatedMapping.metrics_detected.join(", ") || "ninguno"}</p>
                        {generatedMapping.warnings.length > 0 && (
                          <div>
                            <strong className="block mb-1">Revisa esto</strong>
                            <div className="space-y-1">
                              {generatedMapping.warnings.map((warning) => (
                                <p key={warning} className="text-amber-800">{warning}</p>
                              ))}
                            </div>
                          </div>
                        )}
                        <button
                          onClick={() => handleSaveMetadata(dataset.dataset_id, "generated")}
                          disabled={savingDatasetId === dataset.dataset_id}
                          className="rounded bg-primary-500 px-4 py-2 text-sm font-medium text-white hover:bg-primary-600 disabled:opacity-50"
                        >
                          {savingDatasetId === dataset.dataset_id ? "Guardando..." : "Usar sugerencia"}
                        </button>
                      </div>
                    )}

                    <textarea
                      value={metadataDrafts[dataset.dataset_id] ?? ""}
                      onChange={(event) =>
                        setMetadataDrafts((current) => ({
                          ...current,
                          [dataset.dataset_id]: event.target.value,
                        }))
                      }
                      rows={4}
                      className="block w-full rounded border px-3 py-2 text-sm bg-white"
                      placeholder="Ej: country = pais, zone = zona, lead_penetration = porcentaje de usuarios captados"
                    />

                    <div className="flex flex-wrap items-center gap-3">
                      <button
                        onClick={() => handleSaveMetadata(dataset.dataset_id, "manual")}
                        disabled={savingDatasetId === dataset.dataset_id}
                        className="rounded border px-4 py-2 text-sm font-medium text-slate-800 hover:bg-white disabled:opacity-50"
                      >
                        {savingDatasetId === dataset.dataset_id ? "Guardando..." : "Guardar definiciones"}
                      </button>

                      {savedDraft && (
                        <span className="text-xs text-gray-600">
                          {savedDraft.dictionary.columns.length} columnas descritas - {savedDraft.dictionary.metrics.length} indicadores descritos
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>

            <button
              onClick={handleConfirmDatasets}
              disabled={confirmingDatasets || selectedDatasets.some((dataset) => !savedMetadata[dataset.dataset_id])}
              className="w-full rounded bg-primary-500 px-4 py-3 font-medium text-white transition-colors hover:bg-primary-600 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {confirmingDatasets ? "Dejando todo listo..." : "Terminar y empezar a preguntar"}
            </button>
          </div>
        )}

        {activeCollection?.last_dataset_confirm && activeCollection.collection_name === collectionName.trim() && (
          <div className="rounded-xl border bg-white p-5 space-y-3">
            <h3 className="text-base font-semibold text-gray-900">Tus datos ya estan listos</h3>
            <p className="text-sm text-gray-700">
              Tablas listas: {activeCollection.last_dataset_confirm.datasets_confirmed.length}
            </p>
            <div className="flex flex-wrap gap-2">
              {activeCollection.last_dataset_confirm.datasets_confirmed.map((datasetId) => (
                <span key={datasetId} className="rounded-full border bg-slate-50 px-2 py-1 text-xs text-gray-700">
                  {datasetId}
                </span>
              ))}
            </div>
            <p className="text-sm text-gray-700">
              La app ya puede usar esta informacion para responder tus preguntas.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
