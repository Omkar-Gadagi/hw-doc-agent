import type { ChangeKind, ProfileDiff } from "../lib/types";

const KIND_STYLE: Record<ChangeKind, string> = {
  added: "bg-emerald-50 text-emerald-800",
  removed: "bg-red-50 text-red-800",
  changed: "bg-sky-50 text-sky-800",
};

interface Row {
  kind: ChangeKind;
  name: React.ReactNode;
  before: string | null;
  after: string | null;
}

function Section({ title, rows }: { title: string; rows: Row[] }) {
  if (rows.length === 0) return null;
  return (
    <section>
      <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
        {title} ({rows.length})
      </h3>
      <div className="overflow-x-auto rounded-lg bg-white ring-1 ring-slate-200">
        <table className="w-full text-left text-sm">
          <colgroup>
            <col className="w-24" />
            <col className="w-[28%]" />
            <col />
            <col />
          </colgroup>
          <thead className="text-xs text-slate-500">
            <tr>
              <th className="px-3 py-1.5 font-medium" />
              <th className="px-3 py-1.5 font-medium">Item</th>
              <th className="px-3 py-1.5 font-medium">Before</th>
              <th className="px-3 py-1.5 font-medium">After</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((r, i) => (
              <tr key={i} className="align-top">
                <td className="px-3 py-1.5">
                  <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${KIND_STYLE[r.kind]}`}>{r.kind}</span>
                </td>
                <td className="px-3 py-1.5 font-medium">{r.name}</td>
                <td className="px-3 py-1.5 text-slate-500">{r.before ?? ""}</td>
                <td className="px-3 py-1.5">{r.after ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default function DiffView({ diff }: { diff: ProfileDiff }) {
  const specs = diff.fields.filter((c) => c.category !== "firmware_config");
  const settings = diff.fields.filter((c) => c.category === "firmware_config");
  const total = diff.fields.length + diff.pins.length + diff.bom.length + diff.interfaces.length;
  if (total === 0) return <p className="text-sm text-slate-500">No differences.</p>;
  return (
    <div className="space-y-4">
      <Section
        title="Specifications"
        rows={specs.map((c) => ({
          ...c,
          name: (
            <>
              {c.label}
              <div className="font-mono text-[11px] font-normal text-slate-400">{c.key}</div>
            </>
          ),
        }))}
      />
      <Section
        title="Firmware settings"
        rows={settings.map((c) => ({ ...c, name: <span className="font-mono text-xs">{c.key.replace("firmware.config.", "")}</span> }))}
      />
      <Section
        title="Pins"
        rows={diff.pins.map((c) => ({ ...c, name: <span className="font-mono">{`${c.connector} pin ${c.pin}`}</span> }))}
      />
      <Section
        title="Bill of materials"
        rows={diff.bom.map((c) => ({ ...c, name: <span className="font-mono text-xs">{c.refs.join(", ")}</span> }))}
      />
      <Section
        title="Interfaces"
        rows={diff.interfaces.map((c) => ({ ...c, name: c.type + (c.connector ? ` on ${c.connector}` : "") }))}
      />
    </div>
  );
}
