"""The report kit: its CSS stays offline and inside its <style> element, and its chrome escapes
labels and links only to the page itself or the data file beside it."""

import re
from pathlib import Path

from report_kit import environment, stylesheet

REPORTS = Path(__file__).parents[3] / "reports"


def test_the_stylesheet_fetches_nothing_and_cannot_close_its_style_element() -> None:
    css = stylesheet().lower()
    for banned in ("</style", "<script", "url(", "@import"):
        assert banned not in css


def test_the_published_index_uses_the_current_stylesheet() -> None:
    # reports/ is served as is, so it carries a copy: refresh it with
    # `cp packages/report_kit/src/report_kit/templates/kit.css reports/kit.css`.
    assert (REPORTS / "kit.css").read_text(encoding="utf-8") == stylesheet()


def test_the_chrome_escapes_labels_and_links_only_on_the_page_or_beside_it() -> None:
    page = (
        environment("report_kit", "templates")
        .from_string(
            '{% import "kit.html.j2" as kit %}'
            '{{ kit.topbar("<b>Module</b>", "Page", [("a-title", "<i>A</i>")], "run.json") }}'
            '{{ kit.footer("Module") }}'
        )
        .render()
    )
    assert "<b>" not in page
    assert "&lt;i&gt;A&lt;/i&gt;" in page
    assert "<script" not in page
    hrefs = re.findall(r'href="([^"]*)"', page)
    assert hrefs == ["#main", "run.json", "#a-title", "#top"]
