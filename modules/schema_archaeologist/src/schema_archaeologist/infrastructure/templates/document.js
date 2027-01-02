// Shows one view at a time and searches the list. Without it the page shows every view in turn.
"use strict";
document.documentElement.classList.add("js");

document.addEventListener("DOMContentLoaded", () => {
  const byId = (id) => document.getElementById(id);
  const [find, names, count, list] = ["find", "names", "count", "list"].map(byId);
  const phone = matchMedia("(max-width: 860px)");
  const title = document.title;
  const links = document.querySelectorAll(".side a, .page-nav a");
  // Names from the source are only ever read and written as text.
  const rows = [...names.children].map((item) => ({
    item,
    name: item.querySelector(".name").textContent.toLowerCase(),
    hits: item.querySelector(".hits"),
    columns: [...byId(item.querySelector("a").hash.slice(1)).querySelectorAll(".columns code")].map(
      (column) => column.textContent,
    ),
  }));

  function search() {
    const wanted = find.value.trim().toLowerCase();
    const named = [];
    const others = [];
    let shown = 0;
    for (const { item, name, hits, columns } of rows) {
      const found = wanted ? columns.filter((c) => c.toLowerCase().includes(wanted)) : [];
      const more = found.length > 3 ? ` and ${found.length - 3} more` : "";
      hits.textContent = found.slice(0, 3).join(", ") + more;
      item.hidden = !name.includes(wanted) && !found.length;
      shown += !item.hidden;
      (name.includes(wanted) ? named : others).push(item);
    }
    names.append(...named, ...others); // a table of that name comes before one with such a column
    count.textContent = wanted ? `${shown} of ${rows.length} found` : "";
    if (wanted) list.open = true;
  }

  function show(moved) {
    let view = byId(location.hash.slice(1));
    if (!view?.classList.contains("view")) {
      if (moved && location.hash) return; // a link within the page, such as "Skip to content"
      view = byId("overview");
    }
    for (const other of document.querySelectorAll(".view.on")) other.classList.remove("on");
    view.classList.add("on");
    for (const link of links) {
      if (link.hash === `#${view.id}`) {
        link.setAttribute("aria-current", "page");
        if (!phone.matches) link.scrollIntoView({ block: "nearest", behavior: "instant" });
      } else link.removeAttribute("aria-current");
    }
    const heading = view.querySelector("h2");
    document.title = `${heading.textContent} - ${title}`;
    if (!moved) return;
    if (phone.matches) list.open = false;
    heading.focus({ preventScroll: true });
    view.scrollIntoView({ behavior: "instant" });
  }

  list.open = !phone.matches;
  find.addEventListener("input", search);
  addEventListener("hashchange", () => show(true));
  show(false);
});
