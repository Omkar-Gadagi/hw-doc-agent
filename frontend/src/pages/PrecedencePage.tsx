import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router";
import { Button, ErrorText, Spinner } from "../components/ui";
import { api } from "../lib/api";
import type { CategoryOrder } from "../lib/types";

function move<T>(list: T[], i: number, by: number): T[] {
  const out = [...list];
  const j = i + by;
  if (j < 0 || j >= out.length) return out;
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

export default function PrecedencePage() {
  const { projectId = "" } = useParams();
  const queryClient = useQueryClient();
  const prec = useQuery({ queryKey: ["precedence", projectId], queryFn: () => api.precedence(projectId) });
  const save = useMutation({
    mutationFn: (o: Record<string, string[] | null>) => api.setPrecedence(projectId, o),
    onSuccess: (data) => queryClient.setQueryData(["precedence", projectId], data),
  });
  const label = (k: string) => prec.data?.kinds.find((x) => x.kind === k)?.label ?? k;

  const Category = ({ c }: { c: CategoryOrder }) => (
    <section className="rounded-lg bg-white p-3 ring-1 ring-slate-200">
      <header className="mb-2 flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">
          {c.label}
          {c.customized && <span className="ml-2 rounded bg-teal-50 px-1.5 text-xs font-medium text-teal-800">custom</span>}
        </h2>
        {c.customized && (
          <Button variant="ghost" className="text-xs" disabled={save.isPending} onClick={() => save.mutate({ [c.category]: null })}>
            Reset
          </Button>
        )}
      </header>
      <ol className="space-y-1 text-sm">
        {c.order.map((k, i) => (
          <li key={k} className="flex items-center gap-2 rounded px-2 py-1 hover:bg-slate-50">
            <span className="w-5 text-right text-xs tabular-nums text-slate-400">{i + 1}</span>
            <span className="flex-1">{label(k)}</span>
            <button
              aria-label={`Move ${label(k)} up in ${c.label}`}
              className="rounded px-1.5 text-slate-500 hover:bg-slate-200 disabled:opacity-30"
              disabled={i === 0 || save.isPending}
              onClick={() => save.mutate({ [c.category]: move(c.order, i, -1) })}
            >
              ↑
            </button>
            <button
              aria-label={`Move ${label(k)} down in ${c.label}`}
              className="rounded px-1.5 text-slate-500 hover:bg-slate-200 disabled:opacity-30"
              disabled={i === c.order.length - 1 || save.isPending}
              onClick={() => save.mutate({ [c.category]: move(c.order, i, 1) })}
            >
              ↓
            </button>
          </li>
        ))}
      </ol>
    </section>
  );

  return (
    <div className="space-y-5">
      <div>
        <Link to={`/projects/${projectId}/profile`} className="text-xs text-slate-500 hover:text-slate-800">
          ← Hardware profile
        </Link>
        <h1 className="text-xl font-semibold">Source precedence</h1>
        <p className="max-w-3xl text-sm text-slate-500">
          When files disagree, the higher source supplies the value and the field is still flagged as a conflict for
          Gate 1. A Gate 1 edit always wins. Changes apply from the next extraction.
        </p>
      </div>
      <ErrorText error={prec.error ?? save.error} />
      {prec.isPending && <Spinner />}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {prec.data?.categories.map((c) => <Category key={c.category} c={c} />)}
      </div>
    </div>
  );
}
