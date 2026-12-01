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
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ArrowLeft, ArrowRight, CheckCircle2, FileCheck2, Plus, RefreshCw } from "lucide-react";
import { MasterImport } from "@/components/master/MasterImport";
import { PdpjRowDetail } from "@/components/pdpj/PdpjRowDetail";
import { CompleteWithExceptionsDialog } from "@/components/pdpj/CompleteWithExceptionsDialog";
import { PdpjProgress } from "@/components/pdpj/PdpjProgress";
import type { ApiError } from "@/lib/api";
import { MASTER_TYPES, displayValue, masterApi, type ImportResult } from "@/lib/master";
import { existenceLabel, pdpjApi, reviewLabel, type PdpjCompletion, type PdpjStatus, type PdpjSummary } from "@/lib/pdpj";
import { newestCheckpoint } from "@/lib/progress";
import { useAppStore } from "@/store/app";

const control = "min-w-0 rounded-lg border border-ui-border bg-white px-3 py-2 text-sm disabled:opacity-50";
const button = buttonClass.secondary;
const count = (value: number | undefined) => value === undefined ? "—" : value.toLocaleString("id-ID");

function CompletionDialog({ result, onClose }: { result: PdpjCompletion; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { const element = dialog.current; element?.showModal(); return () => element?.close(); }, []);
  const partial = result.published_review.id !== result.id;
  return <dialog ref={dialog} onCancel={onClose} aria-labelledby="pdpj-complete-title" className="fixed inset-0 m-auto w-[calc(100%-2rem)] max-w-md space-y-4 rounded-lg border border-ui-border bg-white p-6  backdrop:bg-black/50"><CheckCircle2 size={32} className="text-green-700" /><h2 id="pdpj-complete-title" className="text-lg font-semibold">{partial ? "Data tersimpan selesai divalidasi" : "PDPJ selesai divalidasi"}</h2><p className="text-sm">{partial ? `Versi ${result.published_review.publication?.version} dengan ${count(result.published_review.publication?.row_count)} baris siap dipakai untuk koreksi. Pemrosesan PDPJ dapat dilanjutkan dari posisi terakhir.` : "Pemeriksaan tersimpan. Data PDPJ ini siap dipakai sebagai acuan pengecualian pada proses koreksi."}</p><div className="flex flex-wrap gap-3"><button type="button" onClick={onClose} className={button}>{partial ? "Kembali ke proses PDPJ" : "Lihat hasil validasi"}</button><Link to="/upload" className={buttonClass.primary}>Buka Data Koreksi</Link></div></dialog>;
}

