import type { SearchPage } from "@/lib/search";
import { api } from "@/lib/api";
import type { CorrectionDecision, SavedChoiceCounts } from "@/lib/corrections";
import type { CorrectionKind } from "@/lib/master";
import type { Fields } from "@/lib/pdpj";
import type { WorkStatus } from "@/lib/review";

export interface ProcessHistory {
  work_status?: WorkStatus;
  id: number; process_name: string; radius_meters: number; matching_status: string;
  review_status: string; total_targets: number; matched_targets: number; unmatched_targets: number; created_at: string;
  category?: CorrectionKind; batch_id?: number; filename?: string; generation?: number;
  chosen_count?: number; saved_rows?: number; not_processed?: number; decision_events?: number;
  partial?: boolean; processing_state?: string;
}
export interface ResultSummary {
  work_status?: WorkStatus;
  saved_choices: SavedChoiceCounts;
  automatic_extension?: import("./corrections").CorrectionProcessing["automatic_extension"];
  process_id: number; process_name: string; category: CorrectionKind; batch_id: number; filename: string;
  pdpj_review_id: number; generation: number; radius_meters: number; matching_status: string;
  review_status: string; processing_state: string; partial: boolean; total_targets: number;
  saved_rows: number; not_processed: number; matched_targets: number; unmatched_targets: number;
  chosen_count: number; cancelled_count: number; not_selected: number; decision_events: number;
}
export type ResultFilter = "selected" | "all" | "not_selected" | "never_selected" | "cancelled" | "not_processed";
export type ResultSearchField = "all" | "row_number" | "objectid" | "agenda" | "idpel";
export type ProcessingFilter = "all" | "processed" | "not_processed";
export interface SavedResult { record_id: number; row_number: number; status: ResultFilter | "not_processed";
  search_status: string; target_fields: Fields; choice: CorrectionDecision | null;
  export_values: (string | number | null)[] }
export type SavedResultsPage = SearchPage<SavedResult> & { summary: ResultSummary; export_headers: string[] };
export interface DecisionEvent extends CorrectionDecision { record_id: number; row_number: number }
export interface SpreadsheetDownload { blob: Blob; filename: string }
export function radiusFilename(prefix: "hasil" | "riwayat", kind: CorrectionKind, process: number, generation: number, radius: number): string {
  return `${prefix}_koreksi_${kind}_${process}_radius_${String(radius).replace(".", "_")}m_v${generation}.xlsx`;
}
async function spreadsheet(path: string, params: Record<string, unknown>, fallback: string): Promise<SpreadsheetDownload> {
  const response = await api.get<Blob>(path, { params, responseType: "blob" });
  const filename = /filename="([^"\\/]+)"/.exec(String(response.headers["content-disposition"] ?? ""))?.[1] ?? fallback;
  return { blob: response.data, filename };
}
export const resultsApi = {
  processes: async (signal?: AbortSignal) => (await api.get<ProcessHistory[]>("/history/processes", { signal })).data,
  rows: async (kind: CorrectionKind, id: number, params: { q: string; status: ResultFilter; skip: number; limit: number; generation?: number; radius_meters?: number; processing_status?: ProcessingFilter; search_field?: ResultSearchField }, signal?: AbortSignal) =>
    (await api.get<SavedResultsPage>(`/corrections/${kind}/checks/${id}/results`, { params, signal, timeout: 20000, timeoutErrorMessage: "Server belum merespons pencarian dalam 20 detik. Coba muat ulang hasil." })).data,
  history: async (kind: CorrectionKind, id: number, record_id: number | undefined, skip: number, signal?: AbortSignal, generation?: number) =>
    (await api.get<{ total: number; items: DecisionEvent[] }>(`/corrections/${kind}/checks/${id}/results/history`, { params: { record_id, skip, limit: 20, generation }, signal })).data,
  export: async (kind: CorrectionKind, id: number, params: { q: string; status: ResultFilter; generation?: number; radius_meters?: number; processing_status?: ProcessingFilter; search_field?: ResultSearchField }) =>
    (await api.get<Blob>(`/corrections/${kind}/checks/${id}/results/export`, { params, responseType: "blob" })).data,
  exportHistory: async (kind: CorrectionKind, id: number, record_id?: number) =>
    (await api.get<Blob>(`/corrections/${kind}/checks/${id}/results/history/export`, { params: { record_id }, responseType: "blob" })).data,
  download: (kind: CorrectionKind, id: number, generation: number, radius: number, q = "", status: ResultFilter = "selected", processing_status: ProcessingFilter = "all", search_field: ResultSearchField = "all") => spreadsheet(`/corrections/${kind}/checks/${id}/results/export`, { generation, q, status, radius_meters: radius, processing_status, search_field }, radiusFilename("hasil", kind, id, generation, radius)),
  downloadHistory: (kind: CorrectionKind, id: number, generation: number, radius: number, record_id?: number) => spreadsheet(`/corrections/${kind}/checks/${id}/results/history/export`, { generation, record_id }, radiusFilename("riwayat", kind, id, generation, radius)),
};

export function downloadSpreadsheet(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const resultStatus = { selected: "Kandidat dipilih", not_selected: "Belum dipilih", never_selected: "Belum pernah dipilih", cancelled: "Pilihan dibatalkan", not_processed: "Belum diproses", all: "Semua baris" };
export function reviewStatusLabel(value?: string): string {
  const labels: Record<string, string> = { not_started: "Belum ditinjau", in_progress: "Sedang ditinjau", finalized: "Peninjauan selesai" };
  return labels[(value ?? "not_started").toLowerCase()] ?? value ?? "Belum ditinjau";
}
export const localTime = (value: string) => new Date(/(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`).toLocaleString("id-ID");

export function workStatus(value: { work_status?: WorkStatus; matching_status: string; processing_state?: string; review_status?: string }): WorkStatus {
  if (value.work_status) return value.work_status;
  if (value.matching_status === "completed") return value.review_status === "finalized" ? "finalized" : value.review_status === "in_progress" ? "in_review" : "ready";
  if (value.matching_status === "running" && value.processing_state === "paused") return "paused";
  return (["queued", "running", "failed", "cancelled"] as const).find((status) => status === value.matching_status) ?? "queued";
}

export function workStatusLabel(value: Parameters<typeof workStatus>[0]): string {
  const labels: Record<WorkStatus, string> = { queued: "Menunggu antrean", running: "Dalam proses", paused: "Dijeda", failed: "Terhenti", cancelled: "Dibatalkan", ready: "Siap ditinjau", in_review: "Sedang ditinjau", finalized: "Selesai ditinjau" };
  return labels[workStatus(value)];
}
