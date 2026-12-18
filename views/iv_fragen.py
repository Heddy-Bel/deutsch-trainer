"""Seite „Fragenbank“: Interviewfragen als Karteikarten, KI-Feedback oder Selbstvergleich."""
from __future__ import annotations

import random
import time
from datetime import date
from pathlib import Path

import streamlit as st

from trainer import db, interview, interview_ai, llm
from views.common import show_error
from views.iv_common import company, length_line, offline_banner, recorder, show_feedback

MODES = ["Zufällig", "Der Reihe nach", "Wiederholen (schwache zuerst)"]
MAX_PRACTICE_SECONDS = 15 * 60  # pro Karte höchstens so viel Übungszeit zählen


def _queue(company_: str, questions: list[interview.Question], mode: str, cats: list[str]) -> dict:
    sig = (company_, mode, tuple(cats))
    s = st.session_state.get("ivf")
    if s is None or s["sig"] != sig:
        ids = [q.id for q in questions if q.kategorie in cats]
        if mode == MODES[0]:
            random.shuffle(ids)
        elif mode == MODES[2]:
            ids = interview.review_order(ids, db.iv_score_history(company_))
        s = {"sig": sig, "ids": ids, "pos": 0, "shown_at": time.time()}
        st.session_state.ivf = s
    return s


def _go(s: dict, delta: int) -> None:
    s["pos"] = (s["pos"] + delta) % len(s["ids"])
    s["shown_at"] = time.time()
    st.session_state.pop("ivf_last", None)


def _practice_seconds(s: dict) -> float:
    secs = min(time.time() - s["shown_at"], MAX_PRACTICE_SECONDS)
    s["shown_at"] = time.time()
    return secs


def render() -> None:
    st.title("Fragenbank")
    comp = company()
    if comp is None:
        return
    try:
        questions = interview.load_questions(comp)
    except interview.InterviewDataError as e:
        st.error(str(e))
        return
    offline = offline_banner()

    c1, c2 = st.columns([2, 3])
    mode = c1.radio("Modus", MODES, horizontal=False, key="ivf_mode")
    cats = c2.multiselect("Kategorien", interview.CATEGORIES, default=interview.CATEGORIES, key="ivf_cats")
    if not cats:
        st.info("Wähle mindestens eine Kategorie.")
        return
    s = _queue(comp, questions, mode, cats)
    if not s["ids"]:
        st.info("Keine Fragen in diesen Kategorien.")
        return
    by_id = {q.id: q for q in questions}
    s["ids"] = [i for i in s["ids"] if i in by_id]
    q = by_id[s["ids"][s["pos"] % len(s["ids"])]]

    nav1, nav2, nav3 = st.columns([1, 3, 1])
    if nav1.button("← Zurück", width="stretch"):
        _go(s, -1)
        st.rerun()
    nav2.caption(f"Karte {s['pos'] + 1} / {len(s['ids'])}")
    if nav3.button("Nächste →", width="stretch", type="primary"):
        _go(s, +1)
        st.rerun()

    _card(comp, q, s, offline)


