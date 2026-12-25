"""The public site: its data is checked and current, its links resolve under a subpath, and its
pages work in a browser with and without the script."""

import json
import re
import shutil
import threading
from collections.abc import Callable, Iterator
from functools import partial
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Literal

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from datafoundry_site import attempts, demos
from datafoundry_site.build import entries, main, render
from datafoundry_site.catalog import load
from datafoundry_site.results import ReportError, read

Json = dict[str, Any]
PAGES = (
    "index.html",
    "scorecard.html",
    "architecture.html",
    "did-not-work.html",
    "start.html",
    "modules/schema-archaeologist.html",
    "modules/data-mirage.html",
    "modules/intent-compiler.html",
    "modules/contract-breaker.html",
    "modules/pipeline-autopsy.html",
)
REPO = "https://github.com/amarnath-parthiban/DataFoundry"
OUTSIDE = (REPO, "https://docs.astral.sh/uv/", "https://ollama.com/")


# ---- The generated files -------------------------------------------------------------------------


def test_the_committed_site_is_what_its_reports_say(repo_root: Path) -> None:
    generated = render(repo_root)
    stale = [
        path.relative_to(repo_root).as_posix()
        for path, text in generated.items()
        if path.read_bytes() != text.encode("utf-8")
    ]
    assert stale == [], "run: uv run datafoundry-site"
    assert {repo_root / "reports" / name for name in PAGES} <= set(generated)


