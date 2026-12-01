import { ImportCompletion } from "@/components/master/ImportCompletion";
import { PowerLoader } from "@/components/data/PowerLoader";
import { DetailRow } from "@/components/data/DetailRow";
import { StatusBadge } from "@/components/data/StatusBadge";
import { WorkspaceHeader, SectionHeading } from "@/components/layout/WorkspaceHeader";
import { usePermissions } from "@/hooks/usePermissions";
import { useDebouncedSearch } from "@/hooks/useDebouncedSearch";
import { SearchFeedback } from "@/components/data/SearchFeedback";
import { searchPreparing, searchRefreshInterval } from "@/lib/search";
import { MetricCard, type MetricTone } from "@/components/data/MetricCard";
import { useState } from "react";
import { InspectionDrawer } from "@/components/data/InspectionDrawer";
import { Link, Navigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, Database, FileSpreadsheet, MapPin, Plus, RefreshCw, Search, X } from "lucide-react";
import { PreviewPagination } from "@/components/data/PreviewPagination";
import { MasterImport } from "@/components/master/MasterImport";
import { MASTER_TYPES, displayValue, masterApi, masterFieldLabel, masterFields, validationMessage, type ImportResult, type MasterKind, type MasterRecord, type MasterStatus } from "@/lib/master";

const controlClass = "rounded-lg border border-ui-border bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-neo-accent";
const count = (value: number | null | undefined) => value == null ? "—" : value.toLocaleString("id-ID");

function RecordBadge({ record }: { record: MasterRecord }) {
  const label = !record.is_valid ? "Perlu perbaikan" : record.coordinates_complete ? "Lengkap" : "Koordinat belum lengkap";
  return <StatusBadge tone={!record.is_valid ? "danger" : record.coordinates_complete ? "success" : "warning"}>{label}</StatusBadge>;
}

function RecordDetail({ kind, id, onClose }: { kind: MasterKind; id: number; onClose: () => void }) {
  const detail = useQuery({ queryKey: ["masters", kind, "detail", id], queryFn: () => masterApi.detail(kind, id) });
  const record = detail.data;
  return <InspectionDrawer label="Detail sumber pelanggan" onClose={onClose}>{(close) => <>
    <header className="geo-drawer-header flex items-center justify-between gap-3">
      <div><p className="text-xs font-semibold uppercase tracking-widest text-ui-muted">Data Master · {MASTER_TYPES.find((item) => item.key === kind)?.label}</p><h2 id="master-detail-title" className="mt-1 text-lg font-semibold">Detail sumber pelanggan</h2></div>
      <button type="button" onClick={close} aria-label="Tutup detail data" className="touch-min rounded-lg border border-ui-border hover:bg-neo-white"><X size={20} /></button>
    </header>
    <div className="geo-drawer-content space-y-5 p-5">
      {detail.isPending && <p role="status" className="flex items-center gap-2 text-sm"><PowerLoader size={16} />Memuat detail…</p>}
      {detail.isError && <p role="alert" className="border border-red-600 bg-red-50 p-3 text-sm text-red-700">Detail tidak dapat dimuat. <button type="button" onClick={() => void detail.refetch()} className="font-semibold underline">Coba lagi</button></p>}
      {record && <>
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-ui-border bg-neo-white p-4"><div><p className="font-mono text-lg font-semibold">{displayValue(record.fields.idpel)}</p><p className="mt-1 text-sm">{displayValue(record.fields.nama)}</p></div><RecordBadge record={record} /></div>
        <section><h3 className="mb-3 text-sm font-semibold">Asal data</h3><dl className="grid grid-cols-2 gap-3 text-xs">
          {[["Nama berkas", record.filename], ["Jenis master", MASTER_TYPES.find((item) => item.key === kind)?.label], ["Sheet", record.source_sheet], ["Baris sumber", record.row_number], ["Periode", record.period]].map(([label, value]) => <div key={String(label)} className="rounded-lg border border-gray-300 p-3"><dt className="font-semibold text-ui-muted">{label}</dt><dd className="mt-1 break-words font-medium">{displayValue(value)}</dd></div>)}
        </dl></section>
        {record.validation_errors.length > 0 && <section className="space-y-2 rounded-lg border border-red-600 bg-red-50 p-4 text-xs text-red-700"><h3 className="font-semibold">Data yang perlu diperbaiki</h3><ul className="list-disc space-y-1 pl-4">{record.validation_errors.map((error, index) => <li key={`${error.field}-${index}`}><strong>{masterFieldLabel(error.field)}:</strong> {validationMessage(error.code)}</li>)}</ul></section>}
        <section><h3 className="mb-3 text-sm font-semibold">Data hasil pemetaan kolom</h3><dl className="grid gap-3 sm:grid-cols-2">
          {masterFields(kind).map((field) => <div key={field.key} className="border-b border-gray-200 pb-2"><dt className="text-xs font-semibold text-ui-muted">{field.label}</dt><dd className="mt-1 break-words text-sm">{displayValue(record.fields[field.key === "nomor_meter" ? "target_ref" : field.key])}</dd></div>)}
        </dl></section>
        <section><h3 className="mb-1 text-sm font-semibold">Data asli berkas</h3><p className="mb-3 text-xs text-ui-muted">Nama kolom dan nilai sumber dipertahankan untuk pemeriksaan.</p><dl className="divide-y divide-gray-200 rounded-lg border border-ui-border">
          {Object.entries(record.raw_data).map(([field, value]) => <div key={field} className="grid grid-cols-2 gap-3 px-3 py-2 text-xs"><dt className="break-words font-semibold">{field}</dt><dd className="break-words font-mono">{displayValue(value)}</dd></div>)}
        </dl></section>
      </>}
    </div>
  </>}</InspectionDrawer>;
}

