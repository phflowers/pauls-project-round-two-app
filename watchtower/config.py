"""Runtime configuration, resolved from the environment with sane defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

#: Every path Watchtower writes lives under this root so a deployment can point
#: the whole library at a persistent volume with one environment variable.
ENV_HOME = "WATCHTOWER_HOME"
ENV_GEMINI_KEY = "GEMINI_API_KEY"
ENV_GEMINI_MODEL = "WATCHTOWER_GEMINI_MODEL"
ENV_ANALYZER = "WATCHTOWER_ANALYZER"
ENV_BATCH = "WATCHTOWER_BATCH_SIZE"

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_ANALYZER = "agent"
DEFAULT_BATCH_SIZE = 10


def default_root() -> Path:
    """Library root: ``$WATCHTOWER_HOME`` or ``./data/watchtower``."""
    env = os.environ.get(ENV_HOME)
    if env:
        return Path(env).expanduser()
    return Path.cwd() / "data" / "watchtower"


@dataclass(frozen=True)
class Config:
    """Resolved paths and backend selection for a single Watchtower run."""

    root: Path
    gemini_api_key: Optional[str] = None
    gemini_model: str = DEFAULT_GEMINI_MODEL
    analyzer: str = DEFAULT_ANALYZER
    batch_size: int = DEFAULT_BATCH_SIZE

    @classmethod
    def from_env(cls, root: Optional[Path] = None) -> "Config":
        try:
            batch = int(os.environ.get(ENV_BATCH, DEFAULT_BATCH_SIZE))
        except ValueError:
            batch = DEFAULT_BATCH_SIZE
        return cls(
            root=Path(root) if root else default_root(),
            gemini_api_key=os.environ.get(ENV_GEMINI_KEY) or None,
            gemini_model=os.environ.get(ENV_GEMINI_MODEL, DEFAULT_GEMINI_MODEL),
            analyzer=os.environ.get(ENV_ANALYZER, DEFAULT_ANALYZER),
            batch_size=max(1, batch),
        )

    # -- derived paths -----------------------------------------------------
    @property
    def db_path(self) -> Path:
        return self.root / "watchtower.db"

    @property
    def queue_dir(self) -> Path:
        """Work orders waiting for an agent (or a human) to fulfil."""
        return self.root / "queue"

    @property
    def analyses_dir(self) -> Path:
        """One markdown walkthrough per analysed item, for easy diffing."""
        return self.root / "analyses"

    @property
    def media_dir(self) -> Path:
        return self.root / "media"

    def ensure_dirs(self) -> "Config":
        for path in (self.root, self.queue_dir, self.analyses_dir, self.media_dir):
            path.mkdir(parents=True, exist_ok=True)
        return self
