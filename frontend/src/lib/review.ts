import { api } from "@/lib/api";
import type { CorrectionKind } from "@/lib/master";

export type WorkStatus = "queued" | "running" | "paused" | "failed" | "cancelled" | "ready" | "in_review" | "finalized";
export interface ReviewCounts {
  total: number; saved: number; selected: number; unselected: number; cancelled: number;
  with_candidates: number; without_candidates: number; pdpj_conflicts: number;
  invalid_data: number; incomplete_coordinates: number; duplicate_choices: number; invalid_choices: number; outside_radius: number;
}
export interface ReviewInfo {
  process_id: number; run_id: number; generation: number; revision: number;
  state: "not_started" | "in_progress" | "finalized"; work_status: WorkStatus;
  historical: boolean; can_start: boolean; can_finalize: boolean; can_reopen: boolean;
  started_at: string | null; started_by: string | null; finalized_at: string | null; finalized_by: string | null;
  note: string; snapshot: ReviewCounts | null; reopened_at: string | null; reopened_by: string | null; reopen_reason: string | null;
  history: { action: "started" | "finalized" | "reopened"; actor: string; at: string; note?: string; counts?: ReviewCounts }[];
}
export interface ReviewPreview extends ReviewInfo {
  radius_meters: number; counts: ReviewCounts; decision_version: number; fingerprint: string; blockers: string[];
}
export interface ReviewControl { generation: number; revision: number }
const path = (kind: CorrectionKind, id: number) => `/corrections/${kind}/checks/${id}/review`;
export const reviewApi = {
  get: async (kind: CorrectionKind, id: number, generation?: number, signal?: AbortSignal) => (await api.get<ReviewInfo>(path(kind, id), { params: { generation }, signal })).data,
  preview: async (kind: CorrectionKind, id: number, generation: number, signal?: AbortSignal) => (await api.get<ReviewPreview>(`${path(kind, id)}/preview`, { params: { generation }, signal })).data,
  start: async (kind: CorrectionKind, id: number, body: ReviewControl) => (await api.post<ReviewInfo>(`${path(kind, id)}/start`, body)).data,
  finalize: async (kind: CorrectionKind, id: number, body: ReviewControl & { fingerprint: string; request_key: string; confirmed: true; accept_unselected: boolean; note: string }) => (await api.post<ReviewInfo>(`${path(kind, id)}/finalize`, body)).data,
  reopen: async (kind: CorrectionKind, id: number, body: ReviewControl & { note: string }) => (await api.post<ReviewInfo>(`${path(kind, id)}/reopen`, body)).data,
};
