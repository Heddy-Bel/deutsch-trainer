"""Auswahl von Thema und Grammatikpunkt für eine neue Lektion."""
from __future__ import annotations

from dataclasses import dataclass

from . import config, db


@dataclass
class Plan:
    topic: str
    grammar_point: str
    grammar_is_review: bool
    next_topic_ptr: int
    next_grammar_ptr: int
    review_reason: str = ""


def plan_next(
    topics: list[str],
    grammar_points: list[str],
    topic_ptr: int,
    grammar_ptr: int,
    error_counts: dict[str, int],
    threshold: int = 3,
    last_lesson: tuple[str, bool] | None = None,
) -> Plan:
    """Reine Funktion (testbar).

    error_counts: Fehler je Kategorie in den letzten N Lektionen.
    last_lesson: (Grammatikpunkt, war_wiederholung) der letzten Lektion.
    """
    if not topics:
        raise ValueError("Die Themenliste (config/topics.yaml) ist leer.")
    if not grammar_points:
        raise ValueError("Die Grammatikliste (config/grammar.yaml) ist leer.")

    topic = topics[topic_ptr % len(topics)]

    candidates = sorted(
        ((error_counts.get(g, 0), g) for g in grammar_points if error_counts.get(g, 0) >= threshold),
        key=lambda x: (-x[0], grammar_points.index(x[1])),
    )
    # Nicht zweimal hintereinander dasselbe Thema als Wiederholung einplanen
    if last_lesson and last_lesson[1]:
        candidates = [c for c in candidates if c[1] != last_lesson[0]]

    if candidates:
        count, g = candidates[0]
        return Plan(topic, g, True, topic_ptr + 1, grammar_ptr,
                    review_reason=f"{count} Fehler zu „{g}“ in den letzten Lektionen")

    g = grammar_points[grammar_ptr % len(grammar_points)]
    return Plan(topic, g, False, topic_ptr + 1, grammar_ptr + 1)


def plan_for(lesson_date: str) -> Plan:
    gcfg = config.grammar_config()
    counts = db.error_counts_last_lessons(int(gcfg["review_window"]), before=lesson_date)
    previous = [r for r in db.list_lessons() if r["date"] < lesson_date]
    last = (previous[0]["grammar_point"], bool(previous[0]["grammar_is_review"])) if previous else None
    return plan_next(
        config.topics(),
        gcfg["grammar"],
        int(db.get_state("topic_ptr", 0)),
        int(db.get_state("grammar_ptr", 0)),
        counts,
        int(gcfg["review_threshold"]),
        last,
    )


def commit(plan: Plan) -> None:
    db.set_state("topic_ptr", plan.next_topic_ptr)
    db.set_state("grammar_ptr", plan.next_grammar_ptr)


def skip_topic() -> None:
    db.set_state("topic_ptr", int(db.get_state("topic_ptr", 0)) + 1)


def repeat_last_topic() -> None:
    db.set_state("topic_ptr", max(0, int(db.get_state("topic_ptr", 0)) - 1))


def upcoming_topic() -> str:
    t = config.topics()
    return t[int(db.get_state("topic_ptr", 0)) % len(t)] if t else ""


def set_next_topic(index: int) -> None:
    db.set_state("topic_ptr", index)
