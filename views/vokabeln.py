"""Seite „Vokabeltrainer“: freie SRS-Wiederholung und Suche."""
from __future__ import annotations

import streamlit as st

from trainer import db
from views.common import flashcards, word_label


def render() -> None:
    st.title("Vokabeltrainer")
    counts = db.vocab_counts()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Wörter gesamt", counts["total"])
    c2.metric("Heute fällig", counts["due"])
    c3.metric("Mind. 1× wiederholt", counts["reviewed"])
    c4.metric("Gelernt (≥ 21 Tage)", counts["learned"])

    tab_review, tab_search = st.tabs(["Wiederholen", "Suchen"])
    with tab_review:
        mode = st.radio("Karten", ["Fällige", "Alle (freies Üben)"], horizontal=True, key="voc_mode")
        rows = db.due_vocab(limit=200) if mode == "Fällige" else db.search_vocab("")
        flashcards(list(rows), key=f"voc_{mode}", show_topic=True)
    with tab_search:
        q = st.text_input("Suche (Deutsch, Englisch, Französisch oder Thema)", key="voc_q")
        rows = db.search_vocab(q.strip())
        st.caption(f"{len(rows)} Treffer")
        st.dataframe(
            [{"Wort": word_label(r), "English": r["en"], "Français": r["fr"], "Beispiel": r["example"],
              "🇨🇭": r["swiss_note"], "Thema": r["topic"], "Fällig": r["due"], "Intervall (Tage)": r["interval"]}
             for r in rows],
            hide_index=True, width="stretch",
        )
