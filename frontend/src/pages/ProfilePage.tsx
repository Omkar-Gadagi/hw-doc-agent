import { useQuery } from "@tanstack/react-query";
import { Fragment, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { Button, ErrorText, Spinner } from "../components/ui";
import { api, downloadProfile } from "../lib/api";
import { formatMeasure, timeAgo } from "../lib/format";
import type { FieldStatus, HardwareProfile, ProfileField, Provenance } from "../lib/types";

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
  other: "Other parameters",
  component: "Components (from component datasheets)",
  firmware_config: "Firmware settings",
};
const CATEGORY_ORDER = Object.keys(CATEGORY_LABEL);

type Tab = "specs" | "pins" | "bom" | "interfaces" | "sources";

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

function FieldRow({ f }: { f: ProfileField }) {
  const [open, setOpen] = useState(false);
  const src = f.observations[0]?.source;
  return (
    <>
      <tr
        className={`cursor-pointer align-top hover:bg-slate-50 ${f.status === "conflict" ? "bg-red-50/40" : ""}`}
        onClick={() => setOpen((o) => !o)}
      >
        <td className="py-2 pr-3">
          <div className="font-medium text-slate-800">{f.label}</div>
          <div className="font-mono text-[11px] text-slate-400">{f.key}</div>
        </td>
        <td className="py-2 pr-3">{f.display ?? <span className="text-slate-400">—</span>}</td>
        <td className="py-2 pr-3">
          <Badge status={f.status} />
          {f.observations.length > 1 && (
            <span className="ml-1 text-xs text-slate-500">{f.observations.length} sources</span>
          )}
        </td>
        <td className="py-2">{src ? <SourceRef src={src} /> : <span className="text-xs text-slate-500">{f.note}</span>}</td>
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
                  </tr>
                </thead>
                <tbody>
                  {f.observations.map((o, i) => (
                    <tr key={i} className={i === 0 ? "font-medium" : ""}>
                      <td className="py-1 pr-3">
                        {o.display} {i === 0 && <span className="text-teal-700">(used)</span>}
                      </td>
                      <td className="py-1 pr-3">
                        {o.source.file_name} <span className="font-mono text-slate-500">{o.source.locator}</span>
                      </td>
                      <td className="max-w-xs truncate py-1 pr-3 font-mono text-slate-600" title={o.source.raw_text}>
                        {o.source.raw_text}
                      </td>
                      <td className="py-1 text-slate-500">
                        {o.source.method}
                        {o.source.confidence < 1 && ` · ${Math.round(o.source.confidence * 100)}%`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </td>
        </tr>
      )}
    </>
  );
}

function SpecsTab({ profile }: { profile: HardwareProfile }) {
  const [filter, setFilter] = useState<"all" | "attention">("all");
  const [showSettings, setShowSettings] = useState(false);
  const groups = useMemo(() => {
    const g: Record<string, ProfileField[]> = {};
    for (const f of Object.values(profile.fields)) {
      if (f.category === "firmware_config" && !showSettings) continue;
      if (filter === "attention" && f.status !== "conflict" && f.status !== "missing") continue;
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
        <span className="text-xs text-slate-500">Click a row to see every source reading.</span>
      </div>
      {groups.length === 0 && <p className="text-sm text-slate-500">Nothing to show.</p>}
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
                  <FieldRow key={f.key} f={f} />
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

export default function ProfilePage() {
  const { projectId = "" } = useParams();
  const [search, setSearch] = useSearchParams();
  const [tab, setTab] = useState<Tab>("specs");
  const project = useQuery({ queryKey: ["project", projectId], queryFn: () => api.getProject(projectId) });
  const versions = useQuery({ queryKey: ["profile-versions", projectId], queryFn: () => api.profileVersions(projectId) });
  const selected = Number(search.get("v")) || versions.data?.[0]?.version;
  const version = useQuery({
    queryKey: ["profile-version", projectId, selected],
    queryFn: () => api.profileVersion(projectId, selected!),
    enabled: selected != null,
  });
  const [dlError, setDlError] = useState<unknown>(null);

  if (versions.isPending) return <Spinner />;
  if (versions.data?.length === 0)
    return (
      <div className="space-y-2">
        <Link to={`/projects/${projectId}`} className="text-xs text-slate-500 hover:text-slate-800">
          ← {project.data?.name ?? "Project"}
        </Link>
        <p className="text-sm text-slate-600">No profile yet. Run the extract_profile job from the project page.</p>
      </div>
    );

  const p = version.data?.profile;
  const s = p?.stats;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link to={`/projects/${projectId}`} className="text-xs text-slate-500 hover:text-slate-800">
            ← {project.data?.name ?? "Project"}
          </Link>
          <h1 className="text-xl font-semibold">Hardware profile</h1>
          {version.data && (
            <p className="text-sm text-slate-500">
              Version {version.data.version} · {version.data.status} · extracted {timeAgo(version.data.created_at)}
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
            {versions.data?.map((v) => (
              <option key={v.version} value={v.version}>
                v{v.version} ({v.status})
              </option>
            ))}
          </select>
          <Button
            variant="secondary"
            disabled={!selected}
            onClick={() => selected && downloadProfile(projectId, selected).catch(setDlError)}
          >
            Download JSON
          </Button>
        </div>
      </div>
      <ErrorText error={version.error ?? dlError} />
      {version.isPending && <Spinner />}

      {p && s && (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
            <Stat label="Fields" value={s.fields_total} />
            <Stat label="Conflicts" value={s.fields_conflict} tone={s.fields_conflict ? "text-red-700" : ""} />
            <Stat label="Missing" value={s.fields_missing} tone={s.fields_missing ? "text-amber-700" : ""} />
            <Stat label="Pins" value={s.pins} />
            <Stat label="BOM parts" value={s.bom_parts} />
            <Stat label="Interfaces" value={s.interfaces} />
            <Stat label="Files for AI" value={s.files_pending_ai} />
            <Stat label="Warnings" value={s.warnings} tone={s.warnings ? "text-amber-700" : ""} />
          </div>

          <nav className="flex gap-1 border-b border-slate-200 text-sm">
            {(
              [
                ["specs", "Specifications"],
                ["pins", `Pins (${p.pins.length})`],
                ["bom", `BOM (${p.bom.length})`],
                ["interfaces", `Interfaces (${p.interfaces.length})`],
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

          {tab === "specs" && <SpecsTab profile={p} />}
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
