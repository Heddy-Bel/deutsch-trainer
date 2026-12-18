from datetime import date

import pytest

from trainer.srs import CardState, is_learned, review

TODAY = date(2026, 11, 1)


def test_first_reviews_follow_sm2_intervals():
    s = review(CardState(), 4, TODAY)
    assert (s.repetitions, s.interval, s.due) == (1, 1, date(2026, 11, 2))
    s = review(s, 4, TODAY)
    assert (s.repetitions, s.interval) == (2, 6)
    s = review(s, 4, TODAY)
    assert s.repetitions == 3
    assert s.interval == 15  # EF bleibt bei q=4 gleich (2.5) -> 6 * 2.5


def test_failed_review_resets_repetitions():
    s = CardState(easiness=2.5, interval=15, repetitions=3)
    s = review(s, 1, TODAY)
    assert s.repetitions == 0 and s.interval == 1
    assert s.easiness < 2.5


def test_easiness_never_below_floor():
    s = CardState()
    for _ in range(20):
        s = review(s, 0, TODAY)
    assert s.easiness == pytest.approx(1.3)


def test_easy_increases_easiness():
    assert review(CardState(), 5, TODAY).easiness > 2.5


def test_invalid_quality():
    with pytest.raises(ValueError):
        review(CardState(), 6, TODAY)


def test_learned_threshold():
    assert not is_learned(CardState(interval=20))
    assert is_learned(CardState(interval=21))


def test_db_review_updates_card(tmp_data):
    from trainer import db

    db.add_vocab([{"lemma": "Massnahme", "article": "die", "plural": "die Massnahmen", "word_type": "Nomen",
                   "en": "measure", "fr": "mesure", "example": "Wir ergreifen Massnahmen.", "swiss_note": ""}],
                 "2026-11-01", "Test")
    assert db.due_vocab(date(2026, 11, 1)) == []          # neu: erst ab morgen fällig
    row = db.due_vocab(date(2026, 11, 2))[0]
    new = db.review_vocab(row["id"], 4, today=date(2026, 11, 2))
    assert new.interval == 1
    assert db.due_vocab(date(2026, 11, 2)) == []
    assert len(db.due_vocab(date(2026, 11, 3))) == 1
    # Duplikate werden ignoriert
    assert db.add_vocab([{"lemma": "Massnahme"}], "2026-11-02", "Test") == 0
