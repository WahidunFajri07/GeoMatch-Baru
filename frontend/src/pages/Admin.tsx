import { PowerLoader } from "@/components/data/PowerLoader";
import { StatusBadge } from "@/components/data/StatusBadge";
import { InspectionDrawer } from "@/components/data/InspectionDrawer";
import { StatStrip } from "@/components/data/StatStrip";
import { WorkspaceHeader, SectionHeading } from "@/components/layout/WorkspaceHeader";
import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, KeyRound, Plus, Search, Shield, ShieldCheck, UserCog, UsersRound, X } from "lucide-react";
import { authApi, type Role, type User } from "@/lib/accounts";
import type { ApiError } from "@/lib/api";
import { buttonClass } from "@/lib/button";
import { useAppStore } from "@/store/app";

const control = "w-full rounded-lg border border-ui-border bg-white px-3 py-2 text-sm";
const roleLabels: Record<Role, string> = { admin: "Administrator", analis: "Analis", auditor: "Auditor (baca saja)" };
const roleDescriptions: Record<Role, string> = {
  admin: "Mengelola pengguna dan seluruh proses rekonsiliasi.",
  analis: "Mengolah data, memeriksa kandidat, dan menyimpan hasil rekonsiliasi.",
  auditor: "Melihat dan mengunduh data tanpa mengubah hasil rekonsiliasi.",
};

