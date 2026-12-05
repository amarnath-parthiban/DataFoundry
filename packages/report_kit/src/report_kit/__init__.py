"""The shared look and navigation of DataFoundry's offline report pages (ADR 0012).

Every report page inlines `kit.css` before its own stylesheet and draws its top bar and footer
with the macros in `kit.html.j2`. The chrome holds no script, so pages that must stay scriptless
keep their Content-Security-Policy, and every link it draws stays on the page or beside it.
"""

from importlib.resources import files

from jinja2 import ChoiceLoader, Environment, PackageLoader, select_autoescape

__all__ = ["environment", "stylesheet"]


def stylesheet() -> str:
    """The kit's CSS: tokens, page chrome, tables and print rules."""
    return (files("report_kit") / "templates" / "kit.css").read_text(encoding="utf-8")


def environment(package: str, path: str) -> Environment:
    """A Jinja environment that finds `package`'s templates under `path`, then the kit's
    `kit.html.j2`, with the kit's CSS as the global `kit_css`."""
    environment = Environment(
        loader=ChoiceLoader(
            [PackageLoader(package, path), PackageLoader("report_kit", "templates")]
        ),
        autoescape=select_autoescape(["html", "j2"]),
    )
    environment.globals["kit_css"] = stylesheet()
    return environment
