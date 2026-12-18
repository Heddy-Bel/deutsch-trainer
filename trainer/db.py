"""SQLite-Speicher: Lektionen, Vokabeln (SM-2), Ergebnisse, Fehlerprotokoll,
Aufnahmen, Fortschritt."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any, Iterator

from . import config
from .srs import CardState, review

SCHEMA = """
CREATE TABLE IF NOT EXISTS lessons (
    date TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    grammar_point TEXT NOT NULL,
    grammar_is_review INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'neu',          -- neu | laufend | pausiert | abgeschlossen
    current_section INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS section_progress (
    date TEXT NOT NULL,
    section TEXT NOT NULL,
    elapsed REAL NOT NULL DEFAULT 0,             -- Sekunden
    running_since REAL,                          -- Unix-Zeit, NULL = pausiert
    heartbeat REAL,
    completed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (date, section)
);
CREATE TABLE IF NOT EXISTS vocab (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lemma TEXT NOT NULL UNIQUE,
    article TEXT, plural TEXT, word_type TEXT,
    en TEXT, fr TEXT, example TEXT, swiss_note TEXT,
    lesson_date TEXT, topic TEXT,
    easiness REAL NOT NULL DEFAULT 2.5,
    interval INTEGER NOT NULL DEFAULT 0,
    repetitions INTEGER NOT NULL DEFAULT 0,
    due TEXT NOT NULL,
    last_review TEXT
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vocab_id INTEGER NOT NULL, quality INTEGER NOT NULL, reviewed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS answers (
    date TEXT NOT NULL, section TEXT NOT NULL, item TEXT NOT NULL,
    answer TEXT, result TEXT, score REAL, created_at TEXT NOT NULL,
    PRIMARY KEY (date, section, item)
);
CREATE TABLE IF NOT EXISTS errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL, section TEXT NOT NULL, category TEXT NOT NULL,
    example TEXT, correction TEXT, reason TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recordings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL, question_id INTEGER NOT NULL, turn INTEGER NOT NULL,
    question TEXT NOT NULL, audio_path TEXT NOT NULL, transcript TEXT,
    duration REAL, feedback TEXT, created_at TEXT NOT NULL,
    UNIQUE (date, question_id, turn)
);
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS usage (day TEXT PRIMARY KEY, input_tokens INTEGER, output_tokens INTEGER);
-- Vorstellungsgespräche
CREATE TABLE IF NOT EXISTS iv_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT NOT NULL, question_id TEXT NOT NULL, category TEXT NOT NULL,
    mode TEXT NOT NULL,                          -- ki | offline
    answer TEXT NOT NULL, feedback TEXT, score REAL,
    est_seconds REAL, created_at TEXT NOT NULL,
    audio_path TEXT,                             -- Aufnahme (falls gesprochen)
    spoken_seconds REAL                          -- echte Aufnahmedauer
);
CREATE INDEX IF NOT EXISTS iv_attempts_q ON iv_attempts(company, question_id);
CREATE TABLE IF NOT EXISTS iv_time (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT NOT NULL, page TEXT NOT NULL, seconds REAL NOT NULL, created_at TEXT NOT NULL
);
"""


@contextmanager
def conn() -> Iterator[sqlite3.Connection]:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


# Spalten, die nach dem ersten Anlegen einer Tabelle dazugekommen sind
_ADDED_COLUMNS = {"iv_attempts": {"audio_path": "TEXT", "spoken_seconds": "REAL"}}


def init() -> None:
    with conn() as c:
        c.executescript(SCHEMA)
        for table, cols in _ADDED_COLUMNS.items():
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols.items():
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- state
def get_state(key: str, default: Any = None) -> Any:
    with conn() as c:
        row = c.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_state(key: str, value: Any) -> None:
    with conn() as c:
        c.execute("INSERT INTO state(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, json.dumps(value)))


def add_usage(inp: int, out: int) -> None:
    with conn() as c:
        c.execute("""INSERT INTO usage(day, input_tokens, output_tokens) VALUES(?,?,?)
                     ON CONFLICT(day) DO UPDATE SET input_tokens=input_tokens+excluded.input_tokens,
                     output_tokens=output_tokens+excluded.output_tokens""", (date.today().isoformat(), inp, out))


# ---------------------------------------------------------------- lessons
def upsert_lesson(d: str, topic: str, grammar_point: str, is_review: bool) -> None:
    with conn() as c:
        c.execute("""INSERT INTO lessons(date, topic, grammar_point, grammar_is_review, created_at)
                     VALUES(?,?,?,?,?) ON CONFLICT(date) DO UPDATE SET topic=excluded.topic,
                     grammar_point=excluded.grammar_point, grammar_is_review=excluded.grammar_is_review""",
                  (d, topic, grammar_point, int(is_review), _now()))


def get_lesson_row(d: str) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM lessons WHERE date=?", (d,)).fetchone()


def list_lessons() -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute("SELECT * FROM lessons ORDER BY date DESC").fetchall()


def delete_lesson_data(d: str) -> None:
    """Fortschritt, Antworten, Fehler und Aufnahmen eines Tages löschen (Neu-Erstellung)."""
    with conn() as c:
        for table in ("lessons", "section_progress", "answers", "errors", "recordings"):
            c.execute(f"DELETE FROM {table} WHERE date=?", (d,))


def set_lesson_status(d: str, status: str, current_section: int | None = None) -> None:
    with conn() as c:
        if current_section is None:
            c.execute("UPDATE lessons SET status=? WHERE date=?", (status, d))
        else:
            c.execute("UPDATE lessons SET status=?, current_section=? WHERE date=?", (status, current_section, d))
        if status == "abgeschlossen":
            c.execute("UPDATE lessons SET completed_at=? WHERE date=?", (_now(), d))


# ---------------------------------------------------------------- timer / progress
def section_state(d: str, section: str) -> dict:
    with conn() as c:
        row = c.execute("SELECT * FROM section_progress WHERE date=? AND section=?", (d, section)).fetchone()
        if row is None:
            c.execute("INSERT INTO section_progress(date, section) VALUES(?,?)", (d, section))
            return {"elapsed": 0.0, "running_since": None, "heartbeat": None, "completed": 0}
    return dict(row)


def section_elapsed(d: str, section: str, now: float | None = None) -> float:
    s = section_state(d, section)
    now = now or time.time()
    extra = (now - s["running_since"]) if s["running_since"] else 0.0
    return s["elapsed"] + extra


def start_section(d: str, section: str) -> None:
    section_state(d, section)
    now = time.time()
    with conn() as c:
        c.execute("""UPDATE section_progress SET running_since=COALESCE(running_since, ?), heartbeat=?
                     WHERE date=? AND section=?""", (now, now, d, section))


def pause_section(d: str, section: str, at: float | None = None) -> None:
    s = section_state(d, section)
    if not s["running_since"]:
        return
    at = at or time.time()
    with conn() as c:
        c.execute("""UPDATE section_progress SET elapsed=?, running_since=NULL, heartbeat=?
                     WHERE date=? AND section=?""",
                  (s["elapsed"] + max(0.0, at - s["running_since"]), at, d, section))


def heartbeat(d: str, section: str) -> None:
    with conn() as c:
        c.execute("UPDATE section_progress SET heartbeat=? WHERE date=? AND section=? AND running_since IS NOT NULL",
                  (time.time(), d, section))


def recover_stale_timers(max_gap: float = 90.0) -> None:
    """Läuft ein Timer noch, obwohl die App geschlossen wurde, wird er beim
    letzten Lebenszeichen pausiert, damit keine Phantomzeit gezählt wird."""
    now = time.time()
    with conn() as c:
        rows = c.execute("SELECT * FROM section_progress WHERE running_since IS NOT NULL").fetchall()
    for r in rows:
        hb = r["heartbeat"] or r["running_since"]
        if now - hb > max_gap:
            pause_section(r["date"], r["section"], at=hb)
            with conn() as c:
                c.execute("UPDATE lessons SET status='pausiert' WHERE date=? AND status='laufend'", (r["date"],))


def complete_section(d: str, section: str) -> None:
    pause_section(d, section)
    with conn() as c:
        c.execute("UPDATE section_progress SET completed=1 WHERE date=? AND section=?", (d, section))


def completed_sections(d: str) -> set[str]:
    with conn() as c:
        rows = c.execute("SELECT section FROM section_progress WHERE date=? AND completed=1", (d,)).fetchall()
    return {r["section"] for r in rows}


def total_seconds_by_day() -> dict[str, float]:
    with conn() as c:
        rows = c.execute("SELECT date, SUM(elapsed) AS s FROM section_progress GROUP BY date").fetchall()
    return {r["date"]: r["s"] or 0.0 for r in rows}


# ---------------------------------------------------------------- vocab / SRS
def add_vocab(items: list[dict], lesson_date: str, topic: str) -> int:
    """Neue Wörter anlegen (fällig ab morgen). Bereits vorhandene Lemmata werden übersprungen."""
    due = (date.fromisoformat(lesson_date) + timedelta(days=1)).isoformat()
    added = 0
    with conn() as c:
        for v in items:
            cur = c.execute("""INSERT OR IGNORE INTO vocab(lemma, article, plural, word_type, en, fr, example, swiss_note,
                               lesson_date, topic, due) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                            (v["lemma"], v.get("article", ""), v.get("plural", ""), v.get("word_type", ""), v.get("en", ""),
                             v.get("fr", ""), v.get("example", ""), v.get("swiss_note", ""), lesson_date, topic, due))
            added += cur.rowcount
    return added


