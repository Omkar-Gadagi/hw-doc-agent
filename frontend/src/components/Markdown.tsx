import type { ReactNode } from "react";
import { useFileUrl } from "./ImageView";

/**
 * A small Markdown renderer for the documents this app generates: headings, paragraphs,
 * bullet and numbered lists, pipe tables, block quotes, rules, figures (![caption](file:<id>),
 * an uploaded image), **bold**, _italic_ and `code`.
 * It builds React elements (never innerHTML), so model text cannot inject markup.
 */

function inline(text: string, key = 0): ReactNode[] {
  const out: ReactNode[] = [];
  // _italic_ only at word edges, so signal names like RS485_A, RS485_B stay intact.
  const re = /(\*\*[^*]+\*\*|`[^`]+`|(?<![A-Za-z0-9])_[^_\n]+_(?![A-Za-z0-9])|\*[^*\s][^*]*\*)/g;
  let last = 0;
  let i = key;
  for (const m of text.matchAll(re)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    if (t.startsWith("**")) out.push(<strong key={i++}>{t.slice(2, -2)}</strong>);
    else if (t.startsWith("`"))
      out.push(
        <code key={i++} className="rounded bg-slate-100 px-1 font-mono text-[0.85em]">
          {t.slice(1, -1)}
        </code>,
      );
    else out.push(<em key={i++}>{t.slice(1, -1)}</em>);
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const FIGURE = /^!\[([^\]]*)\]\(file:([0-9a-fA-F-]{36})\)\s*$/;

function Figure({ fileId, caption }: { fileId: string; caption: string }) {
  const url = useFileUrl(fileId);
  return (
    <figure className="my-2 text-center">
      {url.data ? (
        <img src={url.data} alt={caption} className="mx-auto max-h-80 max-w-full rounded ring-1 ring-slate-200" />
      ) : (
        <div className="mx-auto h-40 max-w-md rounded bg-slate-100" />
      )}
      <figcaption className="mt-1 text-xs text-slate-500">{caption}</figcaption>
    </figure>
  );
}

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((c) => c.trim());

export default function Markdown({ source }: { source: string }) {
  const lines = source.replace(/\r/g, "").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let k = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    if (h) {
      const level = h[1].length;
      const cls = ["text-2xl font-semibold", "mt-6 border-b border-slate-200 pb-1 text-lg font-semibold", "mt-4 font-semibold", "mt-3 text-sm font-semibold text-slate-700"][Math.min(level, 4) - 1];
      const Tag = `h${level}` as "h1";
      blocks.push(
        <Tag key={k++} className={cls}>
          {inline(h[2])}
        </Tag>,
      );
      i++;
      continue;
    }
    const fig = FIGURE.exec(line.trim());
    if (fig) {
      blocks.push(<Figure key={k++} fileId={fig[2]} caption={fig[1]} />);
      i++;
      continue;
    }
    if (/^---+\s*$/.test(line)) {
      blocks.push(<hr key={k++} className="my-4 border-slate-200" />);
      i++;
      continue;
    }
    if (line.trim().startsWith("|") && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const head = cells(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(cells(lines[i++]));
      blocks.push(
        <div key={k++} className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-600">
              <tr>
                {head.map((c, j) => (
                  <th key={j} className="px-2 py-1.5 font-medium">
                    {inline(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {r.map((c, j) => (
                    <td key={j} className="px-2 py-1.5 align-top">
                      {inline(c)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }
    if (line.startsWith(">")) {
      const quote: string[] = [];
      while (i < lines.length && lines[i].startsWith(">")) quote.push(lines[i++].replace(/^>\s?/, ""));
      blocks.push(
        <blockquote key={k++} className="rounded-r border-l-4 border-amber-400 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          {inline(quote.join(" "))}
        </blockquote>,
      );
      continue;
    }
    const bullet = /^\s*[-*+]\s+/;
    const numbered = /^\s*\d+[.)]\s+/;
    if (bullet.test(line) || numbered.test(line)) {
      const ordered = numbered.test(line);
      const re = ordered ? numbered : bullet;
      const items: string[] = [];
      const start = ordered ? Number(/\d+/.exec(line)?.[0] ?? 1) : undefined;
      while (i < lines.length) {
        if (re.test(lines[i])) {
          items.push(lines[i++].replace(re, ""));
          continue;
        }
        // A blank line between items ("1. …\n\n2. …") keeps the same list, so steps are
        // numbered 1, 2, 3 instead of each restarting at 1.
        let j = i;
        while (j < lines.length && !lines[j].trim()) j++;
        if (j > i && j < lines.length && re.test(lines[j])) {
          i = j;
          continue;
        }
        break;
      }
      const List = ordered ? "ol" : "ul";
      blocks.push(
        <List
          key={k++}
          start={start !== 1 ? start : undefined}
          className={`ml-5 space-y-1 ${ordered ? "list-decimal" : "list-disc"}`}
        >
          {items.map((t, j) => (
            <li key={j}>{inline(t)}</li>
          ))}
        </List>,
      );
      continue;
    }
    const para: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,6}\s|>|---+\s*$|\s*[-*+]\s|\s*\d+[.)]\s|\s*\||!\[)/.test(lines[i])
    )
      para.push(lines[i++].trim());
    if (para.length === 0) para.push(lines[i++].trim());
    blocks.push(<p key={k++}>{inline(para.join(" "))}</p>);
  }

  return <div className="space-y-3 text-sm leading-relaxed text-slate-800">{blocks}</div>;
}
