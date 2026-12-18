"""SM-2 Spaced Repetition (SuperMemo 2)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

# Bewertungsknöpfe in der Oberfläche -> SM-2-Qualität (0–5)
RATINGS = {"Nochmal": 1, "Schwer": 3, "Gut": 4, "Leicht": 5}


@dataclass
class CardState:
    easiness: float = 2.5
    interval: int = 0  # Tage
    repetitions: int = 0
    due: date | None = None


def review(state: CardState, quality: int, today: date | None = None) -> CardState:
    """Neuer Zustand nach einer Wiederholung mit Qualität 0–5."""
    if not 0 <= quality <= 5:
        raise ValueError("quality muss zwischen 0 und 5 liegen")
    today = today or date.today()

    if quality < 3:
        repetitions = 0
        interval = 1
    else:
        repetitions = state.repetitions + 1
        if repetitions == 1:
            interval = 1
        elif repetitions == 2:
            interval = 6
        else:
            interval = round(state.interval * state.easiness)

    easiness = state.easiness + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
    easiness = max(1.3, easiness)

    return CardState(easiness=round(easiness, 4), interval=interval, repetitions=repetitions,
                     due=today + timedelta(days=interval))


def is_learned(state: CardState) -> bool:
    """Als „gelernt“ zählt ein Wort ab einem Intervall von 21 Tagen."""
    return state.interval >= 21
