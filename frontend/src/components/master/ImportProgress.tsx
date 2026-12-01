import { PowerLoader } from "@/components/data/PowerLoader";
import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Pause, Play, Trash2 } from "lucide-react";
import { ProcessSteps } from "@/components/data/ProcessSteps";
import { IMPORT_STEPS } from "@/lib/progress";
import { buttonClass } from "@/lib/button";
import type { ImportActivity } from "@/hooks/useUploadProgress";
import type { UploadProgressSnapshot } from "@/lib/upload-files";

const labels: Record<string, string> = {
  uploading: "Mengirim berkas ke server", "server-file": "Memeriksa dan menyimpan berkas asli",
  inspecting: "Memeriksa struktur berkas", archiving: "Menyalin berkas asli ke penyimpanan",
  registering: "Mencatat berkas dalam riwayat", preview: "Membaca pratinjau dan mendeteksi kolom",
  importing: "Membaca dan menyimpan baris sumber", preparing: "Menyiapkan impor dan akses database",
  reading: "Membaca dan menyimpan baris sumber", saving: "Menyelesaikan penyimpanan baris sumber",
  validating: "Memetakan kolom dan memvalidasi baris", finalizing: "Menyelesaikan penyimpanan hasil validasi",
};
const count = (value: number) => Math.round(value).toLocaleString("id-ID");
const bytes = (value: number) => value >= 1024 * 1024 ? `${(value / 1024 / 1024).toLocaleString("id-ID", { maximumFractionDigits: 1 })} MB` : `${(value / 1024).toLocaleString("id-ID", { maximumFractionDigits: 1 })} KB`;
const duration = (seconds: number) => seconds < 60 ? `${Math.ceil(seconds)} detik` : `${Math.floor(seconds / 60)} menit ${Math.ceil(seconds % 60)} detik`;

