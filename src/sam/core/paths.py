"""Safe path handling and project layout definitions for SAM."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sam.core.errors import PathSafetyError


def resolve_safe_path(base_dir: Path, target: Path | str) -> Path:
    """Resolve `target` strictly inside `base_dir`, blocking traversal escapes."""
    base_resolved = base_dir.resolve()
    candidate = Path(target)
    resolved = (
        candidate.resolve()
        if candidate.is_absolute()
        else (base_resolved / candidate).resolve()
    )
    try:
        resolved.relative_to(base_resolved)
    except ValueError as exc:
        raise PathSafetyError(
            f"Path '{target}' escapes allowed directory '{base_resolved}'."
        ) from exc
    return resolved


@dataclass(frozen=True, slots=True)
class ProjectPaths:
    """Standard SAM directory layout rooted at a single workspace path."""

    root: Path

    @classmethod
    def from_root(cls, root: Path | str | None = None) -> ProjectPaths:
        if root is None:
            # Default to current working directory when invoked from workspace root.
            return cls(root=Path.cwd().resolve())
        return cls(root=Path(root).resolve())

    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    @property
    def default_config_file(self) -> Path:
        return self.config_dir / "default_config.json"

    @property
    def local_config_file(self) -> Path:
        return self.config_dir / "local_config.json"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def log_file(self) -> Path:
        return self.logs_dir / "sam.log"

    @property
    def backups_dir(self) -> Path:
        return self.root / "backups"

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def runtime_state_file(self) -> Path:
        return self.data_dir / "runtime_state.json"

    @property
    def plugins_dir(self) -> Path:
        return self.root / "plugins"
