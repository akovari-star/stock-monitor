import type { JSX, SVGProps } from "react";

const base = (p: SVGProps<SVGSVGElement>) => ({
  width: 18, height: 18, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
  strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, ...p,
});

export const ISearch = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
);
export const IChevron = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base({ width: 14, height: 14, ...p })}><path d="m6 9 6 6 6-6" /></svg>
);
export const IChevronLeft = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="m15 6-6 6 6 6" /></svg>
);
export const IMore = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><circle cx="5" cy="12" r="1.2" fill="currentColor" /><circle cx="12" cy="12" r="1.2" fill="currentColor" /><circle cx="19" cy="12" r="1.2" fill="currentColor" /></svg>
);
export const IBell = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15Z" /><path d="M10 20a2 2 0 0 0 4 0" /></svg>
);
export const IGear = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z" /></svg>
);
export const ICompare = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M3 17l5-6 4 3 5-7 4 4" /><path d="M3 20h18" opacity=".5" /></svg>
);
export const IFullscreen = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></svg>
);
export const IReset = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M3 12a9 9 0 1 0 3-6.7" /><path d="M3 4v5h5" /></svg>
);
export const IPlus = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M12 5v14M5 12h14" /></svg>
);
export const IX = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base({ width: 14, height: 14, ...p })}><path d="M6 6l12 12M18 6 6 18" /></svg>
);
export const IEye = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base({ width: 14, height: 14, ...p })}><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" /><circle cx="12" cy="12" r="3" /></svg>
);
export const ITrash = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13" /></svg>
);

// drawing tool icons
export const ToolIcons: Record<string, JSX.Element> = {
  cursor: <svg {...base({})}><path d="M5 3l14 8-6 2-2 6Z" /></svg>,
  hline: <svg {...base({})}><path d="M3 12h18" /><circle cx="12" cy="12" r="1.6" fill="currentColor" /></svg>,
  vline: <svg {...base({})}><path d="M12 3v18" /><circle cx="12" cy="12" r="1.6" fill="currentColor" /></svg>,
  trend: <svg {...base({})}><path d="M4 19 20 5" /><circle cx="4" cy="19" r="1.8" fill="currentColor" /><circle cx="20" cy="5" r="1.8" fill="currentColor" /></svg>,
  channel: <svg {...base({})}><path d="M3 15 15 4M9 20 21 9" /></svg>,
  zone: <svg {...base({})}><rect x="3" y="8" width="18" height="8" rx="1" fill="currentColor" fillOpacity=".25" /><path d="M3 8h18M3 16h18" /></svg>,
  fib: <svg {...base({})}><path d="M3 5h18M3 9.5h18M3 13h18M3 16.5h18M3 20h18" strokeWidth="1.4" /></svg>,
  rect: <svg {...base({})}><rect x="4" y="6" width="16" height="12" rx="1" /></svg>,
  text: <svg {...base({})}><path d="M5 6h14M12 6v13" /></svg>,
  measure: <svg {...base({})}><path d="M4 20 20 4" /><path d="M8 20H4v-4M16 4h4v4" /></svg>,
};
