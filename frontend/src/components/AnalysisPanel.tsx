import { useEffect, useState } from "react";
import { api, enc } from "../api";
import { fmtNum } from "../format";
import { useT } from "../i18n";
import { useStore } from "../store";
import type { Analysis } from "../types";

const ORDER = ["strong_negative", "negative", "neutral", "positive", "strong_positive"];

export function AnalysisPanel({ symbol, refreshKey }: { symbol: string; refreshKey: number }) {
  const t = useT();
  const lang = useStore((s) => s.lang);
  const tf = useStore((s) => s.analysisTf);
  const setPrefs = useStore((s) => s.setPrefs);
  const [data, setData] = useState<Analysis | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [showMethod, setShowMethod] = useState(false);

  useEffect(() => {
    const ctrl = new AbortController();
    setErr(null);
    api
      .get<Analysis>(`/api/analysis/${enc(symbol)}?tf=${tf}&lang=${lang}`, ctrl.signal)
      .then(setData)
      .catch((e) => {
        if (e.name !== "AbortError") setErr(e.message);
      });
    return () => ctrl.abort();
  }, [symbol, tf, lang, refreshKey]);

  const idx = data?.rating ? ORDER.indexOf(data.rating) : -1;
  const scored = data?.items.filter((i) => i.weight != null) ?? [];
  const context = data?.items.filter((i) => i.weight == null) ?? [];

  return (
    <section className="analysis" data-testid="analysis">
      <div className="section-title">
        <span>{t("analysis")}</span>
        <div className="seg">
          {(["1d", "1wk", "1mo"] as const).map((x) => (
            <button key={x} className={tf === x ? "active" : ""} onClick={() => setPrefs({ analysisTf: x })}>
              {t(`tf_${x}` as any)}
            </button>
          ))}
        </div>
      </div>
      {err && <div className="muted">{err}</div>}
      {data && (
        <>
          <div className="rating">
            <div className="gauge" aria-hidden="true">
              {ORDER.map((_, i) => (
                <span key={i} className={i === idx ? `on r${i}` : ""} />
              ))}
            </div>
            <div className="lbl" data-testid="rating">{data.rating_label}</div>
            {data.score != null && (
              <div className="muted">
                {t("score")}: <b style={{ color: "var(--text)" }}>{fmtNum(data.score, lang, 2)}</b> (−1 … +1) · {data.bars} bar
              </div>
            )}
            <button className="toggle" onClick={() => setShowMethod((v) => !v)}>{t("methodology")}</button>
          </div>
          {showMethod && <p className="method">{t("methodologyText")}</p>}
          <table className="an-table">
            <tbody>
              {scored.map((it) => (
                <tr key={it.id}>
                  <td className="t">
                    {it.title}
                    <div className="det">{t("weight")}: {fmtNum(it.weight!, lang, 1)}</div>
                  </td>
                  <td>
                    {it.summary}
                    {it.details.map((d, i) => (
                      <div className="det" key={i}>{d}</div>
                    ))}
                  </td>
                  <td className={"s " + (it.score == null ? "muted" : it.score > 0 ? "up" : it.score < 0 ? "down" : "muted")}>
                    {it.score == null ? "–" : (it.score > 0 ? "+" : "") + fmtNum(it.score, lang, 1)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="section-title" style={{ fontSize: 16, marginTop: 20 }}>{t("context")}</div>
          <table className="an-table">
            <tbody>
              {context.map((it) => (
                <tr key={it.id}>
                  <td className="t">{it.title}</td>
                  <td>
                    {it.summary}
                    {it.details.map((d, i) => (
                      <div className="det" key={i}>{d}</div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
