// Schema Archaeologist run report. Every name in the data comes from the analyzed database,
// so text goes into the page with textContent only, never as HTML.
"use strict";
(function () {
  const data = JSON.parse(document.getElementById("run-data").textContent);
  const run = data.run;
  const claims = data.claims;
  const keys = claims.filter((c) => c.kind === "key").sort(byConfidence);
  const relationships = claims.filter((c) => c.kind === "relationship").sort(byConfidence);
  const findings = claims.filter((c) => c.kind === "finding");
  const roles = claims.filter((c) => c.kind === "role");
  // Kept apart from `claims` everywhere: the run did not select these.
  const undecided = [...(data.undecided || [])].sort(byConfidence);
  // The Verdict that counts for each claim, possibly made on an earlier run's claim.
  const verdicts = data.verdicts || {};
  // Who made each reject in run.config.verdict_ids, and when.
  const applied = data.applied_verdicts || {};
  // A model's plain-language account of a claim, only when it passed every check against the
  // claim's Evidence (ticket 018). A rejected one is never shown.
  const narration = run.metadata.narration || null;
  const narrations = {};
  (narration ? narration.claims : []).forEach((n) => { if (n.valid && n.text) narrations[n.claim_id] = n.text; });
  const SVG = "http://www.w3.org/2000/svg";

  function byConfidence(a, b) { return b.confidence - a.confidence; }

  // One schema prefix shared by every asset (SQLite's "main.") is noise; drop it for display.
  const assetNames = new Set(Object.keys(run.metadata.row_counts));
  [...claims, ...undecided].forEach((c) => {
    assetNames.add(c.asset || c.dependent_asset);
    if (c.referenced_asset) assetNames.add(c.referenced_asset);
  });
  assetNames.delete(undefined);
  const prefixes = new Set([...assetNames].map((a) => a.slice(0, a.lastIndexOf(".") + 1)));
  const prefix = prefixes.size === 1 ? [...prefixes][0] : "";
  const prefixPattern = prefix
    ? new RegExp("(^|[\\s(>])" + prefix.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "g")
    : null;
  const short = (name) => (prefix && name.startsWith(prefix) ? name.slice(prefix.length) : name);
  const shortText = (text) => (prefixPattern ? text.replace(prefixPattern, "$1") : text);

  // ---- small DOM helpers -------------------------------------------------------------
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (v === undefined || v === null || v === false) return;
      if (k === "class") node.className = v;
      else if (k === "on") Object.entries(v).forEach(([e, f]) => node.addEventListener(e, f));
      else node.setAttribute(k, v === true ? "" : v);
    });
    children.flat().forEach((child) => {
      if (child === null || child === undefined || child === false) return;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    });
    return node;
  }
  function svg(tag, attrs, ...children) {
    const node = document.createElementNS(SVG, tag);
    Object.entries(attrs || {}).forEach(([k, v]) => node.setAttribute(k, v));
    children.forEach((child) =>
      node.append(child instanceof Node ? child : document.createTextNode(String(child))));
    return node;
  }
  const code = (text) => el("code", {}, text);
  const two = (n) => n.toFixed(2);
  const signed = (n) => (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n).toFixed(2);
  const integer = (n) => Math.round(n).toLocaleString("en-US");
  const plural = (n, one, many) => `${integer(n)} ${n === 1 ? one : many || one + "s"}`;
  const cols = (columns) => columns.join(", ");
  const human = (name) => {
    const words = name.replace(/_/g, " ");
    return words.charAt(0).toUpperCase() + words.slice(1);
  };
  function utc(iso) {
    const d = new Date(iso);
    const date = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
    const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
    return `${date} at ${time} UTC`;
  }

  function describe(c) {
    if (c.kind === "key") return `${short(c.asset)} (${cols(c.columns)})`;
    if (c.kind === "role") return `${short(c.asset)}: ${c.role}`;
    if (c.kind === "relationship")
      return `${short(c.dependent_asset)} (${cols(c.dependent_columns)}) → ${short(c.referenced_asset)} (${cols(c.referenced_columns)})`;
    const target = c.referenced_asset ? ` → ${short(c.referenced_asset)} (${cols(c.referenced_columns)})` : "";
    return `${short(c.asset)}${c.columns.length ? ` (${cols(c.columns)})` : ""}${target}`;
  }
  const FINDING_LABELS = {
    orphaned_values: "Orphaned values",
    declared_key_violated: "A declared Key is violated",
    declared_relationship_violated: "A declared Relationship is violated",
    asset_without_key: "A table without a Key",
    dead_column: "A dead column",
    suspicious_declared_link: "A suspicious declared link",
    duplicated_attribute: "A duplicated attribute",
    history_gap_or_overlap: "A history with gaps or overlaps",
    denormalized_columns: "Denormalized columns",
  };
  const OBSERVATION_LABELS = {
    dependent_distinct: "Distinct dependent values",
    missing_distinct: "Distinct values with no match",
    row_count: "Rows",
    rows_with_null: "Rows with a null",
    distinct_count: "Distinct values",
    null_count: "Nulls",
    low_containment: "Low containment (1 if so)",
    type_mismatch: "Type mismatch (1 if so)",
    parent_repeated_rows: "Parent rows that repeat a value",
    joined_rows: "Joined rows",
    equal_rows: "Joined rows with equal values",
    interval_count: "Intervals",
    entity_count: "Entities",
    overlap_count: "Overlapping intervals",
    gap_count: "Intervals after a gap",
    determinant_distinct: "Distinct determinant values",
    dependent_count: "Columns it fixes",
    violating_rows: "Rows outside the dependency",
  };

  function verdictWord(v) { return v.decision === "accept" ? "Accepted" : "Rejected"; }
  function verdictText(v) {
    const where = v.run_id === run.id ? "in this run" : `in run ${v.run_id.slice(0, 8)}`;
    return `${verdictWord(v)} ${where} by ${v.decided_by} on ${utc(v.decided_at)}`
      + (v.note ? `: “${v.note}”` : ".");
  }

  // ---- tooltip -----------------------------------------------------------------------
  const tooltip = document.getElementById("tooltip");
  function showTip(x, y, value, label) {
    tooltip.replaceChildren(el("strong", {}, value), el("span", {}, label));
    tooltip.hidden = false;
    const box = tooltip.getBoundingClientRect();
    tooltip.style.left = Math.min(x + 14, window.innerWidth - box.width - 8) + "px";
    tooltip.style.top = Math.max(8, y - box.height - 10) + "px";
  }
  function hideTip() { tooltip.hidden = true; }
  function tipFor(node, value, label) {
    node.addEventListener("pointermove", (e) => showTip(e.clientX, e.clientY, value, label));
    node.addEventListener("pointerleave", hideTip);
    node.addEventListener("focus", () => {
      const r = node.getBoundingClientRect();
      showTip(r.left + r.width / 2, r.top, value, label);
    });
    node.addEventListener("blur", hideTip);
  }

  // ---- masthead ----------------------------------------------------------------------
  document.getElementById("source-name").textContent = data.source_name;
  const seconds = (new Date(run.finished_at) - new Date(run.started_at)) / 1000;
  const summary = document.getElementById("summary");
  summary.append(
    "Run ", code(run.id), ` ${run.status} on ${utc(run.started_at)} and took ${seconds.toFixed(1)} s. `,
  );
  if (run.status === "completed") {
    summary.append(
      "It inferred ", el("strong", {}, plural(keys.length, "Key")), " and ",
      el("strong", {}, plural(relationships.length, "Relationship")), ", and raised ",
      el("strong", {}, plural(findings.length, "Finding")), ", and labelled the role of ",
      el("strong", {}, plural(roles.length, "table")), ".",
    );
  } else {
    const failed = document.getElementById("status-failed");
    failed.hidden = false;
    failed.append("The run failed with ", code(run.error_class || "an error"), `: ${run.error_message || ""}`);
  }

  // ---- detail panel ------------------------------------------------------------------
  const detail = document.getElementById("detail");
  let selectedId = null;

  function contributionChart(c) {
    const model = c.kind === "key" ? run.config.model.keys : run.config.model.relationships;
    const rows = Object.entries(c.evidence.contributions)
      .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]) || a[0].localeCompare(b[0]));
    const W = 380, LABEL = 150, ROW = 26, TEXT = 38, H = rows.length * ROW + 8;
    const axis = LABEL + (W - LABEL) / 2;
    const half = (W - LABEL) / 2 - TEXT;
    const max = Math.max(...rows.map(([, v]) => Math.abs(v)), 1e-9);
    const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "group", "aria-label": "Each feature's contribution to the logit" });
    rows.forEach(([name, value], i) => {
      const y = 4 + i * ROW, mid = y + ROW / 2, len = (Math.abs(value) / max) * half;
      const feature = c.evidence.features[name];
      const row = svg("g", { class: "row", tabindex: "0", "aria-label": `${human(name)}: ${signed(value)}` });
      row.append(svg("rect", { class: "hit", x: 0, y, width: W, height: ROW, fill: "transparent", rx: 3 }));
      row.append(svg("text", { x: 4, y: mid + 4 }, human(name)));
      if (len >= 0.5) {
        const r = Math.min(4, len), top = mid - 6, bottom = mid + 6;
        const x1 = value > 0 ? axis + len : axis - len;
        const d = value > 0
          ? `M${axis},${top}H${x1 - r}Q${x1},${top} ${x1},${top + r}V${bottom - r}Q${x1},${bottom} ${x1 - r},${bottom}H${axis}Z`
          : `M${axis},${top}H${x1 + r}Q${x1},${top} ${x1},${top + r}V${bottom - r}Q${x1},${bottom} ${x1 + r},${bottom}H${axis}Z`;
        row.append(svg("path", { class: value > 0 ? "pos" : "neg", d }));
      }
      const tx = value >= 0 ? axis + len + 4 : axis - len - 4;
      row.append(svg("text", { class: "tick", x: tx, y: mid + 4, "text-anchor": value >= 0 ? "start" : "end" }, signed(value)));
      const weight = model.weights[name];
      tipFor(row, `${signed(value)} to the logit`,
        `${human(name)} is ${feature === undefined ? "n/a" : two(feature)}, weighted ${weight === undefined ? "n/a" : two(weight)}`);
      chart.append(row);
    });
    chart.append(svg("line", { class: "axis", x1: axis, x2: axis, y1: 0, y2: H }));
    const total = rows.reduce((s, [, v]) => s + v, 0);
    const logit = model.intercept + total;
    return el("div", { class: "contrib" }, chart,
      el("p", { class: "sum" },
        `The model starts from ${signed(model.intercept)}. The features add ${signed(total)}, `
        + `for a logit of ${signed(logit)} and a confidence of ${two(1 / (1 + Math.exp(-logit)))}.`));
  }

  function copyRow(text) {
    const input = el("input", { type: "text", readonly: true, value: text, "aria-label": "Command" });
    const button = el("button", { type: "button" }, "Copy");
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(text);
      } catch {
        input.select();
        document.execCommand("copy");
      }
      button.textContent = "Copied";
      setTimeout(() => { button.textContent = "Copy"; }, 1500);
    });
    return el("div", { class: "command" }, input, button);
  }

  function verdictCommands(c) {
    return [
      el("h4", {}, verdicts[c.id] ? "Record a new Verdict" : "Record a Verdict"),
      el("p", {}, "Run one of these where DataFoundry can reach the app database. The next report shows it."),
      el("div", { class: "commands" },
        copyRow(`datafoundry verdict accept ${c.id}`),
        copyRow(`datafoundry verdict reject ${c.id} --note "why it is wrong"`)),
    ];
  }

  function observations(c) {
    const entries = Object.entries(c.evidence.observations);
    if (!entries.length) return [];
    return [el("h4", {}, "Observed"), el("dl", { class: "facts" },
      entries.flatMap(([k, v]) => [el("dt", {}, OBSERVATION_LABELS[k] || human(k)), el("dd", {}, integer(v))]))];
  }

  // A role's rules read these features; they are statistics of the run, never source values.
  function roleFeatures(c) {
    return [el("h4", {}, "Why: the features the rules read"), el("dl", { class: "facts" },
      Object.entries(c.evidence.features).flatMap(([k, v]) =>
        [el("dt", {}, human(k)), el("dd", {}, Number.isInteger(v) ? integer(v) : two(v))]))];
  }

  function rivals(c) {
    const list = c.evidence.rivals;
    if (c.kind === "finding" || c.kind === "role") return [];
    const open = c.tier === "undecided";
    if (!list.length) return [el("h4", {}, "Rivals"), el("p", {}, "No other candidate competed for these columns.")];
    const threshold = c.kind === "key" ? run.config.min_key_confidence : run.config.min_relationship_confidence;
    return [
      el("h4", {}, open ? "Other candidates" : `Beat ${plural(list.length, "rival")}`),
      el("ul", { class: "rivals" }, list.map((r) => el("li", {},
        el("span", { class: "subject" }, shortText(r.subject)),
        el("span", { class: "why" }, r.original_confidence != null
          // A reject Verdict set it just below the threshold, so it was not selected (ticket 017).
          ? `Rejected by a Verdict: confidence ${two(r.original_confidence)}, lowered to just under ${two(threshold)}`
          : `Confidence ${two(r.confidence)}` + (r.lost_on ? `, lost most on ${human(r.lost_on).toLowerCase()}` : ""))))),
    ];
  }

  function showClaim(c, focus) {
    selectedId = c.id;
    const kind = c.tier === "undecided" ? `Undecided ${human(c.kind)}`
      : c.kind === "key" ? "Inferred Key" : c.kind === "relationship" ? "Inferred Relationship"
      : c.kind === "role" ? "Inferred role" : `Finding: ${FINDING_LABELS[c.finding] || human(c.finding)}`;
    const scored = c.kind === "key" || c.kind === "relationship";
    const declared = c.matches_declared === null || c.matches_declared === undefined ? null
      : el("span", { class: c.matches_declared ? "badge yes" : "badge" },
        c.matches_declared ? "Matches a declared constraint" : "Not declared in the database");
    detail.replaceChildren(...[
      el("p", { class: "kind" }, kind),
      el("h2", {}, describe(c)),
      c.message ? el("p", {}, shortText(c.message)) : null,
      c.reason ? el("p", {}, c.reason) : null,
      c.kind === "finding" && c.finding !== "orphaned_values" ? null
        : el("div", { class: "confidence-line" }, el("span", { class: "value" }, two(c.confidence)), el("span", { class: "of" }, "confidence")),
      declared,
      verdicts[c.id] ? el("p", { class: "verdict-note" }, verdictText(verdicts[c.id])) : null,
      narrations[c.id] ? [
        el("h4", {}, "In plain words"),
        el("p", {}, shortText(narrations[c.id])),
        el("p", { class: "sum" }, `Written by ${narration.model}; its numbers and identifier-like names were checked against the Evidence, its other words were not. The score, not this text, is the result.`),
      ] : null,
      scored ? el("h4", {}, "Why: each feature's push on the score") : null,
      scored ? contributionChart(c) : null,
      c.kind === "role" ? roleFeatures(c) : null,
      rivals(c),
      observations(c),
      verdictCommands(c),
      el("p", { class: "sum" }, "Claim ID ", code(c.id)),
    ].flat().filter(Boolean));
    document.querySelectorAll(".claims-table tbody tr").forEach((tr) =>
      tr.setAttribute("aria-selected", String(tr.dataset.id === c.id)));
    if (cy) {
      cy.elements().unselect();
      const edge = cy.getElementById(c.id);
      if (edge.nonempty()) edge.select();
    }
    if (focus) detail.focus({ preventScroll: false });
  }

  function showAsset(asset) {
    selectedId = null;
    const related = claims.filter((c) => c.asset === asset || c.dependent_asset === asset || c.referenced_asset === asset);
    detail.replaceChildren(
      el("p", { class: "kind" }, "Data asset"),
      el("h2", {}, short(asset)),
      el("p", {}, `${plural(run.metadata.row_counts[asset] || 0, "row")}.`),
      el("h4", {}, related.length ? "Claims about it" : "No claims about it"),
      el("ul", { class: "rivals" }, related.map((c) => el("li", {},
        el("button", { type: "button", class: "link", on: { click: () => showClaim(c, true) } }, describe(c)),
        el("span", { class: "why" }, c.kind === "finding" ? FINDING_LABELS[c.finding] : `${human(c.kind)}, confidence ${two(c.confidence)}`))))
    );
  }

  // ---- findings ----------------------------------------------------------------------
  const findingGroups = document.getElementById("findings");
  if (!findings.length) {
    findingGroups.append(el("ul", { class: "findings" }, el("li", { class: "none" }, el("span", { class: "label" }, "No Findings"),
      el("span", {}, "Every table has a Key, no Relationship has values without a match, and no column is dead."))));
  }
  // One list per kind, in FINDING_LABELS order, then any kind this page does not know.
  const findingKinds = [...new Set([...Object.keys(FINDING_LABELS), ...findings.map((f) => f.finding)])];
  findingKinds.forEach((kind) => {
    const group = findings.filter((f) => f.finding === kind);
    if (!group.length) return;
    findingGroups.append(
      el("h3", {}, `${FINDING_LABELS[kind] || human(kind)} (${group.length})`),
      el("ul", { class: "findings" }, ...group.map((f) => el("li", {},
        el("span", { class: "message" }, shortText(f.message)),
        verdicts[f.id] ? el("span", { class: "verdict-note" }, verdictText(verdicts[f.id])) : null,
        el("button", { type: "button", on: { click: () => showClaim(f, true) } }, "Show the Evidence")))));
  });

  // ---- claim tables ------------------------------------------------------------------
  function confidenceCell(c) {
    return el("td", { class: "num" }, two(c.confidence),
      el("span", { class: "meter", "aria-hidden": "true" }, el("span", { style: `width:${Math.round(c.confidence * 100)}%` })));
  }
  function fillTable(id, list, cells, empty) {
    const body = document.querySelector(`#${id} tbody`);
    if (!list.length) body.append(el("tr", { class: "empty-row" }, el("td", { colspan: 5 }, empty)));
    list.forEach((c) => {
      const [first, ...rest] = cells(c);
      const tr = el("tr", { "data-id": c.id, "aria-selected": "false" },
        el("td", {}, el("button", { type: "button", class: "link" }, first)), rest,
        confidenceCell(c), el("td", {}, c.matches_declared ? "Yes" : "No"),
        el("td", { title: verdicts[c.id] ? verdictText(verdicts[c.id]) : null },
          verdicts[c.id] ? verdictWord(verdicts[c.id]) : "Not reviewed"));
      tr.addEventListener("click", () => showClaim(c, false));
      tr.querySelector("button").addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); showClaim(c, true); }
      });
      body.append(tr);
    });
  }
  fillTable("relationships", relationships,
    (c) => [`${short(c.dependent_asset)} (${cols(c.dependent_columns)})`, el("td", {}, `${short(c.referenced_asset)} (${cols(c.referenced_columns)})`)],
    "No Relationships were inferred.");
  fillTable("keys", keys,
    (c) => [short(c.asset), el("td", {}, cols(c.columns))],
    "No Keys were inferred.");
  fillTable("roles", [...roles].sort((a, b) => a.asset.localeCompare(b.asset)),
    (c) => [short(c.asset), el("td", {}, c.role)],
    "No roles were labelled.");
  fillTable("undecided", undecided, (c) => [describe(c), el("td", {}, c.reason)],
    run.metadata.undecided ? "No candidate was left undecided." : "Not recorded for this run.");

  // ---- run facts and phase timings ---------------------------------------------------
  const model = run.config.model;
  const config = run.config;
  const totalRows = Object.values(run.metadata.row_counts).reduce((a, b) => a + b, 0);
  const facts = [
    ["Run ID", code(run.id)],
    ["Snapshot ID", code(run.snapshot_id)],
    ["Trace ID", code(run.metadata.trace_id)],
    ["Started", utc(run.started_at)],
    ["Algorithm version", run.algorithm_version],
    ["Code commit", code(run.metadata.code_commit ?? "not recorded")],
    ["Scoring model", `${model.version}, ${model.kind === "prior" ? "a hand-set prior" : "trained"}`],
    ["Trained on", model.trained_on.length
      ? model.trained_on.map((t) => t.database).join(", ")
      : "Nothing: its weights were set by hand"],
    ["Model file sha256", code(config.model_sha256)],
    ["Settings", `Keys of up to ${config.max_key_width} columns. Relationships need a containment of at least ${two(config.min_containment)}. Claims need a confidence of at least ${two(config.min_key_confidence)} for Keys and ${two(config.min_relationship_confidence)} for Relationships.`],
    // The reject Verdicts that kept a candidate from being selected in this run, with who
    // decided each and when (ticket 017). Their notes stay with the judged claims.
    ["Reject Verdicts applied", config.verdict_ids.length
      ? el("ul", {}, config.verdict_ids.map((id) => el("li", {}, code(id),
        applied[id] ? ` by ${applied[id].decided_by} on ${utc(applied[id].decided_at)}` : "")))
      : "None"],
    ["Data read", `${plural(totalRows, "row")} in ${plural(Object.keys(run.metadata.row_counts).length, "data asset")}`],
  ];
  if (narration) {
    facts.push(["Narration", `${narration.model} (digest ${narration.model_digest.slice(0, 12)}), prompt version ${narration.prompt_version}: `
      + `${Object.keys(narrations).length} of ${plural(narration.claims.length, "Relationship")} passed the checks and are shown`]);
  }
  document.getElementById("run-facts").append(...facts.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));

  (function phaseChart() {
    const phases = run.metadata.phases;
    const host = document.getElementById("phases");
    if (!phases.length) { host.append(el("p", {}, "No phase timings were recorded.")); return; }
    const W = 520, LABEL = 140, ROW = 26, TEXT = 64, H = phases.length * ROW + 4;
    const max = Math.max(...phases.map((p) => p.duration_ms), 1);
    const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "group", "aria-label": "Milliseconds per phase" });
    phases.forEach((p, i) => {
      const y = 2 + i * ROW, mid = y + ROW / 2, len = (p.duration_ms / max) * (W - LABEL - TEXT);
      const row = svg("g", { class: "row", tabindex: "0", "aria-label": `${p.name}: ${p.duration_ms} ms` });
      row.append(svg("rect", { x: 0, y, width: W, height: ROW, fill: "transparent" }));
      row.append(svg("text", { x: 0, y: mid + 4 }, human(p.name)));
      if (len >= 0.5) {
        const r = Math.min(4, len), x0 = LABEL, x1 = LABEL + len, top = mid - 6, bottom = mid + 6;
        row.append(svg("path", { class: "bar", d: `M${x0},${top}H${x1 - r}Q${x1},${top} ${x1},${top + r}V${bottom - r}Q${x1},${bottom} ${x1 - r},${bottom}H${x0}Z` }));
      }
      row.append(svg("text", { class: "value", x: LABEL + len + 6, y: mid + 4 }, `${integer(p.duration_ms)} ms`));
      tipFor(row, `${integer(p.duration_ms)} ms`, `${human(p.name)}: ${integer(p.count_in)} in, ${integer(p.count_out)} out`);
      chart.append(row);
    });
    chart.append(svg("line", { class: "axis", x1: LABEL, x2: LABEL, y1: 0, y2: H }));
    host.append(chart);
  })();

  // ---- graph -------------------------------------------------------------------------
  let cy = null;
  const threshold = document.getElementById("threshold");
  const thresholdValue = document.getElementById("threshold-value");
  const lowest = Math.min(config.min_key_confidence, config.min_relationship_confidence);
  threshold.min = String(Math.floor(lowest * 100) / 100);
  threshold.value = threshold.min;

  function token(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function graphStyle() {
    return [
      { selector: "node", style: {
        shape: "round-rectangle", "background-color": token("--surface"), "border-width": 1,
        "border-color": token("--muted"), label: "data(label)", color: token("--ink"),
        "font-family": token("--ui"), "font-size": 13, "text-wrap": "wrap", "text-valign": "center",
        "text-halign": "center", width: "label", height: "label", padding: "10px",
      } },
      { selector: "node[findings > 0]", style: { "border-color": token("--serious"), "border-width": 2 } },
      { selector: "node:selected", style: { "border-color": token("--selected"), "border-width": 2 } },
      { selector: "edge", style: {
        width: "mapData(confidence, 0.5, 1, 1.5, 4.5)", "line-color": token("--edge"),
        "target-arrow-color": token("--edge"), "target-arrow-shape": "triangle", "arrow-scale": 0.9,
        "curve-style": "bezier", "font-family": token("--ui"), "font-size": 11, color: token("--ink-2"),
        "text-background-color": token("--surface"), "text-background-opacity": 1, "text-background-padding": "2px",
        "text-rotation": "autorotate",
      } },
      { selector: "edge.hover, edge:selected", style: { label: "data(label)" } },
      { selector: "edge:selected", style: { "line-color": token("--selected"), "target-arrow-color": token("--selected"), "z-index": 10 } },
      { selector: ".below", style: { display: "none" } },
    ];
  }

  function applyThreshold() {
    const t = Number(threshold.value);
    thresholdValue.textContent = two(t);
    document.querySelectorAll("#claims .claims-table tbody tr[data-id]").forEach((tr) => {
      const c = claims.find((x) => x.id === tr.dataset.id);
      tr.classList.toggle("below", c.confidence < t);
    });
    if (cy) cy.edges().forEach((e) => { e.toggleClass("below", e.data("confidence") < t); });
  }
  threshold.addEventListener("input", applyThreshold);

  if (typeof window.cytoscape === "function" && assetNames.size) {
    const findingCount = {};
    findings.forEach((f) => { findingCount[f.asset] = (findingCount[f.asset] || 0) + 1; });
    const keyOf = {};
    keys.forEach((k) => { (keyOf[k.asset] = keyOf[k.asset] || []).push(cols(k.columns)); });
    const nodes = [...assetNames].sort().map((a) => {
      const role = roles.find((r) => r.asset === a);
      const lines = [short(a) + (role ? ` (${role.role})` : ""), plural(run.metadata.row_counts[a] || 0, "row")];
      if (keyOf[a]) lines.push(`Key: ${keyOf[a].join("; ")}`);
      if (findingCount[a]) lines.push(`! ${plural(findingCount[a], "Finding")}`);
      return { data: { id: a, label: lines.join("\n"), findings: findingCount[a] || 0 } };
    });
    const edges = relationships.map((r) => ({ data: {
      id: r.id, source: r.dependent_asset, target: r.referenced_asset, confidence: r.confidence,
      label: `${cols(r.dependent_columns)} → ${cols(r.referenced_columns)}`,
    } }));
    cy = window.cytoscape({
      container: document.getElementById("graph"),
      elements: { nodes, edges },
      style: graphStyle(),
      layout: { name: "circle" },
      wheelSensitivity: 0.3,
      minZoom: 0.2,
      maxZoom: 3,
      selectionType: "single",
      boxSelectionEnabled: false,
    });
    cy.layout({
      name: "cose", animate: false, randomize: false, nodeDimensionsIncludeLabels: true,
      idealEdgeLength: () => 100, nodeRepulsion: () => 9000, padding: 32, componentSpacing: 90,
    }).run();
    cy.on("tap", "edge", (e) => showClaim(claims.find((c) => c.id === e.target.id()), false));
    cy.on("tap", "node", (e) => showAsset(e.target.id()));
    cy.on("mouseover", "edge", (e) => {
      e.target.addClass("hover");
      const p = e.renderedPosition, box = cy.container().getBoundingClientRect();
      showTip(box.left + p.x, box.top + p.y, `Confidence ${two(e.target.data("confidence"))}`, e.target.data("label"));
    });
    cy.on("mouseout", "edge", (e) => { e.target.removeClass("hover"); hideTip(); });
    cy.on("mouseover", "node", (e) => {
      const p = e.renderedPosition, box = cy.container().getBoundingClientRect();
      showTip(box.left + p.x, box.top + p.y, short(e.target.id()), plural(run.metadata.row_counts[e.target.id()] || 0, "row"));
    });
    cy.on("mouseout", "node", hideTip);
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => cy.style(graphStyle()));
  } else {
    document.getElementById("graph").append(el("p", { class: "empty", style: "padding:16px" }, "There are no data assets to draw."));
  }
  applyThreshold();
  // Open the most confident Relationship so the panel shows what it is for.
  if (relationships.length) showClaim(relationships[0], false);
})();
