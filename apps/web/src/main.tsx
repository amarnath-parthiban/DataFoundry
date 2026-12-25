// DataFoundry's page over the local HTTP API (ticket 019): a review desk for a run's claims and
// their Verdicts, and the stored records by kind. Names come from untrusted sources; React
// inserts them as text, never HTML. The CSP allows no inline style, so nothing sets `style`.
import "../../../packages/report_kit/src/report_kit/templates/kit.css";
import "./app.css";
import { type ReactNode, StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  type Ask,
  type Catalog,
  type Column,
  FUNCTIONS,
  MAX_PARTS,
  fits,
  joined,
  operators,
  takesValue,
  write,
} from "./intent";

type Value = string | number | boolean | null;
type Row = Record<string, Value>;
type Decision = "accept" | "reject";
type Kind = "key" | "relationship" | "finding" | "role";
type Evidence = {
  features: Record<string, number>;
  contributions: Record<string, number>;
  rivals: { subject: string; confidence: number; lost_on: string | null; original_confidence: number | null }[];
  observations: Record<string, number>;
};
type Claim = {
  id: string;
  kind: Kind;
  confidence: number;
  evidence: Evidence;
  matches_declared?: boolean | null;
  tier?: "selected" | "undecided";
  reason?: string | null;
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
type Report = {
  source_name: string;
  run: { metadata: { undecided: { kept: number } | null } };
  claims: Claim[];
  undecided: Claim[];
  verdicts: Record<string, Verdict>;
};
type Violation = {
  id: string;
  check: string;
  method: string;
  path: string;
  status_code: number;
  reproduced: string | null;
  history: string[] | null;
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
  { id: "overview", label: "Overview" },
  { id: "review", label: "Review" },
  { id: "sources", label: "Sources" },
  { id: "runs", label: "Runs" },
  { id: "datasets", label: "Datasets" },
  { id: "investigations", label: "Investigations" },
  { id: "contracts", label: "Contracts" },
  { id: "plans", label: "Plans" },
] as const;
type Tab = (typeof TABS)[number]["id"];
/** What an address can name: a tab, or a PlanRun, which the Plans tab lists. */
type Place = Tab | "plan-runs";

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
  if (response.status === 404)
    throw new Error("No such record here. The address may come from another workspace or be cut short.");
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

/** The place and record in the address (`#datasets/<id>`, `#sources/<name>`), so Back, a reload and a copied address keep them. */
function readRoute(): { place: Place; id?: string } {
  const [head, ...rest] = window.location.hash.slice(1).split("/");
  const place = head === "plan-runs" || TABS.some((t) => t.id === head) ? (head as Place) : "overview";
  let id: string | undefined;
  try {
    id = decodeURIComponent(rest.join("/"));
  } catch {
    // A malformed escape names no record.
  }
  // The fragment is any link's to set: only a UUID reaches a fetch path. A source's name is
  // sent as an encoded query value.
  return { place, id: id && (place === "sources" || UUID.test(id)) ? id : undefined };
}

function useRoute() {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const onChange = () => {
      setRoute(readRoute());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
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

/** Where a claim stands in the queue: a person's answer changes most where the model's score is
 * nearest to even odds. A Finding's or role's confidence is not a model's score, so they follow. */
function doubt({ kind, confidence }: Claim): number {
  return { key: 0, relationship: 0, finding: 1, role: 2 }[kind] + Math.abs(confidence - 0.5);
}

/** A claim's Evidence as terms and text; empty when the run stored none. */
function grounds({ kind, tier, reason, message: why, evidence }: Claim): [string, string][] {
  const words = (name: string) => name.replaceAll("_", " ");
  const pushes = (sign: 1 | -1) =>
    Object.entries(evidence.contributions)
      .filter(([, push]) => push * sign >= 0.005)
      .sort(([, a], [, b]) => (b - a) * sign)
      .map(([name, push]) => `${words(name)} ${push > 0 ? "+" : ""}${push.toFixed(2)}`)
      .join(", ");
  const { dependent_distinct: distinct, missing_distinct: missing, ...counts } = evidence.observations;
  const observed = Object.entries(counts).map(([name, count]) => `${words(name)} ${count}`);
  if (distinct !== undefined && missing !== undefined)
    observed.unshift(`${distinct - missing} of ${distinct} distinct values are in the referenced columns`);
  const rivals = evidence.rivals.map(
    (r) =>
      `${r.subject} at ${(r.original_confidence ?? r.confidence).toFixed(2)}` +
      (r.original_confidence != null ? ", rejected by a Verdict" : r.lost_on ? `, lost most on ${words(r.lost_on)}` : ""),
  );
  const features = Object.entries(evidence.features).map(([name, value]) => `${words(name)} ${rounded(value)}`);
  const terms: [string, string | null | undefined][] = [
    ["Why it is undecided", tier === "undecided" ? reason : null],
    ["Why", kind === "role" ? why : null],
    ["For, by push on the score", pushes(1)],
    ["Against, by push on the score", pushes(-1)],
    ["Read by the rules", kind === "role" ? features.join(", ") : null],
    ["Observed", observed.join(", ")],
    [tier === "undecided" ? "Other candidates" : "Candidates it beat", rivals.join("; ")],
  ];
  return terms.filter((term): term is [string, string] => Boolean(term[1]));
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
const LABELS: Record<string, string> = {
  id: "ID",
  url: "URL",
  sql: "SQL",
  sha256: "SHA-256",
  dcr_share: "DCR share",
};
/** The list columns that hold a timestamp; any other value is shown as it is. */
const STAMPS = new Set(["created", "compiled", "started", "finished", "first_seen", "approved_at", "at"]);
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

function rounded(value: number | null): number | null {
  return value === null ? null : Math.round(value * 1000) / 1000;
}

function shown(value: Value): string {
  if (value === null) return "none";
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}

/** Which columns of a list open a record, and where. */
type Links = Record<string, Place>;

function Cell({ column, value, links }: { column: string; value: Value; links: Links }) {
  const id = ID_COLUMNS.has(column) && typeof value === "string" && UUID.test(value);
  const content = id ? <span title={value}>{value.slice(0, 8)}</span> : when(column, value);
  return links[column] && value !== null ? (
    <a href={`#${links[column]}/${encodeURIComponent(String(value))}`}>{content}</a>
  ) : (
    content
  );
}

function RowTable({ rows, links = {} }: { rows: Row[]; links?: Links }) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {Object.keys(rows[0]).map((c) => (
              <th key={c} scope="col">
                {label(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={String(row.id ?? i)}>
              {Object.entries(row).map(([c, v]) => (
                <td key={c} className={ID_COLUMNS.has(c) ? "mono id" : typeof v === "number" ? "num" : undefined}>
                  <Cell column={c} value={v} links={links} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Records({ path, empty, title, links }: { path: string; empty: ReactNode; title: string; links: Links }) {
  const [state, retry] = useLoad<Row[]>(path);
  return (
    <section className="records">
      <h2>{title}</h2>
      {state.error ? (
        <Problem text={state.error} retry={retry} />
      ) : !state.data ? (
        <Skeleton />
      ) : state.data.length === 0 ? (
        <Empty>{empty}</Empty>
      ) : (
        <RowTable rows={state.data} links={links} />
      )}
    </section>
  );
}

/** One record: its whole ID, which the CLI takes, its facts and what it holds. */
function Detail(props: { back: Tab; title: string; id?: string; facts: Row; links?: Links; children?: ReactNode }) {
  const { back, title, id, facts, links = {}, children } = props;
  return (
    <article className="detail">
      <p className="back">
        <a href={`#${back}`}>All {TABS.find((t) => t.id === back)?.label}</a>
      </p>
      <h2>
        {title} {id && <span className="mono run-id">{id}</span>}
      </h2>
      <dl className="facts">
        {Object.entries(facts).map(([c, v]) => (
          <div key={c}>
            <dt>{label(c)}</dt>
            <dd>
              <Cell column={c} value={v} links={links} />
            </dd>
          </div>
        ))}
      </dl>
      {children}
    </article>
  );
}

function Part({ title, rows, none }: { title: string; rows: Row[]; none: string }) {
  return (
    <section>
      <h3>{title}</h3>
      {rows.length ? <RowTable rows={rows} /> : <p className="none">{none}</p>}
    </section>
  );
}

/** Loads one record's report and draws it; `draw` picks the fields, so nothing else is shown. */
function Load<T>({ path, draw }: { path: string; draw: (data: T) => ReactNode }) {
  const [state, retry] = useLoad<T>(path);
  if (state.error) return <Problem text={state.error} retry={retry} />;
  return state.data ? draw(state.data) : <Skeleton rows={8} />;
}

const NOT_RECORDED = "not recorded";
const list = (names: string[]) => (names.length ? names.join(", ") : null);

const NO_RUNS = (
  <>
    No runs yet. Analyze a source with <code>datafoundry analyze &lt;name&gt;</code>.
  </>
);

function SourceDetail({ name }: { name: string }) {
  return (
    <Load<Row[]>
      path="/api/sources"
      draw={(sources) => {
        const source = sources.find((s) => s.name === name);
        if (!source) return <Problem text={`No source is named ${name}.`} />;
        const { name: _, ...facts } = source;
        return (
          <Detail back="sources" title={name} facts={facts}>
            <Records
              path={`/api/runs?source=${encodeURIComponent(name)}`}
              title="Analysis runs"
              links={{ id: "review" }}
              empty={NO_RUNS}
            />
          </Detail>
        );
      }}
    />
  );
}

type Dataset = {
  analysis_run_id: string;
  data_source: string;
  created_at: string;
  code_commit: string | null;
  series: string | null;
  sha256: string;
  config: { seed: number; generator: string };
  tables: { name: string; rows: number }[];
  checks: { kind: string; subject: string; violations: number }[];
  fidelity: { columns: { table: string; column: string; metric: string; score: number; null_score: number }[] };
  privacy_risk: {
    tables: { table: string; exact_copy_rate: number; dcr_share: number | null }[];
    warnings: { kind: string; table: string; column: string | null }[];
  };
};

function DatasetDetail({ id }: { id: string }) {
  return (
    <Load<Dataset>
      path={`/api/datasets/${id}`}
      draw={(d) => (
        <Detail
          back="datasets"
          title={`Synthetic ${d.data_source}`}
          id={id}
          links={{ run: "review" }}
          facts={{
            run: d.analysis_run_id,
            created: d.created_at,
            series: d.series,
            seed: d.config.seed,
            generator: d.config.generator,
            code_commit: d.code_commit ?? NOT_RECORDED,
            sha256: d.sha256,
          }}
        >
          <Part title="Tables" none="No tables." rows={d.tables.map((t) => ({ table: t.name, rows: t.rows }))} />
          <Part
            title="Integrity checks"
            none="No Key or Relationship to check."
            rows={d.checks.map((c) => ({ check: c.kind, subject: c.subject, violations: c.violations }))}
          />
          <Part
            title="Privacy warnings"
            none="No warning. That is a measurement, not a privacy guarantee."
            rows={d.privacy_risk.warnings.map((w) => ({ warning: w.kind, table: w.table, column: w.column }))}
          />
          <Part
            title="Privacy measurements"
            none="No table was measured."
            rows={d.privacy_risk.tables.map((t) => ({
              table: t.table,
              exact_copy_rate: rounded(t.exact_copy_rate),
              dcr_share: rounded(t.dcr_share),
            }))}
          />
          <Part
            title="Column fidelity (1 is identical)"
            none="No column was measured."
            rows={d.fidelity.columns.map((c) => ({
              table: c.table,
              column: c.column,
              metric: c.metric,
              score: rounded(c.score),
              null_score: rounded(c.null_score),
            }))}
          />
        </Detail>
      )}
    />
  );
}

type Observation = {
  metric: string;
  observed: number | null;
  healthy_median: number | null;
  detail: string | null;
};
type Investigation = {
  investigation: {
    workflow_run_id: string;
    healthy_run_ids: string[];
    created_at: string;
    algorithm_version: string;
    code_commit: string | null;
    config: { threshold: number };
    suspects: {
      rank: number;
      node: string;
      failure_class: string | null;
      score: number;
      first_seen: string | null;
      evidence: { observations: Observation[] };
    }[];
  };
  workflow_run: { namespace: string; job_name: string; state: string };
  verdicts: (Verdict & { node: string })[];
};

function observation({ metric, observed, healthy_median, detail }: Observation): string {
  const measured = observed === null ? "" : ` ${rounded(observed)}`;
  const healthy = healthy_median === null ? "" : `, healthy median ${rounded(healthy_median)}`;
  return `${metric}${measured}${healthy}${detail ? `: ${detail}` : ""}`;
}

function InvestigationDetail({ id }: { id: string }) {
  return (
    <Load<Investigation>
      path={`/api/investigations/${id}`}
      draw={({ investigation: i, workflow_run, verdicts }) => {
        const counted = i.suspects.filter((s) => s.score >= i.config.threshold);
        const decided = new Map(verdicts.map((v) => [v.node, `${v.decision}, by ${v.decided_by}`]));
        return (
          <Detail
            back="investigations"
            title={`${workflow_run.namespace}/${workflow_run.job_name}`}
            id={id}
            facts={{
              // Whole, as `datafoundry autopsy investigate` takes it; it has no detail of its own.
              investigated_run: i.workflow_run_id,
              run_state: workflow_run.state,
              created: i.created_at,
              healthy_runs_compared: i.healthy_run_ids.length,
              algorithm_version: i.algorithm_version,
              code_commit: i.code_commit ?? NOT_RECORDED,
            }}
          >
            <Part
              title="Suspects"
              none="No anomaly found: no Suspect reached the threshold."
              rows={counted.map((s) => ({
                rank: s.rank,
                suspect: s.node,
                failure_class: s.failure_class,
                score: rounded(s.score),
                first_seen: s.first_seen,
                strongest_evidence: s.evidence.observations.slice(0, 1).map(observation)[0] ?? null,
                verdict: decided.get(s.node) ?? null,
              }))}
            />
            <p className="none">A score ranks the Suspects; it is not a probability.</p>
          </Detail>
        );
      }}
    />
  );
}

type Issue = { code: string; message: string; step: string | null };
type PlanReport = {
  intent: { source: string; origin: string };
  attempt: {
    outcome: string;
    compiled_at: string;
    issues: Issue[];
    plan: {
      approval_needed: boolean;
      warnings: Issue[];
      steps: { name: string; op: string; sql: string }[];
    } | null;
    plan_hash: string | null;
  };
  approvals: { plan_hash: string; approved_by: string; approved_at: string }[];
};

function PlanDetail({ id }: { id: string }) {
  return (
    <Load<PlanReport>
      path={`/api/plans/${id}`}
      draw={({ intent, attempt, approvals }) => (
        <Detail
          back="plans"
          title={attempt.plan ? "Plan" : "Refused Intent"}
          id={id}
          links={{ source: "sources" }}
          facts={{
            source: intent.source,
            origin: intent.origin,
            outcome: attempt.outcome,
            compiled: attempt.compiled_at,
            approval_needed: attempt.plan?.approval_needed ?? null,
            plan_hash: attempt.plan_hash,
          }}
        >
          {attempt.plan ? (
            <>
              <Part
                title="Steps"
                none="No steps."
                rows={attempt.plan.steps.map((s) => ({ step: s.name, operation: s.op, sql: s.sql }))}
              />
              <Part title="Warnings" none="No warnings." rows={attempt.plan.warnings.map(issue)} />
              <Part
                title="Approvals"
                none="No one has approved this Plan."
                rows={approvals
                  .filter((a) => a.plan_hash === attempt.plan_hash)
                  .map((a) => ({ approved_by: a.approved_by, approved_at: a.approved_at }))}
              />
            </>
          ) : (
            <Part title="Why it was refused" none="No issue was recorded." rows={attempt.issues.map(issue)} />
          )}
        </Detail>
      )}
    />
  );
}

const issue = (i: Issue): Row => ({ step: i.step, issue: i.message, code: i.code });

type PlanRunReport = {
  plan: PlanReport;
  run: {
    plan_id: string;
    started_at: string;
    finished_at: string;
    outcome: string;
    failed_step: string | null;
    failure_class: string | null;
    check_rule: string | null;
    check_count: number | null;
    result_rows: number | null;
    result_columns: string[];
    exports: string[];
    code_commit: string | null;
  };
  events: { name: string; at: string }[];
};

function PlanRunDetail({ id }: { id: string }) {
  return (
    <Load<PlanRunReport>
      path={`/api/plan-runs/${id}`}
      draw={({ plan, run, events }) => (
        <Detail
          back="plans"
          title="Plan run"
          id={id}
          links={{ plan: "plans", source: "sources" }}
          facts={{
            plan: run.plan_id,
            source: plan.intent.source,
            started: run.started_at,
            finished: run.finished_at,
            outcome: run.outcome,
            failed_step: run.failed_step,
            failure_class: run.failure_class,
            broken_check: run.check_rule,
            rows_that_broke_it: run.check_count,
            result_rows: run.result_rows,
            result_columns: list(run.result_columns),
            exports: list(run.exports),
            code_commit: run.code_commit ?? NOT_RECORDED,
          }}
        >
          <Part title="Events" none="No events." rows={events.map((e) => ({ event: e.name, at: e.at }))} />
        </Detail>
      )}
    />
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

  const all = [...report.claims, ...report.undecided].sort((a, b) => doubt(a) - doubt(b));
  const matching = (f: Filter) =>
    all.filter((c) => f === "all" || (f === "open" ? !report.verdicts[c.id] : c.kind === f));
  const claims = matching(filter);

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
          {matching("open").length} of {all.length} claims have no Verdict yet.{" "}
          {report.run.metadata.undecided
            ? `Undecided claims: ${report.undecided.length}, which the run nearly selected.`
            : "Undecided claims were not recorded for this run."}{" "}
          A rejected claim is not selected again in later runs of this source; Verdicts never change a score.
        </p>
        <p className="lede">
          Least certain first: Keys and Relationships nearest 0.50, then Findings, then roles.
        </p>
        <SchemaExport
          runId={runId}
          accepted={report.claims
            .filter((c) => c.kind === "key" || c.kind === "relationship")
            .filter((c) => !c.matches_declared && report.verdicts[c.id]?.decision === "accept")
            .map((c) => c.id)}
        />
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
              {f.label} <span className="filter-count">{matching(f.id).length}</span>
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
        <ul className="blocks">
          {claims.map((claim) => {
            const verdict = report.verdicts[claim.id];
            const text = describe(claim);
            const disabled = !csrfToken || busy === claim.id;
            const evidence = grounds(claim);
            return (
              <li key={claim.id} aria-busy={busy === claim.id || undefined}>
                <p>
                  {label(claim.kind)}
                  {claim.tier === "undecided" && ", undecided"}
                  {claim.matches_declared != null && (claim.matches_declared ? ", declared" : ", not declared")}
                  {" · "}
                  <span className="confidence">
                    confidence {claim.confidence.toFixed(2)}
                    <Rule value={claim.confidence} />
                  </span>
                </p>
                <h3 className={claim.kind === "finding" ? undefined : "mono"}>{text}</h3>
                {/* A Verdict lasts, so its buttons are drawn only under the claim's Evidence. */}
                {evidence.length === 0 ? (
                  <p>No Evidence is stored for this claim, so no Verdict can be given here.</p>
                ) : (
                  <>
                    <dl className="facts">
                      {evidence.map(([term, detail]) => (
                        <div key={term}>
                          <dt>{term}</dt>
                          <dd>{detail}</dd>
                        </div>
                      ))}
                    </dl>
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
                  </>
                )}
                {verdict && <span className="decided">by {verdict.decided_by}</span>}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/** The accepted Keys and Relationships as text, reloaded when a Verdict changes them. */
function SchemaExport({ runId, accepted }: { runId: string; accepted: string[] }) {
  const [format, setFormat] = useState("mermaid");
  return (
    <details className="export">
      <summary>Exported schema: {counted(accepted.length, "accepted claim")}</summary>
      {accepted.length === 0 ? (
        <p>Accept a Key or a Relationship to add it here. An undecided claim is never exported.</p>
      ) : (
        <>
          <label>
            Format{" "}
            <select value={format} onChange={(e) => setFormat(e.target.value)}>
              <option value="mermaid">Mermaid diagram</option>
              <option value="dbml">DBML</option>
              <option value="sql">SQL</option>
            </select>
          </label>
          <Load<{ text: string; findings: { id: string; message: string }[] }>
            key={`${format} ${accepted.join()}`}
            path={`/api/runs/${runId}/export?format=${format}`}
            draw={({ text, findings }) => (
              <>
                {findings.map((f) => (
                  <p key={f.id}>Left out, the data contradicts it: {f.message}</p>
                ))}
                <pre tabIndex={0} role="region" aria-label="Exported schema text">
                  {text}
                </pre>
              </>
            )}
          />
        </>
      )}
    </details>
  );
}

type Summary = {
  sources: {
    name: string;
    run: string | null;
    started: string | null;
    status: string | null;
    waiting: number | null;
    datasets: number;
  }[];
  executions: {
    kind: string;
    place: Place;
    id: string;
    source: string | null;
    started: string;
    status: string | null;
  }[];
};

function Overview() {
  return (
    <Load<Summary>
      path="/api/overview"
      draw={({ sources, executions }) => (
        <>
          <section className="records">
            <h2>Sources</h2>
            {sources.length === 0 ? (
              <Empty>
                Nothing here yet. See it work first with <code>datafoundry demo</code>. Then register your own copy of a
                database with <code>datafoundry source add shop sqlite:///shop.db</code> and run{" "}
                <code>datafoundry analyze shop</code>.
              </Empty>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Source</th>
                      <th scope="col">Waiting for a Verdict</th>
                      <th scope="col">Last run</th>
                      <th scope="col">Synthetic datasets</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sources.map((s) => (
                      <tr key={s.name}>
                        <td>
                          <a href={`#sources/${encodeURIComponent(s.name)}`}>{s.name}</a>
                        </td>
                        <td>
                          {s.waiting === null ? (
                            "not analyzed"
                          ) : (
                            <a href={`#review/${s.run}`}>Review {counted(s.waiting, "claim")}</a>
                          )}
                        </td>
                        <td>
                          {when("started", s.started)}
                          {s.status === "failed" && ", failed"}
                        </td>
                        <td>{s.datasets}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          {executions.length > 0 && (
            <section className="records">
              <h2>Latest work</h2>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">What</th>
                      <th scope="col">Source</th>
                      <th scope="col">When</th>
                      <th scope="col">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {executions.map((e) => (
                      <tr key={e.id}>
                        <td>
                          <a href={`#${e.place}/${e.id}`}>
                            {e.kind} <span className="mono">{e.id.slice(0, 8)}</span>
                          </a>
                        </td>
                        <td>{e.source ?? "not recorded"}</td>
                        <td>{when("started", e.started)}</td>
                        <td>{e.status ?? "stored"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    />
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
        <ul className="blocks">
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
              {v.history && v.history.length > 0 && (
                <>
                  <p>Earlier requests it needs, sent first to a service started anew:</p>
                  <ol className="mono">
                    {v.history.map((request, i) => (
                      <li key={i}>{request}</li>
                    ))}
                  </ol>
                </>
              )}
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

/** Builds an Intent's text from choices (roadmap item S5.4). It sends nothing: the CLI checks,
 * compiles and runs the Intent, so the page gains no write (ticket 019). */
function IntentForm() {
  const [source, setSource] = useState("");
  return (
    <section className="records build">
      <h2>Build an Intent</h2>
      <Load<{ name: string }[]>
        path="/api/sources"
        draw={(sources) => (
          <p>
            <label>
              Source{" "}
              <select value={source} onChange={(e) => setSource(e.target.value)}>
                <option value="">Choose a source</option>
                {sources.map((s) => (
                  <option key={s.name}>{s.name}</option>
                ))}
              </select>
            </label>
          </p>
        )}
      />
      {source && (
        <Load<Catalog>
          key={source}
          path={`/api/intent-catalog?source=${encodeURIComponent(source)}`}
          draw={(catalog) =>
            catalog.refusal || !catalog.snapshot_id ? (
              <Problem
                text={catalog.refusal ?? `${source} has no snapshot yet. Run: datafoundry analyze ${source}`}
              />
            ) : (
              <IntentParts catalog={catalog} />
            )
          }
        />
      )}
    </section>
  );
}

const NOTHING: Omit<Ask, "table"> = { joins: [], filters: [], groups: [], measures: [] };

function IntentParts({ catalog }: { catalog: Catalog }) {
  const [ask, setAsk] = useState<Ask>({ table: "", ...NOTHING });
  const change = (part: Partial<Ask>) => setAsk({ ...ask, ...part });
  const { columns: available } = joined(catalog, ask);
  const family = (name: string) => available.find((c) => c.name === name)?.family ?? "other";
  const tables = [ask.table, ...ask.joins.map((j) => j.join.parent_table)];
  const place = (from: number) =>
    from ? `${tables[from]}, by ${ask.joins[from - 1].join.child_columns.join(", ")}` : ask.table;
  const offered = tables
    .flatMap((table, from) => (catalog.joins ?? []).filter((j) => j.child_table === table).map((join) => ({ from, join })))
    .filter((o) => !ask.joins.some((j) => j.from === o.from && j.join === o.join));
  const options = (fit: (c: Column) => boolean) =>
    tables.map((_, from) => {
      const own = available.filter((c) => c.from === from && fit(c));
      return (
        own.length > 0 && (
          <optgroup key={from} label={place(from)}>
            {own.map((c) => (
              <option key={c.name}>{c.name}</option>
            ))}
          </optgroup>
        )
      );
    });
  const replace = <T,>(items: T[], at: number, item: T) => items.map((old, i) => (i === at ? item : old));
  const without = <T,>(items: T[], at: number) => items.filter((_, i) => i !== at);
  /** Takes the last join away, with every choice that named one of its columns. */
  const unjoin = () => {
    const joins = ask.joins.slice(0, -1);
    const left = new Set(joined(catalog, { ...ask, joins }).columns.map((c) => c.name));
    change({
      joins,
      filters: ask.filters.filter((f) => left.has(f.column)),
      groups: ask.groups.filter((g) => left.has(g)),
      measures: ask.measures.filter((m) => !m.column || left.has(m.column)),
    });
  };
  const remove = (what: string, onClick: () => void) => (
    <button type="button" className="button" aria-label={`Remove ${what}`} onClick={onClick}>
      Remove
    </button>
  );
  const { text, problems } = write(catalog, ask);

  return (
    <>
      <p>
        <label>
          Rows of{" "}
          <select value={ask.table} onChange={(e) => setAsk({ table: e.target.value, ...NOTHING })}>
            <option value="">Choose a table</option>
            {catalog.tables.map((t) => (
              <option key={t.qualified_name}>{t.qualified_name}</option>
            ))}
          </select>
        </label>
      </p>
      {ask.table && (
        <>
          <fieldset>
            <legend>Joined tables</legend>
            <p className="none">
              {catalog.joins === null
                ? `No completed analysis says which tables belong together. Run: datafoundry analyze ${catalog.name}`
                : "These follow the source's known Relationships. A row with no match stays, with empty columns."}
            </p>
            <ul>
              {ask.joins.map((_, i) => (
                <li key={i}>
                  {place(i + 1)} {i === ask.joins.length - 1 && remove(place(i + 1), unjoin)}
                </li>
              ))}
            </ul>
            {offered.length > 0 && ask.joins.length < MAX_PARTS && (
              <select
                aria-label="Add a joined table"
                value=""
                onChange={(e) => change({ joins: [...ask.joins, offered[Number(e.target.value)]] })}
              >
                <option value="">Add a table</option>
                {offered.map(({ from, join }, i) => (
                  <option key={i} value={i}>
                    {join.parent_table}, by {join.child_columns.join(", ")} of {tables[from]}
                  </option>
                ))}
              </select>
            )}
          </fieldset>
          <fieldset>
            <legend>Filters</legend>
            <p className="none">Every filter must hold. An empty value passes only “is empty”.</p>
            <ul>
              {ask.filters.map((f, i) => {
                const set = (part: Partial<typeof f>) =>
                  change({ filters: replace(ask.filters, i, { ...f, ...part }) });
                const kind = family(f.column);
                return (
                  <li key={i}>
                    <span className="mono">{f.column}</span>
                    <select
                      aria-label={`Comparison for ${f.column}`}
                      value={f.op}
                      onChange={(e) => set({ op: e.target.value })}
                    >
                      {operators(kind).map(([op, words]) => (
                        <option key={op} value={op}>
                          {words}
                        </option>
                      ))}
                    </select>
                    {takesValue(f.op) && (
                      <input
                        type={kind === "temporal" ? "date" : "text"}
                        aria-label={`Value for ${f.column}`}
                        value={f.value}
                        onChange={(e) => set({ value: e.target.value })}
                      />
                    )}
                    {remove(`the filter on ${f.column}`, () => change({ filters: without(ask.filters, i) }))}
                  </li>
                );
              })}
            </ul>
            {ask.filters.length < MAX_PARTS && (
              <select
                aria-label="Add a filter"
                value=""
                onChange={(e) => {
                  const column = e.target.value;
                  change({ filters: [...ask.filters, { column, op: operators(family(column))[0][0], value: "" }] });
                }}
              >
                <option value="">Add a filter on</option>
                {options(() => true)}
              </select>
            )}
          </fieldset>
          <fieldset>
            <legend>Measures</legend>
            <p className="none">Without a measure, the result is the rows themselves.</p>
            <ul>
              {ask.measures.map((m, i) => (
                <li key={i}>
                  {FUNCTIONS.find(([fn]) => fn === m.fn)?.[1]}
                  {m.fn !== "count" && (
                    <select
                      aria-label={`Column for measure ${i + 1}`}
                      value={m.column}
                      onChange={(e) =>
                        change({ measures: replace(ask.measures, i, { ...m, column: e.target.value }) })
                      }
                    >
                      <option value="">Choose a column</option>
                      {options((c) => fits(m.fn, c.family))}
                    </select>
                  )}
                  {remove(`measure ${i + 1}`, () => change({ measures: without(ask.measures, i) }))}
                </li>
              ))}
            </ul>
            {ask.measures.length < MAX_PARTS && (
              <select
                aria-label="Add a measure"
                value=""
                onChange={(e) => change({ measures: [...ask.measures, { fn: e.target.value, column: "" }] })}
              >
                <option value="">Add a measure</option>
                {FUNCTIONS.map(([fn, words]) => (
                  <option key={fn} value={fn}>
                    {words}
                  </option>
                ))}
              </select>
            )}
          </fieldset>
          <fieldset>
            <legend>For each</legend>
            <ul>
              {ask.groups.map((g, i) => (
                <li key={g}>
                  <span className="mono">{g}</span>
                  {remove(`the group ${g}`, () => change({ groups: without(ask.groups, i) }))}
                </li>
              ))}
            </ul>
            {ask.groups.length < MAX_PARTS && (
              <select
                aria-label="Add a group"
                value=""
                onChange={(e) => change({ groups: [...ask.groups, e.target.value] })}
              >
                <option value="">Add a column</option>
                {options((c) => !ask.groups.includes(c.name))}
              </select>
            )}
          </fieldset>
          <h3>The Intent</h3>
          {text === undefined ? (
            <ul className="none" role="status">
              {problems.map((p, i) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          ) : (
            <>
              <pre tabIndex={0} role="region" aria-label="Intent text">
                {text}
              </pre>
              <p>
                <button type="button" className="button" onClick={() => save(text)}>
                  Save intent.yaml
                </button>
              </p>
              <p>
                Nothing is checked or run here. In the folder you saved it to, this command checks the Intent and prints
                its Plan, with the Plan's ID. Then <code>datafoundry intent run &lt;plan-id&gt;</code> runs it. Neither
                works on the source of <code>datafoundry demo</code>, which is kept in memory only.
              </p>
              <input
                className="command mono"
                readOnly
                value={`datafoundry intent compile --source ${catalog.name} --file intent.yaml`}
                aria-label="Command that checks the Intent"
                onClick={(e) => e.currentTarget.select()}
              />
            </>
          )}
        </>
      )}
    </>
  );
}

function save(text: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "application/yaml" }));
  link.download = "intent.yaml";
  link.click();
  URL.revokeObjectURL(link.href);
}

function App() {
  const { place, id } = useRoute();
  const tab = place === "plan-runs" ? "plans" : place;
  useEffect(() => {
    const name = TABS.find((t) => t.id === tab)?.label;
    document.title = `${id ? `${UUID.test(id) ? id.slice(0, 8) : id} · ` : ""}${name} · DataFoundry`;
  }, [tab, id]);
  return (
    <>
      <a
        className="skip"
        href="#main"
        onClick={(e) => {
          // The fragment holds the place; following the link would lose it.
          e.preventDefault();
          document.getElementById("main")?.focus();
        }}
      >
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
      <main id="main" tabIndex={-1}>
        {place === "overview" && <Overview />}
        {place === "review" && <Review runId={id} />}
        {place === "sources" && id && <SourceDetail key={id} name={id} />}
        {place === "sources" && !id && (
          <Records
            path="/api/sources"
            title="Sources"
            links={{ name: "sources" }}
            empty={
              <>
                No sources yet. Register one with <code>datafoundry source add &lt;name&gt; &lt;url&gt;</code>.
              </>
            }
          />
        )}
        {place === "runs" && (
          <Records
            path="/api/runs"
            title="Analysis runs"
            links={{ id: "review", source: "sources" }}
            empty={NO_RUNS}
          />
        )}
        {place === "datasets" && id && <DatasetDetail key={id} id={id} />}
        {place === "datasets" && !id && (
          <Records
            path="/api/datasets"
            title="Synthetic datasets"
            links={{ id: "datasets", run: "review" }}
            empty={
              <>
                No datasets yet. Generate one from a run with <code>datafoundry generate &lt;run-id&gt;</code>.
              </>
            }
          />
        )}
        {place === "investigations" && id && <InvestigationDetail key={id} id={id} />}
        {place === "investigations" && !id && (
          <Records
            path="/api/investigations"
            title="Investigations"
            links={{ id: "investigations" }}
            empty={
              <>
                No Investigations yet. Ingest a pipeline's events and run{" "}
                <code>datafoundry autopsy investigate &lt;workflow-run-id&gt;</code>.
              </>
            }
          />
        )}
        {place === "contracts" && <Contracts runId={id} />}
        {place === "plans" && id && <PlanDetail key={id} id={id} />}
        {place === "plan-runs" && id && <PlanRunDetail key={id} id={id} />}
        {tab === "plans" && !id && (
          <>
            <IntentForm />
            <Records
              path="/api/plans"
              title="Plans"
              links={{ id: "plans", source: "sources" }}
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
              links={{ id: "plan-runs", plan: "plans" }}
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
