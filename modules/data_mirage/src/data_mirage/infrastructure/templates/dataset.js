// Data Mirage dataset report. Every name in the data comes from the source database,
// so text goes into the page with textContent only, never as HTML.
"use strict";
(function () {
  const data = JSON.parse(document.getElementById("dataset-data").textContent);
  const SVG = "http://www.w3.org/2000/svg";

  // One schema prefix shared by every table (SQLite's "main.") is noise; drop it for display.
  const prefixes = new Set(data.tables.map((t) => t.name.slice(0, t.name.lastIndexOf(".") + 1)));
  const prefix = prefixes.size === 1 ? [...prefixes][0] : "";
  const short = (name) => (prefix && name.startsWith(prefix) ? name.slice(prefix.length) : name);
  const shortText = (text) => (prefix ? text.split(prefix).join("") : text);

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (v === undefined || v === null || v === false) return;
      if (k === "class") node.className = v;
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
    children.forEach((child) => node.append(document.createTextNode(String(child))));
    return node;
  }
  const integer = (n) => Math.round(n).toLocaleString("en-US");
  const two = (n) => (n === null || n === undefined ? "—" : n.toFixed(2));
  const percent = (n) => (n === null || n === undefined ? "—" : (n * 100).toFixed(1) + "%");
  const plural = (n, one, many) => `${integer(n)} ${n === 1 ? one : many || one + "s"}`;
  const row = (cells) => el("tr", {}, cells);
  const td = (content, cls) => el("td", { class: cls }, content);
  function fill(id, rows) {
    document.querySelector(`#${id} tbody`).replaceChildren(...rows);
  }
  function score(value) {
    if (value === null || value === undefined) return td("—", "num muted");
    const bar = el("span", { class: "bar", "aria-hidden": "true" }, el("span"));
    bar.firstChild.style.width = `${Math.max(0, Math.min(1, value)) * 100}%`;
    return td(el("span", { class: "score" }, bar, two(value)), "num");
  }

  // ---- header ------------------------------------------------------------------------
  const rows = data.tables.reduce((sum, t) => sum + t.rows, 0);
  document.getElementById("source-name").textContent = data.data_source;
  document.getElementById("summary").textContent =
    `${plural(data.tables.length, "table")}, ${plural(rows, "row")}, ` +
    `${plural(data.relationships.length, "Relationship")}. Generated ${new Date(data.created_at).toLocaleString()}.`;
  const config = data.config;
  // Records before issue 57 have no scale: the source's row counts.
  const scale = config.scale ?? 1;
  const unscaled = Object.entries(config.table_rules || {})
    .filter(([, r]) => r.rule === "keep").map(([t, r]) => `${short(t)} (${r.reason.replace("_", " ")})`);
  const facts = [
    ["SyntheticDataset", data.id],
    ["AnalysisRun", data.analysis_run_id],
    ["Seed", config.seed],
    ["Scale", scale === 1 ? "the source's row counts"
      : `${scale} × the source's row counts; kept: ${unscaled.join(", ") || "none"}`],
    ["Data Mirage", data.data_mirage_version],
    ["Code commit", data.code_commit ?? "not recorded"],
    ["SQLite SHA-256", data.sha256],
    ["Held out for the audit", percent(config.holdout_share)],
    ["Trace ID", data.trace_id],
  ];
  const generator = config.generator ?? "gaussian_copula";
  const minRows = config.rare_label_min_rows;
  // Only the built-in generators drop every rare label; sdv keeps them (ADR 0011).
  if (generator === "gaussian_copula" || generator === "independent_marginals") {
    facts.splice(-1, 0, ["Rare labels", `seen in fewer than ${minRows} source rows are never generated`]);
  } else if (generator === "dp") {
    facts.splice(-1, 0, ["Rare values",
      `dropped when their noisy count is under ${minRows}; a rare one can survive`]);
  }
  if (config.epsilon != null) {  // the experimental dp generator (ADR 0013)
    facts.splice(3, 0, ["Privacy budget",
      `epsilon ${config.epsilon} per table (experimental), on the noisy value shares and rank` +
      ` correlations of the modelled columns. Value sets (labels and columns with at most` +
      ` ${config.categorical_max_distinct} distinct values), ranges, decimal places, row counts,` +
      ` keys, links and this record are not covered`]);
  }
  document.getElementById("facts").replaceChildren(
    ...facts.flatMap(([k, v]) => [el("dt", {}, k), el("dd", { class: "mono" }, v)]));

  // ---- layers ------------------------------------------------------------------------
  // A table's layer is one more than its deepest parent's. Capped, so a cycle still ends.
  const depth = Object.fromEntries(data.tables.map((t) => [t.name, 0]));
  const links = data.relationships.filter((r) => r.child !== r.parent && r.child in depth && r.parent in depth);
  for (let pass = 0; pass < data.tables.length; pass++) {
    links.forEach((r) => {
      depth[r.child] = Math.min(data.tables.length - 1, Math.max(depth[r.child], depth[r.parent] + 1));
    });
  }
  const layered = [...data.tables].sort((a, b) => depth[a.name] - depth[b.name]);
  const W = 180, H = 44, GX = 70, GY = 16;
  const slots = {};
  const place = {};
  layered.forEach((t) => {
    const d = depth[t.name];
    const y = (slots[d] = (slots[d] ?? -1) + 1);
    place[t.name] = { x: d * (W + GX) + 8, y: y * (H + GY) + 8 };
  });
  const width = Math.max(...Object.values(place).map((p) => p.x)) + W + 16;
  const height = Math.max(...Object.values(place).map((p) => p.y)) + H + 16;
  const graph = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}` });
  const marker = svg("marker", {
    id: "arrow", viewBox: "0 0 10 10", refX: 10, refY: 5, markerWidth: 7, markerHeight: 7,
    orient: "auto-start-reverse",
  });
  marker.append(svg("path", { d: "M0 0L10 5L0 10z", class: "arrow" }));
  const defs = svg("defs");
  defs.append(marker);
  graph.append(defs);
  links.forEach((r) => {
    const c = place[r.child], p = place[r.parent];
    const x1 = c.x, y1 = c.y + H / 2, x2 = p.x + W, y2 = p.y + H / 2;
    const bend = Math.max(30, Math.abs(x1 - x2) / 2);
    const path = svg("path", {
      class: "link", "marker-end": "url(#arrow)",
      d: `M${x1} ${y1}C${x1 - bend} ${y1} ${x2 + bend} ${y2} ${x2} ${y2}`,
    });
    path.append(svg("title", {}, shortText(`${r.child} → ${r.parent}`)));
    graph.append(path);
  });
  data.tables.forEach((t) => {
    const p = place[t.name];
    const node = svg("g", { class: "node", transform: `translate(${p.x} ${p.y})` });
    node.append(svg("rect", { width: W, height: H, rx: 5 }));
    const label = short(t.name);
    node.append(svg("text", { x: 10, y: 19 }, label.length > 24 ? label.slice(0, 23) + "…" : label));
    node.append(svg("text", { x: 10, y: 35, class: "rows" }, plural(t.rows, "row")));
    node.append(svg("title", {}, label));
    graph.append(node);
  });
  document.getElementById("graph").replaceChildren(graph);

  fill("tables", layered.map((t) => {
    const counts = {};
    Object.values(t.columns).forEach((m) => (counts[m] = (counts[m] || 0) + 1));
    const how = Object.entries(counts).map(([m, n]) => `${n} ${m.replace("_", " ")}`).join(", ");
    const why = Object.entries(t.reasons || {}).map(([c, r]) => `${c}: ${r}`).join("; ");
    return row([td(depth[t.name] + 1, "num"), td(short(t.name)), td(integer(t.rows), "num"), td(how), td(why)]);
  }));

  // ---- integrity ---------------------------------------------------------------------
  const broken = data.checks.filter((c) => c.violations);
  const checksSummary = document.getElementById("checks-summary");
  checksSummary.textContent = broken.length
    ? `${plural(broken.length, "check")} failed.`
    : `All ${plural(data.checks.length, "check")} passed: no duplicate Key and no orphaned value.`;
  checksSummary.className = broken.length ? "bad" : "ok";
  fill("checks", data.checks.map((c) => row([
    td(shortText(c.subject)),
    td(c.kind === "orphaned_values" ? "Orphaned values" : "Key violations"),
    td(integer(c.violations), c.violations ? "num bad" : "num"),
  ])));

  // ---- fidelity ----------------------------------------------------------------------
  // The baseline is null when the copy was made with --no-baseline; its cells are then empty.
  const copula = data.fidelity;
  const baseline = data.baseline_fidelity || { columns: [], pairs: [], relationships: [] };
  document.getElementById("no-baseline").hidden = data.baseline_fidelity !== null;
  const keyOf = (...parts) => JSON.stringify(parts);
  const baseColumns = new Map(baseline.columns.map((c) => [keyOf(c.table, c.column), c]));
  const metricName = {
    ks_complement: "1 − KS",
    tv_complement: "1 − total variation",
    correlation_similarity: "correlation",
    contingency_similarity: "contingency",
  };
  fill("columns", copula.columns.map((c) => {
    const b = baseColumns.get(keyOf(c.table, c.column));
    return row([td(short(c.table)), td(c.column), td(metricName[c.metric]),
      score(c.score), score(b && b.score), score(c.null_score)]);
  }));

  // Records written before issue 53 have no unique columns.
  const unique = copula.unique_columns || [];
  const baseUnique = new Map((baseline.unique_columns || []).map((u) => [keyOf(u.table, u.column), u.kept]));
  const kept = (k) => (k === undefined ? td("—", "muted") : td(k ? "Unique" : "Repeats", k ? "" : "bad"));
  document.getElementById("unique-summary").textContent = copula.unique_columns == null
    ? "This record was written before unique columns were measured."
    : unique.length
      ? `Kept unique: ${percent(copula.uniqueness_preserved)} by the copula`
        + (data.baseline_fidelity ? `, ${percent(baseline.uniqueness_preserved)} by the baseline.` : ".")
      : "No modelled column is unique in the source.";
  fill("unique", unique.map((u) => row([td(short(u.table)), td(u.column), kept(u.kept),
    kept(baseUnique.get(keyOf(u.table, u.column)))])));

  // Records written before issue 62 have neither date order nor seasonality.
  const orderOf = (o) => keyOf(o.relationship || o.table, ...o.columns);
  const orders = copula.date_orders || [];
  const baseOrders = new Map((baseline.date_orders || []).map((o) => [orderOf(o), o.violation_rate]));
  const rate = (value) => (value === null || value === undefined
    ? td("—", "num muted") : td(percent(value), value > 0 ? "num bad" : "num"));
  const unordered = orders.filter((o) => o.violation_rate > 0).length;
  document.getElementById("order-summary").textContent = copula.date_orders == null
    ? "This record was written before date order was measured."
    : orders.length
      ? `${plural(orders.length, "ordered pair")}, ${integer(unordered)} broken by the copy.`
      : "No two date columns are ordered in every fitted source row.";
  fill("orders", orders.map((o) => row([td(shortText(o.relationship || o.table)), td(o.columns[0]),
    td(o.columns[1]), rate(o.violation_rate), rate(baseOrders.get(orderOf(o)))])));

  const seasons = copula.seasonality || [];
  const baseSeasons = new Map((baseline.seasonality || []).map((s) => [keyOf(s.table, s.column), s]));
  document.getElementById("seasonality-summary").textContent = copula.seasonality == null
    ? "This record was written before seasonality was measured."
    : seasons.length ? "" : "No modelled date column.";
  fill("seasonality", seasons.map((s) => {
    const b = baseSeasons.get(keyOf(s.table, s.column));
    return row([td(short(s.table)), td(s.column), score(s.weekday_score), score(b && b.weekday_score),
      score(s.month_score), score(b && b.month_score)]);
  }));

  // A columns × columns grid. `value(a, b)` is a number or undefined; strength in [0, 1]
  // and sign pick the color.
  function heatmap(caption, columns, value) {
    const head = el("tr", {}, el("td"), columns.map((c) => el("th", { scope: "col" }, c)));
    const body = columns.map((a) => el("tr", {}, el("th", { scope: "row" }, a), columns.map((b) => {
      const v = a === b ? undefined : value(a, b);
      const cell = el("td", { title: `${a} × ${b}` }, v === undefined || v === null ? "" : two(v));
      if (v !== undefined && v !== null) {
        const strength = Math.min(1, Math.abs(v));
        const hue = v < 0 ? "var(--negative)" : "var(--edge)";
        cell.style.background = `color-mix(in oklab, ${hue} ${Math.round(strength * 100)}%, var(--survey))`;
        if (strength > 0.55) cell.style.color = "#fff";
      }
      return cell;
    })));
    return el("figure", {}, el("figcaption", {}, caption),
      el("table", { class: "heatmap" }, el("thead", {}, head), el("tbody", {}, body)));
  }

  const basePairs = new Map(baseline.pairs.map((p) => [keyOf(p.table, ...p.columns), p.score]));
  const pairTables = [...new Set(copula.pairs.map((p) => p.table))];
  const heatmaps = document.getElementById("pairs");
  if (!pairTables.length) heatmaps.append(el("p", { class: "muted" }, "No table has two modelled columns to compare."));
  pairTables.forEach((table) => {
    const pairs = copula.pairs.filter((p) => p.table === table);
    const columns = [...new Set(pairs.flatMap((p) => p.columns))];
    [["Copula", (p) => p.score], ["Baseline", (p) => basePairs.get(keyOf(p.table, ...p.columns))]]
      .filter(([name]) => name === "Copula" || data.baseline_fidelity)
      .forEach(([name, valueOf]) => {
        const scores = new Map();
        pairs.forEach((p) => {
          scores.set(keyOf(...p.columns), valueOf(p));
          scores.set(keyOf(p.columns[1], p.columns[0]), valueOf(p));
        });
        heatmaps.append(heatmap(`${short(table)}: ${name}`, columns, (a, b) => scores.get(keyOf(a, b))));
      });
  });

  // ---- distributions -----------------------------------------------------------------
  const charts = data.charts;
  document.getElementById("k-rows").textContent = config.rare_label_min_rows;
  const pct = (n) => (n * 100).toFixed(1) + "%";
  function histogram(h) {
    const Wd = 300, Ht = 130, pad = 18, n = h.source.length;
    const top = Math.max(...h.source, ...h.synthetic) || 1;
    const band = Wd / n;
    const chart = svg("svg", { viewBox: `0 0 ${Wd} ${Ht + pad}`, role: "img",
      "aria-label": `Histogram of ${h.column}: source and copy shares in ${n} bins` });
    h.source.forEach((s, i) => {
      [[s, "source", 0], [h.synthetic[i], "copy", 1]].forEach(([share, cls, slot]) => {
        const height = (share / top) * (Ht - 4);
        const bar = svg("rect", { class: `bin ${cls}`, x: i * band + slot * band / 2 + 0.5,
          y: Ht - height, width: Math.max(1, band / 2 - 1), height });
        bar.append(svg("title", {}, `${h.edges[i]} to ${h.edges[i + 1]}: source ${pct(s)}, copy ${pct(h.synthetic[i])}`));
        chart.append(bar);
      });
    });
    const middle = Math.floor(n / 2);
    [[0, "start"], [middle, "middle"], [n, "end"]].forEach(([i, anchor]) =>
      chart.append(svg("text", { class: "axis", x: i * band, y: Ht + 13, "text-anchor": anchor }, h.edges[i])));
    return el("figure", {}, el("figcaption", {}, `${short(h.table)}.${h.column}`), chart);
  }
  function categories(c) {
    const rows = c.labels.map((label, i) => [label, c.source[i], c.synthetic[i], false]);
    if (c.other_source || c.other_synthetic) rows.push(["other labels", c.other_source, c.other_synthetic, true]);
    const top = Math.max(...rows.flatMap((r) => [r[1], r[2]])) || 1;
    const bar = (share, cls) => {
      const node = el("span", { class: `cat ${cls}` });
      node.style.width = `${(share / top) * 100}%`;
      return node;
    };
    const body = rows.map(([label, s, y, other]) => el("tr", { title: `${label}: source ${pct(s)}, copy ${pct(y)}` },
      el("th", { scope: "row", class: other ? "muted" : undefined }, label),
      el("td", { class: "pair" }, bar(s, "source"), bar(y, "copy")),
      el("td", { class: "num" }, pct(s)), el("td", { class: "num" }, pct(y))));
    return el("figure", {}, el("figcaption", {}, `${short(c.table)}.${c.column}`),
      el("table", { class: "cats" }, el("tbody", {}, body)));
  }
  const distributions = document.getElementById("distributions");
  const figures = [...charts.histograms.map(histogram), ...charts.categories.map(categories)];
  distributions.replaceChildren(...(figures.length ? figures
    : [el("p", { class: "muted" }, "No modelled column has enough source rows to chart.")]));

  const correlations = document.getElementById("correlations");
  if (!charts.correlations.length) correlations.append(el("p", { class: "muted" }, "No table has two numeric or date columns."));
  charts.correlations.forEach((m) => {
    const at = (matrix) => (a, b) => matrix[m.columns.indexOf(a)][m.columns.indexOf(b)];
    const difference = (a, b) => {
      const s = at(m.source)(a, b), y = at(m.synthetic)(a, b);
      return s === null || y === null ? null : y - s;
    };
    correlations.append(
      heatmap(`${short(m.table)}: source`, m.columns, at(m.source)),
      heatmap(`${short(m.table)}: copy`, m.columns, at(m.synthetic)),
      heatmap(`${short(m.table)}: copy − source`, m.columns, difference));
  });

  const baseLinks = new Map(baseline.relationships.map((r) => [r.relationship, r.score]));
  fill("relationships", copula.relationships.map((r) =>
    row([td(shortText(r.relationship)), score(r.score), score(baseLinks.get(r.relationship))])));

  // Records written before issue 55 have no cross pairs.
  const baseCross = new Map((baseline.cross_pairs || []).map((p) =>
    [keyOf(p.relationship, ...p.columns), p.score]));
  fill("cross-pairs", (copula.cross_pairs || []).map((p) => row([
    td(shortText(p.relationship)), td(p.columns[0]), td(p.columns[1]), td(metricName[p.metric]),
    score(p.score), score(baseCross.get(keyOf(p.relationship, ...p.columns)))])));

  // ---- privacy -----------------------------------------------------------------------
  const k = config.rare_label_min_rows;
  const minHeld = config.dcr_min_held_out_rows ?? 100;  // absent from older records
  const minRareHeld = config.rare_copy_min_held_out_rows;  // a separate rule (ticket 104)
  const message = {
    exact_copy: "generated rows copy rare source combinations more often than held-out rows do",
    dcr_share: "generated rows sit closer to the fitted rows than to the held-out rows",
    rare_label: `labels seen in fewer than ${k} source rows carry over`,
  };
  const warnings = data.privacy_risk.warnings;
  document.getElementById("warnings").replaceChildren(...(warnings.length
    ? warnings.map((w) => el("li", {},
        `${message[w.kind] || w.kind} in ${short(w.table)}${w.column ? "." + w.column : ""}.`))
    : [el("li", { class: "none" }, "No privacy-risk warning. That is not a privacy guarantee.")]));
  fill("privacy", data.privacy_risk.tables.map((t) => {
    const rare = Object.values(t.rare_labels).reduce((a, b) => a + b, 0);
    // Records written before ticket 104's amendment have no rare-copy rates or held-out count.
    const measured = t.rare_copy_rate != null;
    // Issue #146: a scale well below 1 can leave too few generated rows to judge by; older
    // records have no generated count.
    const fewRows = (minimum) =>
      t.held_out_rows != null && t.held_out_rows < minimum ? ", too few held-out rows"
        : t.generated_rows != null && t.generated_rows < minimum ? ", too few generated rows" : "";
    const fewHeld = fewRows(minHeld);
    const fewRareHeld = fewRows(minRareHeld);
    // Records written before issue #66 have no interval.
    const dcr = percent(t.dcr_share) + (t.dcr_share_low != null
      ? ` (${percent(t.dcr_share_low)}–${percent(t.dcr_share_high)})` : "");
    return row([
      td(short(t.table)),
      td(percent(t.exact_copy_rate), measured || t.exact_copy_rate === 0 ? "num" : "num bad"),
      td(measured
        ? percent(t.rare_copy_rate) + fewRareHeld : "—",
        measured && !fewRareHeld && t.rare_copy_rate > t.rare_copy_bound ? "num bad" : "num"),
      td(measured ? `${percent(t.natural_rare_copy_rate)} (bound ${percent(t.rare_copy_bound)})` : "—",
        "num"),
      td(dcr + fewHeld,
        !fewHeld && t.dcr_share > 0.6 ? "num bad" : "num"),
      // Absent from records written before issue 59 and from tables without held-out rows. With
      // few held-out rows the bootstrap interval is too narrow; with one, it is a point.
      td(t.membership_auc != null
        ? `${two(t.membership_auc)} (${two(t.membership_auc_low)}–${two(t.membership_auc_high)})`
          + fewHeld
        : "—", "num"),
      td(t.held_out_rows != null ? integer(t.held_out_rows) : "—", "num"),
      td(integer(t.compared_rows), "num"),
      td(integer(rare), rare ? "num bad" : "num"),
    ]);
  }));
})();
