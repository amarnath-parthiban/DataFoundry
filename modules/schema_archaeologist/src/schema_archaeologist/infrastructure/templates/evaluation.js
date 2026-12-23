"use strict";
// Schema Archaeologist evaluation page. Everything is built from the embedded JSON with
// textContent: benchmark, asset and column names are data, never markup.
(function () {
  const data = JSON.parse(document.getElementById("evaluation-data").textContent);
  const SVG = "http://www.w3.org/2000/svg";
  const NAMES = {
    adventureworks: "AdventureWorks", chinook: "Chinook", northwind: "Northwind",
    pagila: "Pagila", tpch: "TPC-H",
  };
  const SERIES = [
    { key: "model", name: "Schema Archaeologist", color: "var(--series-1)" },
    { key: "naming convention", name: "Naming-convention baseline", color: "var(--series-2)" },
    { key: "containment only", name: "Containment-only baseline", color: "var(--series-3)" },
  ];

  const $ = (id) => document.getElementById(id);
  const label = (name) => NAMES[name] || name;
  const fixed = (x, digits = 2) => (x === null || x === undefined ? "none" : x.toFixed(digits));
  const signed = (x) => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(3);
  const count = (n) => n.toLocaleString("en-US");
  const predicted = (s) => s.true_positives + s.false_positives;
  const precision = (s) => (predicted(s) ? fixed(s.precision) : "none selected");

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function svg(tag, attrs, text) {
    const node = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  // A bar from x0 to x1: 4px rounded at the data end, square at the baseline.
  function bar(x0, x1, y, h, color) {
    const w = Math.abs(x1 - x0);
    const r = Math.min(4, w / 2, h / 2);
    const left = x1 < x0;
    const a = Math.min(x0, x1);
    const b = Math.max(x0, x1);
    const d = left
      ? `M${b},${y} H${a + r} Q${a},${y} ${a},${y + r} V${y + h - r} Q${a},${y + h} ${a + r},${y + h} H${b} Z`
      : `M${a},${y} H${b - r} Q${b},${y} ${b},${y + r} V${y + h - r} Q${b},${y + h} ${b - r},${y + h} H${a} Z`;
    return svg("path", { d, fill: color, class: "mark" });
  }

  // One tooltip for the page; values lead, labels follow. It never holds the only copy of a
  // value: every chart has a table beside it.
  const tip = $("tooltip");
  function show(content, x, y) {
    tip.replaceChildren();
    tip.append(el("strong", {}, content.value));
    for (const row of content.rows) {
      const line = el("div", { class: "row" });
      if (row.color) {
        const key = el("span", { class: "key" });
        key.style.background = row.color;
        line.append(key);
      }
      line.append(document.createTextNode(row.text));
      tip.append(line);
    }
    tip.hidden = false;
    const { width, height } = tip.getBoundingClientRect();
    const left = Math.min(x + 14, window.innerWidth - width - 8);
    const top = y + height + 18 > window.innerHeight ? y - height - 10 : y + 14;
    tip.style.left = `${Math.max(8, left)}px`;
    tip.style.top = `${Math.max(8, top)}px`;
  }
  function hide() { tip.hidden = true; }
  function hover(node, content, name) {
    node.setAttribute("tabindex", "0");
    node.setAttribute("role", "img");
    node.setAttribute("aria-label", name);
    node.addEventListener("pointermove", (e) => show(content(), e.clientX, e.clientY));
    node.addEventListener("pointerleave", hide);
    node.addEventListener("focus", () => {
      const r = node.getBoundingClientRect();
      show(content(), r.right, r.top);
    });
    node.addEventListener("blur", hide);
  }

  function table(id, head, rows, numeric) {
    const t = $(id);
    t.replaceChildren();
    const tr = el("tr");
    head.forEach((h, i) => tr.append(el("th", { scope: "col", class: numeric.includes(i) ? "num" : "" }, h)));
    const thead = el("thead");
    thead.append(tr);
    t.append(thead);
    const body = el("tbody");
    for (const row of rows) {
      const line = el("tr", row.pooled ? { class: "pooled" } : {});
      row.cells.forEach((c, i) => {
        const cell = el(i === 0 ? "th" : "td", i === 0 ? { scope: "row" } : {});
        if (numeric.includes(i)) cell.className = "num";
        if (c instanceof Node) cell.append(c); else cell.textContent = c;
        line.append(cell);
      });
      body.append(line);
    }
    t.append(body);
  }

  // ---- Header -------------------------------------------------------------------------
  const checks = data.pass_bar;
  const missed = checks.filter((c) => !c.passed).length;
  $("verdict").textContent = data.passed
    ? "The pass bar is met."
    : `The pass bar is missed on ${missed} of ${checks.length} checks.`;
  const engines = [...new Set(data.databases.map((d) => d.engine))].join(" and ");
  const started = new Date(data.started_at);
  $("summary").textContent =
    `${data.databases.length} databases on ${engines}, algorithm ${data.algorithm_version}, ` +
    `run on ${started.toISOString().slice(0, 10)}. Pooled Relationship precision ` +
    `${fixed(data.pooled_relationships.precision)} and recall ${fixed(data.pooled_relationships.recall)}; ` +
    `Key recall ${fixed(data.pooled_keys.recall)}.`;
  document.title = `${data.passed ? "Pass bar met" : "Pass bar missed"}: evaluation ${data.id.slice(0, 8)}`;

  // ---- Pass bar ---------------------------------------------------------------------
  const ICON = {
    pass: "M3.5 8.5l3 3 6-7",
    miss: "M4 4l8 8M12 4l-8 8",
  };
  function statusChip(passed) {
    const chip = el("span", { class: `status ${passed ? "pass" : "miss"}` });
    const icon = svg("svg", { width: 16, height: 16, viewBox: "0 0 16 16", "aria-hidden": "true" });
    icon.append(svg("path", {
      d: passed ? ICON.pass : ICON.miss, fill: "none", stroke: "currentColor",
      "stroke-width": 2.2, "stroke-linecap": "round", "stroke-linejoin": "round",
    }));
    chip.append(icon, document.createTextNode(passed ? "Pass" : "Missed"));
    return chip;
  }
  function barText(c) {
    if (c.at_most) return `bar: at most ${fixed(c.threshold, 3)}`;
    if (c.name.startsWith("Relationship F1 beats")) return `bar: above ${fixed(c.threshold, 3)}`;
    return `bar: at least ${fixed(c.threshold, 3)}`;
  }
  const list = $("pass-bar");
  const gauges = [];
  for (const c of checks) {
    const item = el("li", { class: "check" });
    const value = el("span", { class: "check-value" });
    value.append(el("strong", {}, fixed(c.actual, 3)), el("span", {}, barText(c)));
    const sure = (data.decisions || []).find((d) => d.name === c.name);
    if (sure) value.append(el("span", {},
      `95% interval ${fixed(sure.low, 2)} to ${fixed(sure.high, 2)} over ${sure.units}: ${sure.decision}`));
    const gauge = el("div", { class: "gauge-cell" });
    item.append(statusChip(c.passed), el("span", { class: "check-name" }, c.name), gauge, value);
    list.append(item);
    gauges.push([gauge, c]);
  }
  function drawGauges() {
    for (const [cell, c] of gauges) {
      const w = Math.max(80, cell.clientWidth);
      const x = (v) => Math.max(0, Math.min(1, v)) * w;
      const g = svg("svg", { class: "gauge", width: w, height: 26, "aria-hidden": "true" });
      g.append(svg("rect", { x: 0, y: 10, width: w, height: 6, rx: 3, fill: "var(--grid)" }));
      if (c.actual > 0) g.append(bar(0, Math.max(x(c.actual), 2), 10, 6, c.passed ? "var(--good)" : "var(--critical)"));
      g.append(svg("line", { x1: x(c.threshold), x2: x(c.threshold), y1: 3, y2: 23, stroke: "var(--ink)", "stroke-width": 2 }));
      cell.replaceChildren(g);
    }
  }

  // ---- Per database -----------------------------------------------------------------
  const rows = data.databases.map((d) => ({
    name: label(d.database), model: d.relationships, ...d.baselines,
  }));
  rows.push({ name: "Pooled", model: data.pooled_relationships, ...data.pooled_baselines, pooled: true });

  const legend = (id, items, dot) => {
    const box = $(id);
    box.replaceChildren();
    for (const s of items) {
      const swatch = el("i", dot ? { class: "dot" } : {});
      swatch.style.background = s.color;
      const item = el("span");
      item.append(swatch, document.createTextNode(s.name));
      box.append(item);
    }
  };
  legend("db-legend", SERIES);

  function axisX(g, x, top, bottom, ticks, format) {
    const grid = svg("g", { class: "grid" });
    const axis = svg("g", { class: "axis" });
    for (const t of ticks) {
      grid.append(svg("line", { x1: x(t), x2: x(t), y1: top, y2: bottom }));
      axis.append(svg("text", { x: x(t), y: top - 6, "text-anchor": "middle" }, format(t)));
    }
    g.append(grid, axis);
  }
  const QUARTERS = [0, 0.25, 0.5, 0.75, 1];
  const tick = (t) => (t === 0 || t === 1 ? String(t) : t.toFixed(2));

  function drawDatabases() {
    const box = $("db-chart");
    const width = box.clientWidth - 32;
    const labelW = width < 520 ? 96 : 140;
    const right = 44;
    const barH = 10, gap = 2, band = 3 * barH + 2 * gap + 18;
    const top = 22;
    const height = top + rows.length * band;
    const x = (v) => labelW + v * (width - labelW - right);
    const g = svg("svg", { width, height, role: "group", "aria-label": "Relationship F1 by database, model against both baselines. The table below has every value." });
    axisX(g, x, top, height, QUARTERS, tick);
    rows.forEach((row, i) => {
      const y0 = top + i * band + 9;
      g.append(svg("text", { x: 0, y: y0 + band / 2 - 5, class: row.pooled ? "label-strong" : "" }, row.name));
      SERIES.forEach((s, j) => {
        const score = row[s.key];
        const y = y0 + j * (barH + gap);
        const mark = svg("g");
        mark.append(svg("rect", { x: labelW, y: y - 1, width: width - labelW, height: barH + 2, fill: "transparent", class: "hit" }));
        if (score.f1 > 0) mark.append(bar(x(0), x(score.f1), y, barH, s.color));
        g.append(mark);
        hover(mark, () => ({
          value: fixed(score.f1),
          rows: [
            { color: s.color, text: `${s.name}, ${row.name}` },
            { text: `precision ${precision(score)}, recall ${fixed(score.recall)}` },
          ],
        }), `${s.name}, ${row.name}: F1 ${fixed(score.f1)}`);
        if (j === 0) g.append(svg("text", { x: x(score.f1) + 6, y: y + barH - 1, class: "value" }, fixed(score.f1)));
      });
    });
    g.append(svg("line", { x1: x(0), x2: x(0), y1: top, y2: height, class: "baseline" }));
    box.replaceChildren(g);
  }
  table(
    "db-table",
    ["Database", "Key precision", "Key recall", "Relationship precision", "Relationship recall", "Relationship F1", "Naming F1", "Containment F1", "Neutral", "Latency"],
    [
      ...data.databases.map((d) => ({
        cells: [label(d.database), precision(d.keys), fixed(d.keys.recall), precision(d.relationships),
          fixed(d.relationships.recall), fixed(d.relationships.f1), fixed(d.baselines["naming convention"].f1),
          fixed(d.baselines["containment only"].f1), String(d.relationships.neutral), `${(d.latency_ms / 1000).toFixed(1)} s`],
      })),
      {
        pooled: true,
        cells: ["Pooled", precision(data.pooled_keys), fixed(data.pooled_keys.recall), precision(data.pooled_relationships),
          fixed(data.pooled_relationships.recall), fixed(data.pooled_relationships.f1),
          fixed(data.pooled_baselines["naming convention"].f1), fixed(data.pooled_baselines["containment only"].f1),
          String(data.pooled_relationships.neutral), ""],
      },
    ],
    [1, 2, 3, 4, 5, 6, 7, 8, 9],
  );

  // ---- Recall among shown claims (records from before undecided claims have none) ------
  (function shownTable() {
    const pooled = data.shown_recall || [];
    if (!pooled.length) { $("shown-section").hidden = true; return; }
    const kind = (name) => pooled.find((r) => r.kind === name);
    const cell = (value, [low, high]) => `${fixed(value)} (${fixed(low, 2)} to ${fixed(high, 2)})`;
    const keys = kind("Key"), links = kind("Relationship");
    table("shown-table", ["Database", "Relationships selected", "Relationships shown", "Keys selected", "Keys shown", "Undecided claims"], [
      ...data.databases.map((d) => ({ cells: [label(d.database), fixed(d.relationships.recall),
        fixed(d.shown_relationships.recall), fixed(d.keys.recall), fixed(d.shown_keys.recall), String(d.undecided)] })),
      { pooled: true, cells: ["Pooled", cell(links.selected, links.selected_interval), cell(links.shown, links.shown_interval),
        cell(keys.selected, keys.selected_interval), cell(keys.shown, keys.shown_interval),
        String(data.databases.reduce((n, d) => n + d.undecided, 0))] },
    ], [1, 2, 3, 4, 5]);
  })();

  // ---- Calibration ------------------------------------------------------------------
  const cal = data.calibration;
  $("cal-lede").textContent =
    `ECE ${fixed(cal.ece, 3)} and Brier score ${fixed(cal.brier, 3)}, over ${count(cal.count)} scored ` +
    "Relationship candidates in the held-out folds. A dot on the diagonal is perfectly calibrated; " +
    "its area follows how many candidates the bin holds.";
  if (cal.middle_ece != null) {
    $("cal-lede").textContent += ` Most candidates score near 0, and a scorer that always answers 0 ` +
      `would have an ECE of ${fixed(cal.zero_scorer_ece, 3)}. Among the ${count(cal.middle_count)} ` +
      `scored from 0.1 to 0.9 the ECE is ${fixed(cal.middle_ece, 3)}.`;
  }
  const bins = cal.bins.filter((b) => b.count > 0);
  function drawCalibration() {
    const box = $("cal-chart");
    const size = Math.min(box.clientWidth - 32, 388);
    const m = { left: 60, right: 12, top: 22, bottom: 40 };
    const inner = size - m.left - m.right;
    const x = (v) => m.left + v * inner;
    const y = (v) => m.top + (1 - v) * inner;
    const g = svg("svg", { width: size, height: m.top + inner + m.bottom, role: "group", "aria-label": "Reliability plot: share of candidates that are true against mean confidence, per bin. The table beside it has every value." });
    const grid = svg("g", { class: "grid" });
    const axis = svg("g", { class: "axis" });
    for (const t of QUARTERS) {
      grid.append(svg("line", { x1: x(t), x2: x(t), y1: y(0), y2: y(1) }));
      grid.append(svg("line", { x1: x(0), x2: x(1), y1: y(t), y2: y(t) }));
      axis.append(svg("text", { x: x(t), y: y(0) + 16, "text-anchor": "middle" }, tick(t)));
      axis.append(svg("text", { x: x(0) - 8, y: y(t) + 4, "text-anchor": "end" }, tick(t)));
    }
    g.append(grid, axis);
    g.append(svg("line", { x1: x(0), y1: y(0), x2: x(1), y2: y(1), stroke: "var(--muted)", "stroke-width": 1 }));
    g.append(svg("text", { x: x(0.5), y: y(0) + 34, "text-anchor": "middle" }, "Mean confidence"));
    g.append(svg("text", { x: 10, y: y(0.5), "text-anchor": "middle", transform: `rotate(-90 10 ${y(0.5)})` }, "Share that is true"));
    if (bins.length > 1) {
      g.append(svg("polyline", {
        points: bins.map((b) => `${x(b.mean_confidence)},${y(b.positive_rate)}`).join(" "),
        fill: "none", stroke: "var(--series-1)", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round",
      }));
    }
    const most = Math.max(...bins.map((b) => b.count));
    for (const b of bins) {
      const r = 4 + 8 * Math.sqrt(b.count / most);
      const dot = svg("g");
      dot.append(svg("circle", { cx: x(b.mean_confidence), cy: y(b.positive_rate), r: Math.max(12, r + 4), fill: "transparent", class: "hit" }));
      dot.append(svg("circle", { cx: x(b.mean_confidence), cy: y(b.positive_rate), r, fill: "var(--series-1)", stroke: "var(--surface)", "stroke-width": 2, class: "mark" }));
      g.append(dot);
      hover(dot, () => ({
        value: `${fixed(b.positive_rate)} true`,
        rows: [
          { color: "var(--series-1)", text: `confidence ${fixed(b.lower, 1)} to ${fixed(b.upper, 1)}, mean ${fixed(b.mean_confidence)}` },
          { text: `${count(b.count)} candidates` },
        ],
      }), `Bin ${fixed(b.lower, 1)} to ${fixed(b.upper, 1)}: mean confidence ${fixed(b.mean_confidence)}, share true ${fixed(b.positive_rate)}, ${b.count} candidates`);
    }
    box.replaceChildren(g);
  }
  table(
    "cal-table",
    ["Confidence", "Candidates", "Mean confidence", "Share true"],
    cal.bins.map((b) => ({ cells: [`${fixed(b.lower, 1)} to ${fixed(b.upper, 1)}`, count(b.count), b.count ? fixed(b.mean_confidence) : "", b.count ? fixed(b.positive_rate) : ""] })),
    [1, 2, 3],
  );

  // ---- Failure classes --------------------------------------------------------------
  const groups = new Map();
  for (const d of data.databases) {
    for (const miss of d.misses) {
      const key = `${miss.claim}|${miss.error}|${miss.failure_class}`;
      if (!groups.has(key)) groups.set(key, { miss, counts: {} });
      const g = groups.get(key);
      g.counts[d.database] = (g.counts[d.database] || 0) + 1;
    }
  }
  const failures = [...groups.values()]
    .map((g) => ({ ...g, total: Object.values(g.counts).reduce((a, b) => a + b, 0) }))
    .sort((a, b) => b.total - a.total);
  const heaviest = Math.max(1, ...failures.flatMap((f) => Object.values(f.counts)));
  const heatCell = (n) => {
    const span = el("span", {}, n ? String(n) : "");
    return { node: span, n };
  };
  (function failureTable() {
    const t = $("fail-table");
    t.replaceChildren();
    const head = el("tr");
    for (const h of ["Claim", "Error", "Failure class", ...data.databases.map((d) => label(d.database)), "Total"]) {
      head.append(el("th", { scope: "col", class: ["Claim", "Error", "Failure class"].includes(h) ? "" : "num" }, h));
    }
    const thead = el("thead");
    thead.append(head);
    t.append(thead);
    const body = el("tbody");
    for (const f of failures) {
      const tr = el("tr");
      tr.append(el("th", { scope: "row" }, f.miss.claim === "key" ? "Key" : "Relationship"));
      tr.append(el("td", {}, f.miss.error), el("td", {}, f.miss.failure_class));
      for (const d of data.databases) {
        const { node, n } = heatCell(f.counts[d.database] || 0);
        const td = el("td", { class: "num" });
        if (n) td.style.background = `rgba(var(--heat), ${(0.08 + 0.5 * (n / heaviest)).toFixed(3)})`;
        td.append(node);
        tr.append(td);
      }
      tr.append(el("td", { class: "num" }, String(f.total)));
      body.append(tr);
    }
    t.append(body);
  })();

  // ---- Roles ------------------------------------------------------------------------
  (function roleTables() {
    const pooled = data.pooled_roles || {};
    const methods = Object.keys(pooled);
    if (!methods.length) { $("roles-section").hidden = true; return; }
    const roles = Object.keys(pooled[methods[0]]);
    const labelled = (s) => s.true_positives + s.false_negatives;
    const rows = roles.map((role) => ({ cells: [
      role, count(labelled(pooled[methods[0]][role])),
      ...methods.flatMap((m) => [precision(pooled[m][role]), fixed(pooled[m][role].recall)]),
    ] }));
    const right = (m) => roles.reduce((n, r) => n + pooled[m][r].true_positives, 0);
    const total = roles.reduce((n, r) => n + labelled(pooled[methods[0]][r]), 0);
    rows.push({ pooled: true, cells: [
      "All tables, labelled right", count(total),
      ...methods.flatMap((m) => [`${count(right(m))} of ${count(total)}`, ""]),
    ] });
    const head = ["Role", "Tables", ...methods.flatMap((m) => [`${m}: precision`, `${m}: recall`])];
    table("role-table", head, rows, head.map((_, i) => i).filter((i) => i > 0));
    const misses = data.databases.flatMap((d) => (d.role_misses || []).map((m) => ({ cells: [
      m.asset, label(d.database), m.expected, m.predicted || "none",
    ] })));
    table("role-miss-table", ["Table", "Database", "Labelled", "Rules said"], misses, []);
  })();

  // ---- Dirty variants ---------------------------------------------------------------
  const describe = (r) => `${r.from_asset} (${r.from_columns.join(", ")}) -> ${r.to_asset} (${r.to_columns.join(", ")})`;
  const clean = Object.fromEntries(data.databases.map((d) => [d.database, d.relationships]));
  const DIRTY = [
    { name: "Clean", color: "var(--series-1)" },
    { name: "Dirty", color: "var(--series-2)" },
  ];
  if (!data.dirty.length) {
    $("dirty-lede").textContent = "This run has no dirty variants: they are built on PostgreSQL only.";
    for (const id of ["dirty-legend", "dirty-chart", "dirty-table", "dirty-kinds-title", "dirty-kinds-lede", "dirty-kinds-table"]) $(id).hidden = true;
  } else {
    const o = data.pooled_orphan_findings;
    const dc = data.pooled_dead_column_findings;
    const reported = data.dirty.filter((d) => d.violated_declaration_found).length;
    $("dirty-lede").textContent =
      "Each database's dirty variant has orphaned values in 1–5% of the rows under a recorded " +
      "subset of its true Relationships, one declaration that the data violates, and one column " +
      "outside every true Key and Relationship overwritten with a single value. The fold model " +
      "that scored the clean copy scores it. Orphaned-values Findings, pooled: precision " +
      `${precision(o)}, recall ${fixed(o.recall)} (${o.true_positives} of ${o.true_positives + o.false_negatives}). ` +
      `Dead-column Findings, pooled: precision ${precision(dc)}, recall ${fixed(dc.recall)} ` +
      `(${dc.true_positives} of ${dc.true_positives + dc.false_negatives}; ${dc.neutral} already dead on the clean copy, neutral). ` +
      `Violated declarations reported: ${reported} of ${data.dirty.length}.`;
    legend("dirty-legend", DIRTY, true);
    table(
      "dirty-table",
      ["Database", "Orphaned", "Violated declaration", "Dirty precision", "Dirty recall", "Orphaned-values Findings", "Dead-column Findings", "Violation reported"],
      [
        ...data.dirty.map((d) => {
          const v = d.manifest.violated;
          const found = el("span", { class: d.violated_declaration_found ? "yes" : "no" }, d.violated_declaration_found ? "Yes" : "No");
          return {
            cells: [label(d.database), String(d.manifest.orphaned.length),
              el("span", { class: "subject" }, v ? `${describe(v.relationship)}, ${v.rows} of ${count(v.non_null)} rows` : "none"),
              precision(d.relationships), fixed(d.relationships.recall),
              `${precision(d.orphan_findings)} / ${fixed(d.orphan_findings.recall)}`,
              `${precision(d.dead_column_findings)} / ${fixed(d.dead_column_findings.recall)}`, found],
          };
        }),
        {
          pooled: true,
          cells: ["Pooled", String(data.dirty.reduce((a, d) => a + d.manifest.orphaned.length, 0)), "",
            precision(data.pooled_dirty_relationships), fixed(data.pooled_dirty_relationships.recall),
            `${precision(o)} / ${fixed(o.recall)}`, `${precision(dc)} / ${fixed(dc.recall)}`,
            `${reported} of ${data.dirty.length}`],
        },
      ],
      [1, 3, 4, 5, 6],
    );
    const KINDS = [
      ["suspicious_declared_link", "Suspicious declared link"],
      ["duplicated_attribute", "Duplicated attribute"],
      ["history_gap_or_overlap", "History gap or overlap"],
      ["denormalized_columns", "Denormalized columns"],
    ];
    const cellFor = (s) => (s ? `${precision(s)} / ${fixed(s.recall)}` : "n/a");
    $("dirty-kinds-lede").textContent =
      "One fault of each kind is injected where the benchmark allows it: a declared link that fewer " +
      "than half its values match, a parent column copied into a child, a new table of intervals with " +
      "one overlap and one gap, and a column fixed by another. Each cell is precision / recall. A " +
      "Finding that the clean copy has too is neutral and counted in neither.";
    table(
      "dirty-kinds-table",
      ["Database", ...KINDS.map((k) => k[1])],
      [
        ...data.dirty.map((d) => ({ cells: [label(d.database), ...KINDS.map(([k]) => cellFor(d.finding_kinds[k]))] })),
        { pooled: true, cells: ["Pooled", ...KINDS.map(([k]) => cellFor(data.pooled_finding_kinds[k]))] },
      ],
      [1, 2, 3, 4],
    );
  }
  function drawDirty() {
    if (!data.dirty.length) return;
    const items = data.dirty.map((d) => ({ name: label(d.database), clean: clean[d.database].recall, dirty: d.relationships.recall }));
    items.push({ name: "Pooled", clean: data.pooled_relationships.recall, dirty: data.pooled_dirty_relationships.recall, pooled: true });
    const box = $("dirty-chart");
    const width = box.clientWidth - 32;
    const labelW = width < 520 ? 96 : 140;
    const band = 30, top = 22;
    const height = top + items.length * band + 4;
    const x = (v) => labelW + v * (width - labelW - 44);
    const g = svg("svg", { width, height, role: "group", "aria-label": "Relationship recall on each clean database and its dirty variant. The table below has every value." });
    axisX(g, x, top, height, QUARTERS, tick);
    items.forEach((item, i) => {
      const y = top + i * band + band / 2;
      g.append(svg("text", { x: 0, y: y + 4, class: item.pooled ? "label-strong" : "" }, item.name));
      g.append(svg("line", { x1: x(item.clean), x2: x(item.dirty), y1: y, y2: y, stroke: "var(--baseline)", "stroke-width": 2 }));
      [["Clean", item.clean, DIRTY[0].color], ["Dirty", item.dirty, DIRTY[1].color]].forEach(([which, v, color]) => {
        const dot = svg("g");
        dot.append(svg("circle", { cx: x(v), cy: y, r: 12, fill: "transparent", class: "hit" }));
        dot.append(svg("circle", { cx: x(v), cy: y, r: 5, fill: color, stroke: "var(--surface)", "stroke-width": 2, class: "mark" }));
        g.append(dot);
        hover(dot, () => ({ value: fixed(v), rows: [{ color, text: `${which} Relationship recall, ${item.name}` }] }), `${item.name}, ${which.toLowerCase()} recall ${fixed(v)}`);
      });
      // The dirty value sits beside the dirty dot, on the side away from the clean one.
      const left = item.dirty < item.clean && x(item.dirty) - labelW > 80;
      g.append(svg("text", {
        x: left ? x(item.dirty) - 12 : x(Math.max(item.clean, item.dirty)) + 12,
        y: y + 4, "text-anchor": left ? "end" : "start", class: "value",
      }, `${fixed(item.dirty)} dirty`));
    });
    box.replaceChildren(g);
  }

  // ---- Ablation ---------------------------------------------------------------------
  const ABLATION = [
    { name: "F1 falls without it", color: "var(--pole-cool)" },
    { name: "F1 rises without it", color: "var(--pole-warm)" },
  ];
  const ablation = [...data.ablation].sort((a, b) => a.delta_relationship_f1 - b.delta_relationship_f1);
  if (!ablation.length) {
    $("abl-lede").textContent = "This run skipped the ablation.";
    for (const id of ["abl-legend", "abl-chart", "abl-table"]) $(id).hidden = true;
  } else {
    $("abl-lede").textContent =
      "Every fold refit with one feature left out. With every feature, pooled Relationship F1 is " +
      `${fixed(data.pooled_relationships.f1, 3)} and ECE ${fixed(cal.ece, 3)}. A bar to the left means ` +
      "F1 falls without the feature, so the feature helps.";
    legend("abl-legend", ABLATION);
    table(
      "abl-table",
      ["Feature", "Model", "Relationship F1", "Change", "ECE", "Change"],
      ablation.map((a) => ({
        cells: [el("code", {}, a.feature), a.model === "key" ? "Key" : "Relationship", fixed(a.relationship_f1, 3),
          signed(a.delta_relationship_f1), fixed(a.ece, 3), signed(a.delta_ece)],
      })),
      [2, 3, 4, 5],
    );
  }
  function drawAblation() {
    if (!ablation.length) return;
    const box = $("abl-chart");
    const width = box.clientWidth - 32;
    const labelW = width < 520 ? 150 : 210;
    const barH = 12, band = 24, top = 22;
    const height = top + ablation.length * band + 4;
    const extent = Math.max(0.02, ...ablation.map((a) => Math.abs(a.delta_relationship_f1)));
    const span = Math.ceil(extent * 20) / 20;
    const x = (v) => labelW + 44 + ((v + span) / (2 * span)) * (width - labelW - 88);
    const g = svg("svg", { width, height, role: "group", "aria-label": "Change in pooled Relationship F1 with each feature left out. The table below has every value." });
    const ticks = [-span, -span / 2, 0, span / 2, span];
    axisX(g, x, top, height, ticks, (t) => (t === 0 ? "0" : signed(t).replace(/0+$/, "").replace(/\.$/, "")));
    ablation.forEach((a, i) => {
      const y = top + i * band + (band - barH) / 2;
      const name = svg("text", { x: 0, y: y + barH - 2 });
      name.append(svg("tspan", { class: "label-strong" }, a.feature), svg("tspan", { dx: 6, class: "" }, a.model === "key" ? "Key" : ""));
      g.append(name);
      const d = a.delta_relationship_f1;
      const color = d < 0 ? ABLATION[0].color : ABLATION[1].color;
      const mark = svg("g");
      mark.append(svg("rect", { x: labelW, y: y - 5, width: width - labelW, height: barH + 10, fill: "transparent", class: "hit" }));
      if (Math.abs(x(d) - x(0)) >= 1) mark.append(bar(x(0), x(d), y, barH, color));
      g.append(mark);
      hover(mark, () => ({
        value: signed(d),
        rows: [
          { color, text: `F1 change without ${a.feature}` },
          { text: `F1 ${fixed(a.relationship_f1, 3)}, ECE ${fixed(a.ece, 3)} (${signed(a.delta_ece)})` },
        ],
      }), `${a.feature}: F1 change ${signed(d)}, ECE change ${signed(a.delta_ece)}`);
      if (Math.abs(d) >= 0.005) {
        g.append(svg("text", { x: d < 0 ? x(d) - 6 : x(d) + 6, y: y + barH - 2, "text-anchor": d < 0 ? "end" : "start", class: "value" }, signed(d)));
      }
    });
    g.append(svg("line", { x1: x(0), x2: x(0), y1: top, y2: height, class: "baseline" }));
    box.replaceChildren(g);
  }

  // ---- Models and run record --------------------------------------------------------
  const weights = (m) => Object.entries(m.relationships.weights)
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 3)
    .map(([k, v]) => `${k} ${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)}`).join(", ");
  const models = Object.entries(data.fold_models).map(([db, m]) => ({
    cells: [`Scores ${label(db)}`, m.version, m.trained_on.map((t) => label(t.database)).join(", "), weights(m)],
  }));
  if (data.model) {
    models.push({ pooled: true, cells: ["Every database (ships)", data.model.version, data.model.trained_on.map((t) => label(t.database)).join(", "), weights(data.model)] });
  }
  table("fold-table", ["Model", "Version", "Trained on", "Largest Relationship weights"], models, []);

  const record = $("record");
  const config = data.config;
  for (const [k, v] of [
    ["Report", data.id], ["Trace ID", data.trace_id], ["Started", started.toISOString().replace("T", " ").slice(0, 19) + " UTC"],
    ["Algorithm version", data.algorithm_version],
    ["Code commit", data.code_commit ?? "not recorded"], ["Engines", engines],
    ["Thresholds", `containment at least ${config.min_containment}, Key confidence ${config.min_key_confidence}, Relationship confidence ${config.min_relationship_confidence}, Keys up to ${config.max_key_width} columns`],
    ["Report schema", `version ${data.schema_version}`],
  ]) {
    record.append(el("dt", {}, k), el("dd", {}, String(v)));
  }

  // ---- Draw, and redraw when the layout changes --------------------------------------
  function draw() {
    drawGauges();
    drawDatabases();
    drawCalibration();
    drawDirty();
    drawAblation();
  }
  let pending = false;
  new ResizeObserver(() => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; draw(); });
  }).observe(document.querySelector("main"));
  draw();
})();
