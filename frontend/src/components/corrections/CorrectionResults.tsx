import { DetailRow } from "@/components/data/DetailRow";
import { FileCheck2, SlidersHorizontal, ListChecks } from "lucide-react";
import { WorkspaceHeader, SectionHeading } from "@/components/layout/WorkspaceHeader";
import { useDebouncedSearch } from "@/hooks/useDebouncedSearch";
import { SearchFeedback } from "@/components/data/SearchFeedback";
import { searchPreparing, searchRefreshInterval } from "@/lib/search";
import { MetricCard, type MetricTone } from "@/components/data/MetricCard";
import { StatStrip } from "@/components/data/StatStrip";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ResultDetail } from "@/components/corrections/ResultDetail";
import { AutomaticExtensionNote } from "@/components/corrections/AutomaticExtensionNote";
import { CorrectionReviewPanel } from "@/components/corrections/CorrectionReviewPanel";
import { DecisionHistory } from "@/components/corrections/DecisionHistory";
import type { ApiError } from "@/lib/api";
import { buttonClass } from "@/lib/button";
import { CORRECTION_TYPES, correctionApi } from "@/lib/corrections";
import type { CorrectionKind } from "@/lib/master";
import { downloadSpreadsheet, resultsApi, type ProcessHistory, type ProcessingFilter, type ResultFilter, type ResultSearchField, type SavedResult } from "@/lib/results";

const control = "min-w-0 rounded-lg border border-ui-border bg-white px-3 py-2 text-sm disabled:opacity-50";
const searchFields: Record<ResultSearchField, { label: string; placeholder: string; help: string }> = {
  all: { label: "Semua kolom", placeholder: "Cari identitas, nama, sumber, atau petugas", help: "Mencari pada seluruh atribut pencarian, termasuk baris sumber. Pilih Baris sumber untuk mencari satu nomor secara tepat." },
  row_number: { label: "Baris sumber", placeholder: "Masukkan nomor baris, misalnya 80", help: "Hanya mencari nomor baris asli berkas target yang sama persis. Status pilihan, pemeriksaan, dan radius tetap berlaku." },
  objectid: { label: "OBJECTID", placeholder: "Masukkan OBJECTID atau sebagian nilainya", help: "Hanya mencari OBJECTID target. Nol di depan dan karakter khusus tetap diperhitungkan." },
  agenda: { label: "Nomor agenda", placeholder: "Masukkan nomor agenda atau sebagian nilainya", help: "Hanya mencari nomor agenda yang ditampilkan pada hasil." },
  idpel: { label: "IDPEL", placeholder: "Masukkan IDPEL atau sebagian nilainya", help: "Hanya mencari IDPEL awal target atau IDPEL kandidat pilihan aktif." },
};
const count = (value: number | undefined) => (value ?? 0).toLocaleString("id-ID");

