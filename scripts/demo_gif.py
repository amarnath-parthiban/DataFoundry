"""The README demo GIF for a release (ticket 009, steps 3 and 6): the Pagila run report's graph,
its confidence threshold, and one Relationship's Evidence and rivals, then the evaluation page's
pass bar, per-database F1 and calibration.

    uv run python scripts/demo_gif.py reports/v<version> <path to gifski>

Drives the installed Microsoft Edge (Playwright's `msedge` channel, so no browser download),
takes lossless PNG screenshots, and encodes them with gifski
(https://github.com/ImageOptim/gifski), which keeps small text sharper than a recorded video.
Writes <reports>/demo.gif and refuses to overwrite it.
"""

import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from playwright.sync_api import ViewportSize, sync_playwright

FPS = 10
SIZE: ViewportSize = {"width": 1280, "height": 760}
# The clicked Relationship: two rivals reference the same table and lose on name similarity.
CLICKED = ("public.customer", "store_id", "public.store")
CURSOR = (
    "const d = document.createElement('div'); d.id = 'demo-cursor';"
    "d.style.cssText = 'position:fixed;width:22px;height:22px;margin:-11px 0 0 -11px;"
    "border-radius:50%;background:rgba(42,120,214,.35);border:2px solid #2a78d6;"
    "pointer-events:none;z-index:9999;left:-40px;top:-40px';"
    "document.body.append(d);"
)


class Film:
    """Numbered PNG frames at a fixed rate; a hold repeats the current frame."""

    def __init__(self, page: Any, folder: Path) -> None:
        self.page, self.folder, self.count = page, folder, 0

    def shot(self, seconds: float = 1 / FPS) -> None:
        path = self.folder / f"{self.count:04d}.png"
        self.page.screenshot(path=path)
        self.count += 1
        for _ in range(round(seconds * FPS) - 1):
            (self.folder / f"{self.count:04d}.png").write_bytes(path.read_bytes())
            self.count += 1

    def scroll_to(self, y: float, steps: int = 8, box: str = "document.scrollingElement") -> None:
        start = self.page.evaluate(f"{box}.scrollTop")
        for i in range(1, steps + 1):
            t = i / steps
            eased = t * t * (3 - 2 * t)
            self.page.evaluate(f"{box}.scrollTop = {start + (y - start) * eased}")
            self.shot()

    def move_cursor(self, x: float, y: float, steps: int = 6) -> None:
        box = self.page.evaluate(
            "(() => { const r = document.getElementById('demo-cursor').getBoundingClientRect();"
            " return [r.left + r.width / 2, r.top + r.height / 2]; })()"
        )
        x0, y0 = (x - 160, y + 120) if box[0] < 0 else box
        for i in range(1, steps + 1):
            t = i / steps
            px, py = x0 + (x - x0) * t, y0 + (y - y0) * t
            self.page.evaluate(
                "(([x, y]) => { const d = document.getElementById('demo-cursor');"
                " d.style.left = x + 'px'; d.style.top = y + 'px'; })"
                f"([{px}, {py}])"
            )
            self.shot()


def top_of(page: Any, element_id: str, margin: int = 24) -> float:
    y: float = page.evaluate(
        f"document.getElementById('{element_id}').getBoundingClientRect().top + window.scrollY"
    )
    return max(0.0, y - margin)


def run_report(film: Film, page: Any, url: str) -> None:
    page.goto(url)
    page.wait_for_function("document.getElementById('graph')._cyreg !== undefined")
    page.evaluate(CURSOR)
    film.shot(1.5)
    film.scroll_to(top_of(page, "graph-title", 64))
    cy = "document.getElementById('graph')._cyreg.cy"
    # Zoom to the tables with two or more links, so their labels can be read.
    busy = f"{cy}.nodes().filter(n => n.degree() > 1)"
    page.evaluate(f"{cy}.animate({{ fit: {{ eles: {busy}, padding: 12 }} }}, {{ duration: 900 }})")
    for _ in range(10):
        page.wait_for_timeout(100)
        film.shot()
    film.shot(1.5)
    for value in [0.5 + 0.05 * i for i in range(1, 10)] + [0.95] * 8 + [0.75, 0.6, 0.5]:
        page.evaluate(
            "(v) => { const s = document.getElementById('threshold'); s.value = v;"
            " s.dispatchEvent(new Event('input')); }",
            value,
        )
        film.shot()
    film.shot(0.8)
    source, column, target = CLICKED
    edge = (
        f"{cy}.edges().filter(e => e.source().id() === '{source}'"
        f" && e.target().id() === '{target}' && e.data('label').startsWith('{column} '))[0]"
    )
    point = page.evaluate(
        f"""(() => {{ const e = {edge}, p = e.renderedMidpoint();
        const box = {cy}.container().getBoundingClientRect();
        return [box.left + p.x, box.top + p.y]; }})()"""
    )
    film.move_cursor(*point)
    # A tap event, not a mouse click: edges cross, and a click can land on a neighbour.
    page.evaluate(f"{edge}.emit('tap')")
    film.shot(2.5)
    page.evaluate("document.getElementById('demo-cursor').remove()")
    # The Evidence panel scrolls on its own: bring the rivals to its top.
    detail = "document.getElementById('detail')"
    rivals = page.evaluate(
        f"(() => {{ const d = {detail};"
        " const h = [...d.querySelectorAll('h4')].find(h => h.textContent.startsWith('Beat'));"
        " return h.getBoundingClientRect().top - d.getBoundingClientRect().top + d.scrollTop - 16;"
        " })()"
    )
    film.scroll_to(rivals, steps=10, box=detail)
    film.shot(3.5)


def evaluation(film: Film, page: Any, url: str) -> None:
    page.goto(url)
    page.wait_for_timeout(500)
    film.shot(3)
    film.scroll_to(top_of(page, "db-title"), steps=10)
    film.shot(3)
    film.scroll_to(top_of(page, "cal-title"), steps=10)
    film.shot(3.5)


def main() -> int:
    reports, gifski = Path(sys.argv[1]).resolve(), sys.argv[2]
    out = reports / "demo.gif"
    if out.exists():
        print(f"{out} exists.")
        return 1
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport=SIZE, color_scheme="light")
        film = Film(page, Path(tmp))
        run_report(film, page, (reports / "pagila-clean" / "run.html").as_uri())
        evaluation(film, page, (reports / "evaluation.html").as_uri())
        browser.close()
        # Bare names, run inside the folder: full paths overflow Windows' command-line limit.
        frames = sorted(f.name for f in Path(tmp).glob("*.png"))
        subprocess.run(  # noqa: S603 - the maintainer's gifski path and our frame names, no shell
            # --width: gifski otherwise shrinks to about 800x600, and the labels blur.
            [
                gifski,
                "--fps",
                str(FPS),
                "--quality",
                "90",
                "--width",
                str(SIZE["width"]),
                "--quiet",
                "-o",
                str(out),
                *frames,
            ],
            check=True,
            cwd=tmp,
        )
    print(f"{out}: {film.count} frames, {out.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