export function ImportProgress({ activity, snapshot, disconnected, onTogglePause, onCancel, controlBusy, controlError, mappingAction }: {
  activity: ImportActivity; snapshot?: UploadProgressSnapshot; disconnected: boolean;
  onTogglePause: () => void; onCancel: () => void; controlBusy: boolean; controlError: string | null;
  mappingAction?: { label: string; onClick: () => void; message: string };
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (activity.status !== "running" && activity.status !== "paused") return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [activity.status]);
  const serverPhase = activity.phase === "server-file" || activity.phase === "importing" || activity.phase === "validating";
  const lostConnection = serverPhase && disconnected;
  const matches = snapshot && snapshot.id === activity.id && snapshot.phase !== "waiting" && snapshot.status !== "completed"
    && (activity.phase !== "importing" || ["preparing", "reading", "saving"].includes(snapshot.phase))
    && (activity.phase !== "validating" || ["preparing", "validating", "finalizing"].includes(snapshot.phase));
  const live = serverPhase && matches ? snapshot : undefined;
  const phase = live?.phase ?? activity.phase;
  const processed = live?.processed ?? activity.processed;
  const total = live?.total ?? activity.total;
  const unit = live?.unit ?? activity.unit;
  const running = activity.status === "running" || activity.status === "paused";
  const paused = running && (activity.status === "paused" || live?.status === "paused");
  const resuming = paused && !activity.pauseRequested;
  const failed = activity.status === "failed";
  const cancelling = activity.status === "cancelling";
  const cancelled = activity.status === "cancelled";
  const awaitingMapping = activity.mode === "preview" && activity.status === "completed";
  const canCancel = !cancelled && (running || failed || awaitingMapping || cancelling);
  const phaseNow = paused ? live?.paused_at ? live.paused_at * 1000 : activity.pausedAt ?? now : now;
  const seconds = Math.max(0, (phaseNow - (live ? live.phase_started_at * 1000 : activity.phaseStartedAt + activity.phasePausedMs)) / 1000);
  const rate = seconds > 0 ? processed / seconds : 0;
  const percentage = total && total > 0 ? Math.min(100, processed / total * 100) : null;
  const stale = running && !paused && live && now - live.updated_at * 1000 > 10000;
  const eta = !paused && !activity.pauseRequested && !lostConnection && !stale && total && processed > 0 && processed < total && seconds >= 1 ? (total - processed) / rate : null;
  const activeStep = activity.mode === "preview" ? awaitingMapping ? 2 : activity.phase === "preview" ? 1 : 0
    : phase === "finalizing" ? 5 : activity.phase === "validating" ? 4 : 3;
  const stepStatus = cancelled ? "cancelled" : cancelling ? "cancelling" : failed ? "failed" : paused ? "paused" : awaitingMapping ? "waiting" : running ? "running" : "completed";
  const formatted = (value: number) => unit === "bytes" ? bytes(value) : `${count(value)} baris`;
  return <section aria-label="Progres impor data" aria-busy={running && !paused || cancelling} data-state={activity.status} className="geo-upload-progress">
    <div className="flex flex-wrap items-start justify-between gap-3"><div className="flex min-w-0 flex-1 items-start gap-3">
      {paused ? <Pause size={24} aria-hidden="true" className="shrink-0 text-amber-800" /> : running || cancelling ? <PowerLoader size={28} className="text-ui-primary" /> : failed ? <AlertCircle size={24} className="shrink-0 text-red-700" /> : cancelled ? <Trash2 size={24} className="shrink-0 text-ui-muted" /> : <CheckCircle2 size={24} className="shrink-0 text-green-700" />}
      <div className="min-w-0"><p className="mb-1 text-[10px] font-semibold uppercase tracking-widest text-ui-primary-text">Alur impor data</p><p role="status" className="text-sm font-semibold">{cancelled ? "Proses dibatalkan. Data dari proses ini sudah dihapus." : cancelling ? "Membatalkan proses dan menghapus data unggahan…" : failed ? "Proses terhenti. Silakan coba lagi." : !running ? activity.mode === "preview" ? "Pratinjau siap. Periksa pemetaan kolom, lalu simpan dan validasi." : "Impor selesai. Data sudah disimpan dan divalidasi." : resuming ? "Melanjutkan proses..." : paused ? "Proses dijeda. Klik Lanjutkan untuk meneruskan." : activity.pauseRequested ? "Jeda diminta. Menunggu bagian yang sedang dikerjakan selesai..." : labels[phase] ?? "Menyiapkan proses impor"}</p><p className="mt-1 break-words text-xs text-ui-muted">{activity.filename}</p>{running && activity.pauseRequested && <p className="mt-1 text-xs text-ui-muted">Tahap: {labels[phase] ?? phase}</p>}</div>
    </div><div className="flex flex-wrap gap-2">{running && <button type="button" onClick={onTogglePause} disabled={!activity.id || controlBusy || resuming} className={`${buttonClass.secondary} shrink-0`}>
      {controlBusy ? <PowerLoader size={16} /> : activity.pauseRequested ? <Play size={16} /> : <Pause size={16} />}{activity.pauseRequested ? "Lanjutkan" : "Jeda"}
    </button>}{canCancel && <button type="button" onClick={onCancel} disabled={!activity.id || controlBusy} className={buttonClass.danger}>{cancelling && controlBusy ? <PowerLoader size={16} /> : <Trash2 size={16} />}{cancelling && controlBusy ? "Membatalkan…" : "Batalkan proses"}</button>}</div>
    </div>
    {controlError && <p role="alert" className="text-xs text-red-700">{controlError}</p>}
    {running && <p className="text-xs text-ui-muted">Jeda diterapkan setelah pengiriman atau bagian proses saat ini selesai. Biarkan halaman ini terbuka selama proses dijeda.</p>}
    {awaitingMapping && mappingAction && <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950"><p className="max-w-2xl">{mappingAction.message}</p><button type="button" onClick={mappingAction.onClick} className={buttonClass.secondary}>{mappingAction.label}</button></div>}
    <ProcessSteps steps={IMPORT_STEPS} active={activeStep} status={stepStatus} label="Tahapan impor" activeAction={awaitingMapping ? mappingAction : undefined} />
    <details open={running || failed}><summary className="text-xs font-medium">Detail tahapan impor</summary>
    {running && <>
      {percentage !== null ? <div><div className="mb-1 flex justify-between gap-3 text-xs"><span>{formatted(processed)} dari {formatted(total!)}</span><span className="font-semibold">{percentage.toLocaleString("id-ID", { maximumFractionDigits: 1 })}% tahap ini</span></div><progress aria-label="Progres tahap impor" value={processed} max={total!} className="h-2 w-full overflow-hidden rounded-full accent-ui-primary" /></div>
        : <p className="text-xs font-medium">{processed > 0 ? `${formatted(processed)} sudah diproses. ` : ""}{phase === "reading" ? "Total baris diketahui setelah pembacaan sheet selesai." : "Menunggu hasil tahap ini dari proses yang berjalan."}</p>}
      <dl className="grid gap-3 text-xs sm:grid-cols-3">
        <div><dt className="text-ui-muted">Waktu sejak mulai</dt><dd className="mt-1 font-semibold">{duration(Math.max(0, (now - activity.startedAt) / 1000))}</dd></div>
        <div><dt className="text-ui-muted">Kecepatan tahap ini</dt><dd className="mt-1 font-semibold">{paused ? "Dijeda" : rate > 0 && !stale && !lostConnection ? `${unit === "bytes" ? bytes(rate) : `${rate.toLocaleString("id-ID", { maximumFractionDigits: 1 })} baris`}/detik` : "Mengukur..."}</dd></div>
        <div><dt className="text-ui-muted">Estimasi sisa tahap ini</dt><dd className="mt-1 font-semibold">{paused ? "Dijeda" : eta !== null ? `Sekitar ${duration(eta)}` : percentage === 100 ? "Menyelesaikan tahap ini" : "Belum dapat dihitung"}</dd></div>
      </dl>
      <p className="text-xs text-ui-muted">Persentase mengikuti byte terkirim atau baris yang diproses. Estimasi dihitung dari kecepatan aktual dan dapat berubah.</p>
      {(lostConnection || stale) && <p role="status" className="text-xs font-semibold text-amber-900">{lostConnection ? "Pembaruan progres belum tersambung. Mencoba menghubungkan kembali; proses belum dinyatakan selesai." : "Belum ada pembaruan baru dari server. Proses mungkin sedang membaca berkas atau menunggu database."}</p>}
    </>}
    </details>
  </section>;
}
