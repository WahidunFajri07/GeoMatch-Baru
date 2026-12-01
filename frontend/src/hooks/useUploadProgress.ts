import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { uploadFilesApi } from "@/lib/upload-files";

export interface ImportActivity {
  id?: string;
  mode: "preview" | "validation";
  filename: string;
  phase: string;
  processed: number;
  total: number | null;
  unit: "bytes" | "rows";
  startedAt: number;
  phaseStartedAt: number;
  status: "running" | "paused" | "completed" | "failed" | "cancelling" | "cancelled";
  pauseRequested: boolean;
  pausedAt: number | null;
  phasePausedMs: number;
}

export interface LocalImportControl { pause: () => void; resume: () => void; cancel: () => void }

export function useUploadProgress() {
  const [activity, setActivity] = useState<ImportActivity | null>(null);
  const [controlBusy, setControlBusy] = useState(false);
  const [controlError, setControlError] = useState<string | null>(null);
  const pauseRequested = useRef(false);
  const cancelled = useRef(false);
  const token = useRef<string | undefined>(undefined);
  const controller = useRef(new AbortController());
  const localControl = useRef<LocalImportControl | null>(null);
  const waiting = useRef<(() => void)[]>([]);
  const server = useQuery({
    queryKey: ["upload-progress", activity?.id],
    queryFn: ({ signal }) => uploadFilesApi.progress(activity!.id!, signal),
    enabled: !!activity?.id && ["running", "paused", "cancelling"].includes(activity.status) && activity.phase !== "preview",
    refetchInterval: 500,
    retry: 1,
  });
  const ensureActive = () => { if (cancelled.current) throw new DOMException("Unggahan dibatalkan", "AbortError"); };
  const begin = async (mode: ImportActivity["mode"], filename: string, phase: string, total: number | null = null, reuse = false) => {
    const now = Date.now();
    if (!reuse || cancelled.current) token.current = undefined;
    cancelled.current = false;
    controller.current = new AbortController();
    pauseRequested.current = false;
    localControl.current = null;
    setControlError(null);
    setActivity({ id: token.current, mode, filename, phase, processed: 0, total, unit: phase === "uploading" ? "bytes" : "rows", startedAt: now, phaseStartedAt: now, status: "running", pauseRequested: false, pausedAt: null, phasePausedMs: 0 });
    if (!token.current) token.current = (await uploadFilesApi.createProgress()).id;
    ensureActive();
    setActivity((current) => current ? { ...current, id: token.current } : current);
    return token.current;
  };
  const stage = (phase: string, total: number | null = null, unit: ImportActivity["unit"] = "rows") => {
    ensureActive();
    setActivity((current) => current ? { ...current, phase, processed: 0, total, unit, phaseStartedAt: Date.now(), phasePausedMs: 0 } : current);
  };
  const update = (processed: number, total?: number) => { if (!cancelled.current) setActivity((current) => current ? { ...current, processed, total: total ?? current.total } : current); };
  const finish = (status: "completed" | "failed") => { if (!cancelled.current) setActivity((current) => current ? { ...current, status } : current); };
  const localPaused = (paused: boolean) => {
    if (cancelled.current) return;
    const now = Date.now();
    setActivity((current) => current ? { ...current, status: paused ? "paused" : "running", pausedAt: paused ? current.pausedAt ?? now : null, phasePausedMs: !paused && current.pausedAt ? current.phasePausedMs + now - current.pausedAt : current.phasePausedMs } : current);
  };
  const registerLocal = (control: LocalImportControl | null) => {
    localControl.current = control;
    if (cancelled.current) { control?.cancel(); return; }
    if (pauseRequested.current) control?.pause();
  };
  const waitForResume = async () => {
    ensureActive();
    if (!pauseRequested.current) return;
    localPaused(true);
    await new Promise<void>((resolve) => waiting.current.push(resolve));
    ensureActive();
  };
  const togglePause = async () => {
    if (!activity?.id || controlBusy || cancelled.current) return;
    setControlBusy(true);
    setControlError(null);
    const resume = pauseRequested.current;
    try {
      if (resume) await uploadFilesApi.resume(activity.id);
      else await uploadFilesApi.pause(activity.id);
      pauseRequested.current = !resume;
      setActivity((current) => current ? { ...current, pauseRequested: !resume } : current);
      if (resume) {
        localControl.current?.resume();
        localPaused(false);
        waiting.current.splice(0).forEach((resolve) => resolve());
      } else localControl.current?.pause();
      void server.refetch();
    } catch (error) {
      setControlError((error as { message?: string }).message ?? "Perintah jeda belum dapat dikirim. Coba lagi.");
    } finally { setControlBusy(false); }
  };
  const cancel = async () => {
    if (!token.current || controlBusy) return false;
    cancelled.current = true;
    controller.current.abort();
    localControl.current?.cancel();
    localControl.current = null;
    waiting.current.splice(0).forEach((resolve) => resolve());
    setControlBusy(true); setControlError(null);
    setActivity((current) => current ? { ...current, status: "cancelling" } : current);
    try {
      let result = await uploadFilesApi.cancel(token.current);
      while (result.status !== "cancelled") {
        await new Promise<void>((resolve) => window.setTimeout(resolve, 400));
        result = await uploadFilesApi.cancel(token.current);
      }
      setActivity((current) => current ? { ...current, status: "cancelled" } : current);
      return true;
    } catch (error) {
      setControlError((error as { message?: string }).message ?? "Pembatalan belum selesai. Klik Batalkan proses untuk mencoba lagi.");
      return false;
    } finally { setControlBusy(false); }
  };
  const reset = () => {
    controller.current.abort(); localControl.current?.cancel(); localControl.current = null;
    waiting.current.splice(0).forEach((resolve) => resolve());
    token.current = undefined; cancelled.current = false; pauseRequested.current = false;
    setActivity(null); setControlError(null); setControlBusy(false);
  };
  return { activity, server, begin, stage, update, finish, togglePause, cancel, reset, cancelled, ensureActive, signal: () => controller.current.signal, controlBusy, controlError, registerLocal, localPaused, waitForResume };
}
