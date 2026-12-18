"""Pydantic-Schemas für Lektionsinhalte und Bewertungen.

Jedes LLM-Ergebnis wird gegen eines dieser Modelle validiert. Aus denselben
Modellen wird das JSON-Schema erzeugt, das per `output_config.format` an die
Anthropic API geht (siehe `to_api_schema`).
"""
from __future__ import annotations

import copy
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------------------
# Allgemeine Fehlerkategorien (zusätzlich zu den Grammatikthemen aus grammar.yaml)
# ---------------------------------------------------------------------------
GENERAL_ERROR_CATEGORIES = [
    "Wortwahl",
    "Kollokation",
    "Satzbau",
    "Register / Höflichkeit",
    "Rechtschreibung",
    "Genus / Artikel",
    "Kasus",
    "Verbkonjugation / Tempus",
    "Sonstiges",
]

SECTION_KEYS = ["wiederholung", "wortschatz", "hoeren", "grammatik", "sprechen"]


class _Strict(BaseModel):
    model_config = {"extra": "forbid"}


# ---------------------------------------------------------------------------
# Wortschatz
# ---------------------------------------------------------------------------
class VocabItem(_Strict):
    lemma: str = Field(description="Grundform ohne Artikel, z.B. 'Entscheidungsträger' oder 'eine Massnahme ergreifen'")
    article: Literal["der", "die", "das", ""] = Field(description="Artikel bei Nomen, sonst leer")
    plural: str = Field(description="Pluralform bei Nomen (z.B. 'die Entscheidungsträger'), sonst leer")
    word_type: Literal["Nomen", "Verb", "Adjektiv", "Adverb", "Ausdruck", "Konnektor", "Präposition"]
    en: str = Field(description="English gloss")
    fr: str = Field(description="Glose en français")
    example: str = Field(description="Beispielsatz im Berufskontext")
    swiss_note: str = Field(description="Hinweis auf Schweizer Variante/Helvetismus, sonst leer")


class GapItem(_Strict):
    sentence: str = Field(description="Satz mit genau einer Lücke, markiert als ___")
    answer: str = Field(description="Korrekte Lösung für die Lücke")
    alternatives: list[str] = Field(description="Weitere akzeptable Lösungen (kann leer sein)")
    hint: str = Field(description="Kurzer Hinweis, z.B. englische Bedeutung")


class WortschatzSection(_Strict):
    title: str
    article_text: str = Field(description="Artikel, 300–450 Wörter, Absätze mit \\n\\n getrennt")
    source: Literal["generiert", "eigener Text"]
    vocab: list[VocabItem] = Field(description="15–20 Schlüsselwörter/Chunks aus dem Artikel")
    exercise: list[GapItem] = Field(description="8 Lückensätze mit den Wörtern")

    @field_validator("vocab")
    @classmethod
    def _vocab_len(cls, v: list[VocabItem]) -> list[VocabItem]:
        if not 10 <= len(v) <= 25:
            raise ValueError(f"15–20 Vokabeln erwartet, {len(v)} erhalten")
        return v


# ---------------------------------------------------------------------------
# Hörverstehen
# ---------------------------------------------------------------------------
class Speaker(_Strict):
    name: str
    role: str = Field(description="Rolle, z.B. 'HR-Leiterin', 'CFO'")
    gender: Literal["m", "f"]


class Turn(_Strict):
    speaker: str = Field(description="Name des Sprechers, muss in speakers vorkommen")
    text: str


class MCQuestion(_Strict):
    question: str
    options: list[str] = Field(description="Genau 4 Antwortoptionen")
    correct_index: int = Field(description="Index (0–3) der richtigen Option")
    explanation: str

    @field_validator("correct_index")
    @classmethod
    def _idx(cls, v: int) -> int:
        if not 0 <= v <= 3:
            raise ValueError("correct_index muss 0–3 sein")
        return v

    @field_validator("options")
    @classmethod
    def _opts(cls, v: list[str]) -> list[str]:
        if len(v) != 4:
            raise ValueError("Genau 4 Optionen erwartet")
        return v


class OpenQuestion(_Strict):
    question: str
    model_answer: str


class HoerenSection(_Strict):
    title: str
    genre: Literal["Interview", "Teammeeting", "Stakeholder-Call", "Monolog", "Präsentation", "Kundengespräch"]
    situation: str = Field(description="1–2 Sätze Kontext, der vor dem Hören gezeigt wird")
    speakers: list[Speaker]
    turns: list[Turn] = Field(description="Dialog/Monolog, insgesamt ca. 300–420 Wörter (2–3 Minuten)")
    mc_questions: list[MCQuestion] = Field(description="4–6 Multiple-Choice-Fragen")
    open_questions: list[OpenQuestion] = Field(description="Genau 2 offene Fragen")

    @field_validator("open_questions")
    @classmethod
    def _open(cls, v: list[OpenQuestion]) -> list[OpenQuestion]:
        if len(v) != 2:
            raise ValueError("Genau 2 offene Fragen erwartet")
        return v

    def transcript(self) -> str:
        return "\n\n".join(f"**{t.speaker}:** {t.text}" for t in self.turns)