def test_check_names_an_out_of_date_page_and_writes_nothing(
    repo_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _copy(repo_root, tmp_path)
    page = root / "reports" / "index.html"
    page.write_text("old", encoding="utf-8")
    assert main(["--check", "--root", str(root)]) == 1
    assert "reports/index.html" in capsys.readouterr().err
    assert page.read_text(encoding="utf-8") == "old"
    assert main(["--root", str(root)]) == 0
    assert main(["--check", "--root", str(root)]) == 0


def test_every_release_folder_is_in_the_catalogue(repo_root: Path) -> None:
    # A release that is not catalogued would be missing from the scorecard without a word.
    reports = repo_root / "reports"
    folders = {
        folder.relative_to(reports).as_posix()
        for folder in [*reports.glob("v*"), *reports.glob("*/v*")]
        if folder.is_dir()
    }
    used = {
        evaluation.report.data
        for release in load(reports).releases
        for evaluation in release.evaluations
    }
    assert {f for f in folders if not any(path.startswith(f"{f}/") for path in used)} == set()


def test_two_releases_on_one_day_keep_their_order(repo_root: Path) -> None:
    reports = repo_root / "reports"
    catalog = load(reports)
    scored = entries(catalog, reports)
    for module in catalog.modules:
        newest = next(e for e in scored if e.release and e.module == module)
        assert newest.release == [r for r in catalog.releases if r.module == module.id][-1]


def test_a_version_that_was_not_released_is_not_shown_as_one(repo_root: Path) -> None:
    reports = repo_root / "reports"
    entry = next(e for e in entries(load(reports), reports) if e.candidate)
    assert entry.label == "prompt version 3, not released"
    assert entry.tag is None
    assert entry.holdout is not None
    assert entry.holdout.met < len(entry.holdout.checks)
    page = (reports / "modules" / f"{entry.module.slug}.html").read_text(encoding="utf-8")
    assert "A development run on" not in page


def test_no_published_file_names_a_home_folder(repo_root: Path) -> None:
    home = re.compile(r"[A-Za-z]:\\{1,2}Users\\{1,2}\w|/home/\w|/Users/\w|/mnt/c/")
    named = [
        path.relative_to(repo_root).as_posix()
        for path in (repo_root / "reports").rglob("*")
        if path.suffix in (".html", ".json", ".jsonl", ".py", ".txt", ".xml")
        and home.search(path.read_text(encoding="utf-8"))
    ]
    assert named == []


# ---- Links ---------------------------------------------------------------------------------------


class _Links(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.links: list[str] = []
        self.ids: list[str] = []
        self.unsafe: list[str] = []
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name in ("href", "src") and value:
                self.links.append(value)
            elif name == "id" and value:
                self.ids.append(value)
            elif name == "style" or name.startswith("on"):
                self.unsafe.append(f"{tag} {name}")


@pytest.mark.parametrize("name", PAGES)
def test_links_resolve_and_ids_are_unique(repo_root: Path, name: str) -> None:
    reports = repo_root / "reports"
    page = _Links((reports / name).read_text(encoding="utf-8"))
    assert page.unsafe == [], "the Content-Security-Policy blocks these"
    assert len(set(page.ids)) == len(page.ids)
    broken = []
    for link in page.links:
        if link.startswith("https://"):
            broken += [] if link.startswith(OUTSIDE) else [link]
            continue
        path, _, anchor = link.partition("#")
        target = (reports / name).parent / path if path else reports / name
        # A path from the server's root would leave /DataFoundry/ on GitHub Pages.
        if (
            link.startswith("/")
            or not target.resolve().is_relative_to(reports.resolve())
            or not target.is_file()
            or (anchor and anchor not in _Links(target.read_text(encoding="utf-8")).ids)
        ):
            broken.append(link)
    assert broken == []


def test_repository_links_name_files_that_exist(repo_root: Path) -> None:
    wanted = set()
    for name in PAGES:
        page = _Links((repo_root / "reports" / name).read_text(encoding="utf-8"))
        for link in page.links:
            if found := re.match(rf"{REPO}/(?:blob|tree)/main/([^#]+)", link):
                wanted.add(found[1])
    assert wanted
    assert {path for path in wanted if not (repo_root / path).exists()} == set()


@pytest.mark.parametrize(
    "name", ["README.md", "docs/USAGE.md", "docs/RELEASE.md", "docs/STATUS.md"]
)
def test_links_in_the_guides_resolve(repo_root: Path, name: str) -> None:
    source = repo_root / name
    pages = "https://amarnath-parthiban.github.io/DataFoundry/"
    broken = []
    for link in re.findall(r"\]\(([^)\s]+)\)", source.read_text(encoding="utf-8")):
        path, _, anchor = link.partition("#")
        if link.startswith(pages):
            target = repo_root / "reports" / (path.removeprefix(pages) or "index.html")
        elif link.startswith("https://"):
            continue
        else:
            target = source.parent / path if path else source
        if not target.exists():
            broken.append(link)
        elif anchor:
            text = target.read_text(encoding="utf-8")
            anchors = (
                [
                    re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
                    for heading in re.findall(r"^#+ (.+)$", text, re.M)
                ]
                if target.suffix == ".md"
                else _Links(text).ids
            )
            broken += [] if anchor in anchors else [link]
    assert broken == []


# ---- Bad input fails, and says where -------------------------------------------------------------


def _release(document: Json) -> Json:
    return next(r for r in document["releases"] if r["module"] == "pipeline_autopsy")


def _missing_report(document: Json) -> None:
    _release(document)["evaluations"][0]["report"]["data"] = "autopsy/v9.9.9/nothing.json"


def _outside_report(document: Json) -> None:
    _release(document)["evaluations"][0]["report"]["data"] = "../README.md"


def _no_holdout_and_no_reason(document: Json) -> None:
    del _release(document)["evaluations"][1]


def _no_limitations(document: Json) -> None:
    _release(document)["limitations"] = []


def _unknown_field(document: Json) -> None:
    _release(document)["accuracy"] = 1.0


def _module_without_release(document: Json) -> None:
    others = [r for r in document["releases"] if r["module"] != "pipeline_autopsy"]
    document["releases"] = others


def _two_sets_without_names(document: Json) -> None:
    _release(document)["evaluations"] *= 2


def _newest_first(document: Json) -> None:
    document["releases"].reverse()


def _candidate_hides_its_holdout(document: Json) -> None:
    evaluations = document["candidates"][0]["evaluations"]
    evaluations[1] = evaluations[0]


def _holdout_opened_between_releases(document: Json) -> None:
    document["development_runs"][0]["evaluation"]["split"] = "holdout"


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (_missing_report, "does not exist"),
        (_outside_report, "not a relative path inside"),
        (_no_holdout_and_no_reason, "say in no_holdout why"),
        (_two_sets_without_names, "name each pair"),
        (_no_limitations, "limitations"),
        (_unknown_field, "Extra inputs"),
        (_module_without_release, "released modules"),
        (_newest_first, "oldest first"),
        (_candidate_hides_its_holdout, "then the holdout"),
        (_holdout_opened_between_releases, "opens no holdout"),
    ],
)
def test_a_damaged_catalogue_is_refused(
    repo_root: Path, tmp_path: Path, damage: Callable[[Json], None], message: str
) -> None:
    root = _copy(repo_root, tmp_path)
    path = root / "reports" / "catalog.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    damage(document)
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match=message):  # Pydantic's ValidationError is one
        load(root / "reports")
    assert main(["--check", "--root", str(root)]) == 1


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"passed": False}, "contradicts its checks"),
        ({"holdout": True}, "it is a holdout report"),
        ({"evidence": "recorded"}, "its evidence is recorded"),
        ({"metrics": {}}, "KeyError"),
    ],
)
def test_a_report_that_contradicts_itself_is_refused(
    repo_root: Path, tmp_path: Path, change: Json, message: str
) -> None:
    root = _copy(repo_root, tmp_path)
    catalog = load(root / "reports")
    evaluation = catalog.releases[-1].evaluations[0]
    path = root / "reports" / evaluation.report.data
    document = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(document | change), encoding="utf-8")
    with pytest.raises(ReportError, match=message):
        read(root / "reports", evaluation, catalog.releases[-1].version)