def due_vocab(on: date | None = None, limit: int = 50) -> list[sqlite3.Row]:
    on = on or date.today()
    with conn() as c:
        return c.execute("SELECT * FROM vocab WHERE due<=? ORDER BY due, id LIMIT ?", (on.isoformat(), limit)).fetchall()


def search_vocab(q: str = "") -> list[sqlite3.Row]:
    like = f"%{q}%"
    with conn() as c:
        return c.execute("""SELECT * FROM vocab WHERE lemma LIKE ? OR en LIKE ? OR fr LIKE ? OR topic LIKE ?
                            ORDER BY lemma COLLATE NOCASE""", (like, like, like, like)).fetchall()


def review_vocab(vocab_id: int, quality: int, today: date | None = None) -> CardState:
    today = today or date.today()
    with conn() as c:
        row = c.execute("SELECT * FROM vocab WHERE id=?", (vocab_id,)).fetchone()
        if row is None:
            raise KeyError(vocab_id)
        new = review(CardState(row["easiness"], row["interval"], row["repetitions"]), quality, today)
        c.execute("UPDATE vocab SET easiness=?, interval=?, repetitions=?, due=?, last_review=? WHERE id=?",
                  (new.easiness, new.interval, new.repetitions, new.due.isoformat(), _now(), vocab_id))
        c.execute("INSERT INTO reviews(vocab_id, quality, reviewed_at) VALUES(?,?,?)", (vocab_id, quality, _now()))
    return new


