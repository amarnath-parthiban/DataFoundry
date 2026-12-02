"""A SyntheticDataset's report, built from its stored record (tickets 107, 108)."""

from pathlib import Path

from data_mirage.domain.model import SyntheticDataset


def write_json_report(dataset: SyntheticDataset, directory: Path) -> Path:
    """Write `dataset.json`. A report is derived from the record, so it may be rewritten."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "dataset.json"
    path.write_text(dataset.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    return path
