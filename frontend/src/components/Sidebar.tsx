import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { api, enc } from "../api";
import { fmtPct, fmtPriceCur } from "../format";
import { useT } from "../i18n";
import { activeWatchlist, useStore } from "../store";
import type { Quote, SearchHit, Watchlist } from "../types";
import { IBell, IChevron, ICompare, IGear, ISearch } from "./icons";
import { Menu, type MenuItem } from "./Menu";
import { Sparkline } from "./Sparkline";

const ROW_H = 72;
const HEAD_H = 34;

type Row = { kind: "head"; group: string; count: number } | { kind: "item"; symbol: string; group: string };

export function Sidebar() {
  const width = useStore((s) => s.sidebarWidth);
  const setPrefs = useStore((s) => s.setPrefs);
  const [query, setQuery] = useState("");
  const resizing = useRef(false);
  const [active, setActive] = useState(false);

  const onResizeDown = (e: React.PointerEvent) => {
    resizing.current = true;
    setActive(true);
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
  };
  const onResizeMove = (e: React.PointerEvent) => {
    if (!resizing.current) return;
    const w = Math.max(240, Math.min(600, e.clientX));
    useStore.setState({ sidebarWidth: w });
  };
  const onResizeUp = () => {
    if (!resizing.current) return;
    resizing.current = false;
    setActive(false);
    setPrefs({ sidebarWidth: useStore.getState().sidebarWidth });
  };

  return (
    <aside className="sidebar" style={{ width }} aria-label="watchlist">
      <SearchBox query={query} setQuery={setQuery} />
      {query.trim() ? <SearchResults query={query.trim()} clear={() => setQuery("")} /> : (
        <>
          <WatchlistHeader />
          <WatchlistRows />
        </>
      )}
      <div
        className={"resizer" + (active ? " active" : "")}
        onPointerDown={onResizeDown}
        onPointerMove={onResizeMove}
        onPointerUp={onResizeUp}
        onDoubleClick={() => setPrefs({ sidebarWidth: 320 })}
        role="separator"
        aria-orientation="vertical"
      />
    </aside>
  );
}

// ------------------------------------------------------------------ search
function SearchBox({ query, setQuery }: { query: string; setQuery: (q: string) => void }) {
  const t = useT();
  const ref = useRef<HTMLInputElement>(null);
  const tick = useStore((s) => s.searchFocusTick);
  useEffect(() => {
    if (tick) ref.current?.focus();
  }, [tick]);
  return (
    <div className="search-wrap">
      <div className="search">
        <ISearch />
        <input
          ref={ref}
          value={query}
          placeholder={t("searchPlaceholder")}
          aria-label={t("search")}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              setQuery("");
              ref.current?.blur();
            }
          }}
          spellCheck={false}
          autoComplete="off"
        />
        {query && (
          <button className="clear" onClick={() => setQuery("")} aria-label="clear">
            ✕
          </button>
        )}
      </div>
    </div>
  );
}

