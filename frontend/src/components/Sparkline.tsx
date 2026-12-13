import { memo, useId } from "react";

interface Props {
  values: number[];
  prevClose: number | null;
  width?: number;
  height?: number;
}

/** Intraday mini chart in the Apple Stocks style: line + soft gradient + dotted previous close. */
function SparklineImpl({ values, prevClose, width = 96, height = 40 }: Props) {
  const gid = useId().replace(/:/g, "");
  if (!values || values.length < 2) return <svg width={width} height={height} aria-hidden="true" />;
  let min = Infinity;
  let max = -Infinity;
  for (const v of values) {
    if (v < min) min = v;
    if (v > max) max = v;
  }
  if (prevClose != null) {
    min = Math.min(min, prevClose);
    max = Math.max(max, prevClose);
  }
  const pad = 3;
  const span = max - min || Math.abs(max) * 0.01 || 1;
  const y = (v: number) => pad + (height - 2 * pad) * (1 - (v - min) / span);
  const step = width / (values.length - 1);
  let d = "";
  values.forEach((v, i) => {
    d += `${i ? "L" : "M"}${(i * step).toFixed(1)},${y(v).toFixed(1)}`;
  });
  const last = values[values.length - 1];
  const ref = prevClose ?? values[0];
  const up = last >= ref;
  const color = up ? "var(--green)" : "var(--red)";
  const baseY = prevClose != null ? y(prevClose) : height;
  const area = `${d}L${width},${height}L0,${height}Z`;
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true" style={{ display: "block" }}>
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={up ? "#30d158" : "#ff453a"} stopOpacity="0.32" />
          <stop offset="1" stopColor={up ? "#30d158" : "#ff453a"} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={area} fill={`url(#${gid})`} />
      {prevClose != null && (
        <line x1="0" x2={width} y1={baseY} y2={baseY} stroke={color} strokeOpacity="0.8" strokeWidth="1" strokeDasharray="2.5 2.5" />
      )}
      <path d={d} fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round" />
    </svg>
  );
}

export const Sparkline = memo(SparklineImpl);