# ---------------------------------------------------------------------------
# Grammatik
# ---------------------------------------------------------------------------
class GrammarExample(_Strict):
    sentence: str
    note: str = Field(description="Kurze Erklärung auf Deutsch")


class GrammarExercise(_Strict):
    id: int
    type: Literal["Umformung", "Lückentext", "Satzbau"]
    instruction: str = Field(description="Arbeitsanweisung auf Deutsch")
    prompt: str = Field(description="Ausgangssatz / Lückensatz / Satzbausteine")
    model_answer: str


class GrammatikSection(_Strict):
    grammar_point: str
    is_review: bool
    explanation_de: str = Field(description="Kurze Erklärung auf Deutsch (Markdown erlaubt)")
    english_notes: str = Field(description="Short English notes, incl. contrasts with French/English where useful")
    examples: list[GrammarExample] = Field(description="Genau 3 Beispiele zum Tagesthema")
    exercises: list[GrammarExercise] = Field(description="Genau 10 Übungen")

    @field_validator("exercises")
    @classmethod
    def _ten(cls, v: list[GrammarExercise]) -> list[GrammarExercise]:
        if len(v) != 10:
            raise ValueError(f"10 Übungen erwartet, {len(v)} erhalten")
        return v


# ---------------------------------------------------------------------------
# Sprechen
# ---------------------------------------------------------------------------
class SpeakingQuestion(_Strict):
    id: int
    question: str
    why_asked: str = Field(description="Was der Interviewer mit der Frage herausfinden will (kurz)")
    useful_chunks: list[str] = Field(description="3–4 hilfreiche Redemittel")
    model_answer_c1: str = Field(description="C1-Musterantwort passend zu meinem Lebenslauf, 90–150 Wörter")


class SprechenSection(_Strict):
    questions: list[SpeakingQuestion] = Field(description="4–5 Interviewfragen")


# ---------------------------------------------------------------------------
# Gesamte Lektion (Cache-Datei lesson.json)
# ---------------------------------------------------------------------------
class LessonMeta(_Strict):
    date: str
    topic: str
    grammar_point: str
    grammar_is_review: bool
    model: str
    created_at: str
    voice_variant: Literal["de-DE", "de-CH"]


class Lesson(_Strict):
    meta: LessonMeta
    wortschatz: WortschatzSection | None = None
    hoeren: HoerenSection | None = None
    grammatik: GrammatikSection | None = None
    sprechen: SprechenSection | None = None
    audio_file: str | None = None

    def missing_parts(self) -> list[str]:
        parts = []
        for key in ("wortschatz", "hoeren", "grammatik", "sprechen"):
            if getattr(self, key) is None:
                parts.append(key)
        if self.hoeren is not None and not self.audio_file:
            parts.append("audio")
        return parts


# ---------------------------------------------------------------------------
# Bewertungen
# ---------------------------------------------------------------------------
class LoggedError(_Strict):
    category: str = Field(description="Fehlerkategorie aus der vorgegebenen Liste")
    original: str = Field(description="Fehlerhafte Stelle wörtlich")
    correction: str
    reason: str = Field(description="Kurze Begründung auf Deutsch")


class OpenAnswerResult(_Strict):
    question_index: int
    score: Literal[0, 1, 2] = Field(description="0 = falsch, 1 = teilweise, 2 = vollständig richtig")
    feedback: str
    language_errors: list[LoggedError]


class OpenAnswerGrading(_Strict):
    results: list[OpenAnswerResult]


class GrammarExerciseResult(_Strict):
    id: int
    correct: bool
    corrected_answer: str
    explanation_de: str
    explanation_en: str
    category: str = Field(description="Fehlerkategorie aus der vorgegebenen Liste (bei richtigen Antworten das Grammatikthema)")


class GrammarGrading(_Strict):
    results: list[GrammarExerciseResult]
    summary_de: str = Field(description="2–3 Sätze Gesamtfeedback")


class Chunk(_Strict):
    chunk: str
    en: str
    example: str


