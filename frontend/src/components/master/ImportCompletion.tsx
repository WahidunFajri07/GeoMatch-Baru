import { ProcessSteps } from "@/components/data/ProcessSteps";
import { IMPORT_STEPS } from "@/lib/progress";

export function ImportCompletion() {
  return <section aria-label="Impor berhasil diselesaikan"><ProcessSteps steps={IMPORT_STEPS} active={5} status="completed" label="Tahapan impor selesai" /></section>;
}
