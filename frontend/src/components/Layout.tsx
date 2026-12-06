import { useQuery } from "@tanstack/react-query";
import { Link, Outlet } from "react-router";
import { useAuth } from "../auth";
import { api } from "../lib/api";
import type { LlmBackendStatus } from "../lib/types";
import { Button } from "./ui";

function BackendPill({ label, status }: { label: string; status?: LlmBackendStatus }) {
  const state = !status ? "loading" : !status.configured ? "off" : status.available ? "up" : "down";
  const styles = {
    loading: "bg-slate-100 text-slate-500",
    off: "bg-slate-100 text-slate-500",
    up: "bg-emerald-50 text-emerald-800 ring-emerald-200",
    down: "bg-amber-50 text-amber-800 ring-amber-200",
  }[state];
  const dot = { loading: "bg-slate-300", off: "bg-slate-300", up: "bg-emerald-500", down: "bg-amber-500" }[state];
  const text = { loading: "…", off: "not set", up: "online", down: "offline" }[state];
  const title =
    state === "down"
      ? "Configured but unreachable. Start the Kaggle session and update the tunnel URL in .env."
      : status?.model;
  return (
    <span title={title} className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs ring-1 ring-transparent ${styles}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
      {label}: {text}
    </span>
  );
}

export default function Layout() {
  const { logout } = useAuth();
  const llm = useQuery({ queryKey: ["llm-status"], queryFn: api.llmStatus, refetchInterval: 30_000 });

  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <Link to="/" className="flex items-center gap-2 font-semibold text-slate-900">
            <span className="grid h-7 w-7 place-items-center rounded bg-teal-700 font-mono text-xs text-white">hw</span>
            hw-doc-agent
          </Link>
          <div className="flex items-center gap-2">
            <BackendPill label="LLM" status={llm.data?.text} />
            <BackendPill label="Vision" status={llm.data?.vision} />
            <Button variant="ghost" onClick={logout}>
              Sign out
            </Button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">
        <Outlet />
      </main>
    </div>
  );
}
