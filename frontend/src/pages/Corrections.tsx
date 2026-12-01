import { ImportCompletion } from "@/components/master/ImportCompletion";
import { PowerLoader } from "@/components/data/PowerLoader";
import { DetailRow } from "@/components/data/DetailRow";
import { StatusBadge } from "@/components/data/StatusBadge";
import { WorkspaceHeader, SectionHeading } from "@/components/layout/WorkspaceHeader";
import { usePermissions } from "@/hooks/usePermissions";
import { useDebouncedSearch } from "@/hooks/useDebouncedSearch";
import { SearchFeedback } from "@/components/data/SearchFeedback";
import { searchPreparing, searchRefreshInterval } from "@/lib/search";
import type { MetricTone } from "@/components/data/MetricCard";
import { StatStrip } from "@/components/data/StatStrip";
import { buttonClass } from "@/lib/button";
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, FolderUp, Pause, Plus, RefreshCw } from "lucide-react";
import { PreviewPagination } from "@/components/data/PreviewPagination";
import { MasterImport } from "@/components/master/MasterImport";
import { CorrectionProgress } from "@/components/corrections/CorrectionProgress";
import { CorrectionDetail } from "@/components/corrections/CorrectionDetail";
import type { ApiError } from "@/lib/api";
import { displayValue, type CorrectionKind, type ImportResult } from "@/lib/master";
import { CORRECTION_TYPES, correctionApi, identityLabel, mergeCheckProgress, searchLabel, type CorrectionCheck, type CorrectionFilter, type CorrectionRun, type CorrectionScope } from "@/lib/corrections";
import { useAppStore } from "@/store/app";
import { usePdpjUpdate } from "@/hooks/usePdpjUpdate";

const control = "min-w-0 rounded-lg border border-ui-border bg-white px-3 py-2 text-sm disabled:opacity-50";
const button = buttonClass.secondary;
const count = (value: number | undefined) => value === undefined ? "—" : value.toLocaleString("id-ID");

function CompletedDialog({ run, onClose }: { run: CorrectionRun; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { const element = dialog.current; element?.showModal(); return () => element?.close(); }, []);
  return <dialog ref={dialog} onCancel={onClose} aria-labelledby="correction-complete-title" className="fixed inset-0 m-auto w-[calc(100%_-_2rem)] max-w-md space-y-4 rounded-lg border border-ui-border bg-white p-6  backdrop:bg-black/50">
    <CheckCircle2 size={32} className="text-green-700" /><h2 id="correction-complete-title" className="text-lg font-semibold">Pemeriksaan koreksi selesai</h2>
    <p className="text-sm">Hasil versi {run.generation} untuk {count(run.total_targets)} baris sudah tersimpan. {count(run.matched_targets)} baris memiliki kandidat dalam radius {count(run.radius_meters)} m.</p>
    <p className="text-xs text-ui-muted">Selesai pemeriksaan belum berarti semua baris sudah dipilih kandidatnya. Tinjau ringkasan dan detail setiap baris.</p>
    <button type="button" onClick={onClose} className={button}>Lihat hasil pemeriksaan</button>
  </dialog>;
}