def vocab_counts() -> dict[str, int]:
    with conn() as c:
        total = c.execute("SELECT COUNT(*) FROM vocab").fetchone()[0]
        learned = c.execute("SELECT COUNT(*) FROM vocab WHERE interval>=21").fetchone()[0]
        reviewed = c.execute("SELECT COUNT(*) FROM vocab WHERE repetitions>0").fetchone()[0]
        due = c.execute("SELECT COUNT(*) FROM vocab WHERE due<=?", (date.today().isoformat(),)).fetchone()[0]
    return {"total": total, "learned": learned, "reviewed": reviewed, "due": due}


# ---------------------------------------------------------------- answers
def save_answer(d: str, section: str, item: str, answer: Any, result: Any = None, score: float | None = None) -> None:
    with conn() as c:
        c.execute("""INSERT INTO answers(date, section, item, answer, result, score, created_at) VALUES(?,?,?,?,?,?,?)
                     ON CONFLICT(date, section, item) DO UPDATE SET answer=excluded.answer, result=excluded.result,
                     score=excluded.score, created_at=excluded.created_at""",
                  (d, section, item, json.dumps(answer, ensure_ascii=False),
                   json.dumps(result, ensure_ascii=False) if result is not None else None, score, _now()))


def get_answer(d: str, section: str, item: str) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT * FROM answers WHERE date=? AND section=? AND item=?", (d, section, item)).fetchone()
    if not row:
        return None
    return {"answer": json.loads(row["answer"]) if row["answer"] else None,
            "result": json.loads(row["result"]) if row["result"] else None, "score": row["score"]}


def section_scores() -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute("SELECT date, section, item, score FROM answers WHERE score IS NOT NULL ORDER BY date").fetchall()


# ---------------------------------------------------------------- errors
def log_errors(d: str, section: str, errors: list[dict]) -> None:
    with conn() as c:
        for e in errors:
            c.execute("""INSERT INTO errors(date, section, category, example, correction, reason, created_at)
                         VALUES(?,?,?,?,?,?,?)""",
                      (d, section, e.get("category") or "Sonstiges", e.get("original", ""), e.get("correction", ""),
                       e.get("reason", ""), _now()))


def clear_errors(d: str, section: str, item_prefix: str | None = None) -> None:
    with conn() as c:
        c.execute("DELETE FROM errors WHERE date=? AND section=?", (d, section))


def all_errors() -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute("SELECT * FROM errors ORDER BY date DESC, id DESC").fetchall()


