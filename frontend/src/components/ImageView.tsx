import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { fileObjectUrl } from "../lib/api";
import type { ImageCheck, ImageFindings, ImageItem } from "../lib/types";
import { Spinner } from "./ui";

export const CHECK_STYLE: Record<ImageCheck, { box: string; chip: string; label: string }> = {
  match: { box: "border-emerald-400", chip: "bg-emerald-50 text-emerald-800", label: "matches profile" },
  mismatch: { box: "border-red-500", chip: "bg-red-50 text-red-800", label: "mismatch" },
  only_image: { box: "border-amber-400", chip: "bg-amber-50 text-amber-800", label: "only on image" },
  info: { box: "border-violet-400", chip: "bg-violet-50 text-violet-800", label: "seen" },
};

/** Fetch an uploaded image once (auth header) and keep the object URL while mounted. */
export function useFileUrl(fileId: string) {
  const q = useQuery({ queryKey: ["file-url", fileId], queryFn: () => fileObjectUrl(fileId), staleTime: Infinity, gcTime: 600_000 });
  return q;
}

/** The image with the vision model's boxes drawn on it. Boxes are approximate. */
export function ImageWithBoxes({
  fileId,
  items,
  highlight,
  onPick,
  className = "",
}: {
  fileId: string;
  items: ImageItem[];
  highlight?: number | null;
  onPick?: (i: number) => void;
  className?: string;
}) {
  const url = useFileUrl(fileId);
  if (url.isPending) return <Spinner />;
  if (url.error) return <p className="text-xs text-red-700">Could not load the image.</p>;
  return (
    <div className={`relative inline-block max-w-full ${className}`}>
      <img src={url.data} alt="" className="block max-w-full rounded" />
      {items.map((it, i) =>
        it.bbox ? (
          <button
            key={i}
            type="button"
            title={`${it.label}${it.text ? ` · ${it.text}` : ""}${it.note ? ` · ${it.note}` : ""}`}
            onClick={() => onPick?.(i)}
            className={`absolute rounded-sm border-2 ${CHECK_STYLE[it.check].box} ${highlight === i ? "bg-white/30 ring-2 ring-white" : highlight != null ? "opacity-30" : ""}`}
            style={{
              left: `${it.bbox[0] * 100}%`,
              top: `${it.bbox[1] * 100}%`,
              width: `${(it.bbox[2] - it.bbox[0]) * 100}%`,
              height: `${(it.bbox[3] - it.bbox[1]) * 100}%`,
            }}
          >
            <span className="absolute -top-4 left-0 whitespace-nowrap rounded bg-black/70 px-1 text-[10px] leading-4 text-white">
              {it.label}
            </span>
          </button>
        ) : null,
      )}
    </div>
  );
}

const KIND_LABEL: Record<ImageItem["kind"], string> = {
  connector: "Connector",
  component: "Component",
  marking: "Marking",
  led: "LED",
  button: "Button",
  switch: "Switch",
  other: "Other",
};

/** One analyzed image: picture with boxes on the left, findings on the right. */
export default function ImageFindingsCard({ img }: { img: ImageFindings }) {
  const [pick, setPick] = useState<number | null>(null);
  useEffect(() => setPick(null), [img.file_id]);
  const order: ImageCheck[] = ["mismatch", "only_image", "match", "info"];
  const rows = img.items.map((it, i) => ({ it, i })).sort((a, b) => order.indexOf(a.it.check) - order.indexOf(b.it.check));
  const problems = img.items.filter((it) => it.check === "mismatch" || it.check === "only_image").length;
  return (
    <article className="space-y-3 rounded-lg bg-white p-4 ring-1 ring-slate-200">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-medium">
          {img.file_name} <span className="text-xs font-normal text-slate-500">{img.kind.replace("_", " ")}</span>
        </h3>
        <span className="text-xs text-slate-500">
          read by {img.model} · {img.items.length} items
          {problems > 0 && <span className="ml-1 font-medium text-red-700">· {problems} to check</span>}
        </span>
      </header>
      {img.summary && <p className="text-sm text-slate-600">{img.summary}</p>}
      <div className="grid gap-4 xl:grid-cols-[1fr_320px]">
        <ImageWithBoxes fileId={img.file_id} items={img.items} highlight={pick} onPick={(i) => setPick(pick === i ? null : i)} />
        <ul className="max-h-[480px] divide-y divide-slate-100 overflow-auto text-sm">
          {rows.map(({ it, i }) => (
            <li
              key={i}
              className={`cursor-pointer px-1 py-1.5 hover:bg-slate-50 ${pick === i ? "bg-slate-100" : ""}`}
              onClick={() => setPick(pick === i ? null : i)}
            >
              <div className="flex items-center gap-2">
                <span className="w-20 shrink-0 text-xs text-slate-500">{KIND_LABEL[it.kind]}</span>
                <span className="font-mono text-xs font-medium">{it.label}</span>
                {it.text && <span className="truncate text-xs text-slate-600">{it.text}</span>}
                <span className={`ml-auto shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${CHECK_STYLE[it.check].chip}`}>
                  {CHECK_STYLE[it.check].label}
                </span>
              </div>
              {it.note && <p className="pl-22 text-xs text-slate-600">{it.note}</p>}
              {!it.bbox && <p className="pl-22 text-[10px] text-slate-400">no position given</p>}
            </li>
          ))}
        </ul>
      </div>
      <p className="text-xs text-slate-400">
        Boxes are where the vision model says it saw each item; they are approximate. Nothing here changes a value by
        itself: LEDs, buttons, model and revision become suggestions to confirm, mismatches become warnings.
      </p>
    </article>
  );
}
