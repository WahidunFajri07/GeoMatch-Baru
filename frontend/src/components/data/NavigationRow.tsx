import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";

export function NavigationRow({ to, children, className = "" }: { to: string; children: ReactNode; className?: string }) {
  const navigate = useNavigate();
  return <tr
    tabIndex={0}
    className={`geo-detail-row ${className}`}
    title="Klik baris atau tekan Enter untuk membuka pemeriksaan"
    onClick={(event) => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      if (event.target instanceof Element && event.target.closest("a, button, input, select, textarea, summary, [role='button'], [contenteditable='true']")) return;
      const selection = window.getSelection();
      if (selection && !selection.isCollapsed && selection.containsNode(event.currentTarget, true)) return;
      navigate(to);
    }}
    onKeyDown={(event) => {
      if (event.target !== event.currentTarget || (event.key !== "Enter" && event.key !== " ")) return;
      event.preventDefault();
      navigate(to);
    }}
  >{children}</tr>;
}
