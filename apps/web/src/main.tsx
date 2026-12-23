// DataFoundry's page over the local HTTP API (ticket 019): a review desk for a run's claims and
// their Verdicts, and the stored records by kind. Names come from untrusted sources; React
// inserts them as text, never HTML. The CSP allows no inline style, so nothing sets `style`.
import "../../../packages/report_kit/src/report_kit/templates/kit.css";
import "./app.css";
import { type ReactNode, StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";

type Value = string | number | boolean | null;
type Row = Record<string, Value>;
type Decision = "accept" | "reject";
type Kind = "key" | "relationship" | "finding" | "role";
type Claim = {
  id: string;
  kind: Kind;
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
type Verdict = { decision: Decision; decided_by: string };
type Report = { source_name: string; claims: Claim[]; verdicts: Record<string, Verdict> };
type Violation = {
  id: string;
  check: string;
  method: string;
  path: string;
  status_code: number;
  reproduced: string | null;
  replay: string | null;
  verdict: Decision | null;
  decided_by: string | null;
};
type ContractRun = {
  target: string;
  spec: string;
  started: string;
  engine_version: string;
  requests: number;
  cut_short: boolean;
  code_commit: string;
  violations: Violation[];
};
type Loaded<T> = { data?: T; error?: string };

// `datafoundry serve` writes its per-process CSRF token into the page it serves (issue #213).
// The Vite dev server's page has none: it can browse, not post a Verdict.
const csrfToken = document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content;

const TABS = [
  { id: "review", label: "Review" },
  { id: "sources", label: "Sources" },
  { id: "runs", label: "Runs" },
  { id: "datasets", label: "Datasets" },
  { id: "investigations", label: "Investigations" },
  { id: "contracts", label: "Contracts" },
  { id: "plans", label: "Plans" },
] as const;
type Tab = (typeof TABS)[number]["id"];

const FILTERS = [
  { id: "open", label: "No Verdict yet" },
  { id: "all", label: "All" },
  { id: "key", label: "Keys" },
  { id: "relationship", label: "Relationships" },
  { id: "finding", label: "Findings" },
  { id: "role", label: "Roles" },
] as const;
type Filter = (typeof FILTERS)[number]["id"];

async function get<T>(path: string): Promise<T> {
  const response = await fetch(path).catch(() => {
    throw new Error("Could not reach datafoundry serve. Check that it is running, then try again.");
  });
  if (!response.ok)
    throw new Error(
      `Could not load ${path}: the server answered ${response.status}. Check that datafoundry serve is running, then try again.`,
    );
  return (await response.json()) as T;
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

function useLoad<T>(path: string | undefined): [Loaded<T>, () => void] {
  const [state, setState] = useState<Loaded<T>>({});
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    let live = true;
    setState({});
    get<T>(path)
      .then((data) => live && setState({ data }))
      .catch((e: unknown) => live && setState({ error: message(e) }));
    return () => {
      live = false;
    };
  }, [path, tick]);
  return [state, useCallback(() => setTick((t) => t + 1), [])];
}

/** The tab and run in the address (`#review/<run-id>`, `#contracts/<run-id>`), so Back and a reload keep the place. */
function useRoute(): [Tab, string | undefined] {
  const read = () => {
    const [tab, run] = window.location.hash.slice(1).split("/");
    // The fragment is any link's to set: only a UUID reaches a fetch path.
    return [TABS.some((t) => t.id === tab) ? (tab as Tab) : "review", run && UUID.test(run) ? run : undefined] as const;
  };
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const onChange = () => setRoute(read());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return [route[0], route[1]];
}

function columns(names?: string[]) {
  return names?.length ? ` (${names.join(", ")})` : "";
}

function describe(claim: Claim): string {
  switch (claim.kind) {
    case "key":
      return `${claim.asset}${columns(claim.columns)}`;
    case "relationship":
      return `${claim.dependent_asset}${columns(claim.dependent_columns)} → ${claim.referenced_asset}${columns(claim.referenced_columns)}`;
    case "role":
      return `${claim.asset}: ${claim.role}`;
    default:
      return claim.message ?? claim.kind;
  }
}

/** The confidence rule: a hairline track filled to the claim's confidence. */
function Rule({ value }: { value: number }) {
  const width = 56;
  return (
    <svg className="rule" width={width} height="6" viewBox={`0 0 ${width} 6`} aria-hidden="true">
      <rect className="rule-track" x="0" y="2.5" width={width} height="1" />
      <rect className="rule-fill" x="0" y="1" width={Math.max(1, value * width)} height="4" />
    </svg>
  );
}

function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="skeleton" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="skeleton-row" />
      ))}
    </div>
  );
}