def top_recent_mistakes(n: int = 3, days: int = 14, before: str | None = None) -> list[dict]:
    """Die n häufigsten Fehlerkategorien der letzten `days` Tage, mit jüngstem Beispiel."""
    before = before or date.today().isoformat()
    since = (date.fromisoformat(before) - timedelta(days=days)).isoformat()
    with conn() as c:
        cats = c.execute("""SELECT category, COUNT(*) AS n FROM errors WHERE date>=? AND date<?
                            GROUP BY category ORDER BY n DESC, MAX(id) DESC LIMIT ?""", (since, before, n)).fetchall()
        out = []
        for cat in cats:
            ex = c.execute("""SELECT example, correction, reason, date FROM errors WHERE category=? AND date>=? AND date<?
                              ORDER BY id DESC LIMIT 1""", (cat["category"], since, before)).fetchone()
            out.append({"category": cat["category"], "count": cat["n"], **dict(ex)})
    return out


def error_counts_last_lessons(window: int, before: str) -> dict[str, int]:
    """Fehler je Kategorie in den letzten `window` Lektionen vor dem Datum `before`."""
    with conn() as c:
        dates = [r["date"] for r in c.execute(
            "SELECT date FROM lessons WHERE date<? ORDER BY date DESC LIMIT ?", (before, window)).fetchall()]
        if not dates:
            return {}
        q = ",".join("?" * len(dates))
        rows = c.execute(f"SELECT category, COUNT(*) AS n FROM errors WHERE date IN ({q}) GROUP BY category", dates).fetchall()
    return {r["category"]: r["n"] for r in rows}


# ---------------------------------------------------------------- recordings
def save_recording(d: str, qid: int, turn: int, question: str, audio_path: str, transcript: str | None,
                   duration: float | None, feedback: Any = None) -> None:
    with conn() as c:
        c.execute("""INSERT INTO recordings(date, question_id, turn, question, audio_path, transcript, duration, feedback, created_at)
                     VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(date, question_id, turn) DO UPDATE SET
                     question=excluded.question, audio_path=excluded.audio_path, transcript=excluded.transcript,
                     duration=excluded.duration, feedback=excluded.feedback""",
                  (d, qid, turn, question, audio_path, transcript, duration,
                   json.dumps(feedback, ensure_ascii=False) if feedback is not None else None, _now()))


def get_recordings(d: str, qid: int | None = None) -> list[dict]:
    with conn() as c:
        if qid is None:
            rows = c.execute("SELECT * FROM recordings WHERE date=? ORDER BY question_id, turn", (d,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM recordings WHERE date=? AND question_id=? ORDER BY turn", (d, qid)).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["feedback"] = json.loads(r["feedback"]) if r["feedback"] else None
        out.append(item)
    return out


def total_recording_count() -> int:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM recordings").fetchone()[0]


# ---------------------------------------------------------------- Vorstellungsgespräche
def add_iv_attempt(company: str, question_id: str, category: str, mode: str, answer: str,
                   feedback: Any = None, score: float | None = None, est_seconds: float | None = None,
                   audio_path: str | None = None, spoken_seconds: float | None = None) -> int:
    with conn() as c:
        cur = c.execute("""INSERT INTO iv_attempts(company, question_id, category, mode, answer, feedback, score,
                           est_seconds, created_at, audio_path, spoken_seconds) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (company, question_id, category, mode, answer,
                         json.dumps(feedback, ensure_ascii=False) if feedback is not None else None,
                         score, est_seconds, _now(), audio_path, spoken_seconds))
        return int(cur.lastrowid)


def iv_attempts(company: str, question_id: str | None = None) -> list[dict]:
    """Versuche, neueste zuerst."""
    with conn() as c:
        if question_id is None:
            rows = c.execute("SELECT * FROM iv_attempts WHERE company=? ORDER BY id DESC", (company,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM iv_attempts WHERE company=? AND question_id=? ORDER BY id DESC",
                             (company, question_id)).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["feedback"] = json.loads(r["feedback"]) if r["feedback"] else None
        out.append(item)
    return out


def iv_score_history(company: str) -> dict[str, list[float]]:
    """Frage-id -> Punktzahlen (0–1) in zeitlicher Reihenfolge."""
    with conn() as c:
        rows = c.execute("SELECT question_id, score FROM iv_attempts WHERE company=? AND score IS NOT NULL ORDER BY id",
                         (company,)).fetchall()
    out: dict[str, list[float]] = {}
    for r in rows:
        out.setdefault(r["question_id"], []).append(r["score"])
    return out


def add_iv_time(company: str, page: str, seconds: float) -> None:
    if seconds <= 0:
        return
    with conn() as c:
        c.execute("INSERT INTO iv_time(company, page, seconds, created_at) VALUES(?,?,?,?)",
                  (company, page, float(seconds), _now()))
