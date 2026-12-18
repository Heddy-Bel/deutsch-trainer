"""Deutsch-Trainer – tägliche 2-Stunden-Lektion Business-Deutsch (B2 → C1).

Start:  streamlit run app.py
"""
from __future__ import annotations

import logging

import streamlit as st

from trainer import db
from views import archiv, einstellungen, fehler, fortschritt, heute, iv_fragen, vokabeln

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

st.set_page_config(page_title="Deutsch-Trainer", page_icon="🇨🇭", layout="wide")


@st.cache_resource
def _init_once() -> bool:
    db.init()
    db.recover_stale_timers()
    return True


_init_once()
if "session_started" not in st.session_state:
    st.session_state.session_started = True
    db.recover_stale_timers()

training = [
    st.Page(heute.render, title="Heute", icon=":material/today:", url_path="heute", default=True),
    st.Page(vokabeln.render, title="Vokabeltrainer", icon=":material/style:", url_path="vokabeln"),
    st.Page(fehler.render, title="Fehlerprotokoll", icon=":material/rule:", url_path="fehler"),
    st.Page(fortschritt.render, title="Fortschritt", icon=":material/trending_up:", url_path="fortschritt"),
    st.Page(archiv.render, title="Archiv", icon=":material/history:", url_path="archiv"),
    st.Page(einstellungen.render, title="Einstellungen", icon=":material/settings:", url_path="einstellungen"),
]
interview = [
    st.Page(iv_fragen.render, title="Fragenbank", icon=":material/quiz:", url_path="iv-fragen"),
]
st.navigation({"Training": training, "Vorstellungsgespräche": interview}).run()
