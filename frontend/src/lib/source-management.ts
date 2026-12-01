import { api } from "./api";

export interface SourceDependency {
  kind: "process" | "pdpj" | "snapshot" | "preparation";
  id: number; label: string; status: string | null; href: string | null; roles: string[];
  created_at?: string | null; completed_at?: string | null; total_rows?: number | null; version?: number;
}
export interface ManagedSource {
  id: number; revision: string; filename: string; dataset_type: string; period: string | null; source_sheet: string | null;
  created_at: string | null; status: string; total_rows: number; valid_rows: number; error_rows: number;
  can_delete: boolean; blocked_reasons: string[]; process_count: number; pdpj_count: number; derived_count: number;
  dependencies: SourceDependency[]; references: { label: string; count: number }[];
  archive: { id: number; filename: string; size_bytes: number; sheet_names: string[]; other_batch_ids: number[] } | null;
  column_mapping: Record<string, string>; headers: string[];
}
export interface SourceDeletion { deleted_ids: number[]; deleted_rows: number; deleted_file_ids: number[]; warnings: string[] }
export interface ResetPreview {
  fingerprint: string; generated_at: string; can_reset: boolean; blocked_reasons: string[];
  sources: Pick<ManagedSource, "id" | "filename" | "dataset_type" | "source_sheet" | "period" | "total_rows">[];
  impact: { key: string; label: string; count: number }[]; table_counts: Record<string, number>;
  file_bytes: number; user_count: number; audit_count: number; preserved: string[];
}
export interface ResetAuthorization { verification_id: number; code: string; expires_at: string; fingerprint: string }
export interface ResetResult { message: string; deleted_counts: Record<string, number>; preserved: string[]; warnings: string[] }
export const sourceManagementApi = {
  list: async (signal?: AbortSignal) => (await api.get<ManagedSource[]>("/admin/sources", { signal })).data,
  detail: async (id: number, signal?: AbortSignal) => (await api.get<ManagedSource>(`/admin/sources/${id}`, { signal })).data,
  remove: async (sources: ManagedSource[], admin_password: string, remove_empty_files: boolean) => (await api.post<SourceDeletion>("/admin/sources/delete", { batch_ids: sources.map((item) => item.id), expected_revisions: Object.fromEntries(sources.map((item) => [item.id, item.revision])), admin_password, remove_empty_files })).data,
  resetPreview: async (signal?: AbortSignal) => (await api.get<ResetPreview>("/admin/sources/reset/preview", { signal })).data,
  verifyReset: async (fingerprint: string, admin_password: string) => (await api.post<ResetAuthorization>("/admin/sources/reset/verify", { fingerprint, admin_password, confirmation: "RESET SEMUA DATA", reviewed_sources: true, reviewed_history: true, understands_permanent: true })).data,
  executeReset: async (verification_id: number, code: string) => (await api.post<ResetResult>("/admin/sources/reset/execute", { verification_id, code, confirmed: true })).data,
};
export const sourceLabels: Record<string, string> = { prabayar: "Master Prabayar", pascabayar: "Master Pascabayar", dil: "Master DIL", master: "Master hasil pengolahan", pdpj: "PDPJ", idpel_tidak_ketemu: "Koreksi IDPEL Tidak Ketemu", idpel_kosong: "Koreksi IDPEL Kosong", target: "Target rekonsiliasi", koordinat_kosong: "Koordinat kosong" };
export const sourceStatus: Record<string, string> = { uploaded: "Baru diunggah", needs_mapping: "Menunggu pemetaan", processing: "Sedang diproses", completed: "Selesai validasi", failed: "Terhenti", in_progress: "Dalam pemeriksaan", queued: "Antrean", running: "Berjalan", cancelled: "Dibatalkan", paused: "Dijeda", ready: "Siap", preparing: "Disiapkan" };
