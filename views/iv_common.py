"""Gemeinsame UI-Bausteine für die Seiten unter „Vorstellungsgespräche“."""
from __future__ import annotations

import hashlib
import wave
from datetime import datetime
from pathlib import Path

import streamlit as st

from trainer import config, interview, llm, stt


def company() -> str | None:
    """Firmenauswahl in der Seitenleiste; bleibt über Seitenwechsel erhalten."""
    names = interview.companies()
    if not names:
        st.error(f"Keine Firmenordner gefunden. Lege z.B. {config.INTERVIEW_DIR / '<firma>' / 'questions.yaml'} an "
                 f"(Vorlage: {config.EXAMPLES_DIR / 'interview'}).")
        return None
    current = st.session_state.get("iv_company")
    idx = names.index(current) if current in names else 0
    choice = st.sidebar.selectbox("Firma", names, index=idx, format_func=interview.display_name)
    st.session_state.iv_company = choice
    return choice


def offline_banner() -> bool:
    """Zeigt einen Hinweis, falls kein API-Schlüssel gesetzt ist. Gibt True im Offline-Modus zurück."""
    if llm.has_key():
        return False
    st.info("**Offline-Modus** – kein ANTHROPIC_API_KEY gesetzt. Du vergleichst deine Antwort selbst mit der "
            "Musterantwort und bewertest dich.", icon=":material/cloud_off:")
    return True


def length_line(text: str, rueckfrage: bool = False, spoken_seconds: float | None = None) -> str:
    words = interview.word_count(text)
    secs, measured = interview.answer_seconds(text, spoken_seconds)
    if rueckfrage or not (words or measured):
        return f"{words} Wörter"
    lo, hi = config.interview_settings()["target_seconds"]
    verdict = interview.length_verdict(secs)
    icon = {"gut": "✅", "zu kurz": "⚠️", "zu lang": "⚠️"}[verdict]
    how = f"{secs:.0f} s gesprochen (Aufnahme)" if measured else f"≈ {secs:.0f} s gesprochen (geschätzt)"
    return f"{words} Wörter · {how} · {icon} {verdict} (Ziel {lo}–{hi} s)"


def _wav_seconds(path: Path) -> float | None:
    try:
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return None


def recorder(company_: str, key: str, answer_key: str | None = None) -> dict | None:
    """Aufnahme mit st.audio_input (Wiedergabe direkt im Widget), lokal mit Whisper transkribieren.

    Jede neue Aufnahme wird einmal gespeichert und transkribiert; das Transkript landet im
    Textfeld `answer_key` (muss danach gerendert werden), damit man es korrigieren kann.
    -> {"path", "seconds", "transcript", "error"} oder None, wenn keine Aufnahme da ist.
    """
    audio = st.audio_input("Antwort aufnehmen", key=f"{key}_audio")
    state_key = f"{key}_rec"
    if audio is None:
        st.session_state.pop(state_key, None)
        return None
    data = audio.getvalue()
    digest = hashlib.sha1(data).hexdigest()
    state = st.session_state.get(state_key)
    if state and state["hash"] == digest:
        if state.get("error"):
            st.warning(state["error"])
        return state

    folder = config.DATA_DIR / "iv_recordings" / company_
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{key}_{datetime.now():%Y%m%d-%H%M%S}.wav"
    path.write_bytes(data)
    state = {"hash": digest, "path": str(path), "seconds": _wav_seconds(path), "transcript": None, "error": None}
    try:
        with st.spinner("Transkription läuft lokal mit Whisper (dauert etwa so lang wie die Aufnahme) …"):
            text, dur = stt.transcribe(path, hint=interview.stt_hint(company_))
    except stt.STTError as e:
        state["error"] = f"{e} Du kannst die Antwort auch tippen."
        st.warning(state["error"])
    else:
        state["transcript"] = text
        state["seconds"] = state["seconds"] or dur
        if answer_key:
            st.session_state[answer_key] = text
    st.session_state[state_key] = state
    return state


def show_feedback(fb: dict, answer: str, rueckfrage: bool = False, spoken_seconds: float | None = None) -> None:
    """Das vierteilige KI-Feedback anzeigen (fb = InterviewFeedback.model_dump())."""
    c1, c2 = st.columns([1, 4])
    c1.metric("Punkte", f"{fb['score']}/10")
    c2.markdown(f"{fb['score_reason']}  \n<small>{length_line(answer, rueckfrage, spoken_seconds)}</small>",
                unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown("**(a) Korrigierte Version**")
        st.markdown(interview.render_marked(fb["corrected_marked"]))
        if fb["errors"]:
            with st.expander(f"{len(fb['errors'])} Fehler im Detail"):
                for e in fb["errors"]:
                    st.markdown(f"- ~~{e['original']}~~ → **{e['correction']}** · _{e['reason']}_ "
                                f"<small>({e['category']})</small>", unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown("**(b) Grammatik**")
        if not fb["grammar_notes"]:
            st.caption("Keine wichtigen Grammatikpunkte. 👏")
        for i, n in enumerate(fb["grammar_notes"], 1):
            st.markdown(f"{i}. **{n['rule']}**: ~~{n['example_wrong']}~~ → **{n['example_right']}**  \n"
                        f"   {n['explanation']}")

    with st.container(border=True):
        st.markdown("**(c) Struktur**")
        s = fb["structure"]
        st.markdown(f"{'✅' if s['clear'] else '⚠️'} klar · {'✅' if s['concrete'] else '⚠️'} konkret")
        if s["star"]:
            st.markdown("  \n".join(f"{'✅' if p['present'] else '❌'} **{p['part']}** – {p['hint']}" for p in s["star"]))
        st.write(s["comment"])

    with st.container(border=True):
        st.markdown("**(d) B2-Version zum Lernen**")
        st.write(fb["b2_version"])
        with st.expander("Zum Kopieren (z.B. als Musterantwort in questions.yaml)"):
            st.code(fb["b2_version"], language=None, wrap_lines=True)
