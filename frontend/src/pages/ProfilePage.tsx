import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, type ReactNode, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import ImageFindingsCard, { ImageWithBoxes, useFileUrl } from "../components/ImageView";
import { Button, ErrorText, Spinner } from "../components/ui";
import { api, downloadProfile } from "../lib/api";
import { formatMeasure, timeAgo } from "../lib/format";
import type {
  ExtractionWarning,
  Decision,
  DecisionIn,
  FieldStatus,
  HardwareProfile,
  ImageFindings,
  ImageItem,
  Observation,
  ProfileField,
  ProfileVersion,
  Provenance,
} from "../lib/types";

const OPEN: FieldStatus[] = ["conflict", "missing", "ai_suggested"];

const STATUS_STYLE: Record<FieldStatus, string> = {
  extracted: "bg-emerald-50 text-emerald-800",
  conflict: "bg-red-50 text-red-800",
  missing: "bg-amber-50 text-amber-800",
  ai_suggested: "bg-violet-50 text-violet-800",
  approved: "bg-teal-50 text-teal-800",
  edited: "bg-sky-50 text-sky-800",
};

const CATEGORY_LABEL: Record<string, string> = {
  product: "Product",
  power: "Power",
  interface: "Interfaces",
  processor: "Processing",
  memory: "Memory",
  protection: "Protection",
  environmental: "Environmental",
  mechanical: "Mechanical",
  firmware: "Firmware",
  compliance: "Compliance",
  ui: "Indicators and controls",
  other: "Other parameters",
  component: "Components (from component datasheets)",
  firmware_config: "Firmware settings",
};
const CATEGORY_ORDER = Object.keys(CATEGORY_LABEL);

type Tab = "specs" | "pins" | "bom" | "interfaces" | "images" | "sources";

/** "bbox=0.10,0.20,0.30,0.40" -> [0.1, 0.2, 0.3, 0.4] */
function bboxOf(locator: string): [number, number, number, number] | null {
  const m = /bbox=([\d.]+),([\d.]+),([\d.]+),([\d.]+)/.exec(locator);
  return m ? [Number(m[1]), Number(m[2]), Number(m[3]), Number(m[4])] : null;
}

/** Which boxes of an analyzed image belong to a field. */
const FIELD_ITEM_KIND: Record<string, ImageItem["kind"]> = {
  "ui.leds": "led",
  "ui.buttons": "button",
  "ui.switches": "switch",
  "product.model": "marking",
  "product.revision": "marking",
};

/** Opens the uploaded image in a new browser tab (fetched with the login token). */
function OpenImageLink({ fileId, children }: { fileId: string; children: ReactNode }) {
  const url = useFileUrl(fileId);
  return (
    <button
      type="button"
      className="font-medium text-teal-800 hover:underline disabled:text-slate-400"
      disabled={!url.data}
      onClick={(e) => {
        e.stopPropagation();
        if (url.data) window.open(url.data, "_blank");
      }}
    >
      {children}
    </button>
  );
}

function AiReading({
  o,
  fieldKey,
  images,
  onShowImages,
}: {
  o: Observation;
  fieldKey: string;
  images: ImageFindings[];
  onShowImages: () => void;
}) {
  const fileId = o.source.file_id;
  const bbox = bboxOf(o.source.locator);
  const findings = images.find((img) => img.file_id === fileId);
  const kind = FIELD_ITEM_KIND[fieldKey];
  // The box of this reading if it has one, else every box of the same kind (e.g. all LEDs)
  const items: ImageItem[] = bbox
    ? [{ kind: kind ?? "marking", label: o.display, text: null, bbox, check: "info", note: null }]
    : (findings?.items.filter((it) => it.kind === kind && it.bbox) ?? []);
  return (
    <div className="mt-2 flex flex-wrap items-start gap-3 rounded-md bg-violet-50 p-2 ring-1 ring-violet-200">
      {fileId && <ImageWithBoxes fileId={fileId} items={items} className="w-96" />}
      <div className="max-w-md space-y-2 text-xs text-violet-900">
        <p>
          Read by the vision model from <b>{o.source.file_name}</b>: “{o.source.raw_text}”. Image readings are
          suggestions: accept them if they are right, or edit the value.
        </p>
        {items.length > 0 && <p className="text-violet-700">Boxes show where the model saw them (approximate).</p>}
        <p className="flex gap-3">
          {fileId && <OpenImageLink fileId={fileId}>Open full image ↗</OpenImageLink>}
          <button type="button" className="font-medium text-teal-800 hover:underline" onClick={onShowImages}>
            All image checks →
          </button>
        </p>
      </div>
    </div>
  );
}

