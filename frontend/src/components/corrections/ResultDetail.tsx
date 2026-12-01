import { ArrowLeftRight, FileCheck2, Files, History, MapPin, UserRound, X } from "lucide-react";
import { InspectionDrawer } from "@/components/data/InspectionDrawer";
import { StatusBadge } from "@/components/data/StatusBadge";
import { DecisionHistory } from "@/components/corrections/DecisionHistory";
import { buttonClass } from "@/lib/button";
import { displayValue, masterFieldLabel, type CorrectionKind } from "@/lib/master";
import { localTime, resultStatus, type SavedResult } from "@/lib/results";

export function ResultDetail({ row, category, processId, generation, radius, onClose }: {
  row: SavedResult;
  category: CorrectionKind;
  processId: number;
  generation?: number;
  radius?: number;
  onClose: () => void;
}) {
  const fields = Array.from(new Set([...Object.keys(row.target_fields), ...Object.keys(row.choice?.candidate.fields ?? {})]))
    .filter((key) => !key.startsWith("_") && key !== "validation_errors");
  const sources = row.choice?.candidate.observations ?? [];
  const primaryKeys = ["idpel", "nama", "meter_ref", "nomor_meter_kwh", "nomor_meter_prepaid", "kode_gardu", "lat", "lon"];
  const primaryFields = primaryKeys.filter((key) => fields.includes(key));
  const additionalFields = fields.filter((key) => !primaryKeys.includes(key));
  const fieldComparison = (key: string) => {
    const target = displayValue(row.target_fields[key]);
    const candidate = displayValue(row.choice?.candidate.fields?.[key]);
    return <div key={key} className="geo-comparison-field">
      <dt>{masterFieldLabel(key)}</dt>
      <dd><span>{target}</span><span data-different={row.choice && target !== candidate || undefined}>{candidate}</span></dd>
    </div>;
  };
  return <InspectionDrawer label="Panel detail hasil koreksi" onClose={onClose}>{(close) => <section aria-label="Detail hasil koreksi" className="space-y-5">
      <header className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3"><span className="geo-drawer-emblem"><FileCheck2 size={22} /></span><div><p className="geo-drawer-eyebrow">Hasil rekonsiliasi</p><h2 className="text-base font-semibold">Detail hasil · Baris {row.row_number}</h2><p className="mt-1 text-xs text-ui-muted">Perbandingan target, sumber kandidat, dan riwayat pilihan.</p></div></div>
        <button type="button" onClick={close} aria-label="Tutup detail hasil" className={buttonClass.secondary}><X size={18} /></button>
      </header>
      <div className="geo-choice-card space-y-4 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2"><p className="geo-drawer-eyebrow">Ringkasan pilihan</p><StatusBadge tone={row.status === "selected" ? "success" : row.status === "cancelled" ? "warning" : "neutral"}>{resultStatus[row.status]}</StatusBadge></div>
        {row.choice ? <>
          <div><p className="font-mono text-lg font-semibold">{displayValue(row.choice.candidate.fields?.idpel)}</p><p className="mt-1 break-words text-ui-muted">{displayValue(row.choice.candidate.fields?.nama)}</p></div>
          <div className="geo-choice-metadata"><div><UserRound size={15} /><div><p className="text-xs text-ui-muted">Dipilih oleh</p><p className="mt-1 font-medium">{row.choice.actor}</p><p className="mt-1 text-xs text-ui-muted">{localTime(row.choice.created_at)}</p></div></div><div><MapPin size={15} /><div><p className="text-xs text-ui-muted">Jarak ke target</p><p className="mt-1 font-semibold">{row.choice.candidate.distance_meters == null ? "—" : `${row.choice.candidate.distance_meters.toLocaleString("id-ID", { maximumFractionDigits: 2 })} m`}</p><p className="mt-1 text-xs text-ui-muted">Versi pilihan {row.choice.generation} · Revisi {row.choice.revision}</p></div></div></div>
          {row.choice.candidate.automatic_selection?.mode === "complete" ? <div className="geo-choice-reason"><p className="text-amber-900">Pilihan otomatis · Identitas belum diverifikasi</p><details className="mt-2"><summary className="text-xs font-medium">Alasan dan referensi audit</summary><p className="mt-2 break-words text-xs">{row.choice.reason}</p></details></div> : <div className="geo-choice-reason"><p className="text-xs font-semibold text-ui-muted">Alasan pemilihan</p><p className="mt-1 break-words text-xs leading-relaxed">{row.choice.reason || "Pemilihan pertama"}</p></div>}
        </> : <p className="text-ui-muted">Belum ada pilihan kandidat yang disimpan.</p>}
      </div>
      <section aria-label="Perbandingan target dan kandidat">
        <h3 className="geo-detail-heading"><ArrowLeftRight size={17} />Perbandingan target dan kandidat</h3>
        <div className="geo-comparison-legend"><span>Target sebelum koreksi</span><span>Kandidat terpilih</span></div>
        <dl className="geo-comparison">{primaryFields.map(fieldComparison)}</dl>
        <p className="mt-3 text-xs text-ui-muted">Nilai kandidat yang berbeda dari target diberi latar hijau kebiruan.</p>
        {additionalFields.length > 0 && <details className="mt-4 border-t border-ui-border pt-3"><summary className="text-sm font-medium">Atribut lainnya ({additionalFields.length})</summary><dl className="geo-comparison mt-3">{additionalFields.map(fieldComparison)}</dl></details>}
      </section>
      <section aria-label="Sumber kandidat terpilih"><h3 className="geo-detail-heading"><Files size={17} />Sumber kandidat terpilih</h3>
        {sources.length ? <ul className="space-y-3">{sources.map((source, index) => <li key={index} className="rounded-lg border border-ui-border p-3 text-xs">
          <p className="break-words font-semibold">{source.filename}</p><p className="mt-1">{source.dataset_type.toUpperCase()} · Baris {source.row_number} · Periode {displayValue(source.fields.tglbaca)}</p>
          {source.source_sheet && <p className="mt-1 break-words">Sheet: {source.source_sheet}</p>}
        </li>)}</ul> : <p className="text-sm text-ui-muted">Belum ada sumber kandidat terpilih.</p>}
      </section>
      <div className="geo-detail-history"><p className="geo-detail-heading"><History size={17} />Jejak pemeriksaan</p><DecisionHistory kind={category} processId={processId} recordId={row.record_id} generation={generation} radius={radius} /></div>
    </section>}</InspectionDrawer>;
}