def _card(comp: str, q: interview.Question, s: dict, offline: bool) -> None:
    rueck = q.kategorie == "Rückfragen"
    history = db.iv_attempts(comp, q.id)
    with st.container(border=True):
        meta = [q.kategorie]
        if q.typ == "story":
            meta.append("Erfahrungsfrage (STAR)")
        if history:
            avg = interview.recent_average([a["score"] for a in reversed(history) if a["score"] is not None])
            meta.append(f"{len(history)} Versuch(e)" + (f", zuletzt Ø {avg * 100:.0f} %" if avg is not None else ""))
        st.caption(" · ".join(meta))
        if rueck:
            st.markdown("Du stellst die Frage:")
        st.markdown(f"### {q.prompt}")
        if q.stichworte.strip():
            with st.expander("Stichworte"):
                st.markdown(q.stichworte)

    rec = recorder(comp, f"ivf_{q.id}", answer_key=f"ivf_ans_{q.id}")
    spoken = rec["seconds"] if rec else None
    audio_path = rec["path"] if rec else None
    label = "Transkript (Erkennungsfehler hier korrigieren)" if rec and rec["transcript"] else "Oder Antwort tippen"
    answer = st.text_area(label, key=f"ivf_ans_{q.id}", height=180)
    st.caption(length_line(answer, rueck, spoken))

    b1, b2 = st.columns(2)
    ki = b1.button("KI-Feedback", type="primary", disabled=offline or not answer.strip(), width="stretch",
                   icon=":material/auto_awesome:", help="Braucht ANTHROPIC_API_KEY" if offline else None)
    compare = b2.button("Mit Musterantwort vergleichen", disabled=not answer.strip(), width="stretch",
                        icon=":material/compare_arrows:")

    if ki:
        try:
            with st.spinner("Feedback wird erstellt …"):
                fb = interview_ai.feedback(comp, q, answer, spoken)
        except llm.LLMError as e:
            show_error(e)
        else:
            data = fb.model_dump()
            aid = db.add_iv_attempt(comp, q.id, q.kategorie, "ki", answer.strip(), data,
                                    interview.score_from_ai(fb.score), interview.estimate_seconds(answer),
                                    audio_path, spoken)
            db.log_errors(date.today().isoformat(), f"interview:{q.id}", [e.model_dump() for e in fb.errors])
            db.add_iv_time(comp, "fragen", _practice_seconds(s))
            st.session_state.ivf_last = {"qid": q.id, "mode": "ki", "attempt_id": aid, "feedback": data,
                                         "answer": answer.strip(), "spoken": spoken, "audio_path": audio_path}
    if compare:
        st.session_state.ivf_last = {"qid": q.id, "mode": "offline", "attempt_id": None, "answer": answer.strip(),
                                     "spoken": spoken, "audio_path": audio_path}

    last = st.session_state.get("ivf_last")
    if last and last["qid"] == q.id:
        if last["mode"] == "ki":
            show_feedback(last["feedback"], last["answer"], rueck, last.get("spoken"))
            _model_answer(q, expanded=False)
        else:
            _self_check(comp, q, s, last)

    if history:
        with st.expander(f"Frühere Versuche ({len(history)})"):
            for a in history[:10]:
                score = f"{a['score'] * 100:.0f} %" if a["score"] is not None else "–"
                secs = f" · {a['spoken_seconds']:.0f} s" if a.get("spoken_seconds") else ""
                st.markdown(f"**{a['created_at'][:16].replace('T', ' ')}** · {'KI' if a['mode'] == 'ki' else 'selbst'} "
                            f"· {score}{secs}  \n> {a['answer']}")
                if a.get("audio_path") and Path(a["audio_path"]).exists():
                    st.audio(a["audio_path"], format="audio/wav")


def _model_answer(q: interview.Question, expanded: bool) -> None:
    with st.expander("Musterantwort", expanded=expanded):
        if not q.has_model_answer:
            st.caption("Noch keine Musterantwort – in questions.yaml unter „musterantwort“ ergänzen.")
            return
        if q.status == "Entwurf":
            st.caption("Entwurf – bitte prüfen und in deinen Worten anpassen.")
        st.write(q.musterantwort)


def _self_check(comp: str, q: interview.Question, s: dict, last: dict) -> None:
    st.markdown("#### Vergleich")
    c1, c2 = st.columns(2)
    with c1.container(border=True):
        st.markdown("**Deine Antwort**")
        st.write(last["answer"])
    with c2.container(border=True):
        st.markdown("**Musterantwort**" + (" _(Entwurf)_" if q.status == "Entwurf" else ""))
        if q.has_model_answer:
            st.write(q.musterantwort)
        else:
            st.caption("Noch keine Musterantwort – in questions.yaml ergänzen.")
            if q.stichworte.strip():
                st.markdown(f"Stichworte:  \n{q.stichworte}")
    if last.get("attempt_id"):
        st.success("Gespeichert.")
        return
    st.markdown("Wie gut war deine Antwort? (Sprache, Inhalt, Länge)")
    cols = st.columns(len(interview.SELF_RATINGS))
    for col, (r, label) in zip(cols, interview.SELF_RATINGS.items()):
        if col.button(f"{r} · {label}", key=f"ivf_rate_{q.id}_{r}", width="stretch"):
            last["attempt_id"] = db.add_iv_attempt(comp, q.id, q.kategorie, "offline", last["answer"], None,
                                                   interview.score_from_self(r), interview.estimate_seconds(last["answer"]),
                                                   last.get("audio_path"), last.get("spoken"))
            db.add_iv_time(comp, "fragen", _practice_seconds(s))
            st.rerun()