function Badge({ status }: { status: FieldStatus }) {
  return <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${STATUS_STYLE[status]}`}>{status}</span>;
}

function SourceRef({ src }: { src: Provenance }) {
  return (
    <span className="text-xs text-slate-500" title={src.raw_text}>
      {src.file_name} <span className="font-mono">· {src.locator}</span>
    </span>
  );
}

function Stat({ label, value, tone = "" }: { label: string; value: number; tone?: string }) {
  return (
    <div className="rounded-lg bg-white px-3 py-2 ring-1 ring-slate-200">
      <div className={`text-xl font-semibold tabular-nums ${tone}`}>{value}</div>
      <div className="text-xs text-slate-500">{label}</div>
    </div>
  );
}

interface Review {
  editable: boolean;
  decisions: Record<string, Decision>;
  decide: (key: string, body: DecisionIn) => Promise<unknown>;
  undo: (key: string) => Promise<unknown>;
  busyKey: string | null;
}

const ACTION_TEXT: Record<Decision["action"], string> = {
  accept: "accepted",
  choose: "chose a source",
  edit: "edited",
  not_applicable: "marked not applicable",
  reject: "rejected the AI suggestion",
  remove: "left it out of all documents",
  ask: "sent it to the hardware team",
  ok: "confirmed it",
};

function obsRef(o: Observation) {
  return { file_id: o.source.file_id, locator: o.source.locator, display: o.display };
}

function DecisionPanel({ f, review }: { f: ProfileField; review: Review }) {
  const [editing, setEditing] = useState(false);
  const [input, setInput] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  const d = review.decisions[f.key];
  const busy = review.busyKey === f.key;
  const run = (p: Promise<unknown>) => {
    setError(null);
    return p.catch((e) => {
      setError(e);
      throw e;
    });
  };
  const n = note.trim() || undefined;

  return (
    <div className="mt-2 space-y-2 border-t border-slate-200 pt-2">
      {d && (
        <p className="text-xs text-slate-600">
          <span className="font-medium">{d.decided_by}</span> {ACTION_TEXT[d.action]}
          {d.decided_at && ` ${timeAgo(d.decided_at)}`}
          {d.carried_from && <span className="text-slate-500"> · carried over from v{d.carried_from}</span>}
          {d.note && <span className="italic"> · “{d.note}”</span>}
        </p>
      )}
      {review.editable && !editing && (
        <div className="flex flex-wrap items-center gap-2">
          {f.value != null && f.status !== "approved" && f.status !== "edited" && (
            <Button className="text-xs" disabled={busy} onClick={() => run(review.decide(f.key, { action: "accept", note: n }))}>
              Accept {f.status === "conflict" ? "used value" : "value"}
            </Button>
          )}
          <Button
            variant="secondary"
            className="text-xs"
            disabled={busy}
            onClick={() => {
              setInput(d?.action === "edit" ? (d.input ?? "") : (f.display ?? ""));
              setEditing(true);
            }}
          >
            Edit value
          </Button>
          {f.status === "ai_suggested" && (
            <Button
              variant="danger"
              className="text-xs"
              disabled={busy}
              title="This reading is wrong: leave it out of the profile"
              onClick={() => run(review.decide(f.key, { action: "reject", note: n }))}
            >
              Reject suggestion
            </Button>
          )}
          {f.required && f.status === "missing" && (
            <Button variant="secondary" className="text-xs" disabled={busy} onClick={() => run(review.decide(f.key, { action: "not_applicable", note: n }))}>
              Not applicable
            </Button>
          )}
          {f.value != null && f.status !== "ai_suggested" && (
            <>
              <Button
                variant="secondary"
                className="text-xs"
                disabled={busy}
                title="Not sure it's right: put it on the question sheet; documents leave it out until answered"
                onClick={() => run(review.decide(f.key, { action: "ask", note: n }))}
              >
                ? Ask hardware team
              </Button>
              <Button
                variant="ghost"
                className="text-xs text-red-700"
                disabled={busy}
                title="Wrong or must not be published: no document will mention it"
                onClick={() => run(review.decide(f.key, { action: "remove", note: n }))}
              >
                Leave out of documents
              </Button>
            </>
          )}
          {d && (
            <Button variant="ghost" className="text-xs" disabled={busy} onClick={() => run(review.undo(f.key))}>
              Undo decision
            </Button>
          )}
          <input
            className="min-w-48 flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
            placeholder="Optional note for the audit trail"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          {busy && <Spinner className="h-3.5 w-3.5" />}
        </div>
      )}
      {review.editable && editing && (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            run(review.decide(f.key, { action: "edit", input, note: n })).then(() => setEditing(false), () => {});
          }}
        >
          <input
            autoFocus
            aria-label={`New value for ${f.label}`}
            className="min-w-56 rounded border border-slate-300 px-2 py-1 text-sm"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={typeof f.value === "object" && f.value ? "e.g. 9-36 V" : "Value"}
          />
          <input
            className="min-w-48 flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
            placeholder="Why? (optional)"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <Button type="submit" className="text-xs" disabled={busy || !input.trim()}>
            Save
          </Button>
          <Button type="button" variant="ghost" className="text-xs" onClick={() => setEditing(false)}>
            Cancel
          </Button>
          <span className="w-full text-[11px] text-slate-500">
            Units are converted like source values (e.g. “12000 mV” is stored as 12 V). Your edit outranks every file.
          </span>
        </form>
      )}
      <ErrorText error={error} />
    </div>
  );
}

function FieldRow({
  f,
  review,
  images,
  onShowImages,
  checks,
}: {
  f: ProfileField;
  review: Review;
  images: ImageFindings[];
  onShowImages: () => void;
  checks: string[];
}) {
  const [open, setOpen] = useState(false);
  const src = f.observations[0]?.source;
  const d = review.decisions[f.key];
  const isOpen = OPEN.includes(f.status);
  return (
    <>
      <tr
        className={`cursor-pointer align-top hover:bg-slate-50 ${f.status === "conflict" ? "bg-red-50/40" : f.status === "missing" ? "bg-amber-50/40" : ""}`}
        onClick={() => setOpen((o) => !o)}
      >
        <td className="py-2 pr-3">
          <div className="font-medium text-slate-800">
            {f.label}
            {f.required && <span className="ml-1 text-[10px] font-normal uppercase text-slate-400">required</span>}
          </div>
          <div className="font-mono text-[11px] text-slate-400">{f.key}</div>
        </td>
        <td className="py-2 pr-3">
          {f.display ?? <span className="text-slate-400">—</span>}
          {f.conditions && <span className="ml-1 text-xs text-slate-500">({f.conditions})</span>}
          {checks.length > 0 && (
            <span
              className="ml-1.5 rounded bg-amber-100 px-1 text-xs font-medium text-amber-800"
              title={checks.join(" | ")}
            >
              ⚠ check
            </span>
          )}
        </td>
        <td className="py-2 pr-3">
          <Badge status={f.status} />
          {f.observations.some((o) => o.source.method === "vision") && (
            <span className="ml-1 rounded bg-violet-100 px-1 text-[10px] font-medium text-violet-800" title="Includes a reading from an image">
              image
            </span>
          )}
          {f.observations.length > 1 && (
            <span className="ml-1 text-xs text-slate-500">{f.observations.length} sources</span>
          )}
          {d && <span className="ml-1 text-xs text-teal-700" title={`Decision by ${d.decided_by}`}>✓</span>}
        </td>
        <td className="py-2">
          {src ? <SourceRef src={src} /> : <span className="text-xs text-slate-500">{f.note}</span>}
          {review.editable && isOpen && !open && (
            <span className="ml-2 text-xs font-medium text-teal-800">Review →</span>
          )}
        </td>
      </tr>
      {open && (
        <tr>
          <td colSpan={4} className="bg-slate-50 px-3 pb-3 pt-1">
            {f.note && <p className="mb-2 text-xs text-slate-600">{f.note}</p>}
            {f.observations.length === 0 ? (
              <p className="text-xs text-slate-500">No readings.</p>
            ) : (
              <table className="w-full text-xs">
                <thead className="text-slate-500">
                  <tr>
                    <th className="py-1 text-left font-medium">Reading</th>
                    <th className="py-1 text-left font-medium">File · location</th>
                    <th className="py-1 text-left font-medium">Source text</th>
                    <th className="py-1 text-left font-medium">Method</th>
                    {review.editable && <th />}
                  </tr>
                </thead>
                <tbody>
                  {f.observations.map((o, i) => (
                    <tr key={i} className={i === 0 ? "font-medium" : ""}>
                      <td className="py-1 pr-3">
                        {o.display} {i === 0 && <span className="text-teal-700">(used)</span>}
                      </td>
                      <td className="py-1 pr-3">
                        {o.source.method === "vision" && o.source.file_id ? (
                          <OpenImageLink fileId={o.source.file_id}>{o.source.file_name} ↗</OpenImageLink>
                        ) : (
                          o.source.file_name
                        )}{" "}
                        <span className="font-mono text-slate-500">{o.source.locator}</span>
                      </td>
                      <td className="max-w-xs truncate py-1 pr-3 font-mono text-slate-600" title={o.source.raw_text}>
                        {o.source.raw_text}
                      </td>
                      <td className="py-1 pr-3 text-slate-500">
                        {o.source.method}
                        {o.source.confidence < 1 && ` · ${Math.round(o.source.confidence * 100)}%`}
                      </td>
                      {review.editable && (
                        <td className="py-1 text-right">
                          {o.source.method !== "manual" && (i > 0 || f.status === "conflict") && (
                            <Button
                              variant="secondary"
                              className="px-2 py-0.5 text-xs"
                              disabled={review.busyKey === f.key}
                              onClick={() => review.decide(f.key, { action: "choose", choice: obsRef(o) }).catch(() => {})}
                            >
                              Use this
                            </Button>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {f.observations
              .filter((o) => o.source.method === "vision")
              .slice(0, 1)
              .map((o, i) => (
                <AiReading key={i} o={o} fieldKey={f.key} images={images} onShowImages={onShowImages} />
              ))}
            <DecisionPanel f={f} review={review} />
          </td>
        </tr>
      )}
    </>
  );
}

function SpecsTab({
  profile,
  review,
  filter,
  setFilter,
  onShowImages,
}: {
  profile: HardwareProfile;
  review: Review;
  filter: "all" | "attention";
  setFilter: (f: "all" | "attention") => void;
  onShowImages: () => void;
}) {
  const [showSettings, setShowSettings] = useState(false);
  const groups = useMemo(() => {
    const g: Record<string, ProfileField[]> = {};
    for (const f of Object.values(profile.fields)) {
      if (f.category === "firmware_config" && !showSettings) continue;
      if (filter === "attention" && !OPEN.includes(f.status)) continue;
      (g[f.category] ??= []).push(f);
    }
    const order = (c: string) => (CATEGORY_ORDER.includes(c) ? CATEGORY_ORDER.indexOf(c) : 99);
    return Object.entries(g).sort(([a], [b]) => order(a) - order(b));
  }, [profile, filter, showSettings]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <div className="inline-flex rounded-md ring-1 ring-slate-300">
          {(["all", "attention"] as const).map((v) => (
            <button
              key={v}
              onClick={() => setFilter(v)}
              className={`px-3 py-1 first:rounded-l-md last:rounded-r-md ${filter === v ? "bg-slate-800 text-white" : "bg-white"}`}
            >
              {v === "all" ? "All fields" : "Needs attention"}
            </button>
          ))}
        </div>
        <label className="inline-flex items-center gap-1.5 text-slate-600">
          <input type="checkbox" checked={showSettings} onChange={(e) => setShowSettings(e.target.checked)} />
          Show raw firmware settings
        </label>
        <span className="text-xs text-slate-500">
          Click a row to see every source reading{review.editable ? " and decide" : ""}.
        </span>
      </div>
      {groups.length === 0 && (
        <p className="text-sm text-slate-500">
          {filter === "attention" ? "No open items: nothing blocks approval." : "Nothing to show."}
        </p>
      )}
      {groups.map(([cat, fields]) => (
        <section key={cat}>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
            {CATEGORY_LABEL[cat] ?? cat}
          </h3>
          <div className="overflow-x-auto rounded-lg bg-white ring-1 ring-slate-200">
            <table className="w-full px-3 text-left text-sm">
              <colgroup>
                <col className="w-[30%]" />
                <col className="w-[25%]" />
                <col className="w-[15%]" />
                <col />
              </colgroup>
              <tbody className="divide-y divide-slate-100 [&_td:first-child]:pl-3">
                {fields.map((f) => (
                  <FieldRow
                    key={f.key}
                    f={f}
                    review={review}
                    images={profile.images ?? []}
                    onShowImages={onShowImages}
                    checks={profile.warnings
                      .filter((w) => w.code === "engineering_check" && w.fields?.includes(f.key))
                      .map((w) => w.message)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </div>
  );
}

function SimpleTable({ head, rows }: { head: string[]; rows: (string | React.ReactNode)[][] }) {
  return (
    <div className="overflow-x-auto rounded-lg bg-white ring-1 ring-slate-200">
      <table className="w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-wide text-slate-500">
          <tr>
            {head.map((h) => (
              <th key={h} className="px-3 py-2 font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j} className="px-3 py-1.5 align-top">
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Cross-file problems a hardware reviewer would catch: each value is sourced, but
 *  together they cannot all be true (or the BOM does not support them). */
const CHECK = "check:";

function CheckCard({
  w,
  n,
  profile,
  review,
}: {
  w: ExtractionWarning;
  n: number;
  profile: HardwareProfile;
  review: Review;
}) {
  const key = CHECK + (w.id ?? "");
  const busy = review.busyKey === key;
  const [error, setError] = useState<unknown>(null);
  const run = (p: Promise<unknown>) => {
    setError(null);
    p.catch(setError);
  };
  const fields = (w.fields ?? []).map((k) => profile.fields[k]).filter(Boolean);
  // Offer "leave it out" only for an optional claim (isolation, ESD...): a core spec such as
  // the input voltage is fixed with Edit value, not dropped from the documents.
  const only = fields.length === 1 && !fields[0].required ? fields[0] : null;
  const canAnswer = review.editable && !!w.id;

  if (w.resolution) {
    return (
      <li className="flex flex-wrap items-baseline gap-2 text-sm text-slate-600">
        <span className={w.resolution === "ok" ? "text-emerald-700" : "text-sky-800"}>
          {w.resolution === "ok" ? "✓ Correct" : "? Sent to hardware team"}
        </span>
        <span className="min-w-0 flex-1 truncate" title={w.message}>
          {w.message}
        </span>
        {w.resolved_by && <span className="text-xs text-slate-400">by {w.resolved_by}</span>}
        {canAnswer && (
          <button className="text-xs text-slate-500 underline hover:text-slate-800" onClick={() => run(review.undo(key))}>
            Change answer
          </button>
        )}
        <ErrorText error={error} />
      </li>
    );
  }
  return (
    <li className="rounded-md bg-white p-3 ring-1 ring-amber-200">
      <p className="text-sm text-slate-900">
        <span className="mr-1 font-semibold text-amber-800">{n}.</span>
        {w.message}
        {w.code === "image_check" && <span className="ml-1 text-xs text-slate-500">(board photo)</span>}
      </p>
      {fields.length > 0 && (
        <p className="mt-1 text-xs text-slate-500">
          Values involved: {fields.map((f) => `${f.label} = ${f.display ?? "—"}`).join(" · ")}
        </p>
      )}
      {canAnswer && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button className="text-xs" disabled={busy} onClick={() => run(review.decide(key, { action: "ok" }))}>
            ✓ It's correct
          </Button>
          {only && only.value != null && (
            <Button
              variant="danger"
              className="text-xs"
              disabled={busy}
              title="This value is wrong or not confirmed: no document will mention it"
              onClick={() => run(review.decide(only.key, { action: "remove" }))}
            >
              ✗ Wrong: leave “{only.label}” out of all documents
            </Button>
          )}
          <Button
            variant="secondary"
            className="text-xs"
            disabled={busy}
            title="Adds it to the question sheet; the values involved stay out of documents until answered"
            onClick={() => run(review.decide(key, { action: "ask" }))}
          >
            ? Ask hardware team
          </Button>
          {fields.length > 1 && (
            <span className="text-xs text-slate-500">or fix one of the values in the list below (Edit value)</span>
          )}
          {busy && <Spinner className="h-3.5 w-3.5" />}
        </div>
      )}
      <ErrorText error={error} />
    </li>
  );
}

const READ_PROBLEMS = new Set(["file_not_read", "nothing_found", "unreadable_file", "extractor_error", "unrecognized_table", "no_text_layer", "pictures_not_read"]);

/** Files or tables whose values did not reach the facts: shown on top, never only in a tab. */
function ReadProblems({ profile }: { profile: HardwareProfile }) {
  const items = profile.warnings.filter((w) => READ_PROBLEMS.has(w.code));
  if (items.length === 0) return null;
  return (
    <div className="rounded-lg bg-red-50 px-4 py-3 ring-1 ring-red-200">
      <p className="text-sm font-semibold text-red-900">
        ⚠ {items.length} file{items.length === 1 ? "" : "s"} or table{items.length === 1 ? "" : "s"} not fully read:
        values in them may be missing from the facts below
      </p>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-red-900">
        {items.map((w, i) => (
          <li key={i}>
            {w.file_name && !w.message.includes(w.file_name) && <b>{w.file_name}: </b>}
            {w.message}
          </li>
        ))}
      </ul>
    </div>
  );
}

function EngineeringChecks({
  profile,
  review,
  projectId,
}: {
  profile: HardwareProfile;
  review: Review;
  projectId: string;
}) {
  const checks = profile.warnings.filter((w) => w.code === "engineering_check" || w.code === "image_check");
  const open = checks.filter((w) => !w.resolution);
  const done = checks.filter((w) => w.resolution);
  // One question per asked check, plus values sent on their own (not held by an asked check).
  const askedChecks = done.filter((w) => w.resolution === "ask");
  const covered = new Set(askedChecks.flatMap((w) => w.fields ?? []));
  const asked =
    askedChecks.length +
    Object.values(profile.fields).filter((f) => f.display === "Waiting for the hardware team" && !covered.has(f.key))
      .length;
  const leftOut = Object.values(profile.fields).filter((f) => f.display === "Left out of documents");
  if (checks.length === 0 && leftOut.length === 0) {
    return (
      <p className="rounded-lg bg-emerald-50 px-4 py-2 text-sm text-emerald-900 ring-1 ring-emerald-200">
        ✓ Engineering checks found no contradictions in these values.
        {!profile.images?.length && " No board photo has been compared."}
      </p>
    );
  }
  return (
    <div className={`rounded-lg px-4 py-3 ring-1 ${open.length ? "bg-amber-50 ring-amber-200" : "bg-emerald-50 ring-emerald-200"}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className={`text-sm font-semibold ${open.length ? "text-amber-900" : "text-emerald-900"}`}>
          {open.length
            ? review.editable
              ? `⚠ ${open.length} engineering question${open.length === 1 ? "" : "s"}: answer each one once`
              : `⚠ ${open.length} engineering finding${open.length === 1 ? "" : "s"} not answered in this version`
            : "✓ All engineering checks answered"}
        </p>
        {asked > 0 && (
          <Link className="text-sm font-medium text-sky-800 hover:underline" to={`/projects/${projectId}/questions`}>
            Question sheet for the hardware team ({asked}) →
          </Link>
        )}
      </div>
      {open.length > 0 && !review.editable && (
        <p className="mb-2 text-xs text-amber-800">
          This version is approved and frozen. To answer them, click “Read files again” on the project page: the new
          draft keeps your earlier answers.
        </p>
      )}
      {open.length > 0 && review.editable && (
        <p className="mb-2 text-xs text-amber-800">
          The files don't agree with each other here. Your answer applies to every document, so you never fix the
          same thing twice. Not sure? Ask the hardware team: the values stay out of the documents until they reply.
        </p>
      )}
      <ol className="space-y-2">
        {open.map((w, i) => (
          <CheckCard key={w.id ?? i} w={w} n={i + 1} profile={profile} review={review} />
        ))}
      </ol>
      {(done.length > 0 || leftOut.length > 0) && (
        <ul className="mt-2 space-y-1 border-t border-slate-200 pt-2">
          {done.map((w, i) => (
            <CheckCard key={w.id ?? i} w={w} n={0} profile={profile} review={review} />
          ))}
          {leftOut.map((f) => (
            <li key={f.key} className="flex flex-wrap items-baseline gap-2 text-sm text-slate-600">
              <span className="text-red-700">✗ Left out of documents</span>
              <span className="flex-1">{f.label}</span>
              {review.editable && review.decisions[f.key] && (
                <button
                  className="text-xs text-slate-500 underline hover:text-slate-800"
                  onClick={() => review.undo(f.key).catch(() => {})}
                >
                  Change answer
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Gate1Banner({
  v,
  projectId,
  onShowOpen,
  onShowImages,
}: {
  v: ProfileVersion;
  projectId: string;
  onShowOpen: () => void;
  onShowImages: () => void;
}) {
  const imageChecks = v.profile.stats.image_mismatches ?? 0;
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const approve = useMutation({
    mutationFn: () => api.approve(projectId, v.version, note.trim()),
    onSuccess: (data) => {
      queryClient.setQueryData(["profile-version", projectId, v.version], data);
      queryClient.invalidateQueries({ queryKey: ["profile-versions", projectId] });
      queryClient.invalidateQueries({ queryKey: ["changelog", projectId] });
    },
  });
  const links = (
    <span className="flex gap-3 text-sm">
      {v.version > 1 && (
        <Link className="text-teal-800 hover:underline" to={`/projects/${projectId}/compare?from=${v.version - 1}&to=${v.version}`}>
          Compare with v{v.version - 1}
        </Link>
      )}
      <Link className="text-teal-800 hover:underline" to={`/projects/${projectId}/changelog`}>
        Change Log
      </Link>
    </span>
  );

  if (v.status !== "draft") {
    return (
      <div
        className={`flex flex-wrap items-center justify-between gap-3 rounded-lg px-4 py-3 ring-1 ${v.status === "approved" ? "bg-teal-50 ring-teal-200" : "bg-slate-100 ring-slate-200"}`}
      >
        <div className="text-sm">
          <span className="font-semibold">{v.status === "approved" ? "Approved" : "Superseded"}</span>
          {v.approved_by && (
            <span className="text-slate-600">
              {" "}
              · approved by {v.approved_by}
              {v.approved_at && ` ${timeAgo(v.approved_at)}`}
            </span>
          )}
          {v.status === "superseded" && <span className="text-slate-600"> · a newer version is the approved one</span>}
          {v.approval_note && <p className="mt-0.5 text-slate-600 italic">“{v.approval_note}”</p>}
          <p className="text-xs text-slate-500">Frozen. To change anything, click “Read files again” on the project page: that starts a new draft and keeps your earlier answers.</p>
        </div>
        {links}
      </div>
    );
  }

  const n = v.open_items.length;
  return (
    <div className={`space-y-2 rounded-lg px-4 py-3 ring-1 ${n ? "bg-amber-50 ring-amber-200" : "bg-emerald-50 ring-emerald-200"}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-sm">
          <span className="font-semibold">Gate 1 review</span>
          <span className="text-slate-700">
            {" "}
            ·{" "}
            {n
              ? `${n} item${n === 1 ? "" : "s"} need${n === 1 ? "s" : ""} a decision (conflicts, missing required fields, AI suggestions)`
              : "nothing blocking: check the values, then approve"}
          </span>
          {n > 0 && (
            <button className="ml-2 text-sm font-medium text-teal-800 hover:underline" onClick={onShowOpen}>
              Show them
            </button>
          )}
        </div>
        {links}
      </div>
      {imageChecks > 0 && (
        <p className="text-sm text-slate-700">
          {imageChecks} image check{imageChecks === 1 ? "" : "s"} disagree with the files (not blocking).{" "}
          <button className="font-medium text-teal-800 hover:underline" onClick={onShowImages}>
            Look at the images
          </button>
        </p>
      )}
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          approve.mutate();
        }}
      >
        <input
          className="min-w-64 flex-1 rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm"
          placeholder="Approval note, e.g. “Rev B release” (optional)"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <Button type="submit" disabled={!v.can_approve || approve.isPending} title={v.approve_blocker ?? undefined}>
          Approve v{v.version}
        </Button>
      </form>
      {!v.can_approve && v.approve_blocker && <p className="text-xs text-slate-600">{v.approve_blocker}.</p>}
      <ErrorText error={approve.error} />
    </div>
  );
}

export default function ProfilePage() {
  const { projectId = "" } = useParams();
  const queryClient = useQueryClient();
  const [search, setSearch] = useSearchParams();
  const [tab, setTab] = useState<Tab>("specs");
  const [filter, setFilter] = useState<"all" | "attention">("all");
  const project = useQuery({ queryKey: ["project", projectId], queryFn: () => api.getProject(projectId) });
  const versions = useQuery({ queryKey: ["profile-versions", projectId], queryFn: () => api.profileVersions(projectId) });
  const selected = Number(search.get("v")) || versions.data?.[0]?.version;
  const version = useQuery({
    queryKey: ["profile-version", projectId, selected],
    queryFn: () => api.profileVersion(projectId, selected!),
    enabled: selected != null,
  });
  const [dlError, setDlError] = useState<unknown>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const saved = (data: ProfileVersion) => {
    queryClient.setQueryData(["profile-version", projectId, data.version], data);
    queryClient.invalidateQueries({ queryKey: ["profile-versions", projectId] });
  };
  const withBusy = async (key: string, p: () => Promise<ProfileVersion>) => {
    setBusyKey(key);
    try {
      saved(await p());
    } finally {
      setBusyKey(null);
    }
  };
  const v = version.data;
  const review: Review = useMemo(
    () => ({
      editable: v?.status === "draft",
      decisions: Object.fromEntries((v?.decisions ?? []).map((d) => [d.field_key, d])),
      decide: (key, body) => withBusy(key, () => api.decide(projectId, v!.version, key, body)),
      undo: (key) => withBusy(key, () => api.undoDecision(projectId, v!.version, key)),
      busyKey,
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [v, busyKey, projectId],
  );

  if (versions.isPending) return <Spinner />;
  if (versions.data?.length === 0)
    return (
      <div className="space-y-2">
        <Link to={`/projects/${projectId}`} className="text-xs text-slate-500 hover:text-slate-800">
          ← {project.data?.name ?? "Project"}
        </Link>
        <p className="text-sm text-slate-600">No facts yet. Go back to the project page and click “Read files”.</p>
      </div>
    );

  const p = v?.profile;
  const s = p?.stats;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link to={`/projects/${projectId}`} className="text-xs text-slate-500 hover:text-slate-800">
            ← {project.data?.name ?? "Project"}
          </Link>
          <h1 className="text-xl font-semibold">Hardware profile</h1>
          {v && (
            <p className="text-sm text-slate-500">
              Version {v.version} · {v.status} · extracted {timeAgo(v.created_at)}
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="Profile version"
            className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm"
            value={selected ?? ""}
            onChange={(e) => setSearch({ v: e.target.value })}
          >
            {versions.data?.map((x) => (
              <option key={x.version} value={x.version}>
                v{x.version} ({x.status})
              </option>
            ))}
          </select>
          <Link
            to={`/projects/${projectId}/precedence`}
            className="rounded-md px-3 py-1.5 text-sm font-medium text-slate-600 hover:bg-slate-100"
          >
            Source precedence
          </Link>
          <Button
            variant="secondary"
            disabled={!selected}
            title="The reviewed profile (decisions applied)"
            onClick={() => selected && downloadProfile(projectId, selected).catch(setDlError)}
          >
            Download JSON
          </Button>
        </div>
      </div>
      <ErrorText error={version.error ?? dlError} />
      {version.isPending && <Spinner />}

      {v && p && s && (
        <>
          <Gate1Banner
            v={v}
            projectId={projectId}
            onShowOpen={() => {
              setTab("specs");
              setFilter("attention");
            }}
            onShowImages={() => setTab("images")}
          />
          <ReadProblems profile={p} />
          <EngineeringChecks profile={p} review={review} projectId={projectId} />
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
            <Stat label="Fields" value={s.fields_total} />
            <Stat label="Open items" value={s.open_items} tone={s.open_items ? "text-red-700" : ""} />
            <Stat label="Approved / edited" value={s.fields_approved + s.fields_edited} tone="text-teal-800" />
            <Stat label="Pins" value={s.pins} />
            <Stat label="BOM parts" value={s.bom_parts} />
            <Stat label="Interfaces" value={s.interfaces} />
            <Stat
              label={s.files_pending_ai ? "Files not read yet" : "Image checks"}
              value={s.files_pending_ai || (s.image_mismatches ?? 0)}
              tone={s.files_pending_ai || s.image_mismatches ? "text-amber-700" : ""}
            />
            <Stat label="Warnings" value={s.warnings} tone={s.warnings ? "text-amber-700" : ""} />
          </div>
          <nav className="flex gap-1 border-b border-slate-200 text-sm">
            {(
              [
                ["specs", "Specifications"],
                ["pins", `Pins (${p.pins.length})`],
                ["bom", `BOM (${p.bom.length})`],
                ["interfaces", `Interfaces (${p.interfaces.length})`],
                ["images", `Images (${p.images?.length ?? 0})`],
                ["sources", `Sources & warnings (${p.warnings.length})`],
              ] as [Tab, string][]
            ).map(([t, label]) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`-mb-px border-b-2 px-3 py-2 ${tab === t ? "border-teal-700 font-medium text-teal-800" : "border-transparent text-slate-600 hover:text-slate-900"}`}
              >
                {label}
              </button>
            ))}
          </nav>

          {tab === "specs" && (
            <SpecsTab profile={p} review={review} filter={filter} setFilter={setFilter} onShowImages={() => setTab("images")} />
          )}
          {tab === "pins" && (
            <SimpleTable
              head={["Connector", "Pin", "Signal", "Direction", "Voltage", "Function / notes", "Source"]}
              rows={p.pins.map((x) => [
                <span className="font-mono">{x.connector}</span>,
                <span className="font-mono">{x.pin}</span>,
                <span className="font-mono font-medium">{x.signal}</span>,
                x.direction,
                x.voltage ? formatMeasure(x.voltage) : "",
                [x.function, x.notes].filter(Boolean).join(" · "),
                <SourceRef src={x.source} />,
              ])}
            />
          )}
          {tab === "pins" &&
            p.tables?.map((t, i) => (
              <div key={i} className="space-y-1">
                <p className="text-sm font-medium text-slate-700">
                  {t.kind === "wiring" ? "Wiring list" : "Requirements"}: {t.title} <SourceRef src={t.source} />
                </p>
                <SimpleTable head={t.columns} rows={t.rows} />
              </div>
            ))}
          {tab === "bom" && (
            <SimpleTable
              head={["Refs", "Qty", "Value", "MPN", "Manufacturer", "Footprint", ""]}
              rows={p.bom.map((b) => [
                <span className="font-mono text-xs">{b.refs.join(", ")}</span>,
                b.quantity,
                b.value ?? "",
                <span className="font-mono text-xs">{b.mpn ?? ""}</span>,
                b.manufacturer ?? "",
                b.footprint ?? "",
                b.dnp ? <span className="rounded bg-slate-200 px-1.5 text-xs">DNP</span> : "",
              ])}
            />
          )}
          {tab === "interfaces" && (
            <SimpleTable
              head={["Type", "Connector", "Signals", "Source"]}
              rows={p.interfaces.map((i) => [
                <span className="font-medium">{i.type}</span>,
                i.connector ?? "—",
                <span className="font-mono text-xs">{i.signals.join(", ")}</span>,
                <SourceRef src={i.source} />,
              ])}
            />
          )}
          {tab === "images" &&
            (p.images?.length ? (
              <div className="space-y-4">
                {p.images.map((img) => (
                  <ImageFindingsCard key={img.file_id} img={img} />
                ))}
              </div>
            ) : (
              <p className="text-sm text-slate-600">
                {s.files_pending_ai
                  ? `${s.files_pending_ai} file${s.files_pending_ai === 1 ? " is" : "s are"} waiting for the vision model. Use Analyze images on the project page; a new extraction follows automatically.`
                  : "No images in this project."}
              </p>
            ))}
          {tab === "sources" && (
            <div className="space-y-4">
              <SimpleTable
                head={["File", "Kind", "Status", "Role", "Note"]}
                rows={p.files.map((f) => [f.name, f.kind, f.status, f.role ?? "", f.message ?? ""])}
              />
              {p.warnings.length === 0 ? (
                <p className="text-sm text-slate-500">No warnings.</p>
              ) : (
                <SimpleTable
                  head={["Code", "Message", "Where"]}
                  rows={p.warnings.map((w) => [
                    <span className="font-mono text-xs">{w.code}</span>,
                    w.message,
                    <Fragment>
                      {w.file_name} <span className="font-mono text-xs text-slate-500">{w.locator}</span>
                    </Fragment>,
                  ])}
                />
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