class SpeakingFeedback(_Strict):
    errors: list[LoggedError]
    corrected_version: str = Field(description="Meine Antwort, nur korrigiert, Inhalt unverändert")
    c1_version: str = Field(description="Auf C1-Niveau verbesserte Version")
    chunks: list[Chunk] = Field(description="Genau 3 nützliche Chunks zum Lernen")
    follow_up_question: str = Field(description="Eine Nachfrage, wie sie ein Interviewer stellen würde")
    overall_comment: str = Field(description="1–2 Sätze: Stärken und wichtigster Verbesserungspunkt")


# ---------------------------------------------------------------------------
# Vorstellungsgespräche
# ---------------------------------------------------------------------------
class GrammarNote(_Strict):
    rule: str = Field(description="Die Regel in wenigen Worten, z.B. 'Verb am Ende im Nebensatz'")
    example_wrong: str = Field(description="Meine Formulierung wörtlich")
    example_right: str
    explanation: str = Field(description="1–2 kurze Sätze auf Deutsch, B1-verständlich")


class StarPart(_Strict):
    part: Literal["Situation", "Aufgabe", "Handlung", "Ergebnis"]
    present: bool
    hint: str = Field(description="Was fehlt oder was gut ist, ein kurzer Satz")


class StructureFeedback(_Strict):
    clear: bool = Field(description="Ist die Antwort klar und beantwortet sie die Frage direkt?")
    concrete: bool = Field(description="Enthält sie konkrete Beispiele, Zahlen oder Ergebnisse?")
    star: list[StarPart] = Field(description="Nur bei Erfahrungsfragen: genau 4 Einträge (S, A, H, E). Sonst leere Liste.")
    comment: str = Field(description="2–3 kurze Sätze zur Struktur")


class InterviewFeedback(_Strict):
    corrected_marked: str = Field(
        description="Meine Antwort korrigiert, Inhalt unverändert. Jede Änderung als [[falsch->richtig]] markiert; "
                    "gestrichene Wörter als [[falsch->]], eingefügte als [[->neu]].")
    errors: list[LoggedError] = Field(description="Alle relevanten Fehler, wichtigste zuerst, maximal 8")
    grammar_notes: list[GrammarNote] = Field(description="Maximal 3, wichtigste zuerst")
    structure: StructureFeedback
    b2_version: str = Field(description="Bessere Version auf B2-Niveau zum Lernen, natürlich gesprochen, 45–90 Sekunden")
    score: int = Field(ge=1, le=10, description="Gesamtpunktzahl 1–10 (Sprache, Inhalt, Struktur)")
    score_reason: str = Field(description="Ein Satz: warum diese Punktzahl")

    @field_validator("grammar_notes")
    @classmethod
    def _max_three(cls, v: list) -> list:
        return v[:3]


# ---------------------------------------------------------------------------
# JSON-Schema für die API
# ---------------------------------------------------------------------------
_UNSUPPORTED_KEYS = {
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "minLength", "maxLength", "pattern", "minItems", "maxItems", "uniqueItems",
    "default", "title", "examples",
}


def to_api_schema(model: type[BaseModel], categories: list[str] | None = None) -> dict[str, Any]:
    """Pydantic-Schema -> Schema, das die Structured-Outputs-API akzeptiert.

    - entfernt nicht unterstützte Constraints (die prüft Pydantic lokal)
    - setzt additionalProperties: false und alle Felder als required
    - setzt ein enum für jedes Feld namens `category`, falls `categories` gegeben
    """
    schema = copy.deepcopy(model.model_json_schema())

    def walk(node: Any, prop_name: str | None = None) -> Any:
        if isinstance(node, dict):
            for k in list(node.keys()):
                if k in _UNSUPPORTED_KEYS:
                    node.pop(k)
            if node.get("type") == "object" or "properties" in node:
                node["additionalProperties"] = False
                props = node.get("properties", {})
                node["required"] = list(props.keys())
                for name, sub in props.items():
                    walk(sub, name)
            for key in ("items", "anyOf", "allOf", "$defs"):
                if key in node:
                    val = node[key]
                    if isinstance(val, dict) and key == "$defs":
                        for sub in val.values():
                            walk(sub)
                    elif isinstance(val, list):
                        for sub in val:
                            walk(sub)
                    else:
                        walk(val)
            if categories and prop_name == "category" and node.get("type") == "string":
                node["enum"] = list(categories)
        return node

    return walk(schema)


def swiss_spelling(obj: Any) -> Any:
    """Ersetzt ß durch ss in allen Strings (Schweizer Standarddeutsch)."""
    if isinstance(obj, str):
        return obj.replace("ß", "ss").replace("ẞ", "SS")
    if isinstance(obj, list):
        return [swiss_spelling(x) for x in obj]
    if isinstance(obj, dict):
        return {k: swiss_spelling(v) for k, v in obj.items()}
    return obj