def test_a_walkthrough_that_no_longer_holds_is_refused(repo_root: Path, tmp_path: Path) -> None:
    root = _copy(repo_root, tmp_path)
    path = root / "reports" / demos.WALKTHROUGH
    record = json.loads(path.read_text(encoding="utf-8"))
    record["recovered"]["lost"] = ["Album (ArtistId) -> Artist (ArtistId)"]
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="survived the copy"):
        demos.walkthrough(root / "reports")


def test_a_dropped_idea_is_refused_once_its_report_stops_supporting_the_text(
    repo_root: Path, tmp_path: Path
) -> None:
    reports = _copy(repo_root, tmp_path) / "reports"

    def change(path: str, edit: Callable[[Json], None]) -> None:
        record = json.loads((reports / path).read_text(encoding="utf-8"))
        edit(record)
        (reports / path).write_text(json.dumps(record), encoding="utf-8")

    change(attempts.EMBEDDINGS, lambda r: r["pooled"]["with"].update(mean_log_loss=0.01))
    with pytest.raises(ReportError, match="log loss worse"):
        attempts.embeddings(reports)
    change(
        attempts.RECALIBRATION,
        lambda r: r["results"]["0.25"]["pooled"]["shift"]["relationship_log_loss"].update(mean=0.0),
    )
    with pytest.raises(ReportError, match="log loss worse"):
        attempts.recalibration(reports)
    change(attempts.DP, lambda r: r["curves"]["northwind"][-1].update(passed=True))
    with pytest.raises(ReportError, match="passes on northwind"):
        attempts.privacy(reports)

    def fail_everywhere(record: Json) -> None:
        for database in record["databases"]:
            database["seeds"][0]["missed"] = ["median_column_fidelity"]

    change(f"{attempts.SDV}/gaussian_copula/mirage_evaluation.json", fail_everywhere)
    with pytest.raises(ReportError, match="fewer databases"):
        attempts.sdv(reports)


def _copy(repo_root: Path, tmp_path: Path) -> Path:
    shutil.copytree(
        repo_root / "reports", tmp_path / "reports", ignore=shutil.ignore_patterns("*.gif")
    )
    shutil.copy(repo_root / "README.md", tmp_path / "README.md")
    return tmp_path


# ---- In a browser. Needs `playwright install chromium`; the scan needs `npm ci` in apps/web. -----


class _Pages(SimpleHTTPRequestHandler):
    """Serves `reports/` under /DataFoundry/, as GitHub Pages does, and nothing beside it."""

    def translate_path(self, path: str) -> str:
        prefix = "/DataFoundry/"
        return super().translate_path(
            path.removeprefix(prefix[:-1]) if path.startswith(prefix) else "/outside"
        )

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture(scope="module")
def site(repo_root: Path) -> Iterator[str]:
    handler = partial(_Pages, directory=str(repo_root / "reports"))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_address[1]}/DataFoundry/"
        server.shutdown()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as driver:
        chromium = driver.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser: Browser, site: str) -> Iterator[Page]:
    """A page that fails its test when anything is logged as an error or fails to load."""
    opened = browser.new_page(base_url=site, reduced_motion="reduce")
    problems: list[str] = []
    opened.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    opened.on("pageerror", lambda error: problems.append(str(error)))
    opened.on("requestfailed", lambda request: problems.append(request.url))
    yield opened
    opened.close()
    assert problems == []