export default function PdpjPage() {
  const queryClient = useQueryClient();
  const user = useAppStore((state) => state.user);
  const { canWrite } = usePermissions();
  const [params, setParams] = useSearchParams();
  const requestedBatch = Number(params.get("batch_id")) || null;
  const requestedReview = Number(params.get("review_id")) || null;
  const actor = user?.username ?? "";
  const [showImport, setShowImport] = useState(false);
  const [completedImport, setCompletedImport] = useState<number | null>(null);
  const [resumeId, setResumeId] = useState<number | null>(null);
  const [selectedMasters, setSelectedMasters] = useState<number[] | null>(null);
  const [search, setSearch] = useState("");
  const deferredSearch = useDebouncedSearch(search);
  const [status, setStatus] = useState<PdpjStatus>("all");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [pageInput, setPageInput] = useState<string | null>(null);
  const [pageError, setPageError] = useState("");
  const [rowId, setRowId] = useState<number | null>(null);
  const [notice, setNotice] = useState("");
  const [completion, setCompletion] = useState<PdpjCompletion | null>(null);
  const [bulkReview, setBulkReview] = useState<PdpjSummary | null>(null);
  const [processBusy, setProcessBusy] = useState(false);
  const [bulkSaving, setBulkSaving] = useState(false);
  const [autoRunId, setAutoRunId] = useState<number | null>(null);

  const navigatePage = (next: number) => {
    setPage(next); setPageInput(null); setPageError(""); setRowId(null);
  };

  const batches = useQuery({ queryKey: ["pdpj", "batches"], queryFn: pdpjApi.batches, staleTime: 30_000 });
  const batchId = requestedBatch ?? batches.data?.[0]?.id ?? null;
  const batch = batches.data?.find((item) => item.id === batchId);
  const reviews = useQuery({ queryKey: ["pdpj", "reviews", batchId], queryFn: () => pdpjApi.reviews(batchId!), enabled: batchId !== null, staleTime: 30_000 });
  const selectedReview = requestedReview ? reviews.data?.find((item) => item.id === requestedReview) : reviews.data?.[0];
  const reviewId = selectedReview?.id;
  const review = useQuery({ queryKey: ["pdpj", reviewId, "summary"], queryFn: async ({ signal }) => {
    const fresh = await pdpjApi.summary(reviewId!, signal);
    const current = queryClient.getQueryData<PdpjSummary>(["pdpj", reviewId, "summary"]);
    return current && newestCheckpoint(current, fresh, (value) => value.revision) === current
      ? { ...fresh, revision: current.revision, processing: current.processing, activity: current.activity, status: current.status, completed_at: current.completed_at, completed_by: current.completed_by }
      : fresh;
  }, enabled: reviewId !== undefined, staleTime: 30_000 });
  const records = useQuery({ queryKey: ["pdpj", reviewId, "rows", deferredSearch, status, page, pageSize], queryFn: ({ signal }) => pdpjApi.rows(reviewId!, { q: deferredSearch, status, skip: (page - 1) * pageSize, limit: pageSize }, signal), enabled: reviewId !== undefined && search === deferredSearch, refetchInterval: searchRefreshInterval, staleTime: 30_000 });
  const searchBusy = search !== deferredSearch || searchPreparing(records.data);
  const masters = useQuery({ queryKey: ["masters", "all-ready"], queryFn: async () => (await Promise.all(MASTER_TYPES.map((item) => masterApi.batches(item.key)))).flat().filter((item) => item.status === "completed"), staleTime: 30_000 });
  const saved = useQuery({ queryKey: ["pdpj", "batch", resumeId], queryFn: () => pdpjApi.batch(resumeId!), enabled: resumeId !== null });
  const activeMasterIds = selectedMasters ?? masters.data?.map((item) => item.id) ?? [];
  const latestReview = reviews.data?.[0];
  const loadingMessage = batches.isFetching ? "Memuat daftar berkas PDPJ..."
    : reviews.isFetching ? "Memuat versi pemeriksaan PDPJ..."
    : review.isFetching ? "Memuat ringkasan pemeriksaan PDPJ..."
    : records.isFetching || searchBusy ? "Memuat data hasil pemeriksaan PDPJ..."
    : masters.isFetching ? "Memuat sumber master untuk PDPJ..." : null;

  const start = useMutation({
    mutationFn: () => pdpjApi.start(batchId!, selectedMasters ?? undefined),
    onSuccess: (result) => {
      setParams({ batch_id: String(result.batch_id), review_id: String(result.id) });
      setAutoRunId(result.processing?.state === "running" ? result.id : null);
      setRowId(null); navigatePage(1); setSearch(""); setStatus("all"); setNotice("Pemeriksaan PDPJ tersimpan. Progres dan hasil akan diperbarui selama proses berjalan.");
      void queryClient.invalidateQueries({ queryKey: ["pdpj"] });
    },
  });
  const approved = (result: PdpjCompletion) => {
    setBulkReview(null); setCompletion(result);
    setNotice(result.published_review.id !== result.id ? "Versi data tersimpan siap digunakan untuk koreksi. PDPJ tetap bisa dilanjutkan." : "PDPJ selesai divalidasi dan siap digunakan untuk proses koreksi.");
    void queryClient.invalidateQueries({ queryKey: ["pdpj"] });
    void queryClient.invalidateQueries({ queryKey: ["corrections"] });
  };
  const finish = useMutation<PdpjCompletion, ApiError | Error>({
    mutationFn: () => pdpjApi.complete(reviewId!, review.data!.revision, actor.trim()),
    onSuccess: approved,
  });

  const changeBatch = (id: number) => {
    setParams({ batch_id: String(id) }); setRowId(null); navigatePage(1); setStatus("all"); setSearch("");
    setShowImport(false); setResumeId(null); setNotice("");
  };
  const imported = (result: ImportResult, filename: string) => {
    setCompletedImport(result.batch_id);
    setParams({ batch_id: String(result.batch_id) }); setShowImport(false); setResumeId(null); setRowId(null); navigatePage(1);
    setNotice(`${filename} tersimpan: ${count(result.rows)} baris. Jalankan pemeriksaan IDPEL terhadap master.`);
    void queryClient.invalidateQueries({ queryKey: ["pdpj"] });
  };
  const failure = batches.isError || reviews.isError || review.isError || records.isError || masters.isError;
  const totalPages = Math.max(1, Math.ceil((records.data?.total ?? 0) / pageSize));
  const openPage = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const requested = Number(pageInput ?? page);
    if (!Number.isInteger(requested) || requested < 1 || requested > totalPages) {
      setPageError(`Masukkan nomor halaman antara 1 dan ${count(totalPages)}.`);
      return;
    }
    navigatePage(requested);
  };
  const processingIncomplete = !!review.data?.processing && review.data.processing.state !== "ready";
  const processingLocked = processBusy || review.data?.activity?.active === true || (!!review.data?.processing && (review.data.processing.state === "running" || review.data.processing.processed_rows === 0));
  return <div className="space-y-4">
    <WorkspaceHeader icon={FileCheck2} eyebrow="Validasi pelanggan" title={"Data PDPJ"} description="Periksa identitas pelanggan, tinjau data, lalu selesaikan validasi." actions={<div className="flex gap-2"><button type="button" aria-label="Muat ulang PDPJ" onClick={() => { void queryClient.invalidateQueries({ queryKey: ["pdpj"] }); void queryClient.invalidateQueries({ queryKey: ["masters", "all-ready"] }); }} className={button}><RefreshCw size={16} /></button>{canWrite && <button type="button" onClick={() => { setShowImport(true); setResumeId(null); }} disabled={showImport} className={buttonClass.primary}><Plus size={16} />Unggah PDPJ</button>}</div>} />
    {loadingMessage && <div role="status" aria-live="polite" className="flex items-center gap-3 rounded-lg border border-ui-border bg-white p-4 text-sm">
      <PowerLoader size={22} aria-hidden="true" className="shrink-0  text-ui-primary" />
      <div><p className="font-semibold">{loadingMessage}</p><p className="mt-1 text-xs text-ui-muted">Mohon tunggu, data sedang dimuat.</p></div>
    </div>}
    {notice && <p role="status" className="rounded-lg border border-green-700 bg-green-50 p-4 text-sm text-green-800">{notice}</p>}
    {failure && <p role="alert" className="flex gap-2 rounded-lg border border-red-600 bg-red-50 p-4 text-sm text-red-700"><AlertCircle size={18} />Data belum dapat dimuat. Gunakan tombol muat ulang PDPJ.</p>}
    {completedImport !== null && completedImport === batchId && !showImport && <ImportCompletion />}
    {canWrite && showImport && (resumeId !== null && saved.isPending ? <p role="status" className="flex items-center gap-2 text-sm"><PowerLoader size={16} aria-hidden="true" />Memuat mapping PDPJ…</p> : saved.isError ? <p role="alert" className="text-sm text-red-700">Mapping tidak dapat dimuat.</p> : <MasterImport key={resumeId ?? "new"} kind="pdpj" saved={resumeId !== null ? saved.data : undefined} onSaved={imported} onCancel={() => { setShowImport(false); setResumeId(null); }} onDiscard={() => { setShowImport(false); setResumeId(null); setCompletedImport(null); setNotice(""); setParams({}); setRowId(null); navigatePage(1); }} />)}
    <section className="geo-context space-y-3"><SectionHeading icon={FileCheck2} title="Sumber dan pemeriksaan" />
      <div className="grid items-end gap-3 md:grid-cols-2 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1.4fr)_auto]"><label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Berkas PDPJ<select aria-label="Berkas PDPJ" value={batchId ?? ""} onChange={(event) => changeBatch(Number(event.target.value))} className={control}><option value="" disabled>Pilih berkas PDPJ</option>{batches.data?.map((item) => <option key={item.id} value={item.id}>{item.filename} · {count(item.total_rows)} baris{item.status !== "completed" ? " · Menunggu mapping" : ""}</option>)}</select></label><label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Petugas untuk riwayat<input aria-label="Petugas untuk riwayat" value={actor} readOnly maxLength={80} placeholder="Isi nama petugas" className={control} /></label><label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Versi pemeriksaan<select aria-label="Versi pemeriksaan" disabled={!reviews.data?.length} value={reviewId ?? ""} onChange={(event) => { setParams({ batch_id: String(batchId), review_id: event.target.value }); setRowId(null); navigatePage(1); }} className={control}><option value="" disabled>Belum diperiksa</option>{reviews.data?.map((item) => <option key={item.id} value={item.id}>Pemeriksaan #{item.id} · {reviewLabel(item.status, item.processing)}</option>)}</select></label>{canWrite && <button type="button" onClick={() => start.mutate()} disabled={batch?.status !== "completed" || !activeMasterIds.length || start.isPending || reviews.isPending || latestReview?.status === "in_progress"} className={buttonClass.primary}>{start.isPending && <PowerLoader size={16} />}{latestReview ? "Periksa ulang PDPJ" : "Periksa IDPEL ke master"}</button>}</div>
      {batch?.status !== "completed" && batch && <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-700 bg-amber-50 p-3 text-xs text-amber-900"><p>Selesaikan mapping berkas sebelum pemeriksaan.</p>{canWrite && <button type="button" onClick={() => { setResumeId(batch.id); setShowImport(true); }} className={button}>Lanjutkan mapping PDPJ</button>}</div>}
      {!batches.isPending && !batches.data?.length && <p className="text-sm text-ui-muted">Belum ada berkas PDPJ.</p>}
      <div className="grid gap-3 border-t border-ui-border pt-3 lg:grid-cols-[auto_1fr] lg:items-start">{canWrite && <details className="open:col-span-full"><summary className="cursor-pointer text-xs font-semibold">Sumber master untuk pemeriksaan baru ({activeMasterIds.length} berkas)</summary><p className="mt-2 text-xs text-ui-muted">Secara bawaan seluruh master siap dipakai. Pemeriksaan menyimpan daftar sumbernya agar hasil tidak berubah saat ada unggahan baru.</p><div className="mt-3 grid gap-2 sm:grid-cols-2">{masters.data?.map((item) => <label key={item.id} className="flex min-w-0 items-start gap-2 text-xs"><input type="checkbox" checked={activeMasterIds.includes(item.id)} onChange={(event) => setSelectedMasters(event.target.checked ? [...activeMasterIds, item.id] : activeMasterIds.filter((id) => id !== item.id))} disabled={start.isPending || latestReview?.status === "in_progress"} className="mt-0.5 size-4 shrink-0 accent-neo-accent" /><span className="break-words">{item.dataset_type.toUpperCase()} · {item.filename}{item.period ? ` · ${item.period}` : ""}</span></label>)}</div>{!masters.isPending && !masters.data?.length && <p className="mt-2 text-xs text-amber-900">Unggah referensi melalui <Link to="/master/prabayar" className="font-semibold underline">Data Master</Link> terlebih dahulu.</p>}</details>}

      {canWrite && latestReview?.status === "in_progress" && <p className="text-xs text-ui-muted">Lanjutkan pemeriksaan otomatis yang belum selesai atau tinjau hasilnya sebelum membuat versi baru.</p>}
      </div>
      {start.isError && <p role="alert" className="text-sm text-red-700">{(start.error as unknown as ApiError).message}</p>}
    </section>
    {review.data && <>
      <PdpjProgress key={review.data.id} review={review.data} autoStart={autoRunId === review.data.id} saving={finish.isPending || bulkSaving} onBusyChange={setProcessBusy} />
      {review.data.source_review_id !== null && <p className="rounded-lg border border-blue-700 bg-blue-50 p-4 text-sm text-blue-900">Versi {review.data.publication?.version} yang disetujui: {count(review.data.publication?.row_count)} dari {count(review.data.publication?.total_rows)} baris. Versi ini tetap menjadi acuan bagi koreksi yang sudah menggunakannya. <Link to={`/pdpj?batch_id=${batchId}&review_id=${review.data.source_review_id}`} className="font-semibold underline">Kembali ke pemrosesan PDPJ</Link></p>}
      {!!review.data.publications?.length && <section aria-label="Versi PDPJ untuk koreksi" className="space-y-3 rounded-lg border border-green-700 bg-green-50 p-4 text-sm"><h2 className="font-semibold">Versi yang sudah disetujui untuk koreksi</h2>{review.data.publications.map((item) => <p key={item.id}><Link to={`/pdpj?batch_id=${batchId}&review_id=${item.id}`} className="font-semibold underline">Versi {item.publication?.version} · {count(item.publication?.row_count)} / {count(item.publication?.total_rows)} baris</Link> · {item.completed_by}</p>)}<Link to="/upload" className={button}>Buka Data Koreksi</Link></section>}
      <section aria-label="Ringkasan pemeriksaan PDPJ" ><StatStrip label="Hasil pemeriksaan PDPJ" items={[
        ["Total baris", review.data.summary.total_rows, "primary"], ["IDPEL ditemukan", review.data.summary.found, "success"],
        ["IDPEL tidak ditemukan", review.data.summary.not_found, "danger"], ["IDPEL kosong / format bermasalah", review.data.summary.empty + review.data.summary.invalid, "warning"],
        ["Koordinat belum lengkap", review.data.summary.incomplete_coordinates, "warning"], ["Masalah belum selesai", review.data.summary.unresolved, "danger"],
    ].map(([label, value, tone]) => ({ label: String(label), value: typeof value === "number" ? count(value) : "—", tone: tone as MetricTone }))} /></section>
      <section className="geo-panel geo-data-panel space-y-3 p-4"><div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center"><div><h2 className="text-sm font-semibold">Hasil pemeriksaan · {reviewLabel(review.data.status, review.data.processing)}</h2><p className="mt-1 text-xs text-ui-muted">{review.data.masters.length} sumber tersimpan · {count(review.data.summary.ready)} baris siap · {count(review.data.summary.exceptions)} pengecualian</p></div>{review.data.status === "completed" ? <Link to="/upload" className={button}><CheckCircle2 size={16} />Lanjut ke Data Koreksi</Link> : canWrite && <button type="button" onClick={() => finish.mutate()} disabled={processingLocked || review.data.summary.total_rows === 0 || review.data.summary.unresolved > 0 || !actor.trim() || finish.isPending || review.isFetching} className={buttonClass.success}>{(finish.isPending || review.data.activity?.operation === "publishing") && <PowerLoader size={16} />}{processingIncomplete ? "Selesaikan validasi data tersimpan" : "Selesaikan validasi PDPJ"}</button>}</div>

        {canWrite && review.data.status !== "completed" && <div className="flex flex-wrap items-center gap-2 text-xs text-amber-900">
          {!actor.trim() && <p>Isi <strong>Petugas untuk riwayat</strong> agar tindakan penyimpanan dan penyelesaian aktif.</p>}
          {review.data.summary.unresolved > 0 && <><p>Ada {count(review.data.summary.unresolved)} baris yang masih perlu ditindaklanjuti. Anda dapat mencatat pengecualian massal dengan alasan agar proses koreksi tetap berjalan.</p><button type="button" disabled={processingLocked || review.isFetching || finish.isPending} onClick={() => setBulkReview(review.data!)} className={buttonClass.warning}>Lanjutkan dengan pengecualian massal</button></>}
        </div>}
        {review.data.status === "completed" && <p className="rounded-lg border border-green-700 bg-green-50 p-3 text-xs text-green-900">Diselesaikan oleh {review.data.completed_by}. Pemeriksaan ini terkunci; gunakan Periksa ulang PDPJ untuk pemeriksaan berikutnya.</p>}

        {finish.error && <p role="alert" className="text-sm text-red-700">{finish.error.message}</p>}

        <div className="flex flex-col gap-3 sm:flex-row"><input type="search" maxLength={120} aria-label="Cari data PDPJ" placeholder="Cari IDPEL, nama, atau nomor meter…" value={search} onChange={(event) => { setSearch(event.target.value); navigatePage(1); }} className={`${control} min-w-0 flex-1`} /><select aria-label="Filter pemeriksaan PDPJ" value={status} onChange={(event) => { setStatus(event.target.value as PdpjStatus); navigatePage(1); }} className={control}>{[["all", "Semua kondisi"], ["found", "IDPEL ditemukan"], ["not_found", "IDPEL tidak ditemukan"], ["empty", "IDPEL kosong"], ["invalid", "Format IDPEL bermasalah"], ["incomplete", "Koordinat belum lengkap"], ["unresolved", "Masalah belum selesai"], ["ready", "Siap diselesaikan"], ["exception", "Dengan pengecualian"]].map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></div>
        <div aria-busy={records.isFetching || searchBusy} className="overflow-x-auto rounded-lg border border-ui-border"><table className="w-full min-w-[900px] text-left text-[13px]"><thead className="bg-ui-table-head"><tr>{["Baris", "IDPEL / Nama", "Keberadaan IDPEL", "Koordinat", "Rekomendasi", "Review", "Detail"].map((label) => <th key={label} className="p-3">{label}</th>)}</tr></thead><tbody>{(records.isPending || searchBusy) ? <tr><td colSpan={7} className="p-8 text-center"><span role="status" className="inline-flex items-center gap-2"><PowerLoader size={18} aria-hidden="true" />Memuat hasil pemeriksaan...</span></td></tr> : records.isError ? <tr><td colSpan={7} className="p-8 text-center text-red-700">Hasil belum dapat dimuat.</td></tr> : records.data?.items.length ? records.data.items.map((row) => <DetailRow key={row.id} onOpen={() => setRowId(row.id)} selected={rowId === row.id} disabled={processingLocked} className="border-t border-gray-200"><td className="p-3 font-mono">{row.row_number}</td><td className="p-3"><p className="font-mono font-semibold">{displayValue(row.fields.idpel)}</p><p className="mt-1 max-w-48 truncate">{displayValue(row.fields.nama)}</p></td><td className={`p-3 font-semibold ${row.existence === "found" ? "text-green-800" : "text-red-700"}`}><StatusBadge tone={row.existence === "found" ? "success" : "danger"}>{existenceLabel[row.existence]}</StatusBadge></td><td className="p-3"><p className="font-mono">{displayValue(row.fields.lat)}, {displayValue(row.fields.lon)}</p><p className="mt-1 text-xs">{row.coordinates_complete ? "Lengkap" : "Belum lengkap"}</p></td><td className="p-3">{row.recommendation_count} sumber</td><td className="p-3">{row.exception ? "Pengecualian beralasan" : row.issues.length ? `${row.issues.length} masalah` : row.reviewed ? "Sudah ditinjau" : "Siap disetujui"}{!!row.warnings?.length && <p className="mt-1 text-xs text-blue-800">IDPEL berulang · boleh dilanjutkan</p>}</td><td className="p-3"><button type="button" aria-label={`Detail PDPJ baris ${row.row_number}`} disabled={processingLocked} onClick={() => setRowId(row.id)} className={button}>Detail</button></td></DetailRow>) : <tr><td colSpan={7} className="p-8 text-center">Tidak ada baris sesuai filter.</td></tr>}</tbody></table></div>
      <SearchFeedback state={records.data?.search_index} waiting={search !== deferredSearch} fetching={Boolean(search) && records.isFetching} />
        <footer aria-label="Navigasi halaman PDPJ" className="flex flex-wrap items-center justify-between gap-3 text-xs">
          <p aria-live="polite">{count(records.data?.total)} baris sesuai filter. Halaman {count(page)} dari {count(totalPages)}</p>
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 font-semibold">Baris per halaman
              <select aria-label="Baris per halaman PDPJ" value={pageSize} onChange={(event) => { setPageSize(Number(event.target.value)); navigatePage(1); }} className={control}>
                {[10, 25, 50, 100].map((size) => <option key={size} value={size}>{size} baris</option>)}
              </select>
            </label>
            <form noValidate onSubmit={openPage} className="flex flex-wrap items-center gap-2">
              <label htmlFor="pdpj-page-number" className="font-semibold">Ke halaman</label>
              <input id="pdpj-page-number" aria-label="Nomor halaman PDPJ" aria-invalid={!!pageError} aria-describedby={pageError ? "pdpj-page-error" : undefined} type="number" inputMode="numeric" min={1} max={totalPages} step={1} value={pageInput ?? page} onChange={(event) => { setPageInput(event.target.value); setPageError(""); }} disabled={(records.isFetching || searchBusy) || !records.data?.total} className={`${control} w-24`} />
              <button type="submit" disabled={(records.isFetching || searchBusy) || !records.data?.total} className={button}>Buka halaman</button>
            </form>
            <div className="flex gap-2">
              <button type="button" aria-label="Halaman PDPJ sebelumnya" disabled={page <= 1 || (records.isFetching || searchBusy)} onClick={() => navigatePage(page - 1)} className={button}><ArrowLeft size={16} /></button>
              <button type="button" aria-label="Halaman PDPJ berikutnya" disabled={page >= totalPages || (records.isFetching || searchBusy)} onClick={() => navigatePage(page + 1)} className={button}><ArrowRight size={16} /></button>
            </div>
          </div>
          {pageError && <p id="pdpj-page-error" role="alert" className="w-full text-red-700">{pageError}</p>}
        </footer>
        <div className="flex flex-wrap gap-x-6 gap-y-3 border-t border-ui-border pt-3">
        <details className="text-xs"><summary className="cursor-pointer font-semibold">Lihat sumber master pemeriksaan ini</summary><ul className="mt-2 list-disc space-y-1 pl-4">{review.data.masters.map((item) => <li key={item.id} className="break-words">{item.dataset_type.toUpperCase()} · {item.filename}{item.source_sheet ? ` · Sheet ${item.source_sheet}` : ""}</li>)}</ul></details>
        <details><summary className="text-xs">Tentang hasil pemeriksaan</summary><p className="text-xs text-ui-muted">IDPEL ditemukan belum berarti datanya lengkap. Penyelesaian menyetujui seluruh baris lengkap; baris bermasalah memerlukan perbaikan atau alasan pengecualian.</p></details>
        </div>
      </section>
      {rowId !== null && !processingLocked && <PdpjRowDetail key={`${reviewId}-${rowId}`} review={review.data} rowId={rowId} actor={actor} onClose={() => setRowId(null)} />}
    </>}
    {canWrite && bulkReview && <CompleteWithExceptionsDialog review={bulkReview} actor={actor} onClose={() => setBulkReview(null)} onCompleted={approved} onPendingChange={setBulkSaving} />}
    {completion && <CompletionDialog result={completion} onClose={() => setCompletion(null)} />}
  </div>;
}