function ImportPanel({ kind, resumeId, onSaved, onCancel, onDiscard }: { kind: MasterKind; resumeId: number | null; onSaved: (result: ImportResult, filename: string) => void; onCancel: () => void; onDiscard: () => void }) {
  const saved = useQuery({ queryKey: ["masters", kind, "batch", resumeId], queryFn: () => masterApi.batch(kind, resumeId!), enabled: resumeId !== null });
  if (resumeId !== null && saved.isPending) return <p role="status" className="rounded-lg border border-ui-border bg-white p-4 text-sm">Memuat mapping berkas…</p>;
  if (resumeId !== null && saved.isError) return <div role="alert" className="flex items-center justify-between gap-3 border border-red-600 bg-red-50 p-4 text-sm text-red-700">Berkas tidak dapat dimuat.<button type="button" onClick={onCancel} className="font-semibold underline">Tutup</button></div>;
  return <MasterImport key={resumeId ?? "new"} kind={kind} saved={saved.data} onSaved={onSaved} onCancel={onCancel} onDiscard={onDiscard} />;
}

function MasterWorkspace({ kind }: { kind: MasterKind }) {
  const queryClient = useQueryClient();
  const { canWrite } = usePermissions();
  const descriptor = MASTER_TYPES.find((item) => item.key === kind)!;
  const [batchId, setBatchId] = useState<number | undefined>();
  const [search, setSearch] = useState("");
  const deferredSearch = useDebouncedSearch(search);
  const [status, setStatus] = useState<MasterStatus>("all");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [showImport, setShowImport] = useState(false);
  const [resumeId, setResumeId] = useState<number | null>(null);
  const [detailId, setDetailId] = useState<number | null>(null);
  const [notice, setNotice] = useState<ImportResult & { filename: string } | null>(null);

  const batches = useQuery({ queryKey: ["masters", kind, "batches"], queryFn: () => masterApi.batches(kind) });
  const summary = useQuery({ queryKey: ["masters", kind, "summary", batchId], queryFn: ({ signal }) => masterApi.summary(kind, batchId, signal, false), staleTime: 30_000 });
  const statistics = useQuery({ queryKey: ["masters", kind, "statistics", batchId, summary.data?.source_signature], queryFn: ({ signal }) => masterApi.summary(kind, batchId, signal), enabled: summary.data?.statistics_ready === false, staleTime: Infinity, retry: false });
  const totals = statistics.data?.source_signature === summary.data?.source_signature && statistics.data?.statistics_ready ? statistics.data : summary.data;
  const records = useQuery({ queryKey: ["masters", kind, "records", batchId, deferredSearch, status, page, pageSize], queryFn: ({ signal }) => masterApi.records(kind, { batch_id: batchId, q: deferredSearch, status, skip: (page - 1) * pageSize, limit: pageSize }, signal), enabled: search === deferredSearch, refetchInterval: searchRefreshInterval, staleTime: 30_000 });
  const searchBusy = search !== deferredSearch || searchPreparing(records.data);
  const selectedBatch = batches.data?.find((batch) => batch.id === batchId);
  const failed = batches.isError || summary.isError || records.isError;

  const imported = (result: ImportResult, filename: string) => {
    setNotice({ ...result, filename }); setShowImport(false); setResumeId(null);
    setBatchId(result.batch_id); setSearch(""); setStatus("all"); setPage(1);
    void queryClient.invalidateQueries({ queryKey: ["masters", kind] });
    void queryClient.invalidateQueries({ queryKey: ["upload", "batches"] });
  };

  return <div className="space-y-5 sm:space-y-6">
    <WorkspaceHeader icon={Database} eyebrow="Data referensi" title={<>Data Master {descriptor.label}</>} description={descriptor.description} actions={<div className="flex gap-2"><button type="button" aria-label="Muat ulang data master" onClick={() => void queryClient.invalidateQueries({ queryKey: ["masters", kind] })} className="touch-min rounded-lg border border-ui-border bg-white px-3  hover:bg-gray-100">{batches.isFetching || summary.isFetching || (records.isFetching || searchBusy) ? <PowerLoader size={16} /> : <RefreshCw size={16} />}</button>
        {canWrite && <button type="button" onClick={() => { setResumeId(null); setShowImport(true); }} disabled={showImport} className="touch-min gap-2 rounded-lg border border-ui-border bg-ui-primary px-4 text-xs font-semibold text-white  hover:bg-ui-primary-hover disabled:opacity-40"><Plus size={16} />Unggah berkas</button>}</div>} />
    <nav aria-label="Jenis data master" className="geo-tabs">
      {MASTER_TYPES.map((item) => <Link key={item.key} to={`/master/${item.key}`} aria-current={kind === item.key ? "page" : undefined} className={`touch-min whitespace-nowrap rounded-lg border border-ui-border px-5 text-xs font-semibold ${kind === item.key ? "bg-ui-primary text-white " : "bg-white hover:bg-gray-100"}`}>{item.label}</Link>)}
    </nav>
    {notice && <div role="status" className={`flex items-start justify-between gap-3 rounded-lg border p-4 text-xs ${notice.error_rows ? "border-amber-600 bg-amber-50 text-amber-900" : "border-green-600 bg-green-50 text-green-800"}`}>
      <div><p className="font-semibold">{notice.filename} berhasil disimpan.</p><p className="mt-1">{count(notice.valid_rows)} baris lolos validasi · {count(notice.error_rows)} baris perlu diperbaiki. Data asli tetap tersimpan.</p>{notice.error_rows > 0 && <button type="button" onClick={() => { setStatus("invalid"); setPage(1); }} className="mt-2 font-semibold underline">Lihat baris bermasalah</button>}</div>
      <button type="button" onClick={() => setNotice(null)} aria-label="Tutup pemberitahuan" className="p-1"><X size={16} /></button>
    </div>}
    {notice && !showImport && <ImportCompletion />}
    {canWrite && showImport && <ImportPanel key={`${kind}-${resumeId ?? "new"}`} kind={kind} resumeId={resumeId} onSaved={imported} onCancel={() => { setShowImport(false); setResumeId(null); }} onDiscard={() => { setShowImport(false); setResumeId(null); setBatchId(undefined); setNotice(null); setPage(1); }} />}
    {failed && <div role="alert" className="flex items-start gap-2 rounded-lg border border-red-600 bg-red-50 p-4 text-sm text-red-700"><AlertCircle size={18} className="shrink-0" />Data master belum dapat dimuat. Periksa koneksi dan gunakan tombol muat ulang.</div>}
    <section aria-label="Ringkasan data master" className="geo-metrics geo-metrics-4">
      {[
        { label: "Total baris", value: totals?.total_rows, icon: FileSpreadsheet, tone: "primary" },
        { label: "Lolos validasi", value: totals?.valid_rows, icon: CheckCircle2, tone: "success" },
        { label: "Koordinat belum lengkap", value: totals?.incomplete_coordinates, icon: MapPin, tone: "warning" },
        { label: "Perlu perbaikan", value: totals?.invalid_rows, icon: AlertCircle, tone: "danger" },
      ].map((card) => <MetricCard key={card.label} label={card.label} value={count(card.value)} icon={card.icon} tone={card.tone === "primary" || (card.value ?? 0) > 0 ? card.tone as MetricTone : "neutral"} loading={summary.isFetching} />)}
    </section>
    {totals?.statistics_ready === false && <div aria-label="Status statistik master" className="rounded-lg border border-ui-border bg-white p-3 text-xs">{statistics.isError ? <p role="alert">Statistik rinci belum dapat dimuat. <button type="button" onClick={() => void statistics.refetch()} className="font-semibold underline">Coba lagi statistik master</button></p> : <p role="status" className="flex items-center gap-2"><PowerLoader size={14} />Menghitung IDPEL unik dan kelengkapan koordinat. Jumlah utama dan tabel tetap dapat digunakan.</p>}</div>}
    <section className="geo-panel geo-data-panel space-y-4 p-4 sm:p-5">
      <div className="flex flex-col justify-between gap-3 lg:flex-row lg:items-end">
        <div><SectionHeading icon={Database} title="Daftar sumber master" /><p className="mt-1 text-xs text-ui-muted">{count(totals?.ready_files)} berkas siap · {count(totals?.unique_idpels)} IDPEL unik · {count(totals?.duplicate_observations)} observasi berulang</p></div>
        <label className="flex flex-col gap-1.5 text-xs font-semibold lg:min-w-80">Berkas sumber
          <select aria-label="Berkas sumber" value={batchId ?? ""} onChange={(event) => { setBatchId(event.target.value ? Number(event.target.value) : undefined); setPage(1); }} className={controlClass}><option value="">Semua berkas {descriptor.label}</option>{batches.data?.map((batch) => <option key={batch.id} value={batch.id}>{batch.filename}{batch.period ? ` · ${batch.period}` : ""}{batch.status !== "completed" ? " · Menunggu mapping" : ""}</option>)}</select>
        </label>
      </div>
      {canWrite && !!totals?.pending_files && !selectedBatch && <div className="rounded-lg border border-amber-600 bg-amber-50 p-3 text-xs text-amber-900">Ada {totals.pending_files} berkas menunggu mapping. Pilih berkas tersebut untuk melanjutkan impor.</div>}
      {canWrite && selectedBatch && selectedBatch.status !== "completed" && <div className="flex flex-col justify-between gap-3 rounded-lg border border-amber-600 bg-amber-50 p-3 text-xs text-amber-900 sm:flex-row sm:items-center"><p><strong>{selectedBatch.filename}</strong> memiliki {count(selectedBatch.total_rows)} baris. Selesaikan mapping agar masuk data referensi.</p><button type="button" onClick={() => { setResumeId(selectedBatch.id); setShowImport(true); }} className="touch-min shrink-0 rounded-lg border border-amber-700 bg-white px-3 font-semibold">Lanjutkan mapping</button></div>}
      <div className="flex flex-col gap-3 sm:flex-row"><label className="relative flex-1"><span className="sr-only">Cari data master</span><Search size={16} className="pointer-events-none absolute top-3 left-3 text-ui-muted" /><input type="search" maxLength={120} value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); }} placeholder="Cari IDPEL, nama, kode, atau nomor meter…" className={`${controlClass} w-full pl-9`} /></label>
        <select aria-label="Status kelengkapan data" value={status} onChange={(event) => { setStatus(event.target.value as MasterStatus); setPage(1); }} className={controlClass}><option value="all">Semua kondisi</option><option value="valid">Lolos validasi</option><option value="incomplete">Koordinat belum lengkap</option><option value="invalid">Perlu perbaikan</option></select></div>
      <SearchFeedback state={records.data?.search_index} waiting={search !== deferredSearch} fetching={Boolean(search) && records.isFetching} />
      <p className="text-xs text-ui-muted">Ringkasan menghitung seluruh data pada berkas terpilih. Observasi IDPEL yang berulang tetap dapat ditelusuri per sumber.</p>
      <div className="neo-scrollbar overflow-x-auto rounded-lg border border-ui-border" aria-busy={(records.isFetching || searchBusy)}>
        <table className="w-full min-w-[1050px] whitespace-nowrap text-left text-[13px]">
          <thead className="border-b border-ui-border bg-gray-100"><tr>{["Baris", "IDPEL / Nama", "Koordinat", "Kode sumber / Gardu", "Periode", "Berkas sumber", "Kondisi", "Detail"].map((label) => <th key={label} className="p-3 font-semibold">{label}</th>)}</tr></thead>
          <tbody>{(records.isPending || searchBusy) ? <tr><td colSpan={8} className="p-10 text-center text-sm" role="status">Memuat data master…</td></tr> : records.isError ? <tr><td colSpan={8} className="p-10 text-center text-red-700">Daftar data tidak dapat dimuat.</td></tr> : records.data?.items.length ? records.data.items.map((record) => <DetailRow key={record.id} onOpen={() => setDetailId(record.id)} selected={detailId === record.id} className="border-b border-gray-200">
            <td className="p-3 font-mono">{displayValue(record.row_number)}</td>
            <td className="p-3"><p className="font-mono font-semibold">{displayValue(record.fields.idpel)}</p><p className="mt-1 max-w-56 truncate text-ui-muted">{displayValue(record.fields.nama)}</p></td>
            <td className="p-3 font-mono"><p>{displayValue(record.fields.lat)}</p><p className="mt-1">{displayValue(record.fields.lon)}</p></td>
            <td className="p-3">{kind === "dil" && (record.fields.kode_dlpd || record.fields.kddk) && <><p>KODEDLPD: <span className="font-mono">{displayValue(record.fields.kode_dlpd)}</span></p><p className="mt-1">KDDK: <span className="font-mono">{displayValue(record.fields.kddk)}</span></p></>}{record.fields.kode_dil && <p className="mt-1">Kode DIL: <span className="font-mono">{displayValue(record.fields.kode_dil)}</span></p>}<p className="mt-1">Gardu: <span className="font-mono">{displayValue(record.fields.kode_gardu)}</span></p></td>
            <td className="p-3">{displayValue(record.period)}</td><td className="p-3"><p className="max-w-48 truncate" title={record.filename}>{record.filename}</p>{record.source_sheet && <p className="mt-1 text-xs text-ui-muted">Sheet: {record.source_sheet}</p>}</td><td className="p-3"><RecordBadge record={record} />{kind === "dil" && record.fields.status_dil && <p className="mt-1 text-xs text-ui-muted">STATUS_DIL: {displayValue(record.fields.status_dil)}</p>}</td>
            <td className="p-3"><button type="button" onClick={() => setDetailId(record.id)} aria-label={`Lihat detail baris ${record.row_number ?? record.id}`} className="touch-min rounded-lg border border-ui-border px-3 font-semibold hover:bg-gray-100">Detail</button></td>
          </DetailRow>) : <tr><td colSpan={8} className="p-10 text-center"><Database size={28} className="mx-auto mb-3 text-ui-muted" /><p className="text-sm font-semibold">{search || status !== "all" ? "Tidak ada data sesuai pencarian." : "Belum ada data master yang siap ditampilkan."}</p><p className="mt-1 text-xs text-ui-muted">{search || status !== "all" ? "Sesuaikan pencarian atau filter kondisi data." : "Unggah berkas dan konfirmasi pemetaan kolom untuk menambahkan referensi."}</p></td></tr>}</tbody>
        </table>
      </div>
      <PreviewPagination context="master" page={page} pageSize={pageSize} total={searchBusy ? undefined : records.data?.total} loading={(records.isFetching || searchBusy)} key={`${batchId}-${deferredSearch}-${status}-${pageSize}`} onPageChange={setPage} onPageSizeChange={setPageSize} />
    </section>
    {detailId !== null && <RecordDetail key={detailId} kind={kind} id={detailId} onClose={() => setDetailId(null)} />}
  </div>;
}

export default function MasterPage() {
  const { kind } = useParams();
  if (!MASTER_TYPES.some((item) => item.key === kind)) return <Navigate to="/master/prabayar" replace />;
  return <MasterWorkspace key={kind} kind={kind as MasterKind} />;
}
