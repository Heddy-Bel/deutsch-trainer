"""Seite „Fortschritt“: Serie, Lernzeit, Lektionen, Wörter."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from trainer import db
from views.common import streak, studied_days

SERIES_COLOR = "#2a78d6"
# Sonnet-5.5-Preise in USD pro Mio. Tokens (nur Schätzung)
PRICE_IN, PRICE_OUT = 2.0, 10.0


def render() -> None:
    st.title("Fortschritt")
    secs = db.total_seconds_by_day()
    lessons = db.list_lessons()
    completed = [r for r in lessons if r["status"] == "abgeschlossen"]
    vc = db.vocab_counts()

    c1, c2, c3, c4 = st.columns(4)
    n = streak(studied_days())
    c1.metric("Serie", f"{n} Tag" if n == 1 else f"{n} Tage")
    c2.metric("Lernzeit gesamt", f"{sum(secs.values()) / 3600:.1f} h")
    c3.metric("Lektionen abgeschlossen", f"{len(completed)} / {len(lessons)}")
    c4.metric("Wörter gelernt", vc["learned"], f"{vc['total']} im Wortschatz", delta_color="off")

    st.subheader("Lernzeit pro Tag (letzte 30 Tage)")
    start = date.today() - timedelta(days=29)
    days = [start + timedelta(days=i) for i in range(30)]
    minutes = pd.DataFrame({"Minuten": [round(secs.get(d.isoformat(), 0) / 60) for d in days]},
                           index=[d.strftime("%d.%m.") for d in days])
    st.bar_chart(minutes, color=SERIES_COLOR, y_label="Minuten", height=240)
    st.caption("Ziel: 120 Minuten pro Tag")

    with db.conn() as c:
        vrows = c.execute("SELECT lesson_date, COUNT(*) AS n FROM vocab GROUP BY lesson_date ORDER BY lesson_date").fetchall()
    if vrows:
        st.subheader("Wortschatz (kumuliert)")
        v = pd.DataFrame([dict(r) for r in vrows]).set_index("lesson_date")["n"].cumsum().rename("Wörter")
        st.line_chart(v.to_frame(), color=SERIES_COLOR, x_label="Lektion", y_label="Wörter", height=240)

    scores = db.section_scores()
    if scores:
        st.subheader("Ergebnisse je Abschnitt")
        df = pd.DataFrame([dict(r) for r in scores])
        df["score"] = (df["score"] * 100).round()
        pivot = df.pivot_table(index="date", columns="section", values="score", aggfunc="mean")
        pivot = pivot.rename(columns={"wortschatz": "Wortschatz", "hoeren": "Hörverstehen", "grammatik": "Grammatik"})
        st.dataframe(pivot.style.format("{:.0f} %", na_rep="–"), width="stretch")

    with db.conn() as c:
        u = c.execute("SELECT SUM(input_tokens) i, SUM(output_tokens) o FROM usage").fetchone()
    if u and u["i"]:
        cost = u["i"] / 1e6 * PRICE_IN + u["o"] / 1e6 * PRICE_OUT
        st.caption(f"API-Verbrauch gesamt: {u['i']:,} Input- / {u['o']:,} Output-Tokens ≈ {cost:.2f} USD "
                   "(Schätzung zu Sonnet-5.5-Preisen)")
