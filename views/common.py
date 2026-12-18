"""Gemeinsame UI-Bausteine."""
from __future__ import annotations

import random
from datetime import date

import streamlit as st

from trainer import config, db, llm, srs, stt, tts


def fmt_mmss(seconds: float) -> str:
    sign = "-" if seconds < 0 else ""
    s = int(abs(seconds))
    return f"{sign}{s // 60:02d}:{s % 60:02d}"


def english_notes_on() -> bool:
    if "english_notes" not in st.session_state:
        st.session_state.english_notes = bool(config.settings().get("ui", {}).get("english_notes", True))
    return st.session_state.english_notes


def show_error(e: Exception, retry_label: str | None = None, key: str | None = None) -> bool:
    """Fehlermeldung anzeigen; gibt True zurück, wenn „Erneut versuchen“ geklickt wurde."""
    if isinstance(e, llm.LLMError):
        st.error(e.message)
        if e.detail:
            with st.expander("Technische Details"):
                st.code(e.detail[:3000])
        retry = e.retryable
    elif isinstance(e, (tts.TTSError, stt.STTError)):
        st.error(str(e))
        retry = True
    else:
        st.error(f"Unerwarteter Fehler: {type(e).__name__}: {e}")
        retry = True
    if retry and retry_label and key:
        return st.button(retry_label, key=key, icon=":material/refresh:")
    return False


def word_label(row) -> str:
    art = f"{row['article']} " if row["article"] else ""
    plural = f" ({row['plural']})" if row["plural"] else ""
    return f"{art}{row['lemma']}{plural}"


def flashcards(rows: list, key: str, show_topic: bool = False) -> None:
    """SRS-Karteikarten: Vorderseite EN/FR → deutsches Wort produzieren."""
    if not rows:
        st.success("Keine Karten fällig. 🎉")
        return
    state_key = f"fc_{key}"
    if state_key not in st.session_state:
        ids = [r["id"] for r in rows]
        st.session_state[state_key] = {"queue": ids, "reveal": False, "done": 0}
    s = st.session_state[state_key]
    by_id = {r["id"]: r for r in rows}
    s["queue"] = [i for i in s["queue"] if i in by_id]

    if not s["queue"]:
        st.success(f"Fertig – {s['done']} Karten wiederholt.")
        if st.button("Nochmal von vorn", key=f"{key}_restart"):
            del st.session_state[state_key]
            st.rerun()
        return

    st.caption(f"Noch {len(s['queue'])} Karten · {s['done']} erledigt")
    row = by_id[s["queue"][0]]
    with st.container(border=True):
        st.markdown(f"#### 🇬🇧 {row['en']}  \n🇫🇷 {row['fr']}")
        st.caption(f"{row['word_type']}" + (f" · Thema: {row['topic']}" if show_topic else ""))
        if not s["reveal"]:
            if st.button("Aufdecken", key=f"{key}_reveal", type="primary"):
                s["reveal"] = True
                st.rerun()
        else:
            st.markdown(f"### {word_label(row)}")
            st.markdown(f"_{row['example']}_")
            if row["swiss_note"]:
                st.caption(f"🇨🇭 {row['swiss_note']}")
            cols = st.columns(len(srs.RATINGS))
            for col, (label, q) in zip(cols, srs.RATINGS.items()):
                if col.button(label, key=f"{key}_{label}", width="stretch"):
                    new = db.review_vocab(row["id"], q)
                    s["queue"].pop(0)
                    if q < 3:  # später in dieser Runde nochmal
                        s["queue"].insert(min(len(s["queue"]), random.randint(2, 5)), row["id"])
                    s["done"] += 1
                    s["reveal"] = False
                    st.toast(f"Nächste Wiederholung in {new.interval} Tag(en)")
                    st.rerun()


def streak(days_studied: set[str]) -> int:
    d = date.today()
    if d.isoformat() not in days_studied:
        d = date.fromordinal(d.toordinal() - 1)  # heute noch nicht gelernt: Serie bis gestern zählt
    n = 0
    while d.isoformat() in days_studied:
        n += 1
        d = date.fromordinal(d.toordinal() - 1)
    return n


def studied_days() -> set[str]:
    with db.conn() as c:
        rows = c.execute("SELECT DISTINCT date FROM section_progress WHERE completed=1").fetchall()
    return {r["date"] for r in rows}
