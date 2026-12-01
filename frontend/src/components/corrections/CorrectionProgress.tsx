import { PowerLoader } from "@/components/data/PowerLoader";
import { ProcessSteps } from "@/components/data/ProcessSteps";
import { usePermissions } from "@/hooks/usePermissions";
import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Pause, Play, XCircle } from "lucide-react";
import type { ApiError } from "@/lib/api";
import { buttonClass } from "@/lib/button";
import { correctionApi, type CorrectionCheck, type CorrectionRun } from "@/lib/corrections";
import type { CorrectionKind } from "@/lib/master";
import { useProcessMonitor } from "@/hooks/useProcessMonitor";
import { newestCheckpoint, progressLabel, progressPercent } from "@/lib/progress";

const revision = (value: CorrectionRun) => value.processing?.revision ?? 0;
const count = (value: number) => value.toLocaleString("id-ID");

export function CorrectionProgress({ kind, check, autoStart, onStarted, onBusyChange, showDetails = true }: {
  kind: CorrectionKind; check: CorrectionCheck; autoStart: boolean; onStarted: (runId: number) => void; onBusyChange?: (busy: boolean) => void; showDetails?: boolean;
}) {
  const { canWrite } = usePermissions();
  const client = useQueryClient();
  const generation = useRef(0);
  const autoStarted = useRef<number | null>(null);
  const pauseRecovery = useRef("");
  const request = useRef<Promise<CorrectionRun> | null>(null);
  const lastResultsRefresh = useRef(0);
  const resultsRefreshTimer = useRef<number | undefined>(undefined);
  const [live, setLive] = useState<CorrectionRun | null>(null);
  const [working, setWorking] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState("");
  const [waiting, setWaiting] = useState({ revision: 0, seconds: 0 });
  const runId = check.latest_run.id;
  const run = newestCheckpoint(check.latest_run, live?.id === runId ? live : check.latest_run, revision);
  const progress = run.processing;
  const cancelled = run.status === "cancelled";
  const pausePending = stopping || run.pause_requested === true || run.activity?.operation === "pausing";
  const cancellationPending = cancelling || run.cancellation_requested === true || run.activity?.operation === "cancelling";
  const { mutateAsync: resume } = useMutation({ mutationFn: () => correctionApi.resume(kind, check.process_id, runId), retry: false });
  const { mutateAsync: advance } = useMutation({ mutationFn: (value: CorrectionRun) => correctionApi.advance(kind, check.process_id, value), retry: false });
  const { mutateAsync: stop } = useMutation({ mutationFn: () => correctionApi.pause(kind, check.process_id, runId), retry: false });
  const { mutateAsync: cancelRun } = useMutation({ mutationFn: () => correctionApi.cancel(kind, check.process_id, runId), retry: false });
  const publish = useCallback(async (result: CorrectionRun, refresh = true) => {
    setLive((old) => newestCheckpoint(old, result, revision));
    const key = ["corrections", kind, "check", check.process_id];
    client.setQueryData<CorrectionCheck>(key, (old) => old && old.latest_run.id === result.id && newestCheckpoint(old.latest_run, result, revision) === result ? {
      ...old, status: result.status, latest_run: result,
      current_generation: result.status === "completed" ? result.generation : old.current_generation,
      runs: old.runs.map((item) => item.id === result.id ? result : item),
    } : old);
    if (refresh) {
      const force = result.status === "completed" || result.processing?.state !== "running";
      const refreshResults = () => {
        resultsRefreshTimer.current = undefined;
        lastResultsRefresh.current = Date.now();
        if (result.status === "completed") {
          void client.invalidateQueries({ queryKey: ["corrections", kind] });
        } else {
          void client.invalidateQueries({ queryKey: key }, { cancelRefetch: force });
          for (const section of ["rows", "summary", "detail"]) {
            void client.invalidateQueries({ queryKey: ["corrections", kind, section] }, { cancelRefetch: force });
          }
        }
        for (const section of ["correction-map-rows", "correction-map-candidates", "correction-map-summary"]) {
          void client.invalidateQueries({ queryKey: [section, kind, check.process_id], predicate: (query) => force || (section === "correction-map-rows" ? (query.queryKey[3] as { generation?: number })?.generation : query.queryKey[3]) === result.generation }, { cancelRefetch: force });
        }
      };
      const remaining = 3000 - (Date.now() - lastResultsRefresh.current);
      if (force || remaining <= 0) {
        window.clearTimeout(resultsRefreshTimer.current);
        refreshResults();
      } else if (resultsRefreshTimer.current === undefined) {
        resultsRefreshTimer.current = window.setTimeout(refreshResults, remaining);
      }
    }
  }, [client, kind, check.process_id]);
  useEffect(() => () => window.clearTimeout(resultsRefreshTimer.current), []);
  const serverActive = run.activity?.active === true;
  useEffect(() => {
    if (!canWrite || !run.pause_requested || serverActive || cancellationPending || cancelled) return;
    const checkpoint = `${runId}:${revision(run)}`;
    if (pauseRecovery.current === checkpoint) return;
    pauseRecovery.current = checkpoint;
    // The active request can finish just before it sees the pause intent, or
    // disconnect before saving it. Finalize that acknowledged pause separately.
    void stop().then((result) => publish(result)).catch((cause: ApiError) => setError(cause.message ?? "Status jeda belum dapat disimpan. Coba kembali."));
  }, [canWrite, run, runId, serverActive, cancellationPending, cancelled, stop, publish]);
  const monitor = useProcessMonitor({ queryKey: ["process-monitor", "correction", check.process_id, runId],
    queryFn: () => correctionApi.progress(kind, check.process_id), checkpoint: run, revision,
    enabled: !!progress && ((!cancelled && progress.state !== "ready") || serverActive), publish });
  const start = useCallback(async () => {
    if (cancelled || cancellationPending || pausePending) return;
    autoStarted.current = runId;
    const token = ++generation.current;
    setWorking(true); setError(""); onStarted(runId);
    try {
      request.current = resume();
      let checkpoint = await request.current;
      await publish(checkpoint);
      while (generation.current === token && checkpoint.processing?.state === "running") {
        try {
          request.current = advance(checkpoint);
          checkpoint = await request.current;
        } catch (cause) {
          if ((cause as ApiError).status !== 409) throw cause;
          checkpoint = await correctionApi.progress(kind, check.process_id);
          await publish(checkpoint);
          if (checkpoint.activity?.active || checkpoint.processing?.state !== "running") break;
          continue;
        }
        await publish(checkpoint);
      }
    } catch (cause) {
      if (generation.current === token) {
        if ((cause as ApiError).status === 409) {
          try { await publish(await correctionApi.progress(kind, check.process_id)); return; } catch { /* Preserve the original error if monitoring also fails. */ }
        }
        setError((cause as ApiError).message ?? "Proses terputus. Lanjutkan dari hasil tersimpan.");
        void client.invalidateQueries({ queryKey: ["corrections", kind, "check", check.process_id] });
      }
    } finally { if (generation.current === token) setWorking(false); }
  }, [resume, advance, publish, onStarted, runId, client, kind, check.process_id, cancelled, cancellationPending, pausePending]);
  useEffect(() => {
    const timer = canWrite && autoStart && progress?.state === "running" && autoStarted.current !== runId ? window.setTimeout(() => { autoStarted.current = runId; void start(); }, 0) : undefined;
    return () => window.clearTimeout(timer);
  }, [canWrite, autoStart, start, runId, progress?.state]);
  useEffect(() => () => { generation.current += 1; }, [runId]);
  const busy = working || pausePending || cancelling || serverActive;
  useEffect(() => { onBusyChange?.(busy); return () => onBusyChange?.(false); }, [busy, onBusyChange]);
  useEffect(() => {
    if (!busy) return;
    const started = serverActive && run.activity?.started_at ? Date.parse(`${run.activity.started_at}Z`) : Date.now();
    const revision = progress?.revision ?? 0;
    const timer = window.setInterval(() => setWaiting({ revision, seconds: Math.floor((Date.now() - started) / 1000) }), 1000);
    return () => window.clearInterval(timer);
  }, [busy, progress?.revision, serverActive, run.activity?.started_at]);
  const pause = async () => {
    generation.current += 1; setWorking(false); setStopping(true); setError("");
    try { await publish(await stop()); }
    catch (cause) { setError((cause as ApiError).message ?? "Status jeda belum dapat dikonfirmasi. Muat ulang pemeriksaan."); }
    finally { setStopping(false); }
  };
  const cancel = async () => {
    if (!window.confirm("Batalkan pemeriksaan versi ini? Pemeriksaan akan dihentikan dan tidak dapat dilanjutkan. Data sumber serta hasil yang sudah tersimpan tetap tersedia untuk ditinjau. Jalankan pemeriksaan lagi untuk membuat versi baru.")) return;
    generation.current += 1; setWorking(false); setStopping(false); setCancelling(true); setError("");
    try { await publish(await cancelRun()); }
    catch (cause) {
      setError((cause as ApiError).message ?? "Pembatalan belum dapat dikonfirmasi. Coba kembali.");
      try { const current = await correctionApi.progress(kind, check.process_id); await publish(current); if (current.status === "cancelled") setError(""); } catch { /* Keep the cancellation error visible if monitoring also fails. */ }
    } finally { setCancelling(false); }
  };
  if (!progress || !showDetails) return null;
  const ready = progress.state === "ready";
  const preparation = progress.preparation;
  const percent = progressPercent(progress.processed_rows, progress.validated_rows, progress.total_rows, ready,
    preparation?.reused ? 0 : preparation?.work_done ?? 0, preparation?.reused ? 0 : preparation?.work_total ?? 0);
  const stages = { preparing: "Menyiapkan master dan pengecualian PDPJ", matching: "Memeriksa benturan dan menyimpan kandidat", validating: "Memvalidasi hasil dan bukti kandidat tersimpan", publishing: "Menyimpan penyelesaian pemeriksaan", done: "Pemeriksaan koreksi selesai" };
  const preparationStages = { reading: "Membaca master dan menyimpan identitas", reserving: "Mencadangkan IDPEL PDPJ", materializing: "Menyimpan master gabungan dan master sisa", observations: "Menyimpan indeks seluruh observasi koordinat", ready: "Persiapan master selesai" };
  const stageLabel = progress.stage === "preparing" && preparation ? preparationStages[preparation.phase] : stages[progress.stage];
  const seconds = Math.floor(progress.elapsed_seconds) + (busy && waiting.revision === progress.revision ? waiting.seconds : 0);
  const completedInStage = progress.stage === "matching" ? progress.processed_rows : progress.stage === "validating" ? progress.validated_rows : 0;
  const stageSeconds = (progress.stage_elapsed_seconds ?? 0) + (busy && waiting.revision === progress.revision ? waiting.seconds : 0);
  const timedRows = progress.stage_timed_rows ?? 0;
  const remaining = completedInStage > 0 && timedRows > 0 && stageSeconds > 0
    ? Math.ceil((progress.total_rows - completedInStage) * stageSeconds / timedRows) : null;
  return <section aria-label="Progres pemeriksaan koreksi" aria-busy={busy} className={"geo-process " + (ready ? "geo-process-compact" : "")}>
    <p className="text-xs font-semibold">Pemeriksaan #{check.process_id} · Versi {run.generation} · Radius {count(run.radius_meters)} m · Seluruh berkas</p>
    <div className="flex flex-wrap items-start justify-between gap-3"><div><h2 className="flex items-center gap-2 text-sm font-semibold">{cancelled ? <XCircle size={18} className="text-red-700" /> : busy ? <PowerLoader size={18} /> : ready ? <CheckCircle2 size={18} className="text-green-700" /> : <Pause size={18} />}{cancelled ? "Pemeriksaan dibatalkan" : cancellationPending ? "Membatalkan pemeriksaan…" : stageLabel}</h2><p role="status" className="mt-1 text-xs">{cancelled ? "Pemeriksaan dihentikan. Data sumber dan hasil tersimpan tetap tersedia; versi ini hanya dapat ditinjau." : cancellationPending ? "Menunggu bagian aktif berhenti. Pemeriksaan tidak akan dilanjutkan." : stopping ? "Mengirim permintaan jeda…" : pausePending ? "Permintaan jeda diterima. Menyimpan pekerjaan aktif sebelum berhenti…" : ready ? "Seluruh hasil dan validasi akhir telah tersimpan" : working || serverActive ? "Pemeriksaan berjalan · hasil disimpan bertahap" : progress.state === "failed" || error ? "Proses terhenti · hasil tersimpan dapat dilanjutkan" : progress.state === "running" ? "Menunggu dilanjutkan dari hasil tersimpan" : "Proses dijeda · siap dilanjutkan"}</p></div>
      {canWrite && !ready && !cancelled && <div className="flex flex-wrap gap-2">{working || serverActive || pausePending ? <button type="button" onClick={() => void pause()} disabled={pausePending || cancellationPending} className={buttonClass.secondary}><Pause size={16} />Hentikan sementara koreksi</button> : <button type="button" disabled={pausePending || cancellationPending || monitor.isError} onClick={() => void start()} className={buttonClass.primary}>{stopping ? <PowerLoader size={16} /> : <Play size={16} />}{stopping ? "Menyimpan bagian aktif…" : "Lanjutkan pemeriksaan koreksi"}</button>}<button type="button" disabled={cancelling || run.activity?.operation === "cancelling"} onClick={() => void cancel()} className={buttonClass.danger}>{cancellationPending ? <PowerLoader size={16} /> : <XCircle size={16} />}{cancellationPending ? "Membatalkan pemeriksaan…" : "Batalkan pemeriksaan"}</button></div>}
    </div>
    <details open={!ready} className="geo-progress-details"><summary className="text-xs font-medium">{ready ? "Detail pemeriksaan selesai" : "Detail progres pemeriksaan"}</summary>
    <ProcessSteps steps={["Siapkan sumber", "Cari kandidat", "Validasi hasil", "Simpan hasil", "Selesai"]} active={Math.max(0, ["preparing", "matching", "validating", "publishing", "done"].indexOf(progress.stage))} status={cancelled ? "cancelled" : cancellationPending ? "cancelling" : ready ? "completed" : progress.state === "failed" || error ? "failed" : busy ? "running" : "paused"} />
    <div className="flex items-center gap-3"><progress aria-label="Kemajuan keseluruhan pemeriksaan koreksi" value={percent} max={100} className="h-1.5 min-w-0 flex-1" /><span className="text-sm font-semibold">{progressLabel(percent)}</span></div>


    {busy && <p className="text-xs text-ui-muted">{progress.stage === "preparing" ? "Menyiapkan sumber master yang dipilih…" : progress.stage === "validating" ? "Memeriksa dan menyimpan validasi akhir bagian aktif…" : "Memproses dan menyimpan bagian aktif…"} Angka berikut menunjukkan hasil yang sudah tersimpan.</p>}
    <dl className="geo-process-stats"><div><dt className="font-semibold">Baris koreksi tersimpan</dt><dd aria-live="polite">{count(progress.processed_rows)} / {count(progress.total_rows)} baris</dd></div><div><dt className="font-semibold">Validasi akhir tersimpan</dt><dd aria-live="polite">{count(progress.validated_rows)} / {count(progress.total_rows)} baris</dd>{["preparing", "matching"].includes(progress.stage) && <p className="mt-1 text-ui-muted">Dimulai setelah pemeriksaan seluruh baris selesai.</p>}</div><div><dt className="font-semibold">Baris sumber terakhir tersimpan</dt><dd>{progress.last_row_number === null ? "Belum ada" : count(progress.last_row_number)}</dd></div><div><dt className="font-semibold">Durasi pemrosesan</dt><dd>{Math.floor(seconds / 60)} menit {seconds % 60} detik</dd></div></dl>
    {preparation && <details className="rounded-md border border-ui-border p-3"><summary className="text-xs font-medium">Detail persiapan master</summary><div aria-label="Progres persiapan master" className="space-y-3 rounded-lg border-0 bg-slate-50 p-3 text-xs text-blue-950"><p className="font-semibold">{preparation.reused ? "Snapshot master yang sesuai digunakan kembali" : preparationStages[preparation.phase]}</p>{preparation.source_total !== undefined && <><dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3"><div><dt className="font-semibold">Baris master dibaca dan tersimpan</dt><dd aria-live="polite">{count(preparation.source_rows ?? 0)} / {count(preparation.source_total)} baris</dd></div><div><dt className="font-semibold">IDPEL unik ditemukan</dt><dd>{count(preparation.unique_rows ?? 0)}</dd></div><div><dt className="font-semibold">Normalisasi tersimpan dipakai ulang</dt><dd>{count(preparation.cached_rows ?? 0)} baris</dd></div><div><dt className="font-semibold">Baris PDPJ diperiksa untuk pengecualian</dt><dd>{count(preparation.pdpj_rows ?? 0)} / {count(preparation.pdpj_total ?? 0)} baris</dd></div><div><dt className="font-semibold">Master gabungan tersimpan</dt><dd>{count(preparation.materialized_rows ?? 0)} / {count(preparation.unique_rows ?? 0)} baris</dd></div><div><dt className="font-semibold">Master sisa tersedia</dt><dd>{count(preparation.eligible_rows ?? 0)} baris · {count(preparation.excluded_rows ?? 0)} dikecualikan</dd></div></dl>{preparation.phase === "reading" && <p className="break-words">Berkas {Math.min((preparation.file_index ?? 0) + 1, preparation.file_count ?? 0)} / {preparation.file_count}: {preparation.current_file}</p>}</>}{preparation.observation_source_total !== undefined && <p aria-live="polite">Observasi sumber diperiksa: {count(preparation.observation_source_rows ?? 0)} / {count(preparation.observation_source_total)} baris · Koordinat kandidat tersimpan: {count(preparation.observation_rows ?? 0)}</p>}<p>Persentase mencakup baris persiapan master, pemeriksaan koreksi, dan validasi akhir. Data persiapan disimpan per bagian dan dapat dilanjutkan.</p></div></details>}
    <details><summary className="text-xs">Informasi penyimpanan dan pembaruan</summary><p className="text-xs text-ui-muted">Pembaruan terakhir: {new Date(`${progress.updated_at}Z`).toLocaleString("id-ID")}. {cancelled ? "Pemeriksaan dibatalkan. Hasil tersimpan hanya dapat ditinjau dan versi ini tidak dapat dilanjutkan." : ready ? "Hasil pemeriksaan ini siap ditinjau." : "Kandidat dan bukti disimpan per bagian. Setelah halaman ditutup atau koneksi terputus, lanjutkan pemeriksaan yang sama dari posisi tersimpan. Tabel tetap menampilkan versi hasil yang telah selesai."}</p></details>
    </details>
    {cancelled && <p className="text-xs text-ui-muted">{progress.cancelled_by ? `Dibatalkan oleh ${progress.cancelled_by}. ` : ""}Gunakan Periksa ulang untuk membuat versi baru dari sumber yang sama.</p>}
    {!ready && !cancelled && !cancellationPending && <p aria-label="Estimasi waktu tahap koreksi" className="text-xs text-ui-muted">{remaining === null ? "Estimasi sisa tahap: belum cukup data, menunggu bagian tahap ini tersimpan." : `Perkiraan waktu kerja tersisa pada tahap ini: ${Math.floor(remaining / 60)} menit ${remaining % 60} detik. Perkiraan dapat berubah sesuai jumlah kandidat dan beban server; waktu jeda tidak dihitung.`}</p>}
    {monitor.isError && <p role="alert" className="text-sm text-amber-900">Status server belum dapat dipastikan. Memeriksa ulang sebelum melanjutkan.</p>}
    {(error || progress.error) && <p role="alert" className="text-sm text-red-700">{error || progress.error}</p>}
  </section>;
}
