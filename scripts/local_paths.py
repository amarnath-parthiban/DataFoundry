"""Takes this machine's paths out of report files before they are published."""

import tempfile
from pathlib import Path


def strip_local_paths(directory: Path) -> None:
    """The reports are published, so this machine's paths (and the user name in them) are not."""
    root = Path(__file__).resolve().parent.parent
    places = {str(root): ".", tempfile.gettempdir(): "%TEMP%", str(Path.home()): "~"}
    pages = [path for path in directory.rglob("*") if path.is_file()]
    for path in pages:
        text = path.read_text(encoding="utf-8")
        for local, shown in places.items():
            for form in (local, local.replace("\\", "\\\\"), Path(local).as_posix()):
                text = text.replace(form, shown)
        path.write_text(text, encoding="utf-8", newline="\n")
    name = Path.home().name
    leaked = [path.name for path in pages if name in path.read_text("utf-8")]
    if leaked:
        raise SystemExit(f"a local path is left in {leaked}")
