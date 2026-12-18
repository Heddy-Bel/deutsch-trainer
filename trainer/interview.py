"""Vorstellungsgespräche: Inhalte aus data/interview/<firma>/*.yaml laden und
die reine Logik (Antwortlänge, Bewertung, Reihenfolge im Wiederholen-Modus).

Alles hier ist ohne Streamlit und ohne API testbar.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator

from . import config

CATEGORIES = ["Motivation", "Technik", "Führung", "Modellierung", "Organisatorisches", "Rückfragen"]
STATUSES = ["Platzhalter", "Entwurf", "Fertig"]


class InterviewDataError(Exception):
    """YAML-Datei fehlt oder ist ungültig – Meldung ist für die Oberfläche gedacht."""


# ------------------------------------------------------------------ Inhalte
class Question(BaseModel):
    model_config = {"extra": "forbid"}

    id: str
    kategorie: Literal["Motivation", "Technik", "Führung", "Modellierung", "Organisatorisches", "Rückfragen"]
    frage: str
    aufgabe: str = ""
    typ: Literal["normal", "story"] = "normal"
    stichworte: str = ""
    musterantwort: str = ""
    status: Literal["Platzhalter", "Entwurf", "Fertig"] = "Platzhalter"

    @field_validator("stichworte", "musterantwort", "aufgabe", mode="before")
    @classmethod
    def _none_to_empty(cls, v: Any) -> Any:
        return "" if v is None else v

    @property
    def prompt(self) -> str:
        """Was auf der Vorderseite der Karte steht."""
        return self.aufgabe if self.kategorie == "Rückfragen" and self.aufgabe else self.frage

    @property
    def has_model_answer(self) -> bool:
        return bool(self.musterantwort.strip()) and self.status != "Platzhalter"


def company_dir(company: str) -> Path:
    return config.INTERVIEW_DIR / company


def companies() -> list[str]:
    """Alle Firmenordner unter data/interview/, die eine questions.yaml haben."""
    if not config.INTERVIEW_DIR.exists():
        return []
    return sorted(p.name for p in config.INTERVIEW_DIR.iterdir() if (p / "questions.yaml").exists())


def read_yaml(path: Path) -> Any:
    if not path.exists():
        raise InterviewDataError(f"Datei fehlt: {path}")
    try:
        with path.open(encoding="utf-8") as f:
            return yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise InterviewDataError(f"YAML-Fehler in {path.name}: {e}") from e


def load_questions(company: str) -> list[Question]:
    path = company_dir(company) / "questions.yaml"
    data = read_yaml(path) or {}
    items = data.get("fragen") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise InterviewDataError(f"{path.name}: Es fehlt die Liste „fragen:“.")
    out: list[Question] = []
    seen: set[str] = set()
    for i, raw in enumerate(items, 1):
        try:
            q = Question.model_validate(raw)
        except ValidationError as e:
            ident = raw.get("id", f"Nr. {i}") if isinstance(raw, dict) else f"Nr. {i}"
            first = e.errors()[0]
            field = ".".join(str(x) for x in first["loc"])
            raise InterviewDataError(f"{path.name}, Frage {ident}: Feld „{field}“ – {first['msg']}") from e
        if q.id in seen:
            raise InterviewDataError(f"{path.name}: Die id „{q.id}“ kommt doppelt vor.")
        seen.add(q.id)
        out.append(q)
    return out


def load_profile(company: str) -> dict:
    """Gemeinsames Profil; <firma>/profile.yaml kann einzelne Schlüssel (z.B. regeln) überschreiben."""
    profile = read_yaml(config.INTERVIEW_DIR / "profile.yaml") or {}
    override = company_dir(company) / "profile.yaml"
    if override.exists():
        profile.update(read_yaml(override) or {})
    return profile


def profile_text(company: str) -> str:
    return yaml.safe_dump(load_profile(company), allow_unicode=True, sort_keys=False).strip()


def company_info(company: str) -> dict:
    """Optionale <firma>/company.yaml (name, begriffe)."""
    path = company_dir(company) / "company.yaml"
    data = read_yaml(path) if path.exists() else None
    return data if isinstance(data, dict) else {}


def display_name(company: str) -> str:
    return str(company_info(company).get("name") or company.capitalize())


def stt_hint(company: str) -> str:
    """Zusatz für Whispers initial_prompt: Firmenname und Fachbegriffe aus company.yaml."""
    terms = [str(t).strip() for t in company_info(company).get("begriffe", []) or [] if str(t).strip()]
    return ", ".join(terms) + "." if terms else ""


# ------------------------------------------------------------------ Antwortlänge
def word_count(text: str) -> int:
    return len(re.findall(r"[\wÄÖÜäöü'’-]+", text or ""))


def estimate_seconds(text: str, wpm: int | None = None) -> float:
    wpm = wpm or int(config.interview_settings()["words_per_minute"])
    return word_count(text) / wpm * 60


def answer_seconds(text: str, spoken_seconds: float | None = None) -> tuple[float, bool]:
    """Sprechdauer der Antwort: echte Aufnahmedauer, falls vorhanden, sonst Schätzung.
    -> (Sekunden, gemessen?)"""
    if spoken_seconds:
        return float(spoken_seconds), True
    return estimate_seconds(text), False


def length_verdict(seconds: float, target: tuple[int, int] | list[int] | None = None) -> Literal["zu kurz", "gut", "zu lang"]:
    lo, hi = target or config.interview_settings()["target_seconds"]
    if seconds < lo:
        return "zu kurz"
    if seconds > hi:
        return "zu lang"
    return "gut"


# ------------------------------------------------------------------ Bewertung
def score_from_ai(points: int) -> float:
    """KI-Punkte 1–10 -> 0–1 (wie answers.score im Rest der App)."""
    return round(min(10, max(1, points)) / 10, 2)


SELF_RATINGS = {1: "Gar nicht", 2: "Schwach", 3: "Teilweise", 4: "Gut", 5: "Sehr gut"}


def score_from_self(rating: int) -> float:
    """Selbsteinschätzung 1–5 (Offline-Modus) -> 0–1."""
    if rating not in SELF_RATINGS:
        raise ValueError("rating muss zwischen 1 und 5 liegen")
    return round((rating - 1) / 4, 2)


WEAK_THRESHOLD = 0.7
RECENT_N = 3


def recent_average(scores: list[float], n: int = RECENT_N) -> float | None:
    """Durchschnitt der letzten n Versuche (chronologisch sortierte Liste)."""
    if not scores:
        return None
    last = scores[-n:]
    return sum(last) / len(last)


def review_order(question_ids: list[str], history: dict[str, list[float]]) -> list[str]:
    """Reihenfolge für „Wiederholen“: schwache Fragen zuerst (tiefster Schnitt der
    letzten 3 Versuche), dann noch nie geübte, dann die übrigen (schwächste zuerst).
    Bei Gleichstand bleibt die Reihenfolge aus der YAML-Datei."""
    pos = {q: i for i, q in enumerate(question_ids)}

    def key(qid: str) -> tuple:
        avg = recent_average(history.get(qid, []))
        if avg is None:
            return (1, 0.0, pos[qid])
        return (0 if avg < WEAK_THRESHOLD else 2, avg, pos[qid])

    return sorted(question_ids, key=key)


# ------------------------------------------------------------------ Markierte Korrektur
_MARK = re.compile(r"\[\[(.*?)(?:->|→)(.*?)\]\]", re.S)


def render_marked(text: str) -> str:
    """„[[falsch->richtig]]“ -> Markdown: ~~falsch~~ **richtig**.
    Leere Seite = Wort gestrichen bzw. eingefügt."""

    def sub(m: re.Match) -> str:
        wrong, right = m.group(1).strip(), m.group(2).strip()
        parts = []
        if wrong:
            parts.append(f":red[~~{wrong}~~]")
        if right:
            parts.append(f":green[**{right}**]")
        return " ".join(parts)

    return _MARK.sub(sub, text)


def strip_marks(text: str) -> str:
    """Nur die korrigierte Fassung (für Sprachausgabe oder Kopieren)."""
    return re.sub(r"\s{2,}", " ", _MARK.sub(lambda m: m.group(2).strip(), text)).strip()
