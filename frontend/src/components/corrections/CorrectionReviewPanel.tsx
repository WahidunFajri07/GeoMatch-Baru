import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ClipboardCheck, LockKeyhole, RotateCcw, X } from "lucide-react";
import { InspectionDrawer } from "@/components/data/InspectionDrawer";
import { PowerLoader } from "@/components/data/PowerLoader";
import { usePermissions } from "@/hooks/usePermissions";
import { buttonClass } from "@/lib/button";
import type { ApiError } from "@/lib/api";
import type { CorrectionKind } from "@/lib/master";
import type { CorrectionCheck } from "@/lib/corrections";
import { localTime, workStatusLabel } from "@/lib/results";
import { reviewApi, type ReviewInfo } from "@/lib/review";

const control = "w-full rounded-lg border border-ui-border bg-white px-3 py-2 text-sm";
const count = (value: number) => value.toLocaleString("id-ID");

export function CorrectionReviewPanel({ kind, processId, generation }: { kind: CorrectionKind; processId: number; generation?: number }) {
  const { canWrite, canDelete: isAdmin } = usePermissions();
  const client = useQueryClient();
  const [action, setAction] = useState<"finalize" | "reopen" | null>(null);
  const [note, setNote] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [acceptUnselected, setAcceptUnselected] = useState(false);
  const [notice, setNotice] = useState("");
  const queryKey = ["correction-review", kind, processId, generation];
  const state = useQuery({ queryKey, queryFn: ({ signal }) => reviewApi.get(kind, processId, generation, signal), refetchInterval: 5000 });
  const preview = useQuery({ queryKey: [...queryKey, "preview"], queryFn: ({ signal }) => reviewApi.preview(kind, processId, state.data!.generation, signal), enabled: action === "finalize" && !!state.data, staleTime: 0, refetchOnWindowFocus: false });
  const updated = (value: ReviewInfo) => {
    client.setQueryData(queryKey, value);
    setAction(null); setNote(""); setConfirmed(false); setAcceptUnselected(false);
    setNotice(value.state === "finalized" ? "Peninjauan selesai. Hasil terkunci dan tetap dapat diekspor." : "Peninjauan dapat dilanjutkan.");
    for (const key of [["correction-review", kind, processId], ["corrections", kind], ["process-history"], ["correction-results", processId], ["correction-result-versions", kind, processId]]) void client.invalidateQueries({ queryKey: key });
  };
  const refreshOnError = () => { setConfirmed(false); setAcceptUnselected(false); void state.refetch(); void client.invalidateQueries({ queryKey: [...queryKey, "preview"] }); };
  const start = useMutation({ mutationFn: () => reviewApi.start(kind, processId, { generation: state.data!.generation, revision: state.data!.revision }), onSuccess: updated, onError: refreshOnError });
  const finalize = useMutation({ mutationFn: () => reviewApi.finalize(kind, processId, { generation: preview.data!.generation, revision: preview.data!.revision, fingerprint: preview.data!.fingerprint, request_key: crypto.randomUUID(), confirmed: true, accept_unselected: acceptUnselected, note: note.trim() }), onSuccess: updated, onError: refreshOnError });
  const reopen = useMutation({ mutationFn: () => reviewApi.reopen(kind, processId, { generation: state.data!.generation, revision: state.data!.revision, note: note.trim() }), onSuccess: updated, onError: refreshOnError });
  const busy = start.isPending || finalize.isPending || reopen.isPending;
  const data = state.data;
  useEffect(() => {
    if (!data || data.historical) return;
    const key = ["corrections", kind, "check", processId];
    const check = client.getQueryData<CorrectionCheck>(key);
    if (check?.latest_run.generation === data.generation && check.review_status !== data.state) {
      client.setQueryData<CorrectionCheck>(key, { ...check, review_status: data.state, work_status: data.work_status });
      void client.invalidateQueries({ queryKey: ["process-history"] });
    }
  }, [data, kind, processId, client]);
  const open = (next: "finalize" | "reopen") => { setAction(next); setNote(""); setConfirmed(false); setAcceptUnselected(false); setNotice(""); finalize.reset(); reopen.reset(); };
  const error = (start.error ?? finalize.error ?? reopen.error ?? state.error) as ApiError | null;
  const exceptions = (preview.data?.counts.unselected ?? 0) > 0 || (preview.data?.counts.outside_radius ?? 0) > 0;
  return <section aria-label="Peninjauan hasil koreksi" className="geo-panel space-y-3 p-4">
    <div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="flex items-center gap-2 text-sm font-semibold"><ClipboardCheck size={18} />Peninjauan hasil</h2><p role="status" className="mt-1 text-sm font-semibold">{data ? workStatusLabel({ work_status: data.work_status, matching_status: "completed", review_status: data.state }) : "Memuat status peninjauan…"}</p></div><div className="flex flex-wrap gap-2">
      {canWrite && data?.can_start && <button type="button" disabled={busy || state.isFetching} onClick={() => start.mutate()} className={buttonClass.primary}>{start.isPending ? <PowerLoader size={16} /> : <ClipboardCheck size={16} />}Mulai peninjauan</button>}
      {canWrite && data?.can_finalize && <button type="button" disabled={busy || state.isFetching} onClick={() => open("finalize")} className={buttonClass.success}><CheckCircle2 size={16} />Selesaikan peninjauan</button>}
      {isAdmin && data?.can_reopen && <button type="button" disabled={busy || state.isFetching} onClick={() => open("reopen")} className={buttonClass.secondary}><RotateCcw size={16} />Buka kembali peninjauan</button>}
    </div></div>
    {data && <p className="text-xs text-ui-muted">Versi {data.generation}. {data.historical ? "Versi historis hanya dapat ditinjau; tindakan tersedia pada versi terbaru." : data.state === "finalized" ? "Pilihan kandidat dan pemeriksaan ulang dikunci. Admin dapat membuka kembali dengan alasan." : data.can_start ? "Pemeriksaan selesai. Mulai peninjauan untuk memeriksa pilihan kandidat dan bukti sumber." : data.can_finalize ? "Tinjau pilihan dan baris yang belum dipilih sebelum menyelesaikan peninjauan." : "Selesaikan pemeriksaan aktif sebelum finalisasi. Pilihan pada baris yang sudah tersimpan tetap dapat ditinjau."}</p>}
    {data?.started_by && <p className="text-xs">Dimulai oleh {data.started_by}{data.started_at ? ` · ${localTime(data.started_at)}` : ""}.</p>}
    {data?.state === "finalized" && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm"><p className="flex items-center gap-2 font-semibold text-emerald-900"><LockKeyhole size={16} />Diselesaikan oleh {data.finalized_by ?? "petugas"}{data.finalized_at ? ` · ${localTime(data.finalized_at)}` : ""}</p>{data.snapshot && <p className="mt-1 text-xs">{count(data.snapshot.selected)} pilihan aktif · {count(data.snapshot.unselected)} baris tanpa pilihan saat finalisasi.</p>}{data.note && <p className="mt-2 whitespace-pre-wrap text-xs">Catatan: {data.note}</p>}</div>}
    {data?.state !== "finalized" && data?.reopened_by && <p className="rounded-lg bg-amber-50 p-3 text-xs text-amber-950">Dibuka kembali oleh {data.reopened_by}: {data.reopen_reason}</p>}
    {!!data?.history?.length && <details className="text-xs"><summary className="cursor-pointer font-semibold">Riwayat peninjauan ({data.history.length})</summary><ol className="mt-3 space-y-2">{data.history.map((event, index) => <li key={`${event.at}:${index}`} className="rounded-lg border border-ui-border p-3"><p className="font-semibold">{{ started: "Peninjauan dimulai", finalized: "Peninjauan diselesaikan", reopened: "Peninjauan dibuka kembali" }[event.action]}</p><p className="mt-1 text-ui-muted">{event.actor} · {localTime(event.at)}</p>{event.note && <p className="mt-2 whitespace-pre-wrap">{event.note}</p>}{event.counts && <p className="mt-1">{count(event.counts.selected)} pilihan aktif · {count(event.counts.unselected)} baris tanpa pilihan.</p>}</li>)}</ol></details>}
    {notice && <p role="status" className="text-sm text-emerald-800">{notice}</p>}
    {error && <p role="alert" className="text-sm text-red-700">{error.message}</p>}
    {action && <InspectionDrawer label={action === "finalize" ? "Selesaikan peninjauan koreksi" : "Buka kembali peninjauan koreksi"} onClose={() => setAction(null)} closeDisabled={busy}>{(close) => <div className="flex min-h-full flex-col"><header className="geo-drawer-header"><div><h2 className="text-lg font-semibold">{action === "finalize" ? "Selesaikan peninjauan" : "Buka kembali peninjauan"}</h2><p className="mt-1 text-xs">Pemeriksaan #{processId} · Versi {data?.generation}</p></div><button type="button" aria-label="Tutup peninjauan" disabled={busy} onClick={close} className={buttonClass.secondary}><X size={18} /></button></header><div className="flex-1 space-y-4 p-5">
      {action === "finalize" ? <>
        {preview.isFetching && <p role="status" className="flex items-center gap-2 text-sm"><PowerLoader size={18} />Memeriksa pilihan dan ringkasan terbaru…</p>}
        {preview.isError && <p role="alert" className="text-sm text-red-700">{(preview.error as ApiError).message}</p>}
        {preview.data && <><p className="text-xs text-ui-muted">Ringkasan seluruh berkas pada versi {preview.data.generation}, radius pemeriksaan {count(preview.data.radius_meters)} m.</p><dl className="grid grid-cols-2 gap-3 rounded-lg bg-slate-50 p-4 text-sm">{[["Total baris", preview.data.counts.total], ["Baris diperiksa", preview.data.counts.saved], ["Pilihan aktif", preview.data.counts.selected], ["Belum ada pilihan", preview.data.counts.unselected], ["Tanpa kandidat", preview.data.counts.without_candidates], ["Pilihan dibatalkan", preview.data.counts.cancelled], ["Benturan PDPJ", preview.data.counts.pdpj_conflicts], ["Koordinat belum lengkap", preview.data.counts.incomplete_coordinates], ["Data perlu diperbaiki", preview.data.counts.invalid_data], ["Pilihan di luar radius", preview.data.counts.outside_radius]].map(([label, value]) => <div key={label}><dt className="text-xs text-ui-muted">{label}</dt><dd className="font-semibold">{count(Number(value))}</dd></div>)}</dl>
        {preview.data.blockers.map((message) => <p key={message} role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{message}</p>)}
        <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-950">Finalisasi mengunci perubahan pilihan dan pemeriksaan ulang. Pemilihan otomatis memerlukan peninjauan identitas serta bukti sumber oleh petugas.</p>
        <label className="flex gap-3 text-sm"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} disabled={busy} className="mt-1 size-4 shrink-0" />Saya telah meninjau hasil, pilihan kandidat, dan bukti sumber.</label>
        {preview.data.counts.unselected > 0 && <label className="flex gap-3 text-sm"><input type="checkbox" checked={acceptUnselected} onChange={(event) => setAcceptUnselected(event.target.checked)} disabled={busy} className="mt-1 size-4 shrink-0" />Saya menyetujui penyelesaian dengan {count(preview.data.counts.unselected)} baris tanpa pilihan aktif dan menjelaskannya pada catatan.</label>}
        </>}
        <label className="flex flex-col gap-2 text-sm font-semibold">Catatan peninjauan{exceptions ? " (wajib, minimal 10 karakter)" : " (opsional)"}<textarea aria-label="Catatan peninjauan" value={note} onChange={(event) => setNote(event.target.value)} maxLength={2000} disabled={busy} className={control} rows={4} /></label>
      </> : <><p className="text-sm">Pembukaan kembali mengizinkan perubahan pilihan dan pemeriksaan ulang. Bukti finalisasi sebelumnya tetap dicatat dalam audit.</p><label className="flex flex-col gap-2 text-sm font-semibold">Alasan membuka kembali<textarea aria-label="Alasan membuka kembali peninjauan" value={note} onChange={(event) => setNote(event.target.value)} minLength={10} maxLength={2000} rows={4} disabled={busy} className={control} /></label><p className="text-xs text-ui-muted">Isi alasan minimal 10 karakter. Hanya admin yang dapat membuka kembali.</p></>}
      {(finalize.error || reopen.error) && <p role="alert" className="text-sm text-red-700">{((finalize.error || reopen.error) as ApiError).message}</p>}
    </div><footer className="flex justify-end gap-2 border-t border-ui-border p-4"><button type="button" onClick={close} disabled={busy} className={buttonClass.secondary}>Batal</button><button type="button" className={action === "finalize" ? buttonClass.success : buttonClass.primary} disabled={busy || (action === "finalize" ? !preview.data?.can_finalize || preview.isFetching || preview.isError || !confirmed || (preview.data.counts.unselected > 0 && !acceptUnselected) || (exceptions && note.trim().length < 10) : note.trim().length < 10)} onClick={() => action === "finalize" ? finalize.mutate() : reopen.mutate()}>{busy && <PowerLoader size={16} />}{action === "finalize" ? "Konfirmasi selesai ditinjau" : "Buka kembali peninjauan"}</button></footer></div>}</InspectionDrawer>}
  </section>;
}
