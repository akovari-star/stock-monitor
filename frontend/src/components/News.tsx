import { useEffect, useState } from "react";
import { api, enc } from "../api";
import { relTime } from "../format";
import { useT } from "../i18n";
import { useStore } from "../store";
import type { NewsItem } from "../types";

export function News({ symbol }: { symbol: string }) {
  const t = useT();
  const lang = useStore((s) => s.lang);
  const [items, setItems] = useState<NewsItem[] | null>(null);
  const [more, setMore] = useState(false);

  useEffect(() => {
    const ctrl = new AbortController();
    setItems(null);
    setMore(false);
    api
      .get<{ items: NewsItem[] }>(`/api/news/${enc(symbol)}`, ctrl.signal)
      .then((r) => setItems(r.items))
      .catch(() => setItems([]));
    return () => ctrl.abort();
  }, [symbol]);

  if (items === null) return null;
  const shown = more ? items : items.slice(0, 6);
  return (
    <section data-testid="news">
      <div className="section-title">
        <span>{t("news")}</span>
      </div>
      {!items.length && <div className="muted">{t("noNews")}</div>}
      <div className="news-grid">
        {shown.map((n) => (
          <a key={n.id} className="news-item" href={n.link} target="_blank" rel="noopener noreferrer nofollow">
            <span className="src">{n.publisher}</span>
            <span className="tt">{n.title}</span>
            {n.summary && <span className="sm">{n.summary}</span>}
            <span className="when">{n.published ? relTime(n.published, lang) : ""}</span>
          </a>
        ))}
      </div>
      {items.length > 6 && !more && (
        <div style={{ marginTop: 16, textAlign: "right" }}>
          <button className="toggle" onClick={() => setMore(true)}>{t("moreNews")} ›</button>
        </div>
      )}
    </section>
  );
}
