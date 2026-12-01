import type { SVGProps } from "react";

export function PowerLoader({ size = 20, className = "", ...props }: SVGProps<SVGSVGElement> & { size?: number | string }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props} className={`geo-power-loader ${className.replace(/\banimate-spin\b/g, "")}`}>
    <path className="geo-power-circuit" d="M3 8h3M2 12h3m-2 4h3m12-8h3m-2 4h3m-3 4h2" />
    <path className="geo-power-bolt" d="m13.5 2-8 12h6l-1 8 8-12h-6l1-8Z" />
  </svg>;
}
