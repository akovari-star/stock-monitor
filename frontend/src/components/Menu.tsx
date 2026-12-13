import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

export interface MenuItem {
  label?: string;
  onClick?: () => void;
  checked?: boolean;
  separator?: boolean;
  header?: boolean;
  danger?: boolean;
}

/** Context / dropdown menu positioned at a screen point, closes on outside click or Esc. */
export function Menu({ x, y, items, onClose }: { x: number; y: number; items: MenuItem[]; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ x, y });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    setPos({ x: Math.min(x, window.innerWidth - r.width - 8), y: Math.min(y, window.innerHeight - r.height - 8) });
  }, [x, y]);
  useEffect(() => {
    const down = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    setTimeout(() => document.addEventListener("mousedown", down), 0);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", down);
      document.removeEventListener("keydown", key);
    };
  }, [onClose]);
  return (
    <div className="menu" ref={ref} style={{ left: pos.x, top: pos.y }} role="menu">
      {items.map((it, i) =>
        it.separator ? (
          <hr key={i} />
        ) : it.header ? (
          <div key={i} className="label">{it.label}</div>
        ) : (
          <button
            key={i}
            role="menuitem"
            style={it.danger ? { color: "var(--red)" } : undefined}
            onClick={() => {
              onClose();
              it.onClick?.();
            }}
          >
            <span className="check">{it.checked ? "✓" : ""}</span>
            {it.label}
          </button>
        ),
      )}
    </div>
  );
}

/** Generic floating panel anchored to an element rect. */
export function Popover({ anchor, onClose, children, width }: { anchor: DOMRect; onClose: () => void; children: ReactNode; width?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ x: anchor.left, y: anchor.bottom + 6 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    let y = anchor.bottom + 6;
    if (y + r.height > window.innerHeight - 8) y = Math.max(8, anchor.top - r.height - 6);
    setPos({ x: Math.max(8, Math.min(anchor.left, window.innerWidth - r.width - 8)), y });
  }, [anchor]);
  useEffect(() => {
    const down = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    setTimeout(() => document.addEventListener("mousedown", down), 0);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", down);
      document.removeEventListener("keydown", key);
    };
  }, [onClose]);
  return (
    <div className="popover" ref={ref} style={{ left: pos.x, top: pos.y, width }}>
      {children}
    </div>
  );
}
