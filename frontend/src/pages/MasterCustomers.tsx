import { DetailRow } from "@/components/data/DetailRow";
import { InspectionDrawer } from "@/components/data/InspectionDrawer";
import { MetricCard } from "@/components/data/MetricCard";
import { PreviewPagination } from "@/components/data/PreviewPagination";
import { StatusBadge } from "@/components/data/StatusBadge";
import { SectionHeading } from "@/components/layout/WorkspaceHeader";
import { api } from "@/lib/api";
import { buttonClass } from "@/lib/button";
import { displayValue } from "@/lib/master";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertCircle, Database, FileSpreadsheet, MapPin, X } from "lucide-react";
import { useState } from "react";

interface Customer {
  id: number;
  idpel: string | null;
  name: string | null;
  service: string | null;
  longitude: number | null;
  latitude: number | null;
  filename: string | null;
  source_sheet: string | null;
  period: string | null;
  is_valid: boolean;
}

interface CustomerPage {
  batch_id: number | null;
  total: number;
  items: Customer[];
}

interface CustomerSummary {
  coordinates_pr_pc: number;
  coordinates_dil: number;
  incomplete_coordinates: number;
  invalid_rows: number;
}

const columns = ["No", "IDPEL", "Nama", "Jenis Layanan", "Koordinat X", "Koordinat Y", "Sumber / Sheet", "Kondisi", "Detail"];

function CustomerCondition({ customer }: { customer: Customer }) {
  if (!customer.is_valid) return <StatusBadge tone="danger">Perlu perbaikan</StatusBadge>;
  if (customer.longitude === null || customer.latitude === null) {
    return <StatusBadge tone="warning">Koordinat belum lengkap</StatusBadge>;
  }
  return <StatusBadge tone="success">Lengkap</StatusBadge>;
}

