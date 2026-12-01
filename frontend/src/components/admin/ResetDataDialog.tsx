import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, ArrowRight, Check, CheckCircle2, FileSearch, KeyRound, RefreshCw, ShieldCheck, Trash2, X } from "lucide-react";
import { InspectionDrawer } from "@/components/data/InspectionDrawer";
import { PowerLoader } from "@/components/data/PowerLoader";
import { StatStrip } from "@/components/data/StatStrip";
import { buttonClass } from "@/lib/button";
import type { ApiError } from "@/lib/api";
import { sourceLabels, sourceManagementApi, type ResetAuthorization, type ResetPreview, type ResetResult } from "@/lib/source-management";

const control = "w-full rounded-lg border border-ui-border bg-white px-3 py-2 text-sm";
const count = (value: number) => value.toLocaleString("id-ID");
const phrase = "RESET SEMUA DATA";
const timestamp = (value: string) => new Date(/Z$|[+-]\d{2}:\d{2}$/.test(value) ? value : value + "Z").getTime();

export function ResetDataDialog({ onClose, onReset }: { onClose: () => void; onReset: (result: ResetResult) => void }) {
  const [step, setStep] = useState(0);
  const [reviewed, setReviewed] = useState<ResetPreview | null>(null);
  const [sourcesChecked, setSourcesChecked] = useState(false);
  const [historyChecked, setHistoryChecked] = useState(false);
  const [permanentChecked, setPermanentChecked] = useState(false);
  const [confirmation, setConfirmation] = useState("");
  const [password, setPassword] = useState("");
  const [authorization, setAuthorization] = useState<ResetAuthorization | null>(null);
  const [code, setCode] = useState("");
  const [finalChecked, setFinalChecked] = useState(false);
  const [notice, setNotice] = useState("");
  const [now, setNow] = useState(Date.now);
  const preview = useQuery({ queryKey: ["admin", "sources", "reset-preview"], queryFn: ({ signal }) => sourceManagementApi.resetPreview(signal), enabled: step === 0, staleTime: 0, refetchOnWindowFocus: false });
  useEffect(() => {
    if (!authorization) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [authorization]);
  const restart = (message = "") => { setStep(0); setReviewed(null); setSourcesChecked(false); setHistoryChecked(false); setPermanentChecked(false); setConfirmation(""); setPassword(""); setAuthorization(null); setCode(""); setFinalChecked(false); setNotice(message); void preview.refetch(); };
  const verify = useMutation({ mutationFn: () => sourceManagementApi.verifyReset(reviewed!.fingerprint, password), onSuccess: (result) => { setAuthorization(result); setPassword(""); setNow(Date.now()); setNotice(""); setStep(2); }, onError: (error: ApiError) => { setPassword(""); if (error.status === 409) restart(error.message); } });
  const execute = useMutation({ mutationFn: () => sourceManagementApi.executeReset(authorization!.verification_id, code), onSuccess: onReset, onError: (error: ApiError) => { setCode(""); setFinalChecked(false); if (error.status === 409) restart(error.message); } });
  const busy = verify.isPending || execute.isPending;
  const expired = authorization !== null && now >= timestamp(authorization.expires_at);
  const data = reviewed ?? preview.data;
  const totalRows = data?.table_counts.source_records ?? 0;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (step === 0 && preview.data?.can_reset && !preview.isFetching && !preview.isError && sourcesChecked && historyChecked) { setReviewed(preview.data); setStep(1); setNotice(""); }
    else if (step === 1 && reviewed && sourcesChecked && historyChecked && permanentChecked && confirmation === phrase && password) verify.mutate();
    else if (step === 2 && authorization && !expired && code === authorization.code && finalChecked) execute.mutate();
  };
  return <InspectionDrawer label="Tinjauan reset seluruh data" onClose={onClose} closeDisabled={busy}>{(close) => <section className="geo-reset-dialog space-y-5">
    <header className="flex items-start justify-between gap-3"><div className="flex min-w-0 items-start gap-3"><span className="geo-drawer-emblem"><ShieldCheck size={22} /></span><div><p className="geo-drawer-eyebrow">Khusus administrator · reset menyeluruh</p><h2>Reset seluruh data aplikasi</h2><p className="mt-1 text-xs text-ui-muted">Tinjau dampak, verifikasi identitas, lalu konfirmasi keputusan akhir.</p></div></div><button type="button" onClick={close} disabled={busy} aria-label="Tutup tinjauan reset" className={buttonClass.secondary}><X size={18} /></button></header>
    <ol aria-label="Tahapan verifikasi reset" className="grid grid-cols-3 gap-2">{["Tinjau dampak", "Verifikasi admin", "Konfirmasi akhir"].map((label, index) => <li key={label} aria-current={step === index ? "step" : undefined} className={`rounded-xl border p-3 text-center text-xs ${index < step ? "border-emerald-200 bg-emerald-50 text-emerald-900" : step === index ? "border-red-200 bg-red-50 text-red-900" : "border-ui-border bg-white text-ui-muted"}`}><span className="mx-auto mb-2 flex size-7 items-center justify-center rounded-full border border-current/20 font-semibold">{index < step ? <Check size={15} /> : index + 1}</span>{label}</li>)}</ol>
    {notice && <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">{notice}</p>}
    <form onSubmit={submit} className="space-y-5">
      {step === 0 && <>
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-950"><p className="flex items-center gap-2 font-semibold"><AlertTriangle size={19} />Seluruh data kerja dan berkas asli akan dihapus</p><p className="mt-2 text-xs leading-relaxed">Termasuk sumber yang sedang menjadi acuan proses, hasil pemeriksaan, kandidat, dan riwayat keputusan. Reset tidak dapat dibatalkan dari aplikasi. Membuka panel ini belum menghapus data.</p></div>
        <div className="flex items-center justify-between gap-3"><h3 className="flex items-center gap-2 text-sm font-semibold"><FileSearch size={17} />Dampak pada data saat ini</h3><button type="button" disabled={preview.isFetching} onClick={() => { setSourcesChecked(false); setHistoryChecked(false); void preview.refetch(); }} className={buttonClass.secondary}><RefreshCw size={14} />Perbarui tinjauan</button></div>
        {preview.isFetching && <p role="status" className="flex items-center gap-2 text-xs"><PowerLoader size={18} />Menghitung sumber, hasil, dan riwayat yang akan dihapus…</p>}
        {preview.error && <p role="alert" className="text-sm text-red-700">{(preview.error as ApiError).message}</p>}
        {preview.data && <>
          <StatStrip label="Ringkasan dampak reset" items={[{ label: "Sumber", value: preview.data.sources.length, tone: "danger" }, { label: "Baris sumber", value: preview.data.table_counts.source_records, tone: "warning" }, { label: "Berkas asli", value: preview.data.table_counts.upload_file_archives, tone: "danger" }]} />
          <dl className="divide-y divide-ui-border rounded-xl border border-ui-border bg-white px-4">{preview.data.impact.map((impact) => <div key={impact.key} className="flex justify-between gap-4 py-2.5 text-xs"><dt>{impact.label}</dt><dd className="shrink-0 font-semibold">{count(impact.count)}</dd></div>)}<div className="flex justify-between gap-3 py-2.5 text-xs"><dt>Ukuran berkas asli</dt><dd className="font-semibold">{(preview.data.file_bytes / 1024 / 1024).toLocaleString("id-ID", { maximumFractionDigits: 2 })} MB</dd></div></dl>
          <details className="rounded-xl border border-ui-border bg-white p-4"><summary className="cursor-pointer text-sm font-semibold">Tinjau daftar {count(preview.data.sources.length)} sumber</summary><ul className="mt-3 max-h-72 space-y-2 overflow-auto">{preview.data.sources.map((source) => <li key={source.id} className="rounded-lg border border-ui-border p-3 text-xs"><p className="break-words font-semibold">#{source.id} · {source.filename}</p><p className="mt-1 text-ui-muted">{sourceLabels[source.dataset_type] ?? source.dataset_type} · {source.source_sheet || "CSV / tidak tercatat"} · {source.period || "Tanpa periode"}</p><p className="mt-1">{count(source.total_rows)} baris sumber</p></li>)}</ul></details>
          <section className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-xs text-emerald-950"><p className="font-semibold">Tetap dipertahankan</p><ul className="mt-2 list-disc space-y-1 pl-4">{preview.data.preserved.map((label) => <li key={label}>{label}</li>)}</ul><p className="mt-2">{preview.data.user_count} akun pengguna dan riwayat audit keamanan tetap tersedia.</p></section>
          {!!preview.data.blocked_reasons.length && <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-950"><p className="font-semibold">Reset belum dapat dilanjutkan</p><ul className="mt-2 list-disc space-y-1 pl-4">{preview.data.blocked_reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul></div>}
          <fieldset disabled={!preview.data.can_reset || preview.isFetching} className="space-y-3"><label className="flex items-start gap-3 rounded-lg border border-ui-border bg-white p-3 text-xs leading-relaxed"><input type="checkbox" checked={sourcesChecked} onChange={(event) => setSourcesChecked(event.target.checked)} className="mt-0.5 shrink-0" /><span>Saya sudah meninjau daftar sumber dan jumlah data yang akan dihapus.</span></label><label className="flex items-start gap-3 rounded-lg border border-ui-border bg-white p-3 text-xs leading-relaxed"><input type="checkbox" checked={historyChecked} onChange={(event) => setHistoryChecked(event.target.checked)} className="mt-0.5 shrink-0" /><span>Saya memahami seluruh hasil pemeriksaan, kandidat, dan riwayat keputusan ikut dihapus.</span></label></fieldset>
        </>}
      </>}
      {step === 1 && <>
        <section className="rounded-xl border border-ui-border bg-white p-4"><h3 className="flex items-center gap-2 text-sm font-semibold"><KeyRound size={18} />Verifikasi keputusan administrator</h3><p className="mt-2 text-xs leading-relaxed">Anda meninjau {count(reviewed?.sources.length ?? 0)} sumber dan {count(totalRows)} baris sumber. Data akan diperiksa ulang sebelum verifikasi diberikan.</p></section>
        <label className="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 p-4 text-xs leading-relaxed text-red-950"><input type="checkbox" checked={permanentChecked} onChange={(event) => setPermanentChecked(event.target.checked)} disabled={busy} className="mt-0.5 shrink-0" /><span>Saya memahami reset bersifat permanen dan sudah mempertimbangkan kebutuhan data serta riwayat ini.</span></label>
        <label className="block space-y-2 text-xs font-semibold">Ketik {phrase}<input aria-label="Frasa konfirmasi reset" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} autoComplete="off" spellCheck={false} disabled={busy} className={control} /></label>
        <label className="block space-y-2 text-xs font-semibold">Password admin Anda<input type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" maxLength={128} disabled={busy} className={control} /></label>
        {verify.error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{(verify.error as ApiError).message}</p>}
      </>}
      {step === 2 && authorization && <>
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-950"><p className="flex gap-2 font-semibold"><CheckCircle2 size={18} />Identitas admin berhasil diverifikasi</p><p className="mt-2 text-xs">Belum ada data yang dihapus. Tinjau keputusan Anda sekali lagi sebelum menjalankan reset.</p></div>
        <StatStrip label="Keputusan reset akhir" items={[{ label: "Sumber dihapus", value: reviewed?.sources.length, tone: "danger" }, { label: "Baris sumber dihapus", value: totalRows, tone: "danger" }]} />
        <section className="rounded-xl border border-ui-border bg-white p-4"><p className="text-xs font-semibold">Kode konfirmasi sekali pakai</p><p aria-label="Kode reset yang ditampilkan" className="mt-2 font-mono text-2xl font-semibold tracking-[0.2em] text-red-800">{authorization.code}</p><p className="mt-2 text-xs text-ui-muted">Berlaku hingga {new Date(timestamp(authorization.expires_at)).toLocaleTimeString("id-ID")} untuk sesi admin ini. Perubahan data mengharuskan tinjauan baru.</p></section>
        {expired && <p role="alert" className="text-sm font-semibold text-red-700">Verifikasi kedaluwarsa. Kembali ke tinjauan untuk memulai ulang.</p>}
        <label className="block space-y-2 text-xs font-semibold">Ketik ulang kode konfirmasi<input aria-label="Kode konfirmasi reset" value={code} onChange={(event) => setCode(event.target.value.toUpperCase())} autoComplete="off" autoCapitalize="characters" maxLength={8} spellCheck={false} disabled={busy || expired} className={`${control} font-mono tracking-widest`} /></label>
        <label className="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 p-4 text-xs leading-relaxed text-red-950"><input type="checkbox" checked={finalChecked} onChange={(event) => setFinalChecked(event.target.checked)} disabled={busy || expired} className="mt-0.5 shrink-0" /><span>Saya menyetujui penghapusan seluruh data kerja yang telah ditinjau dan ingin menjalankan reset sekarang.</span></label>
        {execute.error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{(execute.error as ApiError).message}</p>}
      </>}
      <footer className="geo-source-footer"><div className="text-xs text-ui-muted">Langkah {step + 1} dari 3{step === 2 ? " · Penghapusan permanen setelah konfirmasi akhir" : " · Belum menghapus data"}</div><div className="flex flex-wrap justify-end gap-2">{step > 0 ? <button type="button" disabled={busy} onClick={() => restart()} className={buttonClass.secondary}><ArrowLeft size={15} />Kembali ke tinjauan</button> : <button type="button" onClick={close} className={buttonClass.secondary}>Batal</button>}<button type="submit" disabled={busy || (step === 0 ? !preview.data?.can_reset || preview.isFetching || preview.isError || !sourcesChecked || !historyChecked : step === 1 ? !permanentChecked || confirmation !== phrase || !password : expired || code !== authorization?.code || !finalChecked)} className={step === 2 ? buttonClass.danger : buttonClass.primary}>{busy ? <PowerLoader size={16} /> : step === 2 ? <Trash2 size={16} /> : <ArrowRight size={16} />}{step === 0 ? "Lanjut verifikasi admin" : step === 1 ? verify.isPending ? "Memverifikasi…" : "Verifikasi dan lanjut" : execute.isPending ? "Mereset seluruh data…" : "Hapus seluruh data sekarang"}</button></div></footer>
    </form>
  </section>}</InspectionDrawer>;
}
