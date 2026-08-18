import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from watchtower.config import Config
from watchtower.store import Store

SEED_DIR = Path(__file__).resolve().parents[1] / "data" / "seed"


@pytest.fixture
def config(tmp_path) -> Config:
    return Config(root=tmp_path / "library", analyzer="agent").ensure_dirs()


@pytest.fixture
def store(config) -> Store:
    with Store(config.db_path) as store:
        yield store


@pytest.fixture
def reel_markdown() -> str:
    return (SEED_DIR / "instagram_Db1USzsMNnZ.md").read_text(encoding="utf-8")
