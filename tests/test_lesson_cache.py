from trainer import curriculum, db, lesson as lesson_mod, llm
from trainer.schemas import Lesson
from tests.sample_data import sample_lesson


def test_get_or_create_is_cached_and_advances_pointer_once(tmp_data):
    d = "2026-11-01"
    first = lesson_mod.get_or_create(d)
    assert lesson_mod.lesson_path(d).exists()
    assert db.get_state("topic_ptr") == 1
    second = lesson_mod.get_or_create(d)  # zweiter Aufruf: aus Cache, kein neues Thema
    assert second == first
    assert db.get_state("topic_ptr") == 1


def test_cached_lesson_is_not_regenerated(tmp_data, monkeypatch):
    d = "2026-11-02"
    data = sample_lesson(d)
    lesson = Lesson.model_validate(data)
    lesson.audio_file = "hoeren.mp3"
    lesson_mod.save(lesson)
    (lesson_mod.lesson_dir(d) / "hoeren.mp3").write_bytes(b"ID3")

    def boom(*a, **k):
        raise AssertionError("LLM darf nicht aufgerufen werden")

    monkeypatch.setattr(llm, "structured", boom)
    loaded = lesson_mod.get_or_create(d)
    assert loaded.missing_parts() == []
    assert lesson_mod.generate_missing(loaded) == {}


def test_partial_failure_keeps_successful_parts(tmp_data, monkeypatch):
    d = "2026-11-03"
    full = Lesson.model_validate(sample_lesson(d))
    lesson = lesson_mod.get_or_create(d)

    def fake(prompt, model_cls, **kw):
        if model_cls.__name__ == "GrammatikSection":
            raise llm.LLMError("Serverfehler", retryable=True)
        return {"WortschatzSection": full.wortschatz, "HoerenSection": full.hoeren,
                "SprechenSection": full.sprechen}[model_cls.__name__]

    monkeypatch.setattr(llm, "structured", fake)
    monkeypatch.setattr(lesson_mod.tts, "synthesize_listening",
                        lambda sec, dd, out: (out.mkdir(parents=True, exist_ok=True), (out / "hoeren.mp3").write_bytes(b"x"), out / "hoeren.mp3")[2])
    failures = lesson_mod.generate_missing(lesson)
    assert list(failures) == ["grammatik"]

    cached = lesson_mod.load(d)
    assert cached.wortschatz and cached.hoeren and cached.sprechen and cached.audio_file
    assert cached.missing_parts() == ["grammatik"]
    assert db.vocab_counts()["total"] == len(full.wortschatz.vocab)


def test_adaptive_grammar_review():
    topics = ["A", "B"]
    gram = ["Relativsätze", "Passiv", "Konjunktiv II"]
    p = curriculum.plan_next(topics, gram, 0, 1, {"Relativsätze": 3, "Kasus": 9}, threshold=3)
    assert p.grammar_point == "Relativsätze" and p.grammar_is_review
    assert p.next_grammar_ptr == 1  # Progression pausiert
    # Nicht zweimal hintereinander dieselbe Wiederholung
    p2 = curriculum.plan_next(topics, gram, 1, 1, {"Relativsätze": 4}, 3, last_lesson=("Relativsätze", True))
    assert p2.grammar_point == "Passiv" and not p2.grammar_is_review
    # Unter dem Schwellenwert: normale Progression, Themen zyklisch
    p3 = curriculum.plan_next(topics, gram, 3, 2, {"Passiv": 2}, 3)
    assert (p3.topic, p3.grammar_point, p3.next_grammar_ptr) == ("B", "Konjunktiv II", 3)


def test_error_window_counts_last_lessons_only(tmp_data):
    for i, d in enumerate(["2026-10-01", "2026-10-02", "2026-10-03"]):
        db.upsert_lesson(d, "T", "G", False)
        db.log_errors(d, "grammatik", [{"category": "Relativsätze", "original": "x", "correction": "y", "reason": ""}])
    counts = db.error_counts_last_lessons(2, before="2026-10-04")
    assert counts == {"Relativsätze": 2}
