import { PowerLoader } from "@/components/data/PowerLoader";
import type { MetricTone } from "@/components/data/MetricCard";
import { StatStrip } from "@/components/data/StatStrip";
import { ChartNoAxesCombined } from "lucide-react";
import { SectionHeading } from "@/components/layout/WorkspaceHeader";
import type { MapRadiusSummary as RadiusSummary } from "@/lib/corrections";

export function MapRadiusSummary({ data, loading, failed, onRetry, sourceLabel }: {
  data: RadiusSummary | undefined; loading: boolean; failed: boolean; onRetry: () => void; sourceLabel?: string;
}) {
  return <section aria-label="Ringkasan radius peta" aria-busy={loading} className="geo-panel geo-map-radius space-y-3 p-4">
    <div className="flex flex-wrap items-start justify-between gap-3"><SectionHeading icon={ChartNoAxesCombined} title="Ringkasan hasil koreksi" description={sourceLabel ?? "Jumlah target pada sumber aktif, sebelum pencarian dan filter status tabel."} />{loading && <span role="status" className="flex items-center gap-2 text-xs text-ui-muted"><PowerLoader size={16} />Memperbarui jumlah…</span>}</div>
    {failed ? <p role="alert" className="text-sm text-red-700">Ringkasan radius belum dapat dimuat. <button className="underline" onClick={onRetry}>Coba lagi ringkasan radius</button></p> : !data ? <p role="status" className="text-sm">Memuat hitungan dari hasil koreksi tersimpan…</p> : <>
      <p className="text-xs font-semibold">Radius {data.radius_meters.toLocaleString("id-ID")} m · Versi {data.generation} · Seluruh berkas</p>
      {data.partial && <p role="status" className="text-xs text-amber-900">Hasil sementara: {data.saved_rows.toLocaleString("id-ID")} dari {data.total_rows.toLocaleString("id-ID")} baris tersimpan. Baris belum diperiksa tidak dihitung sebagai tanpa kandidat.</p>}
      <StatStrip label="Jumlah target menurut hasil" items={[
          ["Total baris", data.total_rows, "primary"], ["Baris tersimpan", data.saved_rows, "neutral"],
          ["Baris dengan kandidat", data.matched, "success"], ["Baris tanpa kandidat", data.no_candidates, "warning"],
          ["Belum diperiksa", data.not_checked, "neutral"], ["Benturan PDPJ", data.pdpj_conflicts, "danger"],
          ["Data bermasalah", data.invalid_data, "danger"], ["Koordinat belum lengkap", data.incomplete_coordinates, "warning"],
        ].map(([label, value, tone]) => ({ label: String(label), value: Number(value), tone: tone as MetricTone }))} />
      <p className="text-xs">Jumlah kandidat: {data.candidate_total.toLocaleString("id-ID")}. Satu baris dapat mempunyai lebih dari satu kandidat.</p>
      {(data.baseline.generation !== data.generation || data.baseline.radius_meters !== data.radius_meters) && <p aria-label="Perbandingan hasil radius" className="rounded-lg border border-blue-700 bg-blue-50 p-3 text-xs text-blue-950">Acuan tersimpan versi {data.baseline.generation}, radius {data.baseline.radius_meters} m: {data.baseline.no_candidates.toLocaleString("id-ID")} baris tanpa kandidat dan {data.baseline.matched.toLocaleString("id-ID")} baris dengan kandidat. Pada hasil radius {data.radius_meters} m, {data.newly_matched.toLocaleString("id-ID")} baris yang sebelumnya tanpa kandidat kini mendapat kandidat.{data.partial && " Perbandingan masih sementara sampai seluruh baris selesai diperiksa."}</p>}
    </>}
  </section>;
}