export default function MasterCustomers() {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [selected, setSelected] = useState<Customer | null>(null);
  const skip = (page - 1) * pageSize;
  const records = useQuery({
    queryKey: ["masters", "pelanggan", "records", page, pageSize],
    queryFn: async ({ signal }) => (await api.get<CustomerPage>("/master/pelanggan/records", {
      params: { skip, limit: pageSize }, signal,
    })).data,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
  const batchId = records.data?.batch_id;
  const summary = useQuery({
    queryKey: ["masters", "pelanggan", "summary", batchId],
    queryFn: async ({ signal }) => (await api.get<CustomerSummary>("/master/pelanggan/summary", {
      params: { batch_id: batchId }, signal,
    })).data,
    enabled: batchId != null,
    staleTime: 30_000,
  });
  const customerSummary = summary.data;
  const emptyValue = batchId === null ? 0 : undefined;
  const cards = [
    { label: "Total IDPEL Unik", value: records.data?.total, icon: Database },
    { label: "Koordinat dari PR/PC", value: customerSummary?.coordinates_pr_pc ?? emptyValue, icon: FileSpreadsheet },
    { label: "Koordinat dari DIL", value: customerSummary?.coordinates_dil ?? emptyValue, icon: MapPin },
    { label: "Koordinat Belum Lengkap", value: customerSummary?.incomplete_coordinates ?? emptyValue, icon: MapPin },
    { label: "Perlu Perbaikan", value: customerSummary?.invalid_rows ?? emptyValue, icon: AlertCircle },
  ];
  const loadingRows = records.isPending || records.isPlaceholderData;

  return <div className="space-y-5 sm:space-y-6">
    <h1 className="sr-only">Master Pelanggan</h1>
    <section aria-label="Ringkasan master pelanggan" className="geo-metrics md:grid-cols-3 xl:grid-cols-5">
      {cards.map((card, index) => <MetricCard
        key={card.label}
        {...card}
        tone={index === 0 ? "primary" : "neutral"}
        loading={index === 0 ? records.isPending : records.isPending || summary.isFetching}
      />)}
    </section>
    {summary.isError && <p role="alert" className="text-sm text-red-700">Ringkasan koordinat belum dapat dimuat. <button type="button" onClick={() => void summary.refetch()} className="font-semibold underline">Coba lagi</button></p>}
    <section className="geo-panel geo-data-panel space-y-4 p-4 sm:p-5">
      <SectionHeading icon={Database} title="Daftar Master Pelanggan" />
      <div className="neo-scrollbar overflow-x-auto rounded-lg border border-ui-border" aria-busy={loadingRows}>
        <table className="w-full min-w-[970px] text-left text-[13px]">
          <thead className="border-b border-ui-border bg-gray-100">
            <tr>{columns.map((column) => <th key={column} scope="col" className="whitespace-nowrap p-3 font-semibold">{column}</th>)}</tr>
          </thead>
          <tbody>
            {loadingRows ? <tr><td colSpan={columns.length} className="p-10 text-center" role="status">Memuat data master pelanggan…</td></tr>
              : records.isError ? <tr><td colSpan={columns.length} className="p-10 text-center text-red-700" role="alert">Daftar master pelanggan belum dapat dimuat. <button type="button" onClick={() => void records.refetch()} className="font-semibold underline">Coba lagi</button></td></tr>
                : records.data?.items.length ? records.data.items.map((customer, index) => <DetailRow
                  key={customer.id} onOpen={() => setSelected(customer)} selected={selected?.id === customer.id} className="border-b border-gray-200"
                >
                  <td className="p-3 tabular-nums">{skip + index + 1}</td>
                  <td className="p-3 font-mono font-semibold">{displayValue(customer.idpel)}</td>
                  <td className="p-3">{displayValue(customer.name)}</td>
                  <td className="p-3">{displayValue(customer.service)}</td>
                  <td className="p-3 font-mono">{displayValue(customer.longitude)}</td>
                  <td className="p-3 font-mono">{displayValue(customer.latitude)}</td>
                  <td className="p-3"><p className="break-words">{displayValue(customer.filename)}</p>{customer.source_sheet && <p className="mt-1 break-words text-xs text-ui-muted">{customer.source_sheet}</p>}</td>
                  <td className="p-3"><CustomerCondition customer={customer} /></td>
                  <td className="p-3"><button type="button" onClick={() => setSelected(customer)} aria-label={`Lihat detail master pelanggan baris ${skip + index + 1}`} className={buttonClass.secondary}>Detail</button></td>
                </DetailRow>)
                  : <tr><td colSpan={columns.length} className="p-10 text-center text-ui-muted">Belum ada data master pelanggan yang siap ditampilkan.</td></tr>}
          </tbody>
        </table>
      </div>
      <PreviewPagination context="master" page={page} pageSize={pageSize} total={records.data?.total} loading={loadingRows} onPageChange={setPage} onPageSizeChange={setPageSize} />
    </section>
    {selected && <InspectionDrawer label="Detail master pelanggan" onClose={() => setSelected(null)}>{(close) => <>
      <header className="geo-drawer-header flex items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">Detail master pelanggan</h2>
        <button type="button" onClick={close} aria-label="Tutup detail master pelanggan" className={buttonClass.secondary}><X size={18} /></button>
      </header>
      <div className="geo-drawer-content space-y-4 p-5">
        <CustomerCondition customer={selected} />
        <dl className="grid grid-cols-2 gap-3 text-sm">
          {[
            ["IDPEL", selected.idpel], ["Nama", selected.name], ["Jenis Layanan", selected.service],
            ["Periode", selected.period], ["Koordinat X", selected.longitude], ["Koordinat Y", selected.latitude],
            ["Berkas sumber", selected.filename], ["Sheet", selected.source_sheet],
          ].map(([label, value]) => <div key={label} className="rounded-lg border border-ui-border p-3">
            <dt className="text-xs font-semibold text-ui-muted">{label}</dt><dd className="mt-1 break-words">{displayValue(value)}</dd>
          </div>)}
        </dl>
      </div>
    </>}</InspectionDrawer>}
  </div>;
}
