"""YAML-Laden, Längenschätzung, Bewertung und Verlauf der Interview-Seiten."""
import pytest

from trainer import config, db, interview


# ------------------------------------------------------------------ Demo-Inhalte (examples/)
@pytest.fixture()
def examples(monkeypatch):
    """Immer die versionierten Demo-Inhalte, nie die privaten unter data/interview/."""
    monkeypatch.setattr(config, "INTERVIEW_DIR", config.EXAMPLES_DIR / "interview")


def test_example_content_loads(examples):
    qs = interview.load_questions("beispiel-ag")
    assert len(qs) == 13
    assert {q.kategorie for q in qs} == set(interview.CATEGORIES)
    assert len({q.id for q in qs}) == len(qs)
    assert interview.companies() == ["beispiel-ag"]
    assert interview.display_name("beispiel-ag") == "Beispiel AG"


def test_shipped_content_uses_swiss_spelling():
    paths = list((config.EXAMPLES_DIR / "interview").rglob("*.yaml")) + list(config.CONFIG_DIR.glob("*.yaml"))
    assert paths
    for path in paths:
        assert "ß" not in path.read_text(encoding="utf-8"), path


def test_example_profile_contains_rules(examples):
    p = interview.load_profile("beispiel-ag")
    assert any("1. April" in r for r in p["regeln"])
    assert "B1 zertifiziert" in interview.profile_text("beispiel-ag")


def test_private_data_takes_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("DT_INTERVIEW_DIR", raising=False)
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "EXAMPLES_DIR", tmp_path / "examples")
    assert config._interview_dir() == tmp_path / "examples" / "interview"
    (tmp_path / "data" / "interview").mkdir(parents=True)
    assert config._interview_dir() == tmp_path / "data" / "interview"
    monkeypatch.setenv("DT_INTERVIEW_DIR", str(tmp_path / "x"))
    assert config._interview_dir() == tmp_path / "x"


def test_local_profile_takes_precedence(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    (tmp_path / "profile.yaml").write_text("name: Demo\n", encoding="utf-8")
    assert config.profile_path().name == "profile.yaml"
    (tmp_path / "profile.local.yaml").write_text("name: Ich\n", encoding="utf-8")
    assert config.profile_path().name == "profile.local.yaml"
    assert config.profile_text() == "name: Ich"


# ------------------------------------------------------------------ YAML-Fehler
@pytest.fixture()
def iv_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "INTERVIEW_DIR", tmp_path)
    (tmp_path / "acme").mkdir()
    (tmp_path / "profile.yaml").write_text("name: Test\nregeln: [a]\n", encoding="utf-8")
    return tmp_path


def _write(iv_dir, text):
    (iv_dir / "acme" / "questions.yaml").write_text(text, encoding="utf-8")


def test_minimal_question_gets_defaults(iv_dir):
    _write(iv_dir, "fragen:\n  - id: x1\n    kategorie: Technik\n    frage: Was?\n    musterantwort:\n")
    q = interview.load_questions("acme")[0]
    assert (q.typ, q.status, q.musterantwort, q.has_model_answer) == ("normal", "Platzhalter", "", False)


def test_unknown_category_is_reported(iv_dir):
    _write(iv_dir, "fragen:\n  - id: x1\n    kategorie: Sport\n    frage: Was?\n")
    with pytest.raises(interview.InterviewDataError, match="x1.*kategorie"):
        interview.load_questions("acme")


def test_duplicate_ids_are_reported(iv_dir):
    _write(iv_dir, "fragen:\n  - {id: a, kategorie: Technik, frage: A}\n  - {id: a, kategorie: Technik, frage: B}\n")
    with pytest.raises(interview.InterviewDataError, match="doppelt"):
        interview.load_questions("acme")


def test_broken_yaml_and_missing_list(iv_dir):
    _write(iv_dir, "fragen: [unclosed\n")
    with pytest.raises(interview.InterviewDataError, match="YAML-Fehler"):
        interview.load_questions("acme")
    _write(iv_dir, "andere: 1\n")
    with pytest.raises(interview.InterviewDataError, match="fragen"):
        interview.load_questions("acme")


def test_company_profile_overrides_shared(iv_dir):
    (iv_dir / "acme" / "profile.yaml").write_text("regeln: [b]\n", encoding="utf-8")
    assert interview.load_profile("acme") == {"name": "Test", "regeln": ["b"]}


def test_rueckfrage_shows_task_on_front():
    q = interview.Question(id="r", kategorie="Rückfragen", frage="Wie?", aufgabe="Frag nach X.")
    assert q.prompt == "Frag nach X."


# ------------------------------------------------------------------ Länge
def test_estimate_and_verdict():
    text = " ".join(["Wort"] * 120)
    assert interview.estimate_seconds(text, wpm=120) == pytest.approx(60)
    assert interview.length_verdict(30, (45, 90)) == "zu kurz"
    assert interview.length_verdict(60, (45, 90)) == "gut"
    assert interview.length_verdict(91, (45, 90)) == "zu lang"
    assert interview.word_count("Ich heisse Alex, ich komme aus Genf.") == 7


# ------------------------------------------------------------------ Bewertung
def test_scores_are_normalised():
    assert interview.score_from_ai(7) == 0.7
    assert interview.score_from_ai(15) == 1.0
    assert interview.score_from_self(1) == 0.0
    assert interview.score_from_self(5) == 1.0
    assert interview.score_from_self(3) == 0.5
    with pytest.raises(ValueError):
        interview.score_from_self(0)


