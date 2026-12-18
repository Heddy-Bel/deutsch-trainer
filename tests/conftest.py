import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def tmp_data(tmp_path, monkeypatch):
    """Eigene Datenbank und Lektionsordner pro Test."""
    from trainer import config, db

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "LESSONS_DIR", tmp_path / "lessons")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init()
    return tmp_path
