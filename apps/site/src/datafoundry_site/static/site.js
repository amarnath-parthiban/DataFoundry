// What the pages add when a script may run. Without it every panel, table and list is still there.
"use strict";

const all = (selector, within = document) => [...within.querySelectorAll(selector)];

// A table wider than its frame can be scrolled with the keyboard too.
const frames = all(".table-wrap, .code");
const reachable = () => {
  for (const frame of frames)
    if (frame.scrollWidth > frame.clientWidth || frame.scrollHeight > frame.clientHeight)
      frame.tabIndex = 0;
    else frame.removeAttribute("tabindex");
};
window.addEventListener("resize", reachable);

// A row of panels becomes tabs. Arrow keys, Home and End move between them.
for (const group of all("[data-tabs]")) {
  const panels = all(":scope > [data-panel]", group);
  const list = document.createElement("div");
  list.className = "tablist";
  list.setAttribute("role", "tablist");
  list.setAttribute("aria-label", group.dataset.tabs);
  const tabs = panels.map((panel, index) => {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "tab";
    tab.id = `tab-${panel.id}`;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", panel.id);
    if ("numbered" in group.dataset) {
      const number = document.createElement("span");
      number.className = "number";
      number.textContent = index + 1;
      tab.append(number);
    }
    tab.append(panel.dataset.panel);
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tab.id);
    panel.tabIndex = 0;
    tab.addEventListener("click", () => show(index));
    list.append(tab);
    return tab;
  });
  const show = (chosen, focus = false) => {
    tabs.forEach((tab, index) => {
      tab.setAttribute("aria-selected", index === chosen);
      tab.tabIndex = index === chosen ? 0 : -1;
      panels[index].hidden = index !== chosen;
    });
    if (focus) tabs[chosen].focus();
    reachable();
  };
  list.addEventListener("keydown", (event) => {
    const now = tabs.indexOf(document.activeElement);
    const last = tabs.length - 1;
    const next = {
      ArrowRight: now === last ? 0 : now + 1,
      ArrowLeft: now === 0 ? last : now - 1,
      Home: 0,
      End: last,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    show(next, true);
  });
  group.prepend(list);
  group.classList.add("is-tabbed");
  const linked = panels.findIndex((panel) => `#${panel.id}` === location.hash);
  show(Math.max(linked, 0));
}

// The bench: pointing at a module traces what it takes and gives.
for (const bench of all("[data-bench]")) {
  const text = bench.querySelector("[data-bench-text]");
  const resting = text.textContent;
  const label = (slug) =>
    bench.querySelector(`[data-module="${slug}"]`).getAttribute("aria-label").split(":")[0];
  const trace = (slug) => {
    const parts = [];
    for (const wire of all(".wire", bench)) {
      const [from, to] = wire.dataset.wire.split(" ");
      const on = from === slug || to === slug;
      wire.classList.toggle("is-on", on);
      const what = wire.querySelector("text").textContent;
      if (from === slug) parts.push(`gives ${label(to)} ${what}`);
      if (to === slug) parts.push(`takes ${what} from ${label(from)}`);
    }
    bench.classList.add("is-tracing");
    text.textContent = parts.length
      ? `${label(slug)} ${parts.join(", ")}.`
      : `${label(slug)} exchanges no data with the others. It shares the base they stand on.`;
  };
  const rest = () => {
    bench.classList.remove("is-tracing");
    text.textContent = resting;
  };
  for (const plate of all("[data-module]", bench)) {
    for (const on of ["pointerenter", "focus"])
      plate.addEventListener(on, () => trace(plate.dataset.module));
    for (const off of ["pointerleave", "blur"]) plate.addEventListener(off, rest);
  }
}

// A drawing whose parts explain themselves in one line under it.
for (const figure of all("[data-explain]")) {
  const output = figure.querySelector("[data-explain-output]");
  const parts = all("[data-explain-text]", figure);
  const explain = (part) => {
    for (const other of parts) other.classList.toggle("is-on", other === part);
    output.textContent = part.dataset.explainText;
  };
  for (const part of parts)
    for (const on of ["pointerenter", "focus", "click"])
      part.addEventListener(on, () => explain(part));
}