export function CorrectionResults({ process, processes, category }: { process?: ProcessHistory; processes: ProcessHistory[]; category: CorrectionKind }) {
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const [searchField, setSearchField] = useState<ResultSearchField>("all");
  const q = useDebouncedSearch(search, 200);
  const searchMode = searchFields[searchField];
  const rowTerm = search.trim();
  const validSearch = searchField !== "row_number" || !rowTerm || (/^[0-9]{1,10}$/.test(rowTerm) && Number(rowTerm) >= 1 && Number(rowTerm) <= 2147483647);
  const [status, setStatus] = useState<ResultFilter>("selected");
  const [processingStatus, setProcessingStatus] = useState<ProcessingFilter>("all");
  const [page, setPage] = useState(1);
  const [selectedRow, setSelectedRow] = useState<SavedResult | null>(null);
  const descriptor = CORRECTION_TYPES.find((item) => item.key === category)!;
  const versions = useQuery({ queryKey: ["correction-result-versions", category, process?.id, process?.generation], queryFn: ({ signal }) => correctionApi.check(category, process!.id, signal), enabled: !!process, staleTime: 30_000 });
  const generation = Number(params.get("generation")) || versions.data?.latest_run.generation || process?.generation;
  const radiusChoice = params.get("radius_meters");
  const filterRadius = radiusChoice === null ? undefined : Number(radiusChoice);
  const selectedRun = versions.data?.runs.find((run) => run.generation === generation);
  const validRadius = filterRadius === undefined || (Number.isFinite(filterRadius) && filterRadius > 0 && filterRadius <= (selectedRun?.radius_meters ?? 100000));
  const results = useQuery({ queryKey: ["correction-results", process?.id, generation, filterRadius, q, searchField, status, processingStatus, page], queryFn: ({ signal }) => resultsApi.rows(category, process!.id, { q, status, skip: (page - 1) * 25, limit: 25, generation, radius_meters: filterRadius, processing_status: processingStatus, search_field: searchField }, signal), enabled: !!process && !!generation && validRadius && validSearch && search === q, retry: false, refetchInterval: (query) => query.state.status === "error" ? false : searchRefreshInterval(query) || 5000 });
  const searchBusy = validSearch && !results.isError && (search !== q || searchPreparing(results.data));
  const reload = useMutation({ mutationFn: () => results.refetch({ cancelRefetch: false }) });
  const summary = results.data?.summary;
  const choices = summary?.saved_choices;
  const activeRadius = filterRadius ?? summary?.radius_meters;
  const exportHeaders = results.data?.export_headers ?? [];
  const pages = Math.max(1, Math.ceil((results.data?.total ?? 0) / 25));
  const download = useMutation({ mutationFn: () => resultsApi.download(category, process!.id, summary!.generation, filterRadius ?? summary!.radius_meters, q, status, processingStatus, searchField), onSuccess: (file) => {
    downloadSpreadsheet(file.blob, file.filename);
  } });
  const mapUrl = `/peta-koreksi?category=${category}&batch_id=${process?.batch_id}&process_id=${process?.id}${generation ? `&generation=${generation}` : ""}${filterRadius !== undefined && validRadius ? `&radius_meters=${filterRadius}` : ""}`;
  return <div className="space-y-5">
    <AutomaticExtensionNote extension={summary?.automatic_extension} />
    <WorkspaceHeader icon={FileCheck2} eyebrow="Hasil rekonsiliasi" title="Hasil Koreksi" description={`${descriptor.label} ? Pilihan tersimpan dari peta dan pemilihan otomatis.`} actions={<button type="button" aria-label="Muat ulang hasil" aria-busy={reload.isPending} onClick={() => reload.mutate()} disabled={!process || !validRadius || !validSearch || results.isPending || searchBusy || reload.isPending} className={buttonClass.secondary}>{reload.isPending ? "Memuat ulang..." : "Muat ulang hasil"}</button>} />
    <nav aria-label="Kategori hasil koreksi" className="geo-tabs">{CORRECTION_TYPES.map((item) => <Link key={item.key} aria-current={item.key === category ? "page" : undefined} className={item.key === category ? buttonClass.primary : buttonClass.secondary} to={`/result?category=${item.key}`}>{item.label}</Link>)}</nav>
    <section className="geo-context space-y-3"><SectionHeading icon={SlidersHorizontal} title="Pemeriksaan dan cakupan hasil" /><div className="grid items-end gap-3 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)]"><label className="flex min-w-0 flex-col gap-1 text-xs font-semibold">Pemeriksaan hasil<select aria-label="Pemeriksaan hasil koreksi" value={process?.id ?? ""} onChange={(event) => setParams({ category, process_id: event.target.value })} className={control}><option value="" disabled>Pilih pemeriksaan</option>{processes.filter((item) => item.category === category).map((item) => <option key={item.id} value={item.id}>#{item.id} · {item.filename} · {count(item.chosen_count)} pilihan</option>)}</select></label>
      {process && <label className="flex flex-col gap-1 text-xs font-semibold">Versi radius pemeriksaan<select aria-label="Versi radius hasil koreksi" disabled={!versions.data || download.isPending} value={generation ?? ""} onChange={(event) => { setPage(1); setSelectedRow(null); setParams({ category, process_id: String(process.id), generation: event.target.value }); }} className={control}>{versions.data?.runs.map((run) => <option key={run.id} value={run.generation}>{run.radius_meters.toLocaleString("id-ID")} m · Versi {run.generation} · {run.status === "completed" ? "Selesai" : "Hasil sementara"}</option>)}</select></label>}
      {process && <label className="flex flex-col gap-1 text-xs font-semibold">Filter radius hasil / ekspor (meter)<input aria-label="Filter radius hasil ekspor (meter)" type="number" min="0.01" max={selectedRun?.radius_meters ?? 100000} step="any" value={radiusChoice ?? summary?.radius_meters ?? selectedRun?.radius_meters ?? ""} disabled={download.isPending} onChange={(event) => { const next = new URLSearchParams(window.location.search); next.set("radius_meters", event.target.value); setPage(1); setSelectedRow(null); setParams(next, { replace: true }); }} className={control} /></label>}
      </div>
      {!validRadius && <p role="alert" className="text-sm text-red-700">Filter radius harus lebih dari 0 dan maksimal {selectedRun?.radius_meters ?? 100000} meter sesuai versi pemeriksaan.</p>}
      {process && <div className="flex flex-wrap gap-4 text-xs font-semibold"><Link to={mapUrl} className="underline">Buka Peta Koreksi</Link><Link to={`/koreksi/${descriptor.slug}?batch_id=${process.batch_id}&process_id=${process.id}`} className="underline">Lanjutkan pemeriksaan dan tinjau PDPJ</Link><Link to={`/history?process_id=${process.id}${generation ? `&generation=${generation}` : ""}`} className="underline">Buka Riwayat Proses</Link></div>}
      {summary && <p className="text-xs">Pemeriksaan #{summary.process_id} · Berkas {summary.filename} · Acuan PDPJ #{summary.pdpj_review_id} · Versi pemeriksaan {summary.generation} · Radius pencarian {summary.radius_meters} m. Tabel dan ekspor memakai filter {filterRadius ?? summary.radius_meters} m.</p>}
      {summary?.partial && <p role="status" className="border border-amber-700 bg-amber-50 p-3 text-sm text-amber-950">Hasil sebagian: {count(summary.saved_rows)} dari {count(summary.total_targets)} baris sudah diperiksa dan tersimpan. Pilihan aktif tetap tersedia saat sisa pemeriksaan dilanjutkan. Status saat ini: {summary.processing_state === "paused" ? "dijeda" : summary.processing_state === "failed" ? "terhenti" : "pemeriksaan belum selesai"}.</p>}
    </section>
    {process && <CorrectionReviewPanel key={`${process.id}:${generation}`} kind={category} processId={process.id} generation={generation} />}
    {!process ? <p className="rounded-lg border border-gray-300 bg-white p-5">Belum ada pemeriksaan pada kategori ini. Mulai dari <Link className="font-semibold underline" to={`/koreksi/${descriptor.slug}`}>Data Koreksi</Link>.</p> : <>
      <section aria-label="Ringkasan hasil koreksi" className="space-y-2">
        <p className="text-xs text-ui-muted">Ringkasan seluruh berkas pada versi terpilih. Angka tidak berubah saat pencarian atau filter tabel diubah.</p>
        <div className="geo-metrics md:grid-cols-3">
          <MetricCard label="Total baris sumber" value={summary?.total_targets} compact tone="primary" loading={results.isPending} />
          <MetricCard label="Memiliki pilihan aktif" value={summary?.chosen_count} compact tone="success" loading={results.isPending} />
          <MetricCard label="Tanpa pilihan aktif" value={summary?.not_selected} compact tone={summary?.not_selected ? "warning" : "neutral"} loading={results.isPending} />
        </div>
        {validRadius && choices && <p className="text-xs text-ui-muted">{count(choices.within_radius_count)} pilihan berada dalam radius {choices.radius_meters.toLocaleString("id-ID")} m pada seluruh berkas.</p>}
        {validRadius && !!choices?.outside_radius_count && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">{count(choices.outside_radius_count)} pilihan aktif di luar radius {choices.radius_meters.toLocaleString("id-ID")} m tetap tersimpan dan tidak dimasukkan dalam tabel atau ekspor dengan radius ini.</p>}
        {validRadius && !!choices?.unknown_distance_count && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">{count(choices.unknown_distance_count)} pilihan aktif belum memiliki jarak yang valid dan tidak dimasukkan dalam tabel atau ekspor berfilter radius.</p>}
      </section>
      <details className="text-xs"><summary className="cursor-pointer font-medium">Detail pemeriksaan</summary><StatStrip label="Statistik pemeriksaan" items={[
        ["Baris diperiksa", summary?.saved_rows, "neutral"], ["Belum diproses", summary?.not_processed, "warning"],
        ["Target memiliki kandidat", summary?.matched_targets, "success"],
      ].map(([label, value, tone]) => ({ label: String(label), value: count(value as number | undefined), tone: tone as MetricTone }))} /></details>
      <section aria-label="Daftar hasil koreksi" className="geo-panel geo-data-panel space-y-4 p-4"><SectionHeading icon={ListChecks} title="Pratinjau hasil ekspor" />
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-xs font-semibold">Cari berdasarkan<select aria-label="Cari hasil berdasarkan" value={searchField} onChange={(event) => { setSearchField(event.target.value as ResultSearchField); setSearch(""); setPage(1); setSelectedRow(null); }} className={control}>{Object.entries(searchFields).map(([value, field]) => <option key={value} value={value}>{field.label}</option>)}</select></label>
          <label className="flex min-w-48 flex-1 flex-col gap-1 text-xs font-semibold">Pencarian<input aria-label="Cari hasil koreksi" type="search" maxLength={120} value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); }} placeholder={searchMode.placeholder} inputMode={searchField === "row_number" ? "numeric" : "text"} aria-invalid={!validSearch || undefined} aria-describedby={validSearch ? "result-search-help" : "result-search-error"} className={control} /></label>
          <label className="flex flex-col gap-1 text-xs font-semibold">Status pilihan<select aria-label="Filter hasil pilihan" value={status} onChange={(event) => { setStatus(event.target.value as ResultFilter); setPage(1); }} className={control}>{([["all", "Semua status pilihan"], ["selected", "Memiliki pilihan aktif"], ["never_selected", "Belum pernah dipilih"], ["cancelled", "Pilihan dibatalkan"]] as const).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
          <button type="button" disabled={results.isError || !validRadius || !validSearch || download.isPending || results.isPending || searchBusy || q !== search || !results.data?.total} onClick={() => download.mutate()} className={buttonClass.primary}>{download.isPending ? "Menyiapkan ekspor..." : "Ekspor hasil XLSX"}</button>
        </div>
        <p id="result-search-help" className="text-xs text-ui-muted">{searchMode.help}</p>
        {!validSearch && <p id="result-search-error" role="alert" className="text-xs text-red-700">Nomor baris harus berupa bilangan bulat antara 1 dan 2147483647.</p>}
        <details className="text-xs"><summary className="cursor-pointer font-medium">Filter lanjutan{processingStatus !== "all" ? " (aktif)" : ""}</summary>
          <label className="mt-3 flex w-fit max-w-full flex-col gap-1 text-xs font-semibold">Status pemeriksaan<select aria-label="Status pemeriksaan hasil" value={processingStatus} onChange={(event) => { setProcessingStatus(event.target.value as ProcessingFilter); setPage(1); }} className={control}><option value="all">Semua status pemeriksaan</option><option value="processed">Sudah diperiksa</option><option value="not_processed">Belum diproses</option></select></label>
        </details>
        <div aria-label="Cakupan ekspor" className="space-y-1 text-xs text-ui-muted">
          <p>{!validSearch ? "Cakupan ekspor belum tersedia: nomor baris tidak valid." : results.isError ? "Cakupan ekspor belum dapat dimuat. Coba muat ulang hasil." : results.isPending || searchBusy || !validRadius ? "Memperbarui cakupan ekspor..." : `${count(results.data?.total)} baris sesuai filter · Radius ≤ ${activeRadius?.toLocaleString("id-ID")} m`}{processingStatus !== "all" && <> · {processingStatus === "processed" ? "Sudah diperiksa" : "Belum diproses"}</>}</p>
          <p>Ekspor mencakup seluruh hasil filter, termasuk halaman berikutnya. Pilihan di luar radius dan pilihan dengan jarak tidak valid dikecualikan.</p>
        </div>
        {validSearch && !results.isError && <SearchFeedback state={results.data?.search_index} waiting={search !== q} fetching={Boolean(search) && results.isPending && results.isFetching} />}
        <p className="text-xs text-ui-muted">Pratinjau mengikuti kolom dan data ekspor dengan tambahan nomor baris sumber khusus tabel, sesuai pencarian, status, dan radius aktif. Klik Detail untuk melihat perbandingan, petugas, dan riwayat pilihan.</p>
        {(results.isError || download.isError) && <p role="alert" className="text-sm text-red-700">{(results.error as ApiError | null)?.message ?? (download.error as ApiError | null)?.message ?? "Hasil belum dapat dimuat."}</p>}
        <div className="overflow-x-auto"><table className="w-full min-w-[1800px] text-left text-[13px]">
          <thead><tr><th scope="col" className="whitespace-nowrap p-3" title="Nomor baris asli pada berkas target; khusus pratinjau">Baris sumber</th>{exportHeaders.map((label) => <th key={label} scope="col" className="whitespace-nowrap p-3">{label}</th>)}<th scope="col" className="p-3">Detail</th></tr></thead>
          <tbody>{!validSearch ? <tr><td colSpan={exportHeaders.length + 2} className="p-6 text-center">Perbaiki nomor baris untuk menampilkan hasil.</td></tr> : results.isError ? <tr><td colSpan={exportHeaders.length + 2} className="p-6 text-center">Hasil belum dapat dimuat. Coba tombol Muat ulang hasil.</td></tr> : (results.isPending || searchBusy) ? <tr><td colSpan={exportHeaders.length + 2} className="p-6 text-center">Memuat hasil koreksi...</td></tr> : results.data?.items.length ? results.data.items.map((row) => <DetailRow key={row.record_id} onOpen={() => setSelectedRow(row)} selected={selectedRow?.record_id === row.record_id} className="border-t border-gray-200">
            <td className="p-3 align-top font-mono">{row.row_number}</td>
            {exportHeaders.map((header, index) => <td key={header} className="whitespace-pre-line p-3 align-top font-mono">{header === "Jarak Kandidat (m)" && typeof row.export_values[index] === "number"
              ? `${row.export_values[index].toLocaleString("id-ID", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} m`
              : row.export_values[index] ?? ""}</td>)}
            <td className="p-3 align-top"><button type="button" aria-label={`Detail hasil baris ${row.row_number}`} className={buttonClass.secondary} onClick={() => setSelectedRow(row)}>Detail</button></td>
          </DetailRow>) : <tr><td colSpan={exportHeaders.length + 2} className="p-6 text-center">Tidak ada data yang cocok dengan pencarian dan filter aktif.</td></tr>}</tbody>
        </table></div>
        <footer className="flex flex-wrap items-center justify-between gap-2 text-xs"><span>{count(results.data?.total)} baris · Halaman {page} dari {pages}</span><div className="flex gap-2"><button type="button" className={buttonClass.secondary} disabled={page <= 1 || (results.isFetching || searchBusy)} onClick={() => setPage(page - 1)}>Hasil sebelumnya</button><button type="button" className={buttonClass.secondary} disabled={page >= pages || (results.isFetching || searchBusy)} onClick={() => setPage(page + 1)}>Hasil berikutnya</button></div></footer>
      </section>
      <DecisionHistory key={`${process.id}-${generation}`} kind={category} processId={process.id} generation={generation} radius={summary?.radius_meters} />
      {selectedRow && <ResultDetail key={`${process.id}-${selectedRow.record_id}-${generation}`} row={results.data?.items.find((row) => row.record_id === selectedRow.record_id) ?? selectedRow} category={category} processId={process.id} generation={generation} radius={summary?.radius_meters} onClose={() => setSelectedRow(null)} />}
    </>}
  </div>;
}
