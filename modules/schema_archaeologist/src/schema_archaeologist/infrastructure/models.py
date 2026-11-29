"""Scoring model files: package data in `schema_archaeologist/scoring_models/` (ticket 014)."""

import hashlib
from importlib.resources import files
from pathlib import Path

from schema_archaeologist.domain.scoring import ScoringModel

DEFAULT_MODEL = "sa-model-0.1.0.dev0.json"


def load_model(path: Path | None = None) -> tuple[ScoringModel, str]:
    """The model and its file's sha256. Without a path, the model this release ships."""
    data = (
        path.read_bytes()
        if path is not None
        else (files("schema_archaeologist") / "scoring_models" / DEFAULT_MODEL).read_bytes()
    )
    return ScoringModel.model_validate_json(data), hashlib.sha256(data).hexdigest()
