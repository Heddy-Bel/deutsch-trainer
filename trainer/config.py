"""Laden und Speichern der YAML-Konfiguration."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(os.environ.get("DT_ROOT", Path(__file__).resolve().parent.parent))
CONFIG_DIR = ROOT / "config"
PROMPTS_DIR = ROOT / "prompts"
DATA_DIR = Path(os.environ.get("DT_DATA_DIR", ROOT / "data"))
LESSONS_DIR = DATA_DIR / "lessons"
DB_PATH = DATA_DIR / "trainer.db"
EXAMPLES_DIR = ROOT / "examples"


def _interview_dir() -> Path:
    """Inhalte für Vorstellungsgespräche (YAML, ein Ordner pro Firma).

    Reihenfolge: DT_INTERVIEW_DIR, sonst die eigenen (privaten, nicht versionierten)
    Inhalte unter data/interview/, sonst die Demo-Inhalte unter examples/interview/.
    """
    if os.environ.get("DT_INTERVIEW_DIR"):
        return Path(os.environ["DT_INTERVIEW_DIR"])
    private = ROOT / "data" / "interview"
    return private if private.exists() else EXAMPLES_DIR / "interview"


INTERVIEW_DIR = _interview_dir()


def _load(name: str) -> dict[str, Any]:
    path = CONFIG_DIR / name
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _save(name: str, data: dict[str, Any]) -> None:
    path = CONFIG_DIR / name
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)


def settings() -> dict[str, Any]:
    return _load("settings.yaml")


def save_settings(data: dict[str, Any]) -> None:
    _save("settings.yaml", data)


def topics() -> list[str]:
    return [t for t in _load("topics.yaml").get("topics", []) if str(t).strip()]


def save_topics(items: list[str]) -> None:
    _save("topics.yaml", {"topics": items})


def grammar_config() -> dict[str, Any]:
    cfg = _load("grammar.yaml")
    cfg.setdefault("review_threshold", 3)
    cfg.setdefault("review_window", 5)
    cfg.setdefault("grammar", [])
    return cfg


def grammar_points() -> list[str]:
    return list(grammar_config()["grammar"])


def save_grammar_points(items: list[str]) -> None:
    cfg = grammar_config()
    cfg["grammar"] = items
    _save("grammar.yaml", cfg)


def profile_path() -> Path:
    """Eigenes Profil (config/profile.local.yaml, nicht versioniert), sonst das Demo-Profil."""
    local = CONFIG_DIR / "profile.local.yaml"
    return local if local.exists() else CONFIG_DIR / "profile.yaml"


def profile_text() -> str:
    """Profil als YAML-Text für den Systemprompt."""
    path = profile_path()
    raw = path.read_text(encoding="utf-8")
    lines = [ln for ln in raw.splitlines() if not ln.lstrip().startswith("#")]
    return "\n".join(lines).strip()


def section_minutes() -> dict[str, int]:
    defaults = {"wiederholung": 10, "wortschatz": 30, "hoeren": 25, "grammatik": 25, "sprechen": 30}
    defaults.update(settings().get("sections", {}) or {})
    return defaults


def interview_settings() -> dict[str, Any]:
    defaults = {"say_voice": "Anna", "say_rate": 160, "words_per_minute": 120,
                "target_seconds": [45, 90], "mock_minutes": 20}
    defaults.update(settings().get("interview", {}) or {})
    return defaults