function CorrectionWorkspace({ kind }: { kind: CorrectionKind }) {
  const descriptor = CORRECTION_TYPES.find((item) => item.key === kind)!;
  const user = useAppStore((state) => state.user);
  const { canWrite } = usePermissions();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const actor = user?.username ?? "";
  const reviewChoice = Number(params.get("pdpj_review_id")) || null;
  const radiusChoice = params.get("radius_meters");
  const setDraft = (key: string, value: string) => {
    const next = new URLSearchParams(window.location.search);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
  };
  const [showImport, setShowImport] = useState(false);
  const [completedImport, setCompletedImport] = useState<number | null>(null);
  const [resumeId, setResumeId] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const deferredSearch = useDebouncedSearch(search);
  const [status, setStatus] = useState<CorrectionFilter>("all");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [recordId, setRecordId] = useState<number | null>(null);
  const [notice, setNotice] = useState("");
  const [processBusy, setProcessBusy] = useState(false);
  const [waitingRun, setWaitingRun] = useState<number | null>(null);
  const [autoRunId, setAutoRunId] = useState<number | null>(null);
  const [dismissedRun, setDismissedRun] = useState<number | null>(null);
  const requestedBatch = Number(params.get("batch_id")) || null;
  const requestedProcess = Number(params.get("process_id")) || null;
  const generation = Number(params.get("generation")) || undefined;

  const batches = useQuery({ queryKey: ["corrections", kind, "batches"], queryFn: () => correctionApi.batches(kind) });
  const batchId = requestedBatch ?? batches.data?.[0]?.id ?? null;
  const batch = batches.data?.find((item) => item.id === batchId);
  const readyPdpj = useQuery({ queryKey: ["pdpj", "ready-for-correction"], queryFn: correctionApi.readyPdpj });
  const checks = useQuery({ queryKey: ["corrections", kind, "checks", batchId], queryFn: ({ signal }) => correctionApi.checks(kind, batchId!, signal), enabled: batchId !== null });
  const processId = requestedProcess ?? checks.data?.[0]?.process_id ?? null;
  const check = useQuery({ queryKey: ["corrections", kind, "check", processId], queryFn: async ({ signal }) => {
    const response = await correctionApi.check(kind, processId!, signal);
    return mergeCheckProgress(queryClient.getQueryData<CorrectionCheck>(["corrections", kind, "check", processId]), response);
  }, enabled: processId !== null,
    refetchInterval: (query) => !query.state.data?.latest_run?.processing && ["queued", "running"].includes(query.state.data?.latest_run?.status ?? "") ? 1500 : false });
  const pdpjUpdate = usePdpjUpdate(kind, check.data);
  const restoring = batches.isPending || (!!batchId && checks.isPending) || (!!processId && check.isPending);
  const scopeReady = !restoring && !batches.isError && !checks.isError && !check.isError;
  useEffect(() => {
    if (batchId && processId && check.data?.process_id === processId && (requestedBatch !== batchId || requestedProcess !== processId)) {
      const next = new URLSearchParams(params);
      next.set("batch_id", String(batchId)); next.set("process_id", String(processId));
      setParams(next, { replace: true });
    }
  }, [batchId, processId, check.data?.process_id, requestedBatch, requestedProcess, params, setParams]);
  const activeGeneration = (generation ?? (check.data?.latest_run.processing ? check.data.latest_run.generation : check.data?.current_generation)) || undefined;
  const displayedRun = check.data?.runs.find((run) => run.generation === activeGeneration);
  const partialResults = !!displayedRun?.processing && displayedRun.status !== "completed";
  const candidateRadiusChoice = params.get("candidate_radius_meters");
  const candidateRadiusInput = candidateRadiusChoice ?? String(displayedRun?.radius_meters ?? "");
  const settledCandidateRadius = useDebouncedSearch(candidateRadiusInput);
  const filtersCandidates = displayedRun?.status === "completed" && candidateRadiusChoice !== null;
  const candidateRadius = Number(candidateRadiusInput);
  const validCandidateRadius = !filtersCandidates || (Number.isFinite(candidateRadius) && candidateRadius > 0 && candidateRadius <= displayedRun!.radius_meters);
  const candidateFilterReady = validCandidateRadius && (!filtersCandidates || candidateRadiusInput === settledCandidateRadius);
  const filterRadius = filtersCandidates && candidateFilterReady ? candidateRadius : undefined;
  const scope: CorrectionScope = { batch_id: batchId ?? undefined, process_id: processId ?? undefined, generation: activeGeneration, radius_meters: filterRadius };
  const summary = useQuery({ queryKey: ["corrections", kind, "summary", batchId, processId, activeGeneration, filterRadius], queryFn: () => correctionApi.summary(kind, scope), enabled: scopeReady && candidateFilterReady });
  const summaryData = candidateFilterReady ? summary.data : undefined;
  const records = useQuery({ queryKey: ["corrections", kind, "rows", batchId, processId, activeGeneration, filterRadius, deferredSearch, status, page, pageSize], queryFn: ({ signal }) => correctionApi.rows(kind, { ...scope, q: deferredSearch, status, skip: (page - 1) * pageSize, limit: pageSize }, signal), enabled: scopeReady && candidateFilterReady && search === deferredSearch, refetchInterval: searchRefreshInterval });
  const searchBusy = search !== deferredSearch || searchPreparing(records.data) || !candidateFilterReady;
  const saved = useQuery({ queryKey: ["corrections", kind, "batch", resumeId], queryFn: () => correctionApi.batch(kind, resumeId!), enabled: resumeId !== null });
  const reviewId = reviewChoice ?? check.data?.pdpj_review_id ?? (!restoring && !processId ? readyPdpj.data?.[0]?.review_id : null) ?? null;
  const radius = radiusChoice ?? (restoring ? "" : String(check.data?.latest_run.radius_meters ?? 100));
  const pending = check.data?.latest_run.status === "queued" || check.data?.latest_run.status === "running";
  const paused = check.data?.latest_run.processing?.state === "paused";
  const processingActive = processBusy || check.data?.latest_run.activity?.active === true;
  const savedPause = pending && paused && !processingActive && check.data?.latest_run.activity?.active === false;
  const sourceLocked = pending && !savedPause;
  const waitingToResume = !!check.data?.latest_run.processing && !paused && !processingActive;
  const newSource = check.data && reviewId !== check.data.pdpj_review_id;

  const awaitedRun = check.data?.runs.find((item) => item.id === waitingRun);
  const completed = awaitedRun?.status === "completed" && awaitedRun.id !== dismissedRun ? awaitedRun : null;
  useEffect(() => {
    if (awaitedRun?.status === "completed") {
      void queryClient.invalidateQueries({ queryKey: ["corrections", kind] });
    }
  }, [awaitedRun?.id, awaitedRun?.status, queryClient, kind]);

  const execute = useMutation<Awaited<ReturnType<typeof correctionApi.start>>, ApiError | Error, { requestKey: string; fresh: boolean }>({
    mutationFn: async ({ requestKey, fresh }) => {
      if (!batchId || !reviewId) throw new Error("Pilih berkas koreksi dan PDPJ yang selesai divalidasi.");
      const radiusMeters = Number(radius);
      if (!Number.isFinite(radiusMeters) || radiusMeters <= 0 || radiusMeters > 100000) throw new Error("Radius harus lebih dari 0 dan paling besar 100.000 meter.");
      if (!actor.trim()) throw new Error("Isi nama petugas untuk riwayat pemeriksaan.");
      const body = { request_key: requestKey, radius_meters: radiusMeters, actor: actor.trim(), incremental: true };
      return !fresh && check.data ? correctionApi.retry(kind, check.data.process_id, { ...body, latest_run_id: check.data.latest_run.id }) : correctionApi.start(kind, { ...body, batch_id: batchId, pdpj_review_id: reviewId });
    },
    onSuccess: (result) => {
      setParams({ batch_id: String(result.batch_id), process_id: String(result.process_id) });
      setWaitingRun(result.requested_run_id ?? null); setRecordId(null); setPage(1); setStatus("all"); setSearch(""); setNotice("");
      setAutoRunId(result.latest_run.processing?.state === "running" ? result.latest_run.id : null);
      void queryClient.invalidateQueries({ queryKey: ["corrections", kind] });
    },
  });
  const imported = (result: ImportResult, filename: string) => {
    setCompletedImport(result.batch_id);
    setParams({ batch_id: String(result.batch_id) }); setShowImport(false); setResumeId(null); setRecordId(null); setPage(1);
    setStatus("all"); setSearch("");
    setNotice(`${filename} tersimpan: ${count(result.rows)} baris. Jalankan pemeriksaan untuk menyiapkan hasil dan kandidat.`);
    void queryClient.invalidateQueries({ queryKey: ["corrections", kind] });
  };
  const changeBatch = (value: number) => {
    setParams({ batch_id: String(value) }); setRecordId(null); setPage(1); setStatus("all"); setSearch(""); setNotice("");
    setShowImport(false); setResumeId(null); setWaitingRun(null);
  };
  const failure = batches.isError || readyPdpj.isError || checks.isError || check.isError || summary.isError || records.isError;
  const formBlocked = !canWrite || check.data?.review_status === "finalized" || restoring || (!!processId && (check.isPending || check.isError)) || execute.isPending || batch?.status !== "completed" || !reviewId || !actor.trim();
  const newCheckBlocked = formBlocked || sourceLocked || processingActive;
  const upgradePaused = savedPause && check.data?.latest_run.candidate_policy === 1;
  const blocked = newSource || !check.data ? newCheckBlocked : formBlocked || (pending && !upgradePaused) || processingActive;
  return <div className="space-y-5 sm:space-y-6">
    <WorkspaceHeader icon={FolderUp} eyebrow={`Rekonsiliasi pelanggan / ${descriptor.label}`} title={"Data Koreksi"} description="Periksa benturan PDPJ dan temukan kandidat dari master yang tersedia." actions={<div className="flex gap-2"><button type="button" aria-label="Muat ulang data koreksi" onClick={() => { void queryClient.invalidateQueries({ queryKey: ["corrections", kind] }); void readyPdpj.refetch(); }} className={button}><RefreshCw size={16} /></button>{canWrite && <button type="button" disabled={showImport} onClick={() => { setShowImport(true); setResumeId(null); }} className={buttonClass.primary}><Plus size={16} />Unggah data koreksi</button>}</div>} />
    <nav aria-label="Kategori data koreksi" className="geo-tabs">{CORRECTION_TYPES.map((item) => <Link key={item.key} to={`/koreksi/${item.slug}`} aria-current={item.key === kind ? "page" : undefined} className={`${item.key === kind ? buttonClass.primary : button}`}>{item.label}</Link>)}<Link to="/koreksi/pemilihan-otomatis" className={button}>Pemilihan Otomatis</Link></nav>
    {notice && <p role="status" className="rounded-lg border border-green-700 bg-green-50 p-4 text-sm text-green-800">{notice}</p>}
    {failure && <p role="alert" className="flex gap-2 rounded-lg border border-red-700 bg-red-50 p-4 text-sm text-red-800"><AlertCircle size={18} />Data belum dapat dimuat. Periksa berkas/versi yang dipilih dan gunakan tombol muat ulang.</p>}
    {restoring && <p role="status" className="rounded-lg border border-ui-border bg-white p-4 text-sm">Memulihkan pemeriksaan dan progres tersimpan...</p>}
    {completedImport !== null && completedImport === batchId && !showImport && <ImportCompletion />}
    {canWrite && showImport && (resumeId !== null && saved.isPending ? <p role="status" className="text-sm">Memuat mapping berkas…</p> : saved.isError ? <p role="alert" className="text-sm text-red-700">Mapping tidak dapat dimuat.</p> : <MasterImport key={resumeId ?? "new"} kind={kind} saved={resumeId !== null ? saved.data : undefined} onSaved={imported} onCancel={() => { setShowImport(false); setResumeId(null); }} onDiscard={() => { setShowImport(false); setResumeId(null); setCompletedImport(null); setNotice(""); setParams({}); setRecordId(null); setPage(1); }} />)}
    <section className="geo-context space-y-3"><SectionHeading icon={FolderUp} title="Sumber dan pengaturan pemeriksaan" />
      <fieldset disabled={showImport || execute.isPending || restoring || !scopeReady} aria-busy={restoring} className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2"><label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Berkas koreksi<select aria-label="Berkas koreksi" value={batchId ?? ""} onChange={(event) => changeBatch(Number(event.target.value))} className={control}><option value="" disabled>Pilih berkas {descriptor.label}</option>{batches.data?.map((item) => <option key={item.id} value={item.id}>{item.filename} · {count(item.total_rows)} baris{item.status !== "completed" ? " · Menunggu mapping" : ""}</option>)}</select></label><label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">PDPJ selesai divalidasi<select aria-label="PDPJ selesai divalidasi" value={reviewId ?? ""} onChange={(event) => setDraft("pdpj_review_id", event.target.value)} disabled={!canWrite || sourceLocked || processingActive || execute.isPending} className={control}><option value="">Pilih PDPJ sebagai acuan pengecualian master</option>{check.data && !readyPdpj.data?.some((item) => item.review_id === check.data.pdpj_review_id) && <option value={check.data.pdpj_review_id}>PDPJ tersimpan pada pemeriksaan ini · #{check.data.pdpj_review_id}</option>}{readyPdpj.data?.map((item) => <option key={item.review_id} value={item.review_id}>{item.filename} · Pemeriksaan #{item.review_id} · {item.completed_by}{item.publication ? ` (versi ${item.publication.version}, ${count(item.publication.row_count)}/${count(item.publication.total_rows)} baris)` : ""}</option>)}</select></label></div>
      {!readyPdpj.isPending && !readyPdpj.data?.length && !check.data && <p className="rounded-lg border border-amber-700 bg-amber-50 p-3 text-xs text-amber-900">Selesaikan pemeriksaan melalui <Link to="/pdpj" className="font-semibold underline">Data PDPJ</Link> sebelum menjalankan koreksi.</p>}
      {batch && batch.status !== "completed" && <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-700 bg-amber-50 p-3 text-xs text-amber-900"><p>Berkas menunggu konfirmasi mapping.</p>{canWrite && <button type="button" onClick={() => { setResumeId(batch.id); setShowImport(true); }} className={button}>Lanjutkan mapping koreksi</button>}</div>}
      {canWrite && <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3"><label className="flex flex-col gap-1.5 text-xs font-semibold">Petugas untuk riwayat<input aria-label="Petugas untuk riwayat" value={actor} readOnly maxLength={80} className={control} placeholder="Petugas dari akun aktif" /></label><label className="flex flex-col gap-1.5 text-xs font-semibold">Radius pemeriksaan (meter)<input aria-label="Radius pemeriksaan (meter)" type="number" min="0.01" max="100000" step="any" value={radius} onChange={(event) => setDraft("radius_meters", event.target.value)} disabled={!canWrite || sourceLocked || processingActive || execute.isPending} className={control} /></label><div className="flex flex-wrap items-end gap-2"><button type="button" onClick={() => execute.mutate({ requestKey: crypto.randomUUID(), fresh: !check.data || !!newSource })} disabled={blocked} className={buttonClass.primary}>{execute.isPending || (pending && processingActive && !newSource) ? <PowerLoader size={16} /> : paused && !newSource ? <Pause size={16} /> : <CheckCircle2 size={16} />}{restoring ? "Memulihkan pemeriksaan..." : execute.isPending ? "Menyiapkan pemeriksaan..." : upgradePaused && !newSource ? "Periksa ulang dengan seluruh observasi": pending && !newSource ? paused ? "Pemeriksaan dijeda" : waitingToResume ? "Menunggu dilanjutkan" : "Pemeriksaan berjalan…" : check.data && !newSource ? "Periksa ulang" : "Jalankan pemeriksaan"}</button>{check.data && <button type="button" disabled={newCheckBlocked} onClick={() => execute.mutate({ requestKey: crypto.randomUUID(), fresh: true })} className={button}>Pemeriksaan baru</button>}</div></div>}
      {savedPause && <p role="status" className="rounded-lg border border-blue-700 bg-blue-50 p-3 text-xs text-blue-950">Pemeriksaan lama sudah dijeda dan hasilnya tersimpan. Pilih versi PDPJ lain lalu jalankan pemeriksaan baru, atau gunakan tombol Pemeriksaan baru. Hasil dan pilihan kandidat lama tetap tersimpan. Untuk melanjutkan proses lama, gunakan panel progres.</p>}
      {check.data && <p className="text-xs text-ui-muted">Pemeriksaan tersimpan menggunakan PDPJ #{check.data.pdpj_review_id}. Periksa ulang mempertahankan sumber tersebut dan seluruh riwayat kandidat. Pilih PDPJ lain untuk membuat pemeriksaan baru.</p>}
      {execute.error && <p role="alert" className="text-sm text-red-700">{execute.error.message}</p>}
      {pending && !check.data?.latest_run.processing && <p role="status" className="rounded-lg border border-amber-700 bg-amber-50 p-3 text-xs text-amber-900">{check.data?.latest_run.status === "queued" ? "Pemeriksaan menunggu giliran pemrosesan." : "Pemeriksaan sedang diproses."} Popup selesai muncul setelah hasil tersimpan.{!!check.data?.current_generation && ` Tabel sementara menampilkan hasil versi ${check.data.current_generation}.`}</p>}
      {execute.isPending && <p role="status" className="rounded-lg border border-amber-700 bg-amber-50 p-3 text-xs text-amber-900">Menyiapkan pemeriksaan. Pemrosesan lokal data besar dapat memerlukan beberapa menit. Tunggu sampai hasil tersimpan.</p>}
      {check.data?.latest_run.status === "failed" && <p role="alert" className="rounded-lg border border-red-700 bg-red-50 p-3 text-sm text-red-800">{check.data.latest_run.failure_code === "worker_unavailable" ? "Pemeriksaan belum berjalan karena layanan antrean tidak tersedia. Pengelola perlu menjalankan Redis dan worker, atau mengaktifkan pemrosesan lokal. Setelah itu, klik Periksa ulang." : "Pemeriksaan gagal. Klik Periksa ulang. Jika masih gagal, hubungi pengelola untuk memeriksa log server."} Hasil pemeriksaan sebelumnya tetap tersimpan.</p>}
      </fieldset>
    </section>
    {check.data?.latest_run.processing && <CorrectionProgress key={`progress-${check.data.process_id}-${check.data.latest_run.id}`} kind={kind} check={check.data} autoStart={autoRunId === check.data.latest_run.id} onStarted={setWaitingRun} onBusyChange={setProcessBusy} />}
    {pdpjUpdate.update && <section aria-label="Pembaruan versi PDPJ" className="space-y-3 rounded-lg border border-amber-700 bg-amber-50 p-4 text-sm text-amber-950"><p>Versi PDPJ yang lebih baru tersedia: {pdpjUpdate.update.publication?.version ?? "terbaru"} (pemeriksaan #{pdpjUpdate.update.review_id}). Pemeriksaan ini tetap menggunakan PDPJ #{check.data?.pdpj_review_id}. Pilih versi terbaru di atas untuk membuat pemeriksaan baru; hasil dan keputusan sebelumnya tetap tersimpan.</p>{pdpjUpdate.pending && <p role="status">Memeriksa benturan pilihan dengan PDPJ terbaru. Progres pemeriksaan tetap tersedia.</p>}{pdpjUpdate.error && <p role="alert">Benturan PDPJ terbaru belum dapat diperiksa. <button type="button" onClick={pdpjUpdate.retry} className="font-semibold underline">Coba lagi pemeriksaan benturan</button></p>}{pdpjUpdate.update.conflicts.length > 0 && <><p role="alert" className="font-semibold">{count(pdpjUpdate.update.conflicts.length)} keputusan koreksi berbenturan dengan hasil PDPJ terbaru dan perlu ditinjau ulang.</p><div className="flex flex-wrap gap-2">{pdpjUpdate.update.conflicts.map((item) => <button key={item.record_id} type="button" onClick={() => setRecordId(item.record_id)} className={button}>Tinjau data #{item.record_id}</button>)}</div></>}</section>}
    {check.data && <p className="rounded-lg border border-blue-700 bg-blue-50 p-3 text-xs text-blue-950">{displayedRun?.candidate_policy === 2 ? "Pemeriksaan ini mencari seluruh observasi PR/PC dan DIL. Satu IDPEL ditampilkan sekali dengan observasi terdekat beserta sumbernya." : "Pemeriksaan ini menggunakan satu koordinat acuan per IDPEL. Melanjutkan proses tetap memakai aturan yang sama. Untuk seluruh observasi PR/PC dan DIL, jeda proses lalu pilih Periksa ulang; versi baru dimulai dari baris pertama. Hasil dan pilihan sebelumnya tetap tersimpan."}</p>}
    {check.data?.review_status === "finalized" && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-900">Peninjauan sudah selesai. Pemeriksaan ulang terkunci; admin dapat membuka kembali melalui Peninjauan hasil di Peta Koreksi atau Hasil Koreksi.</p>}
    {partialResults && <p role="status" className="rounded-lg border border-amber-700 bg-amber-50 p-3 text-xs text-amber-900">{displayedRun?.status === "cancelled" ? "Pemeriksaan dibatalkan. Menampilkan hasil sebagian" : "Menampilkan hasil sementara"} versi {activeGeneration} yang sudah tersimpan. Baris yang belum diproses tetap berstatus Belum diperiksa. Validasi akhir belum selesai.</p>}
    <section aria-label={`Ringkasan ${descriptor.label}`} ><StatStrip label="Hasil pemeriksaan koreksi" items={[
      ["Total baris", summaryData?.total_rows, "primary"], ["Kandidat ditemukan", summaryData?.matched, "success"], ["Tanpa kandidat dalam radius", summaryData?.no_candidates, "warning"], ["Benturan dengan PDPJ", summaryData?.pdpj_conflicts, "danger"],
      ["Koordinat belum lengkap", summaryData?.incomplete_coordinates, "warning"], ["Data perlu diperbaiki", summaryData?.invalid_data, "danger"], ["IDPEL ditemukan di master", summaryData?.identity_found, "success"], ["Belum diperiksa", summaryData?.not_checked, "primary"],
    ].map(([label, value, tone]) => ({ label: String(label), value: typeof value === "number" ? count(value) : "—", tone: tone as MetricTone }))} /></section>
    {scopeReady && processId && batchId && displayedRun?.status === "completed" && displayedRun.id === check.data?.latest_run.id && !pending && user?.role !== "auditor" && <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-ui-border bg-white p-4"><p className="text-xs text-ui-muted">Pilih kandidat terdekat dan ekspor XLSX melalui halaman Pemilihan Otomatis.</p><Link to={`/koreksi/pemilihan-otomatis?category=${kind}&batch_id=${batchId}&process_id=${processId}&generation=${displayedRun.generation}&radius_meters=${candidateRadiusInput}`} className={buttonClass.primary}>Buka Pemilihan Otomatis</Link></div>}
    <section className="geo-panel geo-data-panel space-y-4 p-4 sm:p-5">
      <div><SectionHeading icon={CheckCircle2} title={`Daftar ${descriptor.label}`} /><p className="mt-1 text-xs text-ui-muted">Kategori mengikuti berkas asal. Ringkasan menghitung seluruh baris pada berkas/versi terpilih, terpisah dari pencarian dan halaman tabel.{filterRadius !== undefined && ` Kandidat dan status menggunakan filter radius ${filterRadius.toLocaleString("id-ID")} m dari pemeriksaan tersimpan ${displayedRun?.radius_meters.toLocaleString("id-ID")} m.`}</p>{processId && displayedRun && (displayedRun.status === "completed" || (displayedRun.processing?.processed_rows ?? 0) > 0) ? <Link to={`/peta-koreksi?category=${kind}&batch_id=${batchId}&process_id=${processId}${activeGeneration ? `&generation=${activeGeneration}` : ""}${filterRadius !== undefined ? `&radius_meters=${filterRadius}` : ""}`} className="mt-3 inline-block text-xs font-semibold underline">Buka Peta Koreksi</Link> : null}</div>
      <div className="grid gap-3 md:grid-cols-2"><label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Pemeriksaan tersimpan<select aria-label="Pemeriksaan tersimpan" value={processId ?? ""} disabled={!checks.data?.length || execute.isPending} onChange={(event) => { setParams({ batch_id: String(batchId), process_id: event.target.value }); setRecordId(null);  setPage(1); setWaitingRun(null); }} className={control}><option value="" disabled>Belum ada pemeriksaan</option>{checks.data?.map((item) => <option key={item.process_id} value={item.process_id}>Pemeriksaan #{item.process_id} · PDPJ #{item.pdpj_review_id}</option>)}</select></label><label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Versi hasil<select aria-label="Versi hasil" value={generation ?? ""} disabled={!check.data?.runs.some((run) => run.status === "completed" || run.processing)} onChange={(event) => { const next = { batch_id: String(batchId), process_id: String(processId), ...(event.target.value ? { generation: event.target.value } : {}) }; setParams(next); setRecordId(null); setPage(1); }} className={control}><option value="">Hasil terbaru tersimpan</option>{check.data?.runs.filter((run) => run.status === "completed" || run.processing).map((run) => <option key={run.id} value={run.generation}>Versi {run.generation} · Radius {count(run.radius_meters)} m{run.status === "cancelled" ? " (dibatalkan)" : run.status !== "completed" ? " (hasil sementara)" : ""}</option>)}</select></label></div>
      {displayedRun?.status === "completed" && <label className="flex max-w-xs flex-col gap-1.5 text-xs font-semibold">Filter radius kandidat (meter)<input aria-label="Filter radius kandidat (meter)" type="number" min="0.01" step="any" max={displayedRun.radius_meters} value={candidateRadiusInput} onChange={(event) => { const next = new URLSearchParams(window.location.search); next.set("candidate_radius_meters", event.target.value); setParams(next, { replace: true }); setPage(1); setRecordId(null); }} className={control} /></label>}
      <div className="flex flex-col gap-3 sm:flex-row"><input type="search" maxLength={120} aria-label="Cari data koreksi" placeholder="Cari IDPEL, nama, meter, agenda, atau referensi…" value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); }} className={`${control} flex-1`} /><select aria-label="Filter hasil koreksi" value={status} onChange={(event) => { setStatus(event.target.value as CorrectionFilter); setPage(1); }} className={control}><option value="all">Semua kondisi</option>{Object.entries(searchLabel).map(([key, label]) => <option key={key} value={key}>{label}</option>)}<option value="identity_found">IDPEL ditemukan di master</option><option value="identity_not_found">IDPEL tidak ditemukan di master</option></select></div>
      <div className="overflow-x-auto rounded-lg border border-ui-border"><table className="w-full min-w-[1000px] text-left text-[13px]"><thead className="bg-ui-table-head"><tr>{["Baris", "IDPEL / Nama", "Referensi", "Koordinat", "Keberadaan IDPEL", "Hasil pemeriksaan", "Kandidat", "Detail"].map((label) => <th key={label} className="p-3">{label}</th>)}</tr></thead><tbody>{!validCandidateRadius ? <tr><td colSpan={8} className="p-8 text-center">Masukkan radius pilihan otomatis yang valid untuk memuat kandidat.</td></tr> : (records.isPending || searchBusy) ? <tr><td colSpan={8} className="p-8 text-center">Memuat data koreksi…</td></tr> : records.isError ? <tr><td colSpan={8} className="p-8 text-center text-red-700">Data belum dapat dimuat.</td></tr> : records.data?.items.length ? records.data.items.map((row) => <DetailRow key={row.id} onOpen={() => setRecordId(row.id)} selected={recordId === row.id} className="border-t border-gray-200"><td className="p-3 font-mono">{row.row_number}</td><td className="p-3"><p className="font-mono font-semibold">{displayValue(row.fields.idpel)}</p><p className="mt-1 max-w-48 truncate">{displayValue(row.fields.nama)}</p></td><td className="p-3 font-mono">{displayValue(row.fields.meter_ref || row.fields.agenda_ref || row.fields.survey_ref || row.fields.target_ref)}</td><td className="p-3 font-mono">{displayValue(row.fields.lat)}, {displayValue(row.fields.lon)}</td><td className="p-3">{identityLabel[row.identity_status]}</td><td className={`p-3 font-semibold ${row.search_status === "pdpj_conflict" || row.search_status === "invalid_data" ? "text-red-700" : row.search_status === "matched" ? "text-green-800" : "text-amber-900"}`}><StatusBadge tone={row.search_status === "matched" ? "success" : row.search_status === "pdpj_conflict" || row.search_status === "invalid_data" ? "danger" : "warning"}>{searchLabel[row.search_status]}</StatusBadge></td><td className="p-3">{row.candidate_count}</td><td className="p-3"><button type="button" aria-label={`Detail koreksi baris ${row.row_number}`} onClick={() => setRecordId(row.id)} className={button}>Detail</button></td></DetailRow>) : <tr><td colSpan={8} className="p-8 text-center">{batch?.status !== "completed" && batch ? "Selesaikan mapping untuk menampilkan baris koreksi." : "Belum ada data sesuai berkas atau filter yang dipilih."}</td></tr>}</tbody></table></div>
      <SearchFeedback state={records.data?.search_index} waiting={search !== deferredSearch} fetching={Boolean(search) && records.isFetching} />
      <PreviewPagination context="koreksi" page={page} pageSize={pageSize} total={searchBusy ? undefined : records.data?.total} loading={(records.isFetching || searchBusy)} key={`${batchId}-${processId}-${activeGeneration}-${deferredSearch}-${status}-${pageSize}`} onPageChange={setPage} onPageSizeChange={setPageSize} />
    </section>
    {recordId !== null && <CorrectionDetail key={`${recordId}-${processId}-${generation ?? check.data?.current_generation}-${filterRadius}`} kind={kind} recordId={recordId} scope={scope} onClose={() => setRecordId(null)} />}
    {completed && <CompletedDialog run={completed} onClose={() => setDismissedRun(completed.id)} />}
  </div>;
}

export default function CorrectionsPage() {
  const { category } = useParams();
  const descriptor = CORRECTION_TYPES.find((item) => item.slug === category);
  if (!descriptor) return <Navigate to="/koreksi/idpel-tidak-ketemu" replace />;
  return <CorrectionWorkspace key={descriptor.key} kind={descriptor.key} />;
}
