"""Schema Archaeologist's public interface. Nothing outside the module imports anything else."""

from schema_archaeologist.infrastructure.tables import metadata

__all__ = ["metadata"]
