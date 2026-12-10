import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";
import { Button, ErrorText, Spinner } from "../components/ui";
import { api } from "../lib/api";

/** One printable page for the hardware team: each question with Yes / No / correct value. */
export default function QuestionsPage() {
  const { projectId = "" } = useParams();
  const q = useQuery({ queryKey: ["questions", projectId], queryFn: () => api.questions(projectId) });
  const data = q.data;

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2 print:hidden">
        <Link to={`/projects/${projectId}/profile`} className="text-xs text-slate-500 hover:text-slate-800">
          ← Back to the facts
        </Link>
        <Button onClick={() => window.print()} disabled={!data?.questions.length}>
          Print / save as PDF
        </Button>
      </div>
      <ErrorText error={q.error} />
      {q.isPending && <Spinner />}
      {data && (
        <article className="space-y-4 rounded-lg bg-white p-6 ring-1 ring-slate-200 print:p-0 print:ring-0">
          <header>
            <h1 className="text-xl font-semibold">Questions for the hardware team</h1>
            <p className="text-sm text-slate-600">
              {data.project} · facts version {data.version} · {new Date().toLocaleDateString()}
            </p>
            <p className="mt-2 text-sm text-slate-700">
              The documentation tool found these points where the design files don't agree. Please tick one answer for
              each and give the correct value if needed. Until answered, these values are left out of every document.
            </p>
          </header>
          {data.questions.length === 0 && (
            <p className="text-sm text-slate-600">No open questions. Send one from the facts page with “? Ask hardware team”.</p>
          )}
          <ol className="space-y-4">
            {data.questions.map((x) => (
              <li key={x.number} className="break-inside-avoid rounded-md border border-slate-300 p-4">
                <p className="font-medium text-slate-900">
                  {x.number}. {x.text}
                </p>
                {x.values.length > 0 && (
                  <table className="mt-2 w-full text-sm">
                    <tbody>
                      {x.values.map((v, i) => (
                        <tr key={i} className="border-t border-slate-100">
                          <td className="py-1 pr-3 text-slate-600">{v.label}</td>
                          <td className="py-1 pr-3 font-medium">{v.value ?? "—"}</td>
                          <td className="py-1 text-xs text-slate-500">{v.source}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <div className="mt-3 flex flex-wrap gap-6 text-sm text-slate-700">
                  <span>☐ Correct as written</span>
                  <span>☐ Wrong. Correct value: ____________________</span>
                  <span>☐ Leave it out</span>
                </div>
                <p className="mt-2 text-sm text-slate-500">Answered by: ______________ Date: __________</p>
              </li>
            ))}
          </ol>
        </article>
      )}
    </div>
  );
}