@pytest.mark.browser
@pytest.mark.parametrize("width", [360, 768, 1280])
def test_no_page_is_wider_than_its_window(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    for name in PAGES:
        page.goto(name)
        assert page.evaluate("document.documentElement.scrollWidth") <= width, name


@pytest.mark.browser
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_an_accessibility_scan_finds_nothing(
    page: Page, repo_root: Path, scheme: Literal["light", "dark"]
) -> None:
    axe = repo_root / "apps" / "web" / "node_modules" / "axe-core" / "axe.min.js"
    page.emulate_media(color_scheme=scheme)
    for name in PAGES:
        page.goto(name)
        page.evaluate("for (const d of document.querySelectorAll('details')) d.open = true")
        page.evaluate(axe.read_text(encoding="utf-8"))
        found = [
            (violation["id"], [node["html"][:160] for node in violation["nodes"]][:4])
            for violation in page.evaluate("axe.run()")["violations"]
        ]
        assert found == [], name


@pytest.mark.browser
def test_tabs_answer_the_keyboard_and_a_link_opens_its_panel(page: Page) -> None:
    page.goto("index.html#walk-run")
    tabs = page.get_by_role("tablist", name="Stages of the walkthrough").get_by_role("tab")
    expect(tabs.nth(3)).to_have_attribute("aria-selected", "true")
    tabs.nth(3).focus()
    page.keyboard.press("ArrowRight")
    expect(tabs.nth(4)).to_be_focused()
    expect(page.locator("#walk-diagnose")).to_be_visible()
    expect(page.locator("#walk-run")).to_be_hidden()
    page.keyboard.press("Home")
    expect(page.locator("#walk-understand")).to_be_visible()


@pytest.mark.browser
def test_pointing_at_a_module_traces_what_it_exchanges(page: Page) -> None:
    page.goto("index.html")
    text = page.locator("[data-bench-text]")
    page.locator(".plate[data-module='data-mirage']").focus()
    expect(text).to_contain_text("takes SchemaGraph from Schema Archaeologist")
    expect(page.locator(".wire.is-on")).to_have_count(3)
    page.locator(".plate[data-module='contract-breaker']").focus()
    expect(text).to_contain_text("exchanges no data")
    expect(page.locator(".wire.is-on")).to_have_count(0)


@pytest.mark.browser
def test_the_schema_graph_filters_and_shows_one_claims_evidence(page: Page) -> None:
    page.goto("modules/schema-archaeologist.html")
    page.get_by_label("Least confidence shown").fill("0.9")
    shown = page.locator("tr[data-link]:not(.is-off)")
    count = shown.count()
    assert 0 < count < page.locator("tr[data-link]").count()
    expect(page.locator("[data-graph-count]")).to_contain_text(f"{count} of")
    page.get_by_role("button", name="rental.customer_id").click()
    expect(page.locator(".evidence-panel:visible")).to_have_count(1)
    expect(page.locator(".evidence-panel:visible h3")).to_contain_text("rental.customer_id")


@pytest.mark.browser
def test_the_scorecard_filters_and_compares(page: Page) -> None:
    page.goto("scorecard.html")
    row = page.locator(".overview-table tbody tr")
    expect(row.filter(has_text="Pipeline Autopsy 0.2.0")).to_contain_text("Injected faults")
    expect(row.filter(has_text="Data Mirage 0.1.0")).to_contain_text("Public databases")
    cards = page.locator(".certificate:visible")
    everything = cards.count()
    page.get_by_role("button", name="Intent Compiler").click()
    assert 0 < cards.count() < everything
    page.get_by_role("combobox", name="Module").select_option(label="Intent Compiler")
    page.get_by_role("combobox", name="First").select_option(label="0.2.0, development")
    page.get_by_role("combobox", name="Second").select_option(label="0.2.0, holdout")
    row = page.get_by_role("row", name=re.compile("^Checks met"))
    expect(row.get_by_role("cell")).to_have_text(["4 of 4", "2 of 4"])


@pytest.mark.browser
def test_the_lineage_example_shows_each_score(page: Page) -> None:
    page.goto("modules/pipeline-autopsy.html")
    expect(page.locator(".when.ranked")).to_be_visible()
    page.get_by_label("on its own measurements").check()
    expect(page.locator(".when.raw")).to_be_visible()
    expect(page.locator(".when.ranked")).to_be_hidden()


@pytest.mark.browser
def test_every_panel_is_readable_without_the_script(browser: Browser, site: str) -> None:
    context = browser.new_context(java_script_enabled=False, base_url=site)
    page = context.new_page()
    for name in PAGES:
        page.goto(name)
        panels = page.locator("[data-panel], [data-evidence]")
        assert all(panels.nth(index).is_visible() for index in range(panels.count())), name
        # A control that does nothing without the script is not offered.
        expect(page.locator("[data-needs-script], [data-filter], [data-compare]")).to_have_count(
            page.locator("[hidden]").count()
        )
    context.close()
