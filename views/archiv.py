"""Seite „Archiv“: frühere Lektionen mit Audio, Text, Antworten und Feedback."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from trainer import db, lesson as lesson_mod


def render() -> None:
    st.title("Archiv")
    rows = db.list_lessons()
    if not rows:
        st.info("Noch keine Lektionen.")
        return
    labels = {r["date"]: f"{r['date']} · {r['topic']} · {r['status']}" for r in rows}
    d = st.selectbox("Lektion", list(labels), format_func=labels.get)
    lesson = lesson_mod.load(d)
    if lesson is None:
        st.warning("Die Lektionsdatei fehlt (data/lessons/…).")
        return
    m = lesson.meta
    st.markdown(f"### {m.topic}")
    st.caption(f"Grammatik: {m.grammar_point}" + (" (Wiederholung)" if m.grammar_is_review else "") + f" · Modell: {m.model}")
    t1, t2, t3, t4 = st.tabs(["Wortschatz", "Hörverstehen", "Grammatik", "Sprechen"])

    with t1:
        w = lesson.wortschatz
        if w:
            st.markdown(f"#### {w.title}")
            st.markdown(w.article_text)
            st.dataframe([{"Wort": (f"{v.article} " if v.article else "") + v.lemma, "Plural": v.plural,
                           "English": v.en, "Français": v.fr, "Beispiel": v.example} for v in w.vocab],
                         hide_index=True, width="stretch")
            a = db.get_answer(d, "wortschatz", "luecken")
            if a and a.get("result"):
                st.markdown(f"**Lückentext: {round((a['score'] or 0) * 100)} %**")
                for i, item in enumerate(w.exercise):
                    ok = a["result"].get(str(i))
                    st.markdown(f"{'✅' if ok else '❌'} {item.sentence} → _{a['answer'].get(str(i), '')}_ "
                                f"(Lösung: **{item.answer}**)")

    with t2:
        h = lesson.hoeren
        if h:
            ap = lesson_mod.audio_path(lesson)
            if ap:
                st.audio(str(ap), format="audio/mpeg")
            st.info(h.situation)
            a = db.get_answer(d, "hoeren", "fragen")
            for i, q in enumerate(h.mc_questions):
                mine = (a or {}).get("answer", {}).get("mc", {}).get(str(i)) if a else None
                mark = "✅" if mine == q.correct_index else "❌"
                st.markdown(f"{mark} **{q.question}**  \nRichtig: {q.options[q.correct_index]}"
                            + (f" · Meine Antwort: {q.options[mine]}" if mine is not None else ""))
            if a and a.get("result"):
                for r in a["result"]["open"]["results"]:
                    qi = r["question_index"]
                    st.markdown(f"**Offene Frage {qi + 1}** ({r['score']}/2): "
                                f"{h.open_questions[qi].question if qi < len(h.open_questions) else ''}")
                    st.markdown(f"> {a['answer']['open'].get(str(qi), '')}")
                    st.caption(r["feedback"])
            with st.expander("Transkript"):
                st.markdown(h.transcript())

    with t3:
        g = lesson.grammatik
        if g:
            st.markdown(g.explanation_de)
            st.caption(g.english_notes)
            a = db.get_answer(d, "grammatik", "uebungen")
            res = {r["id"]: r for r in ((a or {}).get("result") or {}).get("results", [])}
            for ex in g.exercises:
                r = res.get(ex.id)
                mine = (a or {}).get("answer", {}).get(str(ex.id), "") if a else ""
                mark = "" if r is None else ("✅ " if r["correct"] else "❌ ")
                st.markdown(f"{mark}**{ex.id}.** {ex.prompt}  \nMeine Antwort: _{mine or '–'}_  \n"
                            f"Lösung: **{r['corrected_answer'] if r else ex.model_answer}**")

    with t4:
        sp = lesson.sprechen
        recs = db.get_recordings(d)
        if sp:
            for q in sp.questions:
                st.markdown(f"#### {q.id}. {q.question}")
                for r in [x for x in recs if x["question_id"] == q.id]:
                    if r["turn"] > 0:
                        st.markdown(f"**Nachfrage {r['turn']}:** {r['question']}")
                    if r["audio_path"].endswith(".wav") and Path(r["audio_path"]).exists():
                        st.audio(r["audio_path"], format="audio/wav")
                    if r["transcript"]:
                        st.markdown(f"> {r['transcript']}")
                    fb = r["feedback"]
                    if fb:
                        with st.expander("Feedback"):
                            for e in fb["errors"]:
                                st.markdown(f"- ~~{e['original']}~~ → **{e['correction']}** · _{e['reason']}_")
                            st.markdown("**C1-Version**")
                            st.write(fb["c1_version"])
                            st.markdown("**Chunks:** " + " · ".join(c["chunk"] for c in fb["chunks"]))
                with st.expander("Musterantwort"):
                    st.write(q.model_answer_c1)
