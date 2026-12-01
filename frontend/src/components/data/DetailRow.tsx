import type { ReactNode } from "react";

const interactive = "button, a, input, select, textarea, summary, [role='button'], [contenteditable='true']";

export function DetailRow({ children, onOpen, selected = false, disabled = false, className = "" }: {
  children: ReactNode;
  onOpen: () => void;
  selected?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  return <tr
    className={`geo-detail-row ${className}`}
    tabIndex={disabled ? undefined : 0}
    aria-haspopup="dialog"
    aria-expanded={selected}
    aria-selected={selected}
    aria-disabled={disabled || undefined}
    title={disabled ? undefined : "Klik baris atau tekan Enter untuk membuka detail"}
    onClick={(event) => {
      if (disabled || (event.target instanceof Element && event.target.closest(interactive))) return;
      const selection = window.getSelection();
      if (selection && !selection.isCollapsed && selection.containsNode(event.currentTarget, true)) return;
      event.currentTarget.focus({ preventScroll: true });
      onOpen();
    }}
    onKeyDown={(event) => {
      if (disabled || event.target !== event.currentTarget || (event.key !== "Enter" && event.key !== " ")) return;
      event.preventDefault();
      onOpen();
    }}
  >{children}</tr>;
}