function Problem({ text, retry }: { text: string; retry?: () => void }) {
  return (
    <div className="problem" role="alert">
      <p>{text}</p>
      {retry && (
        <button type="button" className="button" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

const ID_COLUMNS = new Set(["id", "run", "snapshot", "plan", "workflow_run"]);
const LABELS: Record<string, string> = { id: "ID", url: "URL" };
/** The list columns that hold a timestamp; any other value is shown as it is. */
const STAMPS = new Set(["created", "compiled", "started"]);
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const stamp = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function label(column: string): string {
  const words = column.replaceAll("_", " ");
  return LABELS[column] ?? words.charAt(0).toUpperCase() + words.slice(1);
}

function when(column: string, value: Value): ReactNode {
  const time = STAMPS.has(column) && typeof value === "string" ? Date.parse(value) : NaN;
  return Number.isNaN(time) ? shown(value) : <time dateTime={value as string}>{stamp.format(time)}</time>;
}

function counted(value: Value, noun: string): string {
  return `${shown(value)} ${noun}${value === 1 ? "" : "s"}`;
}

function shown(value: Value): string {
  if (value === null) return "none";
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}

function Records({ path, empty, title }: { path: string; empty: ReactNode; title?: string }) {
  const [state, retry] = useLoad<Row[]>(path);
  const body = state.error ? (
    <Problem text={state.error} retry={retry} />
  ) : !state.data ? (
    <Skeleton />
  ) : state.data.length === 0 ? (
    <Empty>{empty}</Empty>
  ) : (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {Object.keys(state.data[0]).map((c) => (
              <th key={c} scope="col">
                {label(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {state.data.map((row, i) => (
            <tr key={String(row.id ?? i)}>
              {Object.entries(row).map(([c, v]) => (
                <td key={c} className={ID_COLUMNS.has(c) ? "mono id" : typeof v === "number" ? "num" : undefined}>
                  {when(c, v)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
  return (
    <section className="records">
      {title && <h2>{title}</h2>}
      {body}
    </section>
  );
}

function RunList({ runs, current }: { runs: Row[]; current?: string }) {
  return (
    <nav className="run-list" aria-label="Analysis runs, newest first">
      <h2 className="pane-title">Runs</h2>
      <ul>
        {runs.map((run) => {
          const id = String(run.id);
          return (
            <li key={id}>
              <a href={`#review/${id}`} aria-current={id === current ? "true" : undefined}>
                <span className="run-source">{shown(run.source)}</span>
                <span className="run-meta">
                  <span className="mono">{id.slice(0, 8)}</span>
                  <span className={`status status-${shown(run.status)}`}>{shown(run.status)}</span>
                </span>
                <span className="run-counts">
                  {counted(run.keys, "key")} · {counted(run.relationships, "relationship")} ·{" "}
                  {counted(run.findings, "finding")}
                </span>
              </a>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function ClaimReview({ runId }: { runId: string }) {
  const [state, retry] = useLoad<Report>(`/api/runs/${runId}`);
  const [report, setReport] = useState<Report>();
  const [filter, setFilter] = useState<Filter>("open");
  const [busy, setBusy] = useState<string>();
  const [failure, setFailure] = useState<string>();
  useEffect(() => setReport(state.data), [state.data]);
  useEffect(() => setFailure(undefined), [runId]);

  if (state.error) return <Problem text={state.error} retry={retry} />;
  if (!report) return <Skeleton rows={8} />;

  const open = report.claims.filter((c) => !report.verdicts[c.id]);
  const count = (f: Filter) =>
    f === "open" ? open.length : f === "all" ? report.claims.length : report.claims.filter((c) => c.kind === f).length;
  const claims = filter === "open" ? open : filter === "all" ? report.claims : report.claims.filter((c) => c.kind === filter);

  async function decide(claim: Claim, decision: Decision) {
    setBusy(claim.id);
    setFailure(undefined);
    try {
      if (!csrfToken) throw new Error("Open this page from datafoundry serve to record a Verdict.");
      const response = await fetch("/api/verdicts", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({ claim_id: claim.id, decision }),
      });
      // The token changes whenever the server restarts; reloading the page gets the new one.
      if (response.status === 403) throw new Error("The server refused the Verdict. Reload the page and try again.");
      if (!response.ok) throw new Error(`The Verdict was not recorded: the server answered ${response.status}.`);
      setReport(await get<Report>(`/api/runs/${runId}`));
    } catch (e) {
      setFailure(message(e));
    } finally {
      setBusy(undefined);
    }
  }

  return (
    <section className="claims" aria-labelledby="claims-title">
      <header className="claims-head">
        <h2 id="claims-title">
          {report.source_name} <span className="mono run-id">{runId}</span>
        </h2>
        <p className="lede">
          {open.length} of {report.claims.length} claims have no Verdict yet. A rejected claim is not selected
          again in later runs of this source; Verdicts never change a score.
        </p>
      </header>
      <fieldset className="filters">
        <legend className="visually-hidden">Show</legend>
        {FILTERS.map((f) => (
          <label key={f.id} className="filter">
            <input
              type="radio"
              name="filter"
              value={f.id}
              checked={filter === f.id}
              onChange={() => setFilter(f.id)}
            />
            <span>
              {f.label} <span className="filter-count">{count(f.id)}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {failure && <Problem text={failure} />}
      {claims.length === 0 ? (
        <Empty>
          {filter === "open" ? "Every claim in this run has a Verdict." : "This run has no claims of this kind."}
        </Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Kind</th>
                <th scope="col">Claim</th>
                <th scope="col" className="num">
                  Confidence
                </th>
                <th scope="col">Verdict</th>
              </tr>
            </thead>
            <tbody>
              {claims.map((claim) => {
                const verdict = report.verdicts[claim.id];
                const text = describe(claim);
                const disabled = !csrfToken || busy === claim.id;
                return (
                  <tr key={claim.id} aria-busy={busy === claim.id || undefined}>
                    <td className="kind">{claim.kind}</td>
                    <td className={claim.kind === "finding" ? "claim" : "claim mono"}>{text}</td>
                    <td className="num confidence">
                      <span>{claim.confidence.toFixed(2)}</span>
                      <Rule value={claim.confidence} />
                    </td>
                    <td className="verdict">
                      <div className="decide" role="group" aria-label={`Verdict on ${text}`}>
                        {(["accept", "reject"] as const).map((d) => (
                          <button
                            key={d}
                            type="button"
                            className={`button decision-${d}`}
                            aria-pressed={verdict?.decision === d}
                            disabled={disabled}
                            onClick={() => decide(claim, d)}
                          >
                            {d === "accept" ? "Accept" : "Reject"}
                          </button>
                        ))}
                      </div>
                      {verdict && <span className="decided">by {verdict.decided_by}</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Review({ runId }: { runId?: string }) {
  const [runs, retry] = useLoad<Row[]>("/api/runs");
  if (runs.error) return <Problem text={runs.error} retry={retry} />;
  if (!runs.data) return <Skeleton rows={6} />;
  if (runs.data.length === 0)
    return (
      <Empty>
        No analysis runs yet. Register a source and analyze it: <code>datafoundry source add shop sqlite:///shop.db</code>
        , then <code>datafoundry analyze shop</code>.
      </Empty>
    );
  const current = runId ?? String(runs.data[0].id);
  return (
    <div className="desk">
      <RunList runs={runs.data} current={current} />
      <ClaimReview key={current} runId={current} />
    </div>
  );
}

function verdictOn({ verdict, decided_by }: Violation): string {
  if (!verdict) return "No Verdict yet";
  return `${verdict === "accept" ? "Accepted as a defect" : "Rejected: the Contract or the check is wrong"}, by ${decided_by}`;
}

function Violations({ runId }: { runId: string }) {
  const [{ data: run, error }, retry] = useLoad<ContractRun>(`/api/contract-runs/${runId}`);
  if (error) return <Problem text={error} retry={retry} />;
  if (!run) return <Skeleton rows={8} />;
  return (
    <section className="claims" aria-labelledby="violations-title">
      <header className="claims-head">
        <h2 id="violations-title">
          {run.target} <span className="mono run-id">{runId}</span>
        </h2>
        <p className="lede">
          {when("started", run.started)}, {counted(run.requests, "request")}
          {run.cut_short && ", cut short by its budget"}. Schemathesis {run.engine_version}, code commit{" "}
          <span className="mono">{run.code_commit}</span>. Contract read from <span className="mono">{run.spec}</span>.
        </p>
        {run.violations.length > 0 && (
          <p className="lede">
            A Violation is a defect only once a Verdict accepts it. <code>datafoundry contract report {runId}</code>{" "}
            writes each one's message and requests.
          </p>
        )}
      </header>
      {run.violations.length === 0 ? (
        <Empty>This run found no Violation.</Empty>
      ) : (
        <ul className="violations">
          {run.violations.map((v) => (
            <li key={v.id}>
              <h3>
                <span className="mono">
                  {v.method} {v.path}
                </span>
                : {v.check}
              </h3>
              <p>
                Answered {v.status_code}. {v.reproduced ? `Reproduced ${v.reproduced}` : "Not replayable"}.{" "}
                {verdictOn(v)}.
              </p>
              {/* A read-only input: Tab or a click selects the whole command, ready to copy. */}
              {v.replay && (
                <input
                  className="command mono"
                  readOnly
                  value={v.replay}
                  aria-label={`Command that replays ${v.check} on ${v.method} ${v.path}`}
                  onClick={(e) => e.currentTarget.select()}
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Contracts({ runId }: { runId?: string }) {
  const [runs, retry] = useLoad<Row[]>("/api/contract-runs");
  if (runs.error) return <Problem text={runs.error} retry={retry} />;
  if (!runs.data) return <Skeleton rows={6} />;
  if (runs.data.length === 0)
    return (
      <Empty>
        No ContractRuns yet. Test the shipped sample service with <code>datafoundry contract run</code>.
      </Empty>
    );
  const current = runId ?? String(runs.data[0].id);
  return (
    <div className="desk">
      <nav className="run-list" aria-label="ContractRuns, newest first">
        <h2 className="pane-title">ContractRuns</h2>
        <ul>
          {runs.data.map((run) => {
            const id = String(run.id);
            return (
              <li key={id}>
                <a href={`#contracts/${id}`} aria-current={id === current ? "true" : undefined}>
                  <span className="run-source">{shown(run.target)}</span>
                  <span className="run-meta">
                    <span className="mono">{id.slice(0, 8)}</span>
                    <span>{when("started", run.started)}</span>
                  </span>
                  <span className="run-counts">
                    {counted(run.violations, "Violation")} · {counted(run.requests, "request")}
                    {run.cut_short && " · cut short"}
                  </span>
                </a>
              </li>
            );
          })}
        </ul>
      </nav>
      <Violations key={current} runId={current} />
    </div>
  );
}

function App() {
  const [tab, runId] = useRoute();
  useEffect(() => {
    document.title = `${TABS.find((t) => t.id === tab)?.label} · DataFoundry`;
  }, [tab]);
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="topbar">
        <div className="topbar-row">
          <p className="crumbs">
            <span className="brand">DataFoundry</span>
            <span className="sep" aria-hidden="true">
              /
            </span>
            <span>127.0.0.1</span>
            <span className="sep" aria-hidden="true">
              /
            </span>
            <span className="here">{TABS.find((t) => t.id === tab)?.label}</span>
          </p>
          <p className={csrfToken ? "mode mode-on" : "mode mode-off"}>
            {csrfToken ? "Verdicts on" : "Read only: open the page from datafoundry serve to record Verdicts"}
          </p>
        </div>
        <nav className="page-nav" aria-label="Sections">
          <ul>
            {TABS.map((t) => (
              <li key={t.id}>
                <a href={`#${t.id}`} aria-current={t.id === tab ? "page" : undefined}>
                  {t.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main id="main">
        {tab === "review" && <Review runId={runId} />}
        {tab === "sources" && (
          <Records
            path="/api/sources"
            title="Sources"
            empty={
              <>
                No sources yet. Register one with <code>datafoundry source add &lt;name&gt; &lt;url&gt;</code>.
              </>
            }
          />
        )}
        {tab === "runs" && (
          <Records
            path="/api/runs"
            title="Analysis runs"
            empty={
              <>
                No runs yet. Analyze a source with <code>datafoundry analyze &lt;name&gt;</code>.
              </>
            }
          />
        )}
        {tab === "datasets" && (
          <Records
            path="/api/datasets"
            title="Synthetic datasets"
            empty={
              <>
                No datasets yet. Generate one from a run with <code>datafoundry generate &lt;run-id&gt;</code>.
              </>
            }
          />
        )}
        {tab === "investigations" && (
          <Records
            path="/api/investigations"
            title="Investigations"
            empty={
              <>
                No Investigations yet. Ingest a pipeline's events and run{" "}
                <code>datafoundry autopsy investigate &lt;workflow-run-id&gt;</code>.
              </>
            }
          />
        )}
        {tab === "contracts" && <Contracts runId={runId} />}
        {tab === "plans" && (
          <>
            <Records
              path="/api/plans"
              title="Plans"
              empty={
                <>
                  No Plans yet. Compile an Intent with{" "}
                  <code>datafoundry intent compile --source &lt;name&gt; --file &lt;intent.yaml&gt;</code>.
                </>
              }
            />
            <Records
              path="/api/plan-runs"
              title="Plan runs"
              empty={
                <>
                  No Plan has run yet. Approve one, then <code>datafoundry intent run &lt;plan-id&gt;</code>.
                </>
              }
            />
          </>
        )}
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
