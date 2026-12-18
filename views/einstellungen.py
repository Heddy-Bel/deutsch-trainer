"""Seite „Einstellungen“."""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import streamlit as st
import yaml

from trainer import config, curriculum, db, lesson as lesson_mod, llm, stt, tts
from views.common import show_error

EFFORTS = ["low", "medium", "high", "xhigh", "max"]
WHISPER_SIZES = ["tiny", "base", "small", "medium", "large-v3"]
TTS_MODES = {
    "alternate_days": "Abwechselnd pro Tag (de-DE / de-CH)",
    "alternate_turns": "Beide Varianten im selben Dialog",
    "de-DE": "Immer Deutschland (de-DE)",
    "de-CH": "Immer Schweiz (de-CH)",
}


def render() -> None:
    st.title("Einstellungen")
    s = config.settings()
    llm_cfg, tts_cfg, stt_cfg, ui_cfg = (s.setdefault(k, {}) for k in ("llm", "tts", "stt", "ui"))

    with st.form("settings"):
        st.subheader("Sprachmodell")
        model = st.text_input("Modell", llm_cfg.get("model", "claude-sonnet-5-5"))
        c1, c2 = st.columns(2)
        eff_gen = c1.selectbox("Effort für Lektionsinhalte", EFFORTS, EFFORTS.index(llm_cfg.get("effort_generation", "medium")))
        eff_gr = c2.selectbox("Effort für Bewertungen", EFFORTS, EFFORTS.index(llm_cfg.get("effort_grading", "low")))

        st.subheader("Stimmen (Text-to-Speech)")
        mode = st.selectbox("Varianten", list(TTS_MODES), list(TTS_MODES).index(tts_cfg.get("mode", "alternate_days")),
                            format_func=TTS_MODES.get)
        rate = st.select_slider("Sprechtempo", ["-20%", "-15%", "-10%", "-5%", "+0%", "+5%", "+10%"],
                                value=tts_cfg.get("rate", "-5%"))
        voices = tts_cfg.get("voices", {})
        vc = st.columns(4)
        v_de_f = vc[0].text_input("de-DE weiblich", voices.get("de-DE", {}).get("f", "de-DE-KatjaNeural"))
        v_de_m = vc[1].text_input("de-DE männlich", voices.get("de-DE", {}).get("m", "de-DE-ConradNeural"))
        v_ch_f = vc[2].text_input("de-CH weiblich", voices.get("de-CH", {}).get("f", "de-CH-LeniNeural"))
        v_ch_m = vc[3].text_input("de-CH männlich", voices.get("de-CH", {}).get("m", "de-CH-JanNeural"))

        st.subheader("Spracherkennung (Whisper, lokal)")
        size = st.selectbox("Modellgrösse", WHISPER_SIZES, WHISPER_SIZES.index(stt_cfg.get("whisper_model", "small")),
                            help="Grösser = genauer, aber langsamer. Auf älteren Macs ist „base“ deutlich schneller.")

        st.subheader("Anzeige")
        en_notes = st.toggle("Englische Notizen standardmässig anzeigen", ui_cfg.get("english_notes", True))

        if st.form_submit_button("Speichern", type="primary"):
            llm_cfg.update(model=model.strip(), effort_generation=eff_gen, effort_grading=eff_gr)
            tts_cfg.update(mode=mode, rate=rate, voices={"de-DE": {"f": v_de_f, "m": v_de_m}, "de-CH": {"f": v_ch_f, "m": v_ch_m}})
            stt_cfg.update(whisper_model=size)
            ui_cfg.update(english_notes=en_notes)
            config.save_settings(s)
            st.session_state.pop("english_notes", None)
            st.success("Gespeichert.")

    c1, c2, c3 = st.columns(3)
    if c1.button("API-Verbindung testen"):
        try:
            from pydantic import BaseModel

            class Ping(BaseModel):
                antwort: str

            with st.spinner("…"):
                r = llm.structured("Antworte mit antwort = 'Grüezi'.", Ping, purpose="grading")
            st.success(f"OK: {r.antwort}")
        except Exception as e:
            show_error(e)
    if c2.button("Stimmen anhören"):
        try:
            with st.spinner("…"):
                for v in [v_de_f, v_de_m, v_ch_f, v_ch_m]:
                    audio = asyncio.run(tts._synth(f"Grüezi, ich bin die Stimme {v.split('-')[2].replace('Neural', '')}.",
                                                   v, rate))
                    st.caption(v)
                    st.audio(audio, format="audio/mpeg")
        except Exception as e:
            show_error(e)
    if c3.button("Whisper-Modell laden"):
        try:
            with st.spinner("Modell wird geladen (beim ersten Mal Download) …"):
                stt.load_model()
            st.success("Whisper ist bereit.")
        except Exception as e:
            show_error(e)

    st.divider()
    st.subheader("Themen")
    topics = config.topics()
    ptr = int(db.get_state("topic_ptr", 0))
    st.caption(f"Nächstes Thema: **{curriculum.upcoming_topic()}**")
    b1, b2, b3 = st.columns(3)
    if b1.button("Nächstes Thema überspringen"):
        curriculum.skip_topic()
        st.rerun()
    if b2.button("Letztes Thema wiederholen"):
        curriculum.repeat_last_topic()
        st.rerun()
    if topics:
        nxt = b3.selectbox("Nächstes Thema festlegen", range(len(topics)), index=ptr % len(topics),
                           format_func=lambda i: topics[i], label_visibility="collapsed")
        if nxt != ptr % len(topics):
            curriculum.set_next_topic(nxt)
            st.rerun()

    with st.form("topics"):
        text = st.text_area("Themenliste (eine Zeile pro Thema, Reihenfolge = Reihenfolge im Kurs)",
                            "\n".join(topics), height=300)
        if st.form_submit_button("Themen speichern"):
            config.save_topics([t.strip() for t in text.splitlines() if t.strip()])
            st.success("Gespeichert.")

    with st.form("grammar"):
        gp = config.grammar_points()
        st.caption(f"Nächster Grammatikpunkt (ohne Wiederholung): **{gp[int(db.get_state('grammar_ptr', 0)) % len(gp)] if gp else '–'}**")
        gtext = st.text_area("Grammatikprogression (eine Zeile pro Punkt)", "\n".join(gp), height=260)
        if st.form_submit_button("Grammatik speichern"):
            config.save_grammar_points([t.strip() for t in gtext.splitlines() if t.strip()])
            st.success("Gespeichert.")

    st.subheader("Profil")
    # Gespeichert wird immer ins eigene, nicht versionierte profile.local.yaml
    source = config.profile_path()
    target = config.CONFIG_DIR / "profile.local.yaml"
    with st.form("profile"):
        if source != target:
            st.caption("Das ist das Demo-Profil. Beim Speichern entsteht dein eigenes config/profile.local.yaml "
                       "(wird nicht mit git geteilt).")
        ptxt = st.text_area(target.name, source.read_text(encoding="utf-8"), height=360)
        if st.form_submit_button("Profil speichern"):
            try:
                yaml.safe_load(ptxt)
                target.write_text(ptxt, encoding="utf-8")
                st.success("Gespeichert. Gilt ab der nächsten erzeugten Lektion.")
            except yaml.YAMLError as e:
                st.error(f"Ungültiges YAML: {e}")

    st.divider()
    st.subheader("Heutige Lektion")
    today = lesson_mod.today()
    st.caption("Verwirft die heutige Lektion inkl. Antworten und Aufnahmen. Beim nächsten Öffnen von „Heute“ "
               "wird eine neue erstellt (mit dem dann nächsten Thema).")
    confirm = st.checkbox("Ja, die heutige Lektion verwerfen")
    if st.button("Heutige Lektion verwerfen", disabled=not confirm, type="secondary"):
        lesson_mod.discard(today)
        st.session_state.pop("prep_failures", None)
        st.success("Verworfen.")
