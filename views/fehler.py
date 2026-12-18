"""Seite „Fehlerprotokoll“: Fehler nach Kategorie, mit Verlauf."""
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from trainer import db

SERIES_COLOR = "#2a78d6"


def _section_label(s: str) -> str:
    if s.startswith("interview"):
        return "Vorstellungsgespräch"
    return {"hoeren": "Hörverstehen", "grammatik": "Grammatik"}.get(s, "Sprechen" if s.startswith("sprechen") else s)


def render() -> None:
    st.title("Fehlerprotokoll")
    rows = db.all_errors()
    if not rows:
        st.info("Noch keine Fehler protokolliert. Sie werden beim Bewerten von Grammatik, Hörverstehen und Sprechen gesammelt.")
        return
    df = pd.DataFrame([dict(r) for r in rows])
    df["date"] = pd.to_datetime(df["date"])

    period = st.radio("Zeitraum", ["Letzte 14 Tage", "Letzte 30 Tage", "Alles"], horizontal=True, index=1)
    if period != "Alles":
        days = 14 if period.startswith("Letzte 14") else 30
        df = df[df["date"] >= pd.Timestamp(date.today()) - pd.Timedelta(days=days)]
    if df.empty:
        st.info("Keine Fehler in diesem Zeitraum.")
        return

    counts = df.groupby("category").size().sort_values(ascending=False)
    c1, c2 = st.columns(2)
    c1.metric("Fehler im Zeitraum", int(counts.sum()))
    c2.metric("Häufigste Kategorie", counts.index[0], f"{int(counts.iloc[0])}×", delta_color="off")

    st.subheader("Fehler je Kategorie")
    st.bar_chart(counts.rename("Fehler").to_frame(), horizontal=True, color=SERIES_COLOR,
                 x_label="Anzahl", y_label="", height=max(220, 32 * len(counts)))

    st.subheader("Verlauf pro Woche")
    cat = st.selectbox("Kategorie", ["Alle"] + list(counts.index))
    sub = df if cat == "Alle" else df[df["category"] == cat]
    weekly = sub.set_index("date").resample("W-MON", label="left", closed="left").size().rename("Fehler")
    weekly.index = weekly.index.strftime("%d.%m.")
    st.bar_chart(weekly.to_frame(), color=SERIES_COLOR, x_label="Woche ab", y_label="Fehler", height=240)

    st.subheader("Alle Fehler nach Kategorie")
    for category, n in counts.items():
        with st.expander(f"{category} · {n}×"):
            items = df[df["category"] == category].sort_values("date", ascending=False)
            for _, r in items.iterrows():
                st.markdown(f"- {r['date']:%d.%m.} · {_section_label(r['section'])}: ~~{r['example']}~~ → "
                            f"**{r['correction']}**" + (f"  \n  <small>{r['reason']}</small>" if r["reason"] else ""),
                            unsafe_allow_html=True)