function AccountForm({ target, onClose, onSaved }: { target: User | null; onClose: () => void; onSaved: () => void }) {
  const [username, setUsername] = useState(target?.username ?? "");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [adminPassword, setAdminPassword] = useState("");
  const [role, setRole] = useState<Role>(target?.role ?? "analis");
  const [active, setActive] = useState(target?.is_active ?? true);
  const save = useMutation({
    mutationFn: async () => {
      if ((!target || password) && password !== confirmation) throw new Error("Konfirmasi password tidak sama.");
      if (target) return authApi.updateUser(target.id, { role, is_active: active, admin_password: adminPassword, ...(password ? { password } : {}) });
      return authApi.createUser({ username, password, role, admin_password: adminPassword });
    },
    onSuccess: () => { setPassword(""); setConfirmation(""); setAdminPassword(""); onSaved(); },
    onError: () => setAdminPassword(""),
  });
  const submit = (event: FormEvent) => { event.preventDefault(); if (!save.isPending) save.mutate(); };
  return <InspectionDrawer label={target ? "Kelola akses pengguna" : "Tambah pengguna"} onClose={onClose} closeDisabled={save.isPending}>{(close) => <section className="geo-account-editor space-y-5" aria-label={target ? "Ubah pengguna" : "Tambah pengguna"}>
    <header className="flex items-start justify-between gap-3"><div className="flex min-w-0 items-center gap-3"><span className="geo-drawer-emblem"><UserCog size={22} /></span><div><p className="geo-drawer-eyebrow">Manajemen pengguna</p><h2>{target ? "Ubah pengguna " + target.username : "Tambah pengguna"}</h2><p className="mt-1 text-xs text-ui-muted">{target ? "Atur peran, status akun, atau perbarui password." : "Siapkan akun dan tentukan akses ke ruang kerja."}</p></div></div><button type="button" disabled={save.isPending} onClick={close} aria-label="Tutup formulir pengguna" className={buttonClass.secondary}><X size={18} /></button></header>
    <form onSubmit={submit} className="space-y-5">
      <fieldset disabled={save.isPending} className="space-y-4">
        <section className="geo-account-section"><SectionHeading icon={UsersRound} title="Identitas dan akses" />
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Username<input required readOnly={!!target} name="account-username" value={username} onChange={(event) => setUsername(event.target.value)} autoCapitalize="none" autoComplete="off" minLength={3} maxLength={64} pattern="[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}" className={control} /></label>
            <label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Peran<select aria-label="Peran" value={role} onChange={(event) => setRole(event.target.value as Role)} className={control}>{Object.entries(roleLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
          </div>
          <p className="mt-3 rounded-lg bg-violet-50 px-3 py-2 text-xs leading-relaxed text-violet-900"><strong>{roleLabels[role]}:</strong> {roleDescriptions[role]}</p>
          {target && <label className="mt-4 flex items-center justify-between gap-3 rounded-lg border border-ui-border p-3"><span><span className="block text-sm font-semibold">Akun aktif</span><span className="mt-1 block text-xs text-ui-muted">{active ? "Pengguna dapat masuk ke aplikasi." : "Pengguna tidak dapat masuk ke aplikasi."}</span></span><input type="checkbox" checked={active} onChange={(event) => setActive(event.target.checked)} aria-label="Akun aktif" className="size-4 shrink-0" /></label>}
        </section>
        <section className="geo-account-section"><SectionHeading icon={KeyRound} title={target ? "Perbarui password" : "Password pengguna"} description={target ? "Kosongkan kedua kolom untuk mempertahankan password saat ini." : "Gunakan passphrase 15–128 karakter."} />
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">{target ? "Password baru (opsional)" : "Password pengguna"}<input type="password" autoComplete="new-password" required={!target} minLength={15} maxLength={128} value={password} onChange={(event) => setPassword(event.target.value)} className={control} /></label>
            <label className="flex min-w-0 flex-col gap-1.5 text-xs font-semibold">Konfirmasi password pengguna<input type="password" autoComplete="new-password" required={!target || !!password} minLength={15} maxLength={128} value={confirmation} onChange={(event) => setConfirmation(event.target.value)} className={control} /></label>
          </div>
          {target && <p className="mt-3 text-xs leading-relaxed text-ui-muted">Gunakan passphrase 15–128 karakter. Perubahan peran, status, atau password akan mengakhiri seluruh sesi pengguna ini.</p>}
        </section>
        <section className="geo-account-section geo-account-verification"><SectionHeading icon={ShieldCheck} title="Konfirmasi administrator" description="Masukkan password akun Anda untuk menyimpan perubahan." />
          <label className="flex flex-col gap-1.5 text-xs font-semibold">Password admin Anda<input type="password" autoComplete="current-password" required maxLength={128} value={adminPassword} onChange={(event) => setAdminPassword(event.target.value)} className={control} /></label>
        </section>
      </fieldset>
      {save.error && <p role="alert" className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700"><AlertCircle size={16} className="mt-0.5 shrink-0" />{(save.error as ApiError).message}</p>}
      <footer className="geo-account-footer"><button type="button" disabled={save.isPending} onClick={close} className={buttonClass.secondary}>Batal</button><button type="submit" disabled={save.isPending} className={buttonClass.primary}>{save.isPending ? <PowerLoader size={16} /> : <CheckCircle2 size={16} />}{save.isPending ? "Menyimpan…" : target ? "Simpan perubahan pengguna" : "Buat pengguna"}</button></footer>
    </form>
  </section>}</InspectionDrawer>;
}

export default function AdminPage() {
  const user = useAppStore((state) => state.user);
  const client = useQueryClient();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [editing, setEditing] = useState<User | null | undefined>(undefined);
  const [notice, setNotice] = useState("");
  const users = useQuery({ queryKey: ["admin", "users"], queryFn: authApi.users, enabled: user?.role === "admin", staleTime: 0 });
  if (user?.role !== "admin") return <div role="alert" className="geo-panel space-y-3 p-6"><Shield size={32} /><h1 className="text-xl font-semibold">Akses Ditolak</h1><p>Manajemen pengguna hanya tersedia untuk administrator.</p></div>;
  const filtered = users.data?.filter((item) => item.username.toLowerCase().includes(search.toLowerCase()) && (status === "all" || item.is_active === (status === "active"))) ?? [];
  const activeCount = users.data?.filter((item) => item.is_active).length;
  return <div className="space-y-5">
    <WorkspaceHeader icon={UserCog} eyebrow="Administrasi" title={"Manajemen Pengguna"} description="Kelola akun, peran, dan akses pengguna ke ruang kerja." actions={<button type="button" className={buttonClass.primary} onClick={() => { setEditing(null); setNotice(""); }}><Plus size={16} />Tambah pengguna</button>} />
    <StatStrip label="Ringkasan pengguna" items={[
      { label: "Total pengguna", value: users.data?.length, tone: "primary" },
      { label: "Akun aktif", value: activeCount, tone: "success" },
      { label: "Akun nonaktif", value: users.data?.filter((item) => !item.is_active).length, tone: "neutral" },
      { label: "Administrator", value: users.data?.filter((item) => item.role === "admin").length, tone: "violet" },
    ]} />
    {notice && <p role="status" className="flex items-center gap-2 rounded-lg border border-green-200 bg-green-50 p-3 text-sm text-green-800"><CheckCircle2 size={17} />{notice}</p>}
    {editing !== undefined && <AccountForm key={editing?.id ?? "new"} target={editing} onClose={() => setEditing(undefined)} onSaved={() => { setEditing(undefined); setNotice("Pengguna berhasil disimpan."); void client.invalidateQueries({ queryKey: ["admin", "users"] }); }} />}
    <section className="geo-panel space-y-4 p-4 sm:p-5" aria-label="Daftar pengguna"><div className="flex flex-wrap items-center justify-between gap-4"><SectionHeading icon={UsersRound} title="Daftar pengguna" description={users.data ? `${filtered.length.toLocaleString("id-ID")} dari ${users.data.length.toLocaleString("id-ID")} pengguna ditampilkan` : "Kelola akun dan hak akses pengguna."} />
      <div className="flex w-full flex-wrap gap-2 lg:w-auto"><label className="relative min-w-0 flex-1 lg:w-72"><Search size={16} aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ui-muted" /><input type="search" aria-label="Cari pengguna" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Cari username…" className={`${control} pl-9`} /></label><select aria-label="Filter status pengguna" value={status} onChange={(event) => setStatus(event.target.value)} className="rounded-lg border border-ui-border bg-white px-3 py-2 text-sm"><option value="all">Semua status</option><option value="active">Aktif</option><option value="inactive">Nonaktif</option></select></div>
    </div>
    {users.isPending && <p role="status" className="flex items-center gap-2"><PowerLoader size={18} />Memuat pengguna...</p>}
    {users.isError && <p role="alert" className="text-red-700">{(users.error as ApiError).message}</p>}
    {users.data && <p className="text-xs text-ui-muted sm:hidden">Geser tabel untuk melihat peran, status, dan tindakan.</p>}
    {users.data && <div className="overflow-x-auto rounded-xl border border-ui-border"><table className="w-full text-left text-sm"><thead className="border-b border-ui-border bg-ui-table-head"><tr><th className="p-3">Username</th><th className="p-3">Peran</th><th className="p-3">Status</th><th className="p-3">Tindakan</th></tr></thead><tbody>{filtered.map((item) => <tr key={item.id} className="border-b border-ui-border"><td className="p-3"><div className="flex items-center gap-3"><span aria-hidden="true" className="geo-account-avatar">{item.username.slice(0, 2).toUpperCase()}</span><div><p className="font-semibold text-neo-black">{item.username}{item.id === user.id && <span className="ml-1 font-normal text-ui-muted">(Anda)</span>}</p>{item.id === user.id && <p className="mt-1 text-xs text-ui-muted">Ubah kata sandi melalui menu akun.</p>}</div></div></td><td className="p-3"><StatusBadge tone={item.role === "admin" ? "info" : "neutral"}>{roleLabels[item.role]}</StatusBadge></td><td className="p-3"><StatusBadge tone={item.is_active ? "success" : "neutral"}>{item.is_active ? "Aktif" : "Nonaktif"}</StatusBadge></td><td className="w-44 p-3"><button type="button" disabled={item.id === user.id} aria-label={"Ubah pengguna " + item.username} onClick={() => { setEditing(item); setNotice(""); }} className={`${buttonClass.secondary} whitespace-nowrap`}><UserCog size={15} />Kelola akses</button></td></tr>)}</tbody></table>{!filtered.length && <div className="space-y-2 p-8 text-center"><Search size={24} className="mx-auto text-ui-muted" /><p className="text-sm font-semibold">Tidak ada pengguna sesuai pencarian.</p><p className="text-xs text-ui-muted">Sesuaikan username atau filter status akun.</p></div>}</div>}
    </section>
  </div>;
}
