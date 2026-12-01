import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

export function InspectionDrawer({ label, onClose, children, closeDisabled = false }: { label: string; onClose: () => void; children: (close: () => void) => ReactNode; closeDisabled?: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const pressedOutside = useRef(false);
  const [closing, setClosing] = useState(false);
  const closeCallback = useRef(onClose);
  useEffect(() => { closeCallback.current = onClose; }, [onClose]);
  const requestClose = () => { if (!closeDisabled) setClosing(true); };
  const isOutside = (element: HTMLDialogElement, x: number, y: number) => {
    const bounds = element.getBoundingClientRect();
    return x < bounds.left || x > bounds.right || y < bounds.top || y > bounds.bottom;
  };
  useEffect(() => {
    const previous = document.activeElement;
    const overflow = document.body.style.overflow;
    const element = dialog.current;
    document.body.style.overflow = "hidden";
    element?.showModal();
    return () => {
      element?.close();
      document.body.style.overflow = overflow;
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    if (!closing) return;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const timeout = window.setTimeout(() => closeCallback.current(), reducedMotion ? 0 : 280);
    return () => window.clearTimeout(timeout);
  }, [closing]);
  return createPortal(<dialog ref={dialog} aria-label={label} className="geo-drawer neo-scrollbar" data-closing={closing || undefined}
    onPointerDown={(event) => { pressedOutside.current = event.target === event.currentTarget && isOutside(event.currentTarget, event.clientX, event.clientY); }}
    onClick={(event) => {
      if (pressedOutside.current && event.target === event.currentTarget && isOutside(event.currentTarget, event.clientX, event.clientY)) requestClose();
      pressedOutside.current = false;
    }}
    onAnimationEnd={(event) => { if (event.target === event.currentTarget && event.animationName === "geo-drawer-out") closeCallback.current(); }}
    onCancel={(event) => { event.preventDefault(); requestClose(); }}>{children(requestClose)}</dialog>, document.body);
}