def test_recent_average_uses_last_three():
    assert interview.recent_average([]) is None
    assert interview.recent_average([0.0, 1.0, 1.0, 0.4]) == pytest.approx(0.8)


def test_review_order_weak_first_then_new_then_strong():
    ids = ["strong", "new", "weak", "weaker", "new2"]
    history = {"strong": [0.9, 0.8], "weak": [0.6], "weaker": [1.0, 0.2, 0.1, 0.3]}
    assert interview.review_order(ids, history) == ["weaker", "weak", "new", "new2", "strong"]


def test_marked_correction():
    t = "Ich [[habe->bin]] nach Basel [[gegangen->gezogen]].[[->Seit 2021.]] [[sehr->]]"
    md = interview.render_marked(t)
    assert ":red[~~habe~~] :green[**bin**]" in md
    assert interview.strip_marks(t) == "Ich bin nach Basel gezogen.Seit 2021."


# ------------------------------------------------------------------ Verlauf (SQLite)
def test_attempt_history_roundtrip(tmp_data):
    db.add_iv_attempt("beispiel-ag", "mot-01", "Motivation", "offline", "Antwort 1", None, 0.25, 50)
    db.add_iv_attempt("beispiel-ag", "mot-01", "Motivation", "ki", "Antwort 2", {"score": 8}, 0.8, 70)
    db.add_iv_attempt("beispiel-ag", "tech-01", "Technik", "ki", "X", None, 0.5)
    db.add_iv_attempt("andere-ag", "mot-01", "Motivation", "ki", "anders", None, 0.1)

    rows = db.iv_attempts("beispiel-ag", "mot-01")
    assert [r["answer"] for r in rows] == ["Antwort 2", "Antwort 1"]  # neueste zuerst
    assert rows[0]["feedback"] == {"score": 8}
    assert rows[0]["created_at"]
    assert db.iv_score_history("beispiel-ag") == {"mot-01": [0.25, 0.8], "tech-01": [0.5]}
    assert db.iv_score_history("andere-ag") == {"mot-01": [0.1]}


def test_practice_time_ignores_zero(tmp_data):
    db.add_iv_time("beispiel-ag", "fragen", 0)
    db.add_iv_time("beispiel-ag", "fragen", 42.5)
    with db.conn() as c:
        assert c.execute("SELECT SUM(seconds) FROM iv_time").fetchone()[0] == 42.5


def test_feedback_schema_is_api_compatible():
    from trainer.schemas import InterviewFeedback, to_api_schema

    schema = to_api_schema(InterviewFeedback, ["Kasus", "Satzbau"])
    assert "minimum" not in str(schema) and "maximum" not in str(schema)
    assert set(schema["required"]) == set(InterviewFeedback.model_fields)


# ------------------------------------------------------------------ Aufnahme / Spracherkennung
def test_answer_seconds_prefers_recording():
    assert interview.answer_seconds("eins zwei", 74.2) == (74.2, True)
    secs, measured = interview.answer_seconds(" ".join(["Wort"] * 60))
    assert not measured and secs > 0


def test_company_info_and_stt_hint(iv_dir):
    assert interview.display_name("acme") == "Acme"
    assert interview.stt_hint("acme") == ""
    (iv_dir / "acme" / "company.yaml").write_text("name: ACME AG\nbegriffe: [Team Alpha, BigQuery]\n",
                                                  encoding="utf-8")
    assert interview.display_name("acme") == "ACME AG"
    assert interview.stt_hint("acme") == "Team Alpha, BigQuery."


def test_example_hint_has_team_names(examples):
    assert "Team Datenplattform" in interview.stt_hint("beispiel-ag")


def test_old_attempts_table_gets_new_columns(tmp_path, monkeypatch):
    """Eine Datenbank aus der ersten Version (ohne Aufnahme-Spalten) wird beim Start ergänzt."""
    import sqlite3

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "old.db")
    c = sqlite3.connect(tmp_path / "old.db")
    c.execute("""CREATE TABLE iv_attempts (id INTEGER PRIMARY KEY AUTOINCREMENT, company TEXT NOT NULL,
                 question_id TEXT NOT NULL, category TEXT NOT NULL, mode TEXT NOT NULL, answer TEXT NOT NULL,
                 feedback TEXT, score REAL, est_seconds REAL, created_at TEXT NOT NULL)""")
    c.execute("""INSERT INTO iv_attempts(company, question_id, category, mode, answer, score, created_at)
                 VALUES('beispiel-ag','mot-01','Motivation','offline','alt',0.5,'2026-12-09T10:00:00')""")
    c.commit()
    c.close()
    db.init()
    db.init()  # zweimal: darf nichts doppelt anlegen
    db.add_iv_attempt("beispiel-ag", "mot-01", "Motivation", "ki", "neu", None, 0.9, 60, "/x.wav", 71.0)
    rows = db.iv_attempts("beispiel-ag", "mot-01")
    assert rows[0]["spoken_seconds"] == 71.0 and rows[0]["audio_path"] == "/x.wav"
    assert rows[1]["answer"] == "alt" and rows[1]["spoken_seconds"] is None
