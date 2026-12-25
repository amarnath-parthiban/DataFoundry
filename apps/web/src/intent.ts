// What the Intent form asks for, and the written form (ticket 404) of it. Nothing here decides
// whether an Intent is valid: `datafoundry intent compile` does, with the only validator.

export type Catalog = {
  name: string;
  snapshot_id: string | null;
  refusal: string | null;
  tables: { qualified_name: string; columns: { name: string; family: string }[] }[];
  /** null when no completed AnalysisRun says which Relationships may be used. */
  joins: { child_table: string; child_columns: string[]; parent_table: string; parent_columns: string[] }[] | null;
};
type Join = NonNullable<Catalog["joins"]>[number];

/** A column of the joined rows. `from` is 0 for the start table and n for the nth join. */
export type Column = { name: string; family: string; from: number };
export type Filter = { column: string; op: string; value: string };
export type Measure = { fn: string; column: string };
export type Ask = {
  table: string;
  /** Each join adds the parent of a table already here, so it never multiplies the rows. */
  joins: { from: number; join: Join }[];
  filters: Filter[];
  groups: string[];
  measures: Measure[];
};

/** At most this many joins, filters, groups and measures each: an Intent holds 50 Steps. */
export const MAX_PARTS = 10;

const NUMBERS = ["integer", "decimal", "float"];
const EMPTY: [string, string][] = [
  ["is null", "is empty"],
  ["is not null", "is not empty"],
];

/** The comparisons offered for a column, as [operator, words]. A date gets no "is": on a
 * timestamp it would match midnight only. */
export function operators(family: string): [string, string][] {
  if (NUMBERS.includes(family))
    return [["=", "is"], ["!=", "is not"], [">", "is more than"], [">=", "is at least"], ["<", "is less than"], ["<=", "is at most"], ...EMPTY];
  if (family === "text") return [["=", "is"], ["!=", "is not"], ...EMPTY];
  if (family === "temporal") return [[">=", "is on or after"], ["<", "is before"], ...EMPTY];
  if (family === "boolean") return [["= true", "is true"], ["= false", "is false"], ...EMPTY];
  return EMPTY;
}

export const takesValue = (op: string) => /^[<>!=]+$/.test(op);

export const FUNCTIONS: [string, string][] = [
  ["count", "Count the rows"],
  ["sum", "Sum of"],
  ["avg", "Average of"],
  ["min", "Smallest"],
  ["max", "Largest"],
];

export function fits(fn: string, family: string): boolean {
  return NUMBERS.includes(family) || ((fn === "min" || fn === "max") && ["text", "temporal"].includes(family));
}

/** `name`, or it with a number, so that it is none of `taken`. DuckDB ignores a name's case. */
function free(name: string, taken: string[]): string {
  const used = new Set(taken.map((t) => t.toLowerCase()));
  const base = name.slice(0, 120); // a column name holds 128 characters
  let found = base;
  for (let n = 2; used.has(found.toLowerCase()); n++) found = `${base}_${n}`;
  return found;
}

/** A YAML double-quoted scalar. JSON's escapes are a part of YAML's, which also needs these
 * characters escaped: it refuses them or reads them as line breaks. */
