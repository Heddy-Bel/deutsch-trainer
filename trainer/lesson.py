"""Erstellung und Cache der Tageslektion.

Jede Lektion liegt unter data/lessons/YYYY-MM-DD/:
    lesson.json      – alle generierten Inhalte (Schema: schemas.Lesson)
    hoeren.mp3       – Audio für das Hörverstehen
    recordings/      – eigene Sprachaufnahmen

Jeder Teil wird einzeln erzeugt und sofort gespeichert. Ein Neuladen der Seite
liest nur die Datei – es entstehen keine neuen API-Kosten. Schlägt ein Teil
fehl, bleiben die anderen erhalten und nur der fehlende wird neu angefragt.
"""
from __future__ import annotations

import json
import shutil
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from . import config, curriculum, db, llm, prompts, tts
from .schemas import (
    GENERAL_ERROR_CATEGORIES,
    GrammatikSection,
    HoerenSection,
    Lesson,
    LessonMeta,
    SprechenSection,
    WortschatzSection,
)

PARTS = ["wortschatz", "hoeren", "grammatik", "sprechen", "audio"]
PART_LABELS = {
    "wortschatz": "Artikel und Wortschatz",
    "hoeren": "Hörtext und Fragen",
    "grammatik": "Grammatikeinheit",
    "sprechen": "Interviewfragen",
    "audio": "Audio (Text-to-Speech)",
}


def today() -> str:
    return date.today().isoformat()


def lesson_dir(d: str) -> Path:
    return config.LESSONS_DIR / d


def lesson_path(d: str) -> Path:
    return lesson_dir(d) / "lesson.json"


def error_categories() -> list[str]:
    return list(config.grammar_points()) + GENERAL_ERROR_CATEGORIES


# ------------------------------------------------------------------ cache
def load(d: str) -> Lesson | None:
    path = lesson_path(d)
    if not path.exists():
        return None
    return Lesson.model_validate_json(path.read_text(encoding="utf-8"))


def save(lesson: Lesson) -> None:
    path = lesson_path(lesson.meta.date)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(lesson.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(path)  # atomar, damit nie eine halbe Datei entsteht


def get_or_create(d: str) -> Lesson:
    """Lektion aus dem Cache – oder ein neues Gerüst (ohne API-Aufruf) anlegen."""
    existing = load(d)
    if existing is not None:
        if db.get_lesson_row(d) is None:  # DB gelöscht, Cache vorhanden
            db.upsert_lesson(d, existing.meta.topic, existing.meta.grammar_point, existing.meta.grammar_is_review)
        return existing
    plan = curriculum.plan_for(d)
    model = config.settings().get("llm", {}).get("model", "claude-sonnet-5-5")
    lesson = Lesson(meta=LessonMeta(
        date=d, topic=plan.topic, grammar_point=plan.grammar_point, grammar_is_review=plan.grammar_is_review,
        model=model, created_at=datetime.now().isoformat(timespec="seconds"),
        voice_variant=tts.voice_variant_for(d),  # type: ignore[arg-type]
    ))
    save(lesson)
    curriculum.commit(plan)
    db.upsert_lesson(d, plan.topic, plan.grammar_point, plan.grammar_is_review)
    return lesson


def discard(d: str) -> None:
    """Lektion eines Tages komplett verwerfen (für „neu erstellen“)."""
    with db.conn() as c:
        c.execute("DELETE FROM vocab WHERE lesson_date=? AND repetitions=0", (d,))
    db.delete_lesson_data(d)
    shutil.rmtree(lesson_dir(d), ignore_errors=True)


# ------------------------------------------------------------------ generation
def _recent_errors_note(grammar_point: str) -> str:
    with db.conn() as c:
        rows = c.execute("SELECT example, correction FROM errors WHERE category=? ORDER BY id DESC LIMIT 6",
                         (grammar_point,)).fetchall()
    if not rows:
        return ""
    lines = "\n".join(f"- „{r['example']}“ → „{r['correction']}“" for r in rows)
    return f"Meine letzten Fehler zu diesem Thema (baue Übungen ein, die genau diese Muster trainieren):\n{lines}"


def generate_part(lesson: Lesson, part: str, own_text: str | None = None) -> Lesson:
    m = lesson.meta
    if part == "wortschatz":
        if own_text:
            p = prompts.render("wortschatz_own_text", topic=m.topic, article_text=own_text.strip())
        else:
            p = prompts.render("wortschatz", topic=m.topic, grammar_point=m.grammar_point)
        section = llm.structured(p, WortschatzSection)
        if own_text:  # vorher generierte, noch nie geübte Wörter ersetzen
            with db.conn() as c:
                c.execute("DELETE FROM vocab WHERE lesson_date=? AND repetitions=0", (m.date,))
        lesson.wortschatz = section
        save(lesson)
        db.add_vocab([v.model_dump() for v in section.vocab], m.date, m.topic)
    elif part == "hoeren":
        p = prompts.render("hoeren", topic=m.topic, grammar_point=m.grammar_point)
        lesson.hoeren = llm.structured(p, HoerenSection)
        lesson.audio_file = None
        save(lesson)
    elif part == "grammatik":
        review_note = ("Dies ist eine gezielte WIEDERHOLUNG, weil ich in den letzten Lektionen wiederholt Fehler "
                       "zu diesem Thema gemacht habe. is_review = true." if m.grammar_is_review else "is_review = false.")
        p = prompts.render("grammatik", topic=m.topic, grammar_point=m.grammar_point, review_note=review_note,
                           recent_errors=_recent_errors_note(m.grammar_point))
        section = llm.structured(p, GrammatikSection)
        section.grammar_point = m.grammar_point
        section.is_review = m.grammar_is_review
        lesson.grammatik = section
        save(lesson)
    elif part == "sprechen":
        p = prompts.render("sprechen", topic=m.topic)
        lesson.sprechen = llm.structured(p, SprechenSection)
        save(lesson)
    elif part == "audio":
        if lesson.hoeren is None:
            raise ValueError("Für das Audio wird zuerst der Hörtext benötigt.")
        path = tts.synthesize_listening(lesson.hoeren, m.date, lesson_dir(m.date))
        lesson.audio_file = path.name
        save(lesson)
    else:
        raise ValueError(part)
    return lesson


def generate_missing(lesson: Lesson, on_progress: Callable[[str, str], None] | None = None) -> dict[str, str]:
    """Alle fehlenden Teile erzeugen. -> {Teil: Fehlermeldung} für fehlgeschlagene Teile."""
    failures: dict[str, str] = {}
    for part in PARTS:
        if part not in lesson.missing_parts():
            continue
        if part == "audio" and lesson.hoeren is None:
            continue
        if on_progress:
            on_progress(part, "start")
        try:
            generate_part(lesson, part)
            if on_progress:
                on_progress(part, "ok")
        except (llm.LLMError, tts.TTSError) as e:
            failures[part] = getattr(e, "message", str(e))
            if on_progress:
                on_progress(part, "error")
            if isinstance(e, llm.LLMError) and not e.retryable:
                break  # z.B. fehlender API-Schlüssel – weitere Versuche sinnlos
    return failures


def audio_path(lesson: Lesson) -> Path | None:
    if not lesson.audio_file:
        return None
    p = lesson_dir(lesson.meta.date) / lesson.audio_file
    return p if p.exists() else None


def export_json(lesson: Lesson) -> str:
    return json.dumps(lesson.model_dump(), ensure_ascii=False, indent=2)