// The schema graph: a confidence threshold, and one Relationship's Evidence at a time.
for (const graph of all("[data-graph]")) {
  const rows = all("tr[data-link]", graph);
  const slider = graph.querySelector("input[type=range]");
  const output = graph.querySelector("output");
  const count = graph.querySelector("[data-graph-count]");
  const pick = (id) => {
    for (const panel of all("[data-evidence]", graph)) panel.hidden = panel.dataset.evidence !== id;
    for (const marked of all("[data-link]", graph))
      marked.classList.toggle("is-picked", marked.dataset.link === id);
  };
  // On a narrow screen the Evidence can be out of sight.
  const pickAndShow = (id) => {
    pick(id);
    document.getElementById(`evidence-${id}`).scrollIntoView({ block: "nearest" });
  };
  const filter = () => {
    const least = Number(slider.value);
    output.textContent = least.toFixed(2);
    let shown = 0;
    for (const row of rows) {
      const off = Number(row.dataset.confidence) < least;
      if (!off) shown += 1;
      for (const part of all(`[data-link="${row.dataset.link}"]`, graph))
        part.classList.toggle("is-off", off);
    }
    count.textContent = `${shown} of ${rows.length} Relationships`;
  };
  slider.addEventListener("input", filter);
  for (const button of all("[data-pick]", graph))
    button.addEventListener("click", () => pickAndShow(button.dataset.pick));
  for (const edge of all(".edge-hit", graph))
    edge.addEventListener("click", () => pickAndShow(edge.dataset.link));
  graph.querySelector("[data-needs-script]").hidden = false;
  filter();
  pick(rows[0].dataset.link);
}

// Scorecard: show one module's releases.
for (const filter of all("[data-filter]")) {
  const buttons = all("button", filter);
  const show = (module) => {
    for (const button of buttons)
      button.setAttribute("aria-pressed", button.dataset.show === module);
    for (const card of all(".certificate"))
      card.hidden = module !== "" && card.dataset.module !== module;
  };
  for (const button of buttons)
    button.addEventListener("click", () => show(button.dataset.show));
  // A link to a hidden release shows every release again.
  window.addEventListener("hashchange", () => {
    if (location.hash && document.getElementById(location.hash.slice(1))?.hidden) {
      show("");
      document.getElementById(location.hash.slice(1)).scrollIntoView();
    }
  });
  filter.hidden = false;
}

// Scorecard: two evaluations of one module, side by side.
for (const section of all("[data-compare]")) {
  const entries = JSON.parse(section.querySelector("[data-compare-data]").textContent);
  const choices = entries.flatMap((entry) =>
    entry.evaluations.map((evaluation) => ({
      ...evaluation,
      module: entry.module,
      key: [entry.id, evaluation.name, evaluation.split].filter(Boolean).join("-"),
      label: [entry.label, evaluation.name, evaluation.split].filter(Boolean).join(", "),
    })),
  );
  const [module, first, second] = ["module", "first", "second"].map((name) =>
    section.querySelector(`[data-compare-${name}]`),
  );
  const output = section.querySelector("[data-compare-output]");
  const cell = (tag, text, row, className = "") => {
    const made = document.createElement(tag);
    made.textContent = text;
    if (tag === "th") made.scope = row.parentElement?.tagName === "THEAD" ? "col" : "row";
    if (className) made.className = className;
    row.append(made);
  };
  const draw = () => {
    const pair = [first, second].map((select) =>
      choices.find((choice) => choice.key === select.value),
    );
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();
    for (const text of ["Measure", ...pair.map((choice) => choice.label)]) cell("th", text, head);
    const body = table.createTBody();
    const add = (name, values, classes = []) => {
      const row = body.insertRow();
      cell("th", name, row);
      values.forEach((value, index) => cell("td", value, row, classes[index] ?? ""));
    };
    add("Cases", pair.map((choice) => choice.benchmark));
    add(
      "Checks met",
      pair.map((choice) =>
        choice.checks_met === null
          ? "Measured, no bar"
          : `${choice.checks_met} of ${choice.checks.length}`,
      ),
    );
    const names = (list) => [
      ...new Set(pair.flatMap((choice) => choice[list].map((item) => item.name))),
    ];
    const find = (choice, list, name) => choice[list].find((item) => item.name === name);
    for (const name of names("metrics"))
      add(name, pair.map((choice) => find(choice, "metrics", name)?.text ?? "Not measured"));
    for (const name of names("checks")) {
      const found = pair.map((choice) => find(choice, "checks", name));
      add(
        `Check: ${found.find(Boolean).text}`,
        found.map((check) =>
          check ? `${check.measured}, ${check.passed ? "met" : "missed"}` : "Not a check here",
        ),
        found.map((check) => (check && !check.passed ? "is-missed" : "")),
      );
    }
    output.replaceChildren(table);
    reachable();
  };
  const fill = () => {
    const own = choices.filter((choice) => choice.module === module.value);
    for (const select of [first, second])
      select.replaceChildren(...own.map((choice) => new Option(choice.label, choice.key)));
    // The newest release's development set against the evaluation that says most beside it.
    first.selectedIndex = 0;
    second.selectedIndex = Math.min(1, own.length - 1);
    draw();
  };
  module.addEventListener("change", fill);
  first.addEventListener("change", draw);
  second.addEventListener("change", draw);
  section.hidden = false;
  fill();
}

reachable();

// A link into the page may point below something the script just folded away.
if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