const quoted = (text: string) =>
  JSON.stringify(text).replace(
    /[\x7f-\x9f\u2028\u2029\ufeff]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`,
  );
const identifier = (name: string) => `"${name.replaceAll('"', '""')}"`;
const step = (name: string, op: string, fields: Record<string, string>) =>
  [`  - name: ${name}`, `    op: ${op}`, ...Object.entries(fields).map(([k, v]) => `    ${k}: ${v}`)].join("\n");

/** The columns of the joined rows, the Steps that join them and the last one's name. A column
 * whose name is taken is renamed to its table's name and its own. */
export function joined(catalog: Catalog, ask: Ask): { columns: Column[]; steps: string[]; last: string } {
  const of = (table: string) => catalog.tables.find((t) => t.qualified_name === table)?.columns ?? [];
  const columns: Column[] = of(ask.table).map((c) => ({ ...c, from: 0 }));
  // For each table here, what its own columns are called in the joined rows.
  const names = [new Map(columns.map((c) => [c.name, c.name]))];
  const steps = [step("start", "read", { table: quoted(ask.table) })];
  let last = "start";
  ask.joins.forEach(({ from, join }, i) => {
    const n = i + 1;
    const parent = of(join.parent_table);
    const left = join.child_columns.map((c) => names[from].get(c) ?? c);
    const own = new Map<string, string>();
    const renames: string[] = [];
    for (const { name, family } of parent) {
      own.set(name, name);
      if (left[join.parent_columns.indexOf(name)] === name) continue; // a join keeps one of the two
      const here = columns.map((c) => c.name);
      if (free(name, here) !== name) {
        const table = join.parent_table.slice(join.parent_table.lastIndexOf(".") + 1);
        const renamed = free(`${table}_${name}`, [...here, ...parent.map((c) => c.name)]);
        own.set(name, renamed);
        renames.push(`${quoted(name)}: ${quoted(renamed)}`);
      }
      columns.push({ name: own.get(name)!, family, from: n });
    }
    names.push(own);
    steps.push(step(`table_${n}`, "read", { table: quoted(join.parent_table) }));
    let right = `table_${n}`;
    if (renames.length) {
      steps.push(step(`renamed_${n}`, "rename", { input: right, columns: `{${renames.join(", ")}}` }));
      right = `renamed_${n}`;
    }
    const on = join.parent_columns.map((c, k) => `{left: ${quoted(left[k])}, right: ${quoted(own.get(c) ?? c)}}`);
    steps.push(step(`joined_${n}`, "join", { left: last, right, how: "left", on: `[${on.join(", ")}]` }));
    last = `joined_${n}`;
  });
  return { columns, steps, last };
}

/** The filter as an expression, or what it still needs. */
function condition({ column, op, value }: Filter, family: string): { where?: string; problem?: string } {
  const name = identifier(column);
  if (!takesValue(op)) return { where: `${name} ${op}` };
  if (NUMBERS.includes(family))
    return /^-?\d+(\.\d+)?$/.test(value.trim())
      ? { where: `${name} ${op} ${value.trim()}` }
      : { problem: `The filter on ${column} needs a number, such as 12 or 0.5.` };
  if (family === "temporal")
    return /^\d{4}-\d\d-\d\d$/.test(value)
      ? { where: `${name} ${op} DATE '${value}'` }
      : { problem: `The filter on ${column} needs a date.` };
  if (!value) return { problem: `The filter on ${column} needs a value.` };
  return { where: `${name} ${op} '${value.replaceAll("'", "''")}'` };
}

/** The Intent's text, or what the form still needs. */
export function write(catalog: Catalog, ask: Ask): { text?: string; problems: string[] } {
  const { columns, steps, last } = joined(catalog, ask);
  const problems: string[] = [];
  let input = last;
  ask.filters.forEach((filter, i) => {
    const { where, problem } = condition(filter, columns.find((c) => c.name === filter.column)?.family ?? "other");
    if (problem) problems.push(problem);
    else {
      steps.push(step(`filtered_${i + 1}`, "filter", { input, where: quoted(where!) }));
      input = `filtered_${i + 1}`;
    }
  });
  if (ask.groups.length && !ask.measures.length) problems.push("Add a measure: it says what to work out for each group.");
  if (ask.measures.length) {
    const taken = [...ask.groups];
    const measures = ask.measures.map(({ fn, column }) => {
      if (fn !== "count" && !column) problems.push("A measure needs a column.");
      const name = free(fn === "count" ? "row_count" : `${fn}_${column}`, taken);
      taken.push(name);
      return `\n      - {name: ${quoted(name)}, function: ${fn}${fn === "count" ? "" : `, column: ${quoted(column)}`}}`;
    });
    steps.push(step("measured", "aggregate", { input, group_by: `[${ask.groups.map(quoted).join(", ")}]`, measures: measures.join("") }));
    input = "measured";
  }
  steps.push(step("result", "report", { input, title: quoted(ask.table.slice(0, 200)) }));
  if (problems.length) return { problems };
  return { text: `schema_version: 1\nsource: ${quoted(catalog.name)}\nsteps:\n${steps.join("\n")}\n`, problems };
}
