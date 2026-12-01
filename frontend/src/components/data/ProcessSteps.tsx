import { Check, Pause, X } from "lucide-react";
import { PowerLoader } from "./PowerLoader";

export type StepStatus = "running" | "waiting" | "paused" | "completed" | "failed" | "cancelling" | "cancelled";

export function ProcessSteps({ steps, active, status, label = "Tahapan proses", activeAction }: {
  steps: string[]; active: number; status: StepStatus; label?: string;
  activeAction?: { label: string; onClick: () => void };
}) {
  return <ol aria-label={label} className={`geo-process-steps geo-process-steps-${steps.length}`}>{steps.map((step, index) => {
    const done = status !== "cancelled" && (status === "completed" || index < active);
    const current = index === active && status !== "completed";
    const state = done ? "done" : current ? status : "pending";
    const action = current && status === "waiting" ? activeAction : undefined;
    const content = <>
      <span className="geo-step-marker" aria-hidden="true">{done ? <Check size={18} /> : current && (status === "failed" || status === "cancelled") ? <X size={18} /> : current && status === "paused" ? <Pause size={17} /> : current && (status === "running" || status === "cancelling") ? <PowerLoader size={23} /> : <span>{index + 1}</span>}</span>
      <span className="geo-step-label">{step}</span>
      <span className="geo-step-status">{action?.label ?? (done ? "Selesai" : !current ? "Menunggu" : status === "waiting" ? "Perlu tindakan" : status === "paused" ? "Dijeda" : status === "failed" ? "Terhenti" : status === "cancelled" ? "Dibatalkan" : status === "cancelling" ? "Membatalkan" : "Berlangsung")}</span>
    </>;
    return <li key={step} data-state={state} aria-current={current ? "step" : undefined}>
      {action ? <button type="button" className="geo-step-action" aria-label={`${step}: ${action.label}`} onClick={action.onClick}>{content}</button> : content}
    </li>;
  })}</ol>;
}
