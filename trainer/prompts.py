"""Prompt-Vorlagen aus dem Ordner prompts/ laden und füllen.

Platzhalter haben die Form {{name}}. Unbekannte Platzhalter bleiben leer.
"""
from __future__ import annotations

import re

from . import config

_PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def render(name: str, **values: object) -> str:
    path = config.PROMPTS_DIR / f"{name}.md"
    text = path.read_text(encoding="utf-8")
    return _PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), "")), text).strip()


def system_prompt() -> str:
    return render("system", profile=config.profile_text())
