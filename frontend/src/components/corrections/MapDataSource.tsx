import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Database, FileSpreadsheet } from "lucide-react";
import { SectionHeading } from "@/components/layout/WorkspaceHeader";
import { StatusBadge } from "@/components/data/StatusBadge";
import { CORRECTION_TYPES, correctionApi, mergeCheckProgress, type CorrectionCheck } from "@/lib/corrections";
import type { CorrectionKind } from "@/lib/master";

export interface MapSource {
  kind: CorrectionKind;
  batchId?: number;
  processId?: number;
  generation?: number;
  radius?: number;
}

const control = "min-w-0 w-full rounded-lg border border-ui-border bg-white px-3 py-2 text-sm disabled:opacity-50";

export function MapDataSource({ active, filename, loading, locked, historical, onChange }: {
  active: MapSource;
  filename?: string;
  loading: boolean;
  locked: boolean;
  historical: boolean;
  onChange: (source: MapSource) => void;
}) {
  const client = useQueryClient();
  const { kind, batchId, processId, generation } = active;
  const batches = useQuery({ queryKey: ["correction-batches", kind], queryFn: () => correctionApi.batches(kind) });
  const checks = useQuery({ queryKey: ["corrections", kind, "checks", batchId],
    queryFn: ({ signal }) => correctionApi.checks(kind, batchId!, signal), enabled: !!batchId });
  const check = useQuery({ queryKey: ["corrections", kind, "check", processId],
    queryFn: async ({ signal }) => mergeCheckProgress(client.getQueryData<CorrectionCheck>(["corrections", kind, "check", processId]), await correctionApi.check(kind, processId!, signal)),
    enabled: !!processId });
  const failed = batches.isError || (!!batchId && checks.isError) || (!!processId && check.isError);
  const descriptor = CORRECTION_TYPES.find((item) => item.key === active.kind)!;

  return <div className="space-y-4">
    <SectionHeading icon={Database} title="Sumber data yang ditampilkan" description="Pilih kategori, berkas, pemeriksaan, atau versi. Peta, ringkasan, dan ekspor diperbarui otomatis." />
    <div aria-label="Sumber data aktif" className="geo-map-active-source">
      <span className="geo-map-source-icon" aria-hidden="true"><FileSpreadsheet size={21} /></span>
      <div className="min-w-0 flex-1"><p className="text-[10px] font-semibold uppercase tracking-widest text-ui-primary-text">Sedang ditampilkan · {descriptor.label}</p><p className="mt-1 break-words text-sm font-semibold">{filename ?? (loading ? "Memuat berkas…" : "Belum ada berkas pemeriksaan")}</p>
        <p className="mt-1 text-xs text-ui-muted">{active.processId ? `Pemeriksaan #${active.processId}` : "Belum ada pemeriksaan"}{active.generation ? ` · Versi ${active.generation}` : ""}{active.radius !== undefined ? ` · Filter ${active.radius.toLocaleString("id-ID")} m` : ""}</p>
      </div>
      <StatusBadge tone={historical ? "warning" : "info"}>{historical ? "Versi historis" : "Sumber aktif"}</StatusBadge>
    </div>
    <fieldset id="map-dataset-context" disabled={loading || locked} className="grid min-w-0 gap-3 md:grid-cols-2">
      <label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Kategori data<select aria-label="Kategori peta" value={kind} onChange={(event) => onChange({ kind: event.target.value as CorrectionKind })} className={control}>{CORRECTION_TYPES.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}</select></label>
      <label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Berkas sumber<select aria-label="Berkas peta" value={batchId ?? ""} disabled={batches.isPending} onChange={(event) => onChange({ kind, batchId: Number(event.target.value) })} className={control}><option value="" disabled>{batches.isPending ? "Memuat berkas…" : "Belum ada berkas"}</option>{batches.data?.filter((item) => item.status === "completed").map((item) => <option key={item.id} value={item.id}>#{item.id} · {item.filename}</option>)}</select></label>
      <label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Pemeriksaan<select aria-label="Pemeriksaan peta" value={processId ?? ""} disabled={!batchId || checks.isPending} onChange={(event) => onChange({ kind, batchId, processId: Number(event.target.value) })} className={control}><option value="" disabled>{batchId && checks.isPending ? "Memuat pemeriksaan…" : "Belum diperiksa"}</option>{checks.data?.map((item) => <option key={item.process_id} value={item.process_id}>#{item.process_id} · PDPJ #{item.pdpj_review_id}</option>)}</select></label>
      <label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Versi hasil / radius pencarian<select aria-label="Versi radius pemeriksaan" value={generation ?? ""} disabled={!processId || check.isPending} onChange={(event) => { const selectedGeneration = Number(event.target.value); onChange({ kind, batchId, processId, generation: selectedGeneration, radius: check.data?.runs.find((item) => item.generation === selectedGeneration)?.radius_meters }); }} className={control}><option value="" disabled>{processId && check.isPending ? "Memuat versi…" : "Belum ada versi"}</option>{check.data?.runs.map((item) => <option key={item.id} value={item.generation} disabled={item.status !== "completed" && !item.processing}>{item.radius_meters.toLocaleString("id-ID")} m · Versi {item.generation} · {item.status === "completed" ? "Selesai" : item.status === "cancelled" ? "Dibatalkan" : item.processing?.state === "paused" ? "Dijeda" : item.status === "failed" ? "Terhenti" : "Belum selesai"}{item.generation === check.data.latest_run.generation ? " · Terbaru" : ""}</option>)}</select></label>
    </fieldset>
    {failed && <p role="alert" className="text-sm text-red-700">Pilihan sumber belum dapat dimuat. <button type="button" className="font-semibold underline" onClick={() => { void batches.refetch(); if (batchId) void checks.refetch(); if (processId) void check.refetch(); }}>Coba lagi sumber data</button></p>}
  </div>;
}