function SearchResults({ query, clear }: { query: string; clear: () => void }) {
  const t = useT();
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [cursor, setCursor] = useState(0);
  const [adding, setAdding] = useState<string | null>(null);
  const wl = useStore(activeWatchlist);
  const select = useStore((s) => s.select);
  const toast = useStore((s) => s.toast);

  useEffect(() => {
    setHits(null);
    const ctrl = new AbortController();
    const h = setTimeout(() => {
      api
        .get<SearchHit[]>(`/api/search?q=${enc(query)}`, ctrl.signal)
        .then((r) => {
          // allow direct symbol entry even if search does not list it
          const q = query.toUpperCase();
          if (/^[A-Z0-9^=.\-]{1,20}$/.test(q) && !r.find((x) => x.symbol === q)) {
            r = [...r, { symbol: q, name: "", exchange: "", type: "" }];
          }
          setHits(r);
          setCursor(0);
        })
        .catch(() => undefined);
    }, 250);
    return () => {
      clearTimeout(h);
      ctrl.abort();
    };
  }, [query]);

  const add = async (sym: string) => {
    if (!wl) return;
    setAdding(sym);
    try {
      await api.post(`/api/watchlists/${wl.id}/items`, { symbol: sym });
      await useStore.getState().loadWatchlists();
      await useStore.getState().refreshQuotes();
      toast(`${sym}: ${t("added")}`);
    } catch (e: any) {
      toast(`${sym}: ${e.message}`, "error");
    } finally {
      setAdding(null);
    }
  };

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (!hits?.length) return;
      if (e.key === "ArrowDown") {
        setCursor((c) => Math.min(hits.length - 1, c + 1));
        e.preventDefault();
      } else if (e.key === "ArrowUp") {
        setCursor((c) => Math.max(0, c - 1));
        e.preventDefault();
      } else if (e.key === "Enter") {
        const h = hits[cursor];
        if (h) {
          if (e.metaKey || e.ctrlKey) add(h.symbol);
          else {
            select(h.symbol);
            clear();
          }
        }
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });

  const inList = new Set(wl?.items.map((i) => i.symbol));
  return (
    <div className="results" role="listbox">
      {hits === null && <div className="muted" style={{ padding: 12 }}>{t("searching")}</div>}
      {hits && hits.length === 0 && <div className="muted" style={{ padding: 12 }}>{t("noResults")}</div>}
      {hits?.map((h, i) => (
        <div
          key={h.symbol}
          className={"result" + (i === cursor ? " active" : "")}
          role="option"
          aria-selected={i === cursor}
          onMouseEnter={() => setCursor(i)}
          onClick={() => {
            select(h.symbol);
            clear();
          }}
        >
          <div style={{ minWidth: 0 }}>
            <div className="sym">{h.symbol}</div>
            <div className="nm">{[h.name, h.exchange, h.type].filter(Boolean).join(" · ")}</div>
          </div>
          <button
            disabled={inList.has(h.symbol) || adding === h.symbol}
            onClick={(e) => {
              e.stopPropagation();
              add(h.symbol);
            }}
          >
            {inList.has(h.symbol) ? "✓" : adding === h.symbol ? "…" : t("add")}
          </button>
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ header
function WatchlistHeader() {
  const t = useT();
  const watchlists = useStore((s) => s.watchlists);
  const wl = useStore(activeWatchlist);
  const setPrefs = useStore((s) => s.setPrefs);
  const unread = useStore((s) => s.unreadAlerts);
  const view = useStore((s) => s.view);
  const panel = useStore((s) => s.panel);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);

  const reload = () => useStore.getState().loadWatchlists();
  const items: MenuItem[] = [
    ...watchlists.map((w) => ({
      label: `${w.name} (${w.items.length})`,
      checked: w.id === wl?.id,
      onClick: () => {
        setPrefs({ activeWl: w.id });
        setTimeout(() => useStore.getState().refreshQuotes(), 0);
      },
    })),
    { separator: true },
    {
      label: t("newWatchlist"),
      onClick: async () => {
        const name = prompt(t("watchlistName"), t("newWatchlist"));
        if (!name?.trim()) return;
        const r = await api.post<{ id: number }>("/api/watchlists", { name: name.trim() });
        setPrefs({ activeWl: r.id });
        await reload();
      },
    },
    {
      label: t("renameWatchlist"),
      onClick: async () => {
        if (!wl) return;
        const name = prompt(t("watchlistName"), wl.name);
        if (!name?.trim()) return;
        await api.patch(`/api/watchlists/${wl.id}`, { name: name.trim() });
        await reload();
      },
    },
    {
      label: t("deleteWatchlist"),
      danger: true,
      onClick: async () => {
        if (!wl || watchlists.length < 2) return;
        if (!confirm(t("confirmDeleteWl", { name: wl.name }))) return;
        await api.del(`/api/watchlists/${wl.id}`);
        setPrefs({ activeWl: null });
        await reload();
      },
    },
    { separator: true },
    { header: true, label: t("sortBy") },
    ...(["custom", "name", "symbol", "change"] as const).map((m) => ({
      label: t(`sort_${m}` as any),
      checked: wl?.sort_mode === m,
      onClick: async () => {
        if (!wl) return;
        useStore.setState({ watchlists: watchlists.map((w) => (w.id === wl.id ? { ...w, sort_mode: m } : w)) });
        await api.patch(`/api/watchlists/${wl.id}`, { sort_mode: m });
      },
    })),
  ];

  return (
    <div className="wl-header">
      <button
        className="wl-title"
        onClick={(e) => {
          const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
          setMenu({ x: r.left, y: r.bottom + 4 });
        }}
        aria-haspopup="menu"
        data-testid="wl-menu"
      >
        <span>{wl?.name ?? t("watchlist")}</span>
        <IChevron />
      </button>
      <div style={{ display: "flex", gap: 2 }}>
        <button
          className={"icon-btn" + (view === "compare" ? " active" : "")}
          title={t("compare")}
          aria-label={t("compare")}
          onClick={() => useStore.setState({ view: view === "compare" ? "instrument" : "compare", mobileDetail: true })}
        >
          <ICompare />
        </button>
        <button
          className={"icon-btn" + (panel === "alerts" ? " active" : "")}
          title={t("alerts")}
          aria-label={t("alerts")}
          onClick={() => useStore.setState({ panel: panel === "alerts" ? null : "alerts" })}
        >
          <IBell />
          {unread > 0 && <span className="badge">{unread > 99 ? "99+" : unread}</span>}
        </button>
        <button
          className={"icon-btn" + (panel === "settings" ? " active" : "")}
          title={t("settings")}
          aria-label={t("settings")}
          onClick={() => useStore.setState({ panel: panel === "settings" ? null : "settings" })}
        >
          <IGear />
        </button>
      </div>
      {menu && <Menu x={menu.x} y={menu.y} items={items} onClose={() => setMenu(null)} />}
    </div>
  );
}

// ------------------------------------------------------------------ rows
export function sortedRows(wl: Watchlist | undefined, quotes: Record<string, Quote>, collapsed: string[]): Row[] {
  if (!wl) return [];
  const items = [...wl.items];
  if (wl.sort_mode !== "custom") {
    const key = (s: string) => quotes[s];
    if (wl.sort_mode === "name")
      items.sort((a, b) => (key(a.symbol)?.short_name || a.symbol).localeCompare(key(b.symbol)?.short_name || b.symbol));
    else if (wl.sort_mode === "symbol") items.sort((a, b) => a.symbol.localeCompare(b.symbol));
    else items.sort((a, b) => (key(b.symbol)?.change_pct ?? -1e9) - (key(a.symbol)?.change_pct ?? -1e9));
    return items.map((i) => ({ kind: "item", symbol: i.symbol, group: i.group }));
  }
  const groups: string[] = [];
  for (const i of items) if (i.group && !groups.includes(i.group)) groups.push(i.group);
  const rows: Row[] = items.filter((i) => !i.group).map((i) => ({ kind: "item" as const, symbol: i.symbol, group: "" }));
  for (const g of groups) {
    const gi = items.filter((i) => i.group === g);
    rows.push({ kind: "head", group: g, count: gi.length });
    if (!collapsed.includes(g)) for (const i of gi) rows.push({ kind: "item", symbol: i.symbol, group: g });
  }
  return rows;
}

function WatchlistRows() {
  const t = useT();
  const wl = useStore(activeWatchlist);
  const quotes = useStore((s) => s.quotes);
  const selected = useStore((s) => s.selected);
  const collapsed = useStore((s) => s.collapsedGroups);
  const select = useStore((s) => s.select);
  const setPrefs = useStore((s) => s.setPrefs);
  const watchlists = useStore((s) => s.watchlists);
  const parentRef = useRef<HTMLDivElement>(null);
  const rows = useMemo(() => sortedRows(wl, quotes, collapsed), [wl, quotes, collapsed]);
  const [menu, setMenu] = useState<{ x: number; y: number; symbol: string } | null>(null);
  const [drag, setDrag] = useState<{ symbol: string; over: number } | null>(null);
  const dragStart = useRef<{ symbol: string; y: number; id: number } | null>(null);

  const virt = useVirtualizer({
    count: rows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: (i) => (rows[i].kind === "head" ? HEAD_H : ROW_H),
    overscan: 8,
  });

  // keep selected row in view
  useEffect(() => {
    const i = rows.findIndex((r) => r.kind === "item" && r.symbol === selected);
    if (i >= 0) virt.scrollToIndex(i, { align: "auto" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected]);

  const indexAtY = useCallback(
    (clientY: number) => {
      const el = parentRef.current!;
      const y = clientY - el.getBoundingClientRect().top + el.scrollTop;
      const items = virt.getVirtualItems();
      for (const it of items) if (y < it.start + it.size / 2) return it.index;
      return rows.length;
    },
    [virt, rows.length],
  );

  const finishDrop = async (symbol: string, over: number) => {
    if (!wl) return;
    const target = rows[over];
    const ordered = rows.filter((r) => r.kind === "item").map((r) => (r as any).symbol as string);
    const from = ordered.indexOf(symbol);
    // count items before the drop position
    let to = rows.slice(0, over).filter((r) => r.kind === "item").length;
    if (from < to) to -= 1;
    if (from < 0) return;
    // new group = group of the row we drop in front of (or of the previous row at the end)
    let group = "";
    if (target) group = target.group;
    else if (rows.length) group = rows[rows.length - 1].group;
    const oldGroup = wl.items.find((i) => i.symbol === symbol)?.group ?? "";
    ordered.splice(from, 1);
    ordered.splice(to, 0, symbol);
    // all items (including collapsed groups) keep relative order
    const all = wl.items.map((i) => i.symbol);
    const rest = all.filter((s) => !ordered.includes(s));
    const finalOrder = [...ordered, ...rest];
    const items = finalOrder.map((s) => {
      const it = wl.items.find((i) => i.symbol === s)!;
      return s === symbol ? { ...it, group } : it;
    });
    useStore.setState({ watchlists: watchlists.map((w) => (w.id === wl.id ? { ...w, items } : w)) });
    await api.put(`/api/watchlists/${wl.id}/items-order`, { symbols: finalOrder });
    if (group !== oldGroup) await api.patch(`/api/watchlists/${wl.id}/items/${enc(symbol)}`, { group });
  };

  const onPointerDown = (e: React.PointerEvent, symbol: string) => {
    if (e.button !== 0 || wl?.sort_mode !== "custom") return;
    dragStart.current = { symbol, y: e.clientY, id: e.pointerId };
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const ds = dragStart.current;
    if (!ds) return;
    if (!drag && Math.abs(e.clientY - ds.y) < 6) return;
    if (!drag) parentRef.current?.setPointerCapture(ds.id);
    setDrag({ symbol: ds.symbol, over: indexAtY(e.clientY) });
    // autoscroll
    const el = parentRef.current!;
    const r = el.getBoundingClientRect();
    if (e.clientY < r.top + 30) el.scrollTop -= 12;
    else if (e.clientY > r.bottom - 30) el.scrollTop += 12;
  };
  const onPointerUp = () => {
    const d = drag;
    dragStart.current = null;
    setDrag(null);
    if (d) finishDrop(d.symbol, d.over);
  };

  if (!wl) return <div className="list" />;
  if (!wl.items.length) return <div className="list"><div className="muted" style={{ padding: 18 }}>{t("emptyList")}</div></div>;

  const selIdx = rows.findIndex((r) => r.kind === "item" && r.symbol === selected);

  const menuItems = (symbol: string): MenuItem[] => {
    const others = watchlists.filter((w) => w.id !== wl.id);
    return [
      {
        label: t("setGroup"),
        onClick: async () => {
          const cur = wl.items.find((i) => i.symbol === symbol)?.group ?? "";
          const g = prompt(t("groupName"), cur);
          if (g === null) return;
          await api.patch(`/api/watchlists/${wl.id}/items/${enc(symbol)}`, { group: g.trim() });
          await useStore.getState().loadWatchlists();
        },
      },
      ...(others.length ? [{ separator: true }, { header: true, label: t("addToList") }] : []),
      ...others.map((o) => ({
        label: o.name,
        onClick: async () => {
          await api.post(`/api/watchlists/${o.id}/items`, { symbol });
          await useStore.getState().loadWatchlists();
        },
      })),
      { separator: true },
      {
        label: t("compare"),
        onClick: () => {
          const st = useStore.getState();
          const syms = Array.from(new Set([...(st.selected && st.selected !== symbol ? [st.selected] : []), symbol]));
          st.setPrefs({ compare: { ...st.compare, symbols: syms } });
          useStore.setState({ view: "compare", mobileDetail: true });
        },
      },
      {
        label: t("remove"),
        danger: true,
        onClick: async () => {
          await api.del(`/api/watchlists/${wl.id}/items/${enc(symbol)}`);
          await useStore.getState().loadWatchlists();
        },
      },
    ];
  };

  return (
    <>
      <div
        className="list"
        ref={parentRef}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        data-testid="watchlist"
      >
        <div style={{ height: virt.getTotalSize(), position: "relative" }}>
          {virt.getVirtualItems().map((vi) => {
            const r = rows[vi.index];
            if (r.kind === "head") {
              const isCollapsed = collapsed.includes(r.group);
              return (
                <div
                  key={"h:" + r.group}
                  className={"group-header" + (drag && drag.over === vi.index ? " drop-before" : "")}
                  style={{ position: "absolute", top: vi.start, left: 0, right: 0, height: vi.size }}
                  onClick={() =>
                    setPrefs({ collapsedGroups: isCollapsed ? collapsed.filter((g) => g !== r.group) : [...collapsed, r.group] })
                  }
                >
                  <span style={{ display: "inline-block", transform: isCollapsed ? "rotate(-90deg)" : undefined }}>
                    <IChevron />
                  </span>
                  {r.group} <span style={{ opacity: 0.6 }}>({r.count})</span>
                </div>
              );
            }
            return (
              <WatchRow
                key={r.symbol}
                symbol={r.symbol}
                top={vi.start}
                selected={r.symbol === selected}
                beforeSelected={vi.index === selIdx - 1}
                dragging={drag?.symbol === r.symbol}
                dropBefore={!!drag && drag.over === vi.index && drag.symbol !== r.symbol}
                onSelect={select}
                onPointerDown={onPointerDown}
                onMenu={(x, y) => setMenu({ x, y, symbol: r.symbol })}
              />
            );
          })}
        </div>
      </div>
      {menu && <Menu x={menu.x} y={menu.y} items={menuItems(menu.symbol)} onClose={() => setMenu(null)} />}
    </>
  );
}

interface RowProps {
  symbol: string;
  top: number;
  selected: boolean;
  beforeSelected: boolean;
  dragging: boolean;
  dropBefore: boolean;
  onSelect: (s: string) => void;
  onPointerDown: (e: React.PointerEvent, s: string) => void;
  onMenu: (x: number, y: number) => void;
}

const WatchRow = memo(function WatchRow(p: RowProps) {
  const q = useStore((s) => s.quotes[p.symbol]);
  const lang = useStore((s) => s.lang);
  const pct = q?.change_pct;
  const dir = pct == null ? "flat" : pct > 0 ? "up" : pct < 0 ? "down" : "flat";
  const displaySym = p.symbol === "^GSPC" ? "S&P 500" : p.symbol;
  return (
    <div
      className={
        "row" + (p.selected ? " selected" : "") + (p.beforeSelected ? " before-selected" : "") +
        (p.dragging ? " dragging" : "") + (p.dropBefore ? " drop-before" : "")
      }
      style={{ top: p.top, height: ROW_H }}
      role="option"
      aria-selected={p.selected}
      data-symbol={p.symbol}
      onClick={() => p.onSelect(p.symbol)}
      onPointerDown={(e) => p.onPointerDown(e, p.symbol)}
      onContextMenu={(e) => {
        e.preventDefault();
        p.onMenu(e.clientX, e.clientY);
      }}
    >
      <div style={{ minWidth: 0 }}>
        <div className="sym">
          {displaySym}
          {q?.stale && <span className="stale-dot" title="stale" />}
        </div>
        <div className="nm">{(q?.short_name && q.short_name !== displaySym ? q.short_name : null) || (displaySym !== p.symbol ? p.symbol : q?.name) || ""}</div>
      </div>
      <Sparkline values={q?.spark ?? []} prevClose={q?.prev_close ?? null} />
      <div className="right">
        <div className="px">{q ? fmtPriceCur(q.price, q.currency, lang, q.type, q.price_hint) : "–"}</div>
        <span className={"chip " + dir}>{fmtPct(pct, lang)}</span>
      </div>
    </div>
  );
});
