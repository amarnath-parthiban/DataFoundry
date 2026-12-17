// DataFoundry's first page over the HTTP API (ticket 019): sources, runs, a run's claims, and
// Verdicts on them. Names come from untrusted sources; React inserts them as text, never HTML.
import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";

type Row = Record<string, string | number | boolean>;
type Decision = "accept" | "reject";
type Claim = {
  id: string;
  kind: "key" | "relationship" | "finding" | "role";
  confidence: number;
  asset?: string;
  columns?: string[];
  dependent_asset?: string;
  dependent_columns?: string[];
  referenced_asset?: string;
  referenced_columns?: string[];
  role?: string;
  message?: string;
};
type Report = {
  source_name: string;
  claims: Claim[];
  verdicts: Record<string, { decision: Decision; decided_by: string }>;
};

// `datafoundry serve` writes its per-process CSRF token into the page it serves (issue #213).
// The Vite dev server's page has none: it can browse, not post a Verdict.
const csrfToken = document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content;

async function get<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`GET ${path} failed: ${response.status}`);
  return (await response.json()) as T;
}

function describe(claim: Claim): string {
  switch (claim.kind) {
    case "key":
      return `${claim.asset} (${claim.columns?.join(", ")})`;
    case "relationship":
      return (
        `${claim.dependent_asset} (${claim.dependent_columns?.join(", ")}) -> ` +
        `${claim.referenced_asset} (${claim.referenced_columns?.join(", ")})`
      );
    case "role":
      return `${claim.asset}: ${claim.role}`;
    default:
      return claim.message ?? claim.kind;
  }
}

function Rows({ rows, open }: { rows: Row[]; open?: (row: Row) => void }) {
  if (rows.length === 0) return <p>None yet.</p>;
  const columns = Object.keys(rows[0]);
  return (
    <table>
      <thead>
        <tr>
          {columns.map((c) => (
            <th key={c} scope="col">
              {c}
            </th>
          ))}
          {open && <th scope="col">report</th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, i) => (
          <tr key={i}>
            {columns.map((c) => (
              <td key={c}>{String(row[c])}</td>
            ))}
            {open && (
              <td>
                <button onClick={() => open(row)}>Open run</button>
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function App() {
  const [sources, setSources] = useState<Row[]>([]);
  const [runs, setRuns] = useState<Row[]>([]);
  const [runId, setRunId] = useState<string>();
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState<string>();
  const fail = (e: unknown) => setError(e instanceof Error ? e.message : String(e));

  useEffect(() => {
    Promise.all([get<Row[]>("/api/sources"), get<Row[]>("/api/runs")])
      .then(([s, r]) => {
        setSources(s);
        setRuns(r);
      })
      .catch(fail);
  }, []);

  useEffect(() => {
    if (runId) get<Report>(`/api/runs/${runId}`).then(setReport).catch(fail);
  }, [runId]);

  async function decide(claim: Claim, decision: Decision) {
    try {
      if (!csrfToken) throw new Error("Open the page from datafoundry serve to post a Verdict.");
      const response = await fetch("/api/verdicts", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({ claim_id: claim.id, decision }),
      });
      // The token changes whenever the server restarts; reloading the page fetches the new one.
      if (response.status === 403) throw new Error("Refused: reload the page and try again.");
      if (!response.ok) throw new Error(`The Verdict was not recorded: ${response.status}`);
      setReport(await get<Report>(`/api/runs/${runId}`));
      setError(undefined);
    } catch (e) {
      fail(e);
    }
  }

  return (
    <main>
      <h1>DataFoundry</h1>
      {error && <p role="alert">{error}</p>}
      <h2>Sources</h2>
      <Rows rows={sources} />
      <h2>Runs</h2>
      <Rows rows={runs} open={(row) => setRunId(String(row.id))} />
      {report && (
        <section aria-live="polite">
          <h2>
            Run {runId} of {report.source_name}
          </h2>
          <p>
            Verdicts are recorded for later runs to show. A rejected claim is not selected again
            in later runs of this source.
          </p>
          <table>
            <thead>
              <tr>
                <th scope="col">kind</th>
                <th scope="col">claim</th>
                <th scope="col">confidence</th>
                <th scope="col">verdict</th>
                <th scope="col">record</th>
              </tr>
            </thead>
            <tbody>
              {report.claims.map((claim) => {
                const verdict = report.verdicts[claim.id];
                const text = describe(claim);
                return (
                  <tr key={claim.id}>
                    <td>{claim.kind}</td>
                    <td>{text}</td>
                    <td>{claim.confidence.toFixed(2)}</td>
                    <td>{verdict ? `${verdict.decision} by ${verdict.decided_by}` : "none"}</td>
                    <td>
                      <button aria-label={`Accept ${text}`} onClick={() => decide(claim, "accept")}>
                        Accept
                      </button>{" "}
                      <button aria-label={`Reject ${text}`} onClick={() => decide(claim, "reject")}>
                        Reject
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}
    </main>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
