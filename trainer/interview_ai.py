"""KI-Funktionen für die Interview-Seiten (Feedback, später Probeinterview)."""
from __future__ import annotations

from . import config, interview, llm, prompts
from .lesson import error_categories
from .schemas import InterviewFeedback

STAR_INSTRUCTION = ("Das ist eine Erfahrungsfrage: prüfe in structure.star die vier Teile Situation, Aufgabe, "
                    "Handlung, Ergebnis (genau 4 Einträge).")
NO_STAR = "Das ist keine Erfahrungsfrage: structure.star bleibt eine leere Liste."


def system_prompt(company: str) -> str:
    return prompts.render("interview_system", company=interview.display_name(company),
                          profile=interview.profile_text(company))


SOURCE_TYPED = ("getippt; eventuell zuerst laut gesprochen und dann aufgeschrieben – Tippfehler und Zeichensetzung "
                "nicht streng bewerten")
SOURCE_SPOKEN = ("gesprochen und automatisch mit Whisper transkribiert, danach eventuell von mir korrigiert – ignoriere "
                 "offensichtliche Transkriptionsfehler, falsch erkannte Eigennamen und fehlende Satzzeichen; bewerte "
                 "nicht die Zeichensetzung")


def feedback(company: str, q: interview.Question, answer: str,
             spoken_seconds: float | None = None) -> InterviewFeedback:
    cfg = config.interview_settings()
    lo, hi = cfg["target_seconds"]
    if q.kategorie == "Rückfragen":
        extra = ("Hier bin ICH dran: Ich stelle dem Interviewer eine Rückfrage. Meine Aufgabe war: "
                 f"„{q.aufgabe or q.frage}“. Bewerte, ob meine Frage korrekt, höflich und natürlich formuliert ist. "
                 "Eine Rückfrage darf kurz sein – Länge nicht als Fehler werten.")
    else:
        extra = ""
    cats = error_categories()
    p = prompts.render(
        "interview_feedback",
        category=q.kategorie,
        question_type="Erfahrungsfrage (STAR)" if q.typ == "story" else "normale Frage",
        question=q.frage,
        extra=extra,
        answer=answer.strip(),
        source=SOURCE_SPOKEN if spoken_seconds else SOURCE_TYPED,
        seconds_label="Gemessene Sprechdauer (Aufnahme)" if spoken_seconds else "Geschätzte Sprechdauer",
        seconds=round(interview.answer_seconds(answer, spoken_seconds)[0]),
        target=f"{lo}–{hi}",
        categories=", ".join(cats),
        star_instruction=STAR_INSTRUCTION if q.typ == "story" else NO_STAR,
    )
    return llm.structured(p, InterviewFeedback, purpose="grading", categories=cats, system=system_prompt(company))
