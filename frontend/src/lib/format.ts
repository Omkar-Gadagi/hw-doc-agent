export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(v < 10 ? 1 : 0)} ${units[i]}`;
}

/** Mirror of backend units.format_measure for values not pre-formatted (e.g. pin voltages). */
export function formatMeasure(m: { min: number | null; typ: number | null; max: number | null; unit: string | null }): string {
  const unit = m.unit === "degC" ? "°C" : m.unit === "ohm" ? "Ω" : (m.unit ?? "");
  const f = (x: number) => String(Number(x.toPrecision(12)));
  const sp = unit === "%" || unit === "°C" ? "" : " ";
  let core: string;
  if (m.min != null && m.max != null && m.typ == null && m.min === -m.max) core = `±${f(m.max)}`;
  else if (m.min != null && m.max != null) core = `${f(m.min)} – ${f(m.max)}${m.typ != null ? ` (typ ${f(m.typ)})` : ""}`;
  else if (m.typ != null) core = f(m.typ) + (m.max != null ? ` (max ${f(m.max)})` : "");
  else if (m.max != null) core = `max ${f(m.max)}`;
  else if (m.min != null) core = `min ${f(m.min)}`;
  else return "";
  return `${core}${sp}${unit}`.trim();
}

const rtf =new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });

export function timeAgo(iso: string): string {
  const seconds = Math.round((new Date(iso).getTime() - Date.now()) / 1000);
  const abs = Math.abs(seconds);
  if (abs < 60) return rtf.format(seconds, "second");
  if (abs < 3600) return rtf.format(Math.round(seconds / 60), "minute");
  if (abs < 86400) return rtf.format(Math.round(seconds / 3600), "hour");
  return rtf.format(Math.round(seconds / 86400), "day");
}
