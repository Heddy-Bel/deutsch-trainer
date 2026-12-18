"""Bewertung: lokal (Lückentext, Multiple Choice) und per LLM (offene Antworten,
Grammatik, Sprechen). Fehler landen im Fehlerprotokoll."""
from __future__ import annotations

import re
import unicodedata

from . import db, llm, prompts
from .lesson import error_categories
from .schemas import (
    GapItem,
    GrammarGrading,
    GrammatikSection,
    HoerenSection,
    Lesson,
    OpenAnswerGrading,
    SpeakingFeedback,
)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "").strip().lower().replace("ß", "ss")
    s = re.sub(r"[\s]+", " ", s)
    return s.strip(" .,!?;:„“\"'")


def check_gap(item: GapItem, answer: str) -> bool:
    accepted = {_norm(item.answer), *(_norm(a) for a in item.alternatives)}
    return _norm(answer) in accepted


def grade_gaps(lesson: Lesson, answers: dict[int, str]) -> dict:
    assert lesson.wortschatz
    results = {i: check_gap(item, answers.get(i, "")) for i, item in enumerate(lesson.wortschatz.exercise)}
    score = sum(results.values()) / max(1, len(results))
    db.save_answer(lesson.meta.date, "wortschatz", "luecken", answers, results, score)
    return {"results": results, "score": score}


def grade_mc(hoeren: HoerenSection, answers: dict[int, int | None]) -> dict[int, bool]:
    return {i: answers.get(i) == q.correct_index for i, q in enumerate(hoeren.mc_questions)}


def grade_open(lesson: Lesson, answers: dict[int, str]) -> OpenAnswerGrading:
    h = lesson.hoeren
    assert h
    block = "\n\n".join(
        f"Frage {i}: {q.question}\nMusterantwort: {q.model_answer}\nMeine Antwort: {answers.get(i, '').strip() or '(keine Antwort)'}"
        for i, q in enumerate(h.open_questions)
    )
    cats = error_categories()
    p = prompts.render("grade_open", transcript="\n".join(f"{t.speaker}: {t.text}" for t in h.turns),
                       answers=block, categories=", ".join(cats))
    grading = llm.structured(p, OpenAnswerGrading, purpose="grading", categories=cats)
    d = lesson.meta.date
    db.clear_errors(d, "hoeren")
    db.log_errors(d, "hoeren", [e.model_dump() for r in grading.results for e in r.language_errors])
    return grading


def grade_grammar(lesson: Lesson, answers: dict[int, str]) -> GrammarGrading:
    g: GrammatikSection | None = lesson.grammatik
    assert g
    block = "\n\n".join(
        f"Übung {ex.id} ({ex.type}): {ex.instruction}\nAufgabe: {ex.prompt}\nMusterlösung: {ex.model_answer}\n"
        f"Meine Lösung: {answers.get(ex.id, '').strip() or '(keine Antwort)'}"
        for ex in g.exercises
    )
    cats = error_categories()
    p = prompts.render("grade_grammar", grammar_point=g.grammar_point, answers=block, categories=", ".join(cats))
    grading = llm.structured(p, GrammarGrading, purpose="grading", categories=cats)
    d = lesson.meta.date
    db.clear_errors(d, "grammatik")
    by_id = {ex.id: ex for ex in g.exercises}
    db.log_errors(d, "grammatik", [
        {"category": r.category, "original": answers.get(r.id, ""), "correction": r.corrected_answer,
         "reason": r.explanation_de}
        for r in grading.results if not r.correct and r.id in by_id
    ])
    score = sum(r.correct for r in grading.results) / max(1, len(g.exercises))
    db.save_answer(d, "grammatik", "uebungen", answers, grading.model_dump(), score)
    return grading


def speaking_feedback(lesson: Lesson, question: str, transcript: str, history: list[dict] | None = None) -> SpeakingFeedback:
    context = ""
    if history:
        lines = "\n".join(f"Frage: {h['question']}\nMeine Antwort: {h['transcript']}" for h in history)
        context = f"Bisheriger Gesprächsverlauf zu dieser Frage (dies ist eine Nachfrage):\n{lines}"
    cats = error_categories()
    p = prompts.render("feedback_speaking", topic=lesson.meta.topic, question=question, transcript=transcript,
                       context=context, categories=", ".join(cats))
    return llm.structured(p, SpeakingFeedback, purpose="grading", categories=cats)
