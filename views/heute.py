"""Seite „Heute“: die Tageslektion mit fünf getimten Abschnitten."""
from __future__ import annotations

import time

import streamlit as st

from trainer import config, db, grading, lesson as lesson_mod, llm, stt
from trainer.schemas import SECTION_KEYS, Lesson, SpeakingFeedback
from views.common import english_notes_on, flashcards, fmt_mmss, show_error

SECTION_TITLES = {
    "wiederholung": "1 · Wiederholung",
    "wortschatz": "2 · Wortschatz",
    "hoeren": "3 · Hörverstehen",
    "grammatik": "4 · Grammatik",
    "sprechen": "5 · Sprechen",
}
MAX_FOLLOW_UPS = 2


def render() -> None:
    d = lesson_mod.today()
    try:
        lesson = lesson_mod.get_or_create(d)
    except ValueError as e:  # leere Themen-/Grammatikliste
        st.error(str(e))
        return

    m = lesson.meta
    st.title("Heute")
    st.markdown(f"### {m.topic}")
    badge = " · 🔁 **Wiederholung** (häufige Fehler)" if m.grammar_is_review else ""
    st.caption(f"{d} · Grammatik: **{m.grammar_point}**{badge} · Stimmen: {m.voice_variant}")

    missing = lesson.missing_parts()
    if missing:
        _preparation(lesson, missing)
        if any(p in lesson.missing_parts() for p in ("wortschatz", "hoeren", "grammatik", "sprechen")):
            return

    done = db.completed_sections(d)
    current = next((i for i, s in enumerate(SECTION_KEYS) if s not in done), len(SECTION_KEYS))
    _overall_progress(d, done)

    if current == len(SECTION_KEYS):
        db.set_lesson_status(d, "abgeschlossen", current)
        st.success("Lektion abgeschlossen – stark! Bis morgen. 🎉")
        st.balloons() if not st.session_state.get("ballooned") else None
        st.session_state.ballooned = True

    def label(i: int) -> str:
        s = SECTION_KEYS[i]
        return SECTION_TITLES[s] + (" ✓" if s in done else (" 🔒" if i > current else ""))

    if st.session_state.get("_heute_date") != d or st.session_state.pop("_heute_jump", False):
        st.session_state["_heute_date"] = d
        st.session_state["heute_sel"] = min(current, len(SECTION_KEYS) - 1)
    idx = st.radio("Abschnitt", list(range(len(SECTION_KEYS))), format_func=label, key="heute_sel",
                   horizontal=True, label_visibility="collapsed")
    section = SECTION_KEYS[idx]

    if idx > current:
        st.info("Dieser Abschnitt ist noch gesperrt. Schliesse zuerst die vorherigen Abschnitte ab.")
        return

    _timer(d, section, section in done, idx)
    st.divider()
    {
        "wiederholung": _wiederholung,
        "wortschatz": _wortschatz,
        "hoeren": _hoeren,
        "grammatik": _grammatik,
        "sprechen": _sprechen,
    }[section](lesson)


# ---------------------------------------------------------------- Vorbereitung
def _preparation(lesson: Lesson, missing: list[str]) -> None:
    content_missing = [p for p in missing if p != "audio"]
    with st.container(border=True):
        if content_missing:
            st.markdown("#### Lektion vorbereiten")
            st.write("Die Inhalte für heute werden einmal erzeugt und gespeichert (ca. 2–4 Minuten). "
                     "Danach kostet ein Neuladen nichts mehr.")
            own = st.text_area("Optional: eigenen Artikel für den Wortschatz einfügen (sonst wird einer generiert)",
                               key="own_article_prep", height=120)
        else:
            st.markdown("#### Audio fehlt noch")
            own = ""
        failures = st.session_state.get("prep_failures", {})
        for part, msg in failures.items():
            st.error(f"{lesson_mod.PART_LABELS[part]}: {msg}")
        label = "Lektion erstellen" if len(content_missing) == 4 else "Fehlende Teile erneut erzeugen"
        if st.button(label, type="primary", icon=":material/auto_awesome:"):
            _run_generation(lesson, own)


def _run_generation(lesson: Lesson, own_text: str) -> None:
    failures: dict[str, str] = {}
    with st.status("Lektion wird erstellt …", expanded=True) as status:
        if own_text.strip() and "wortschatz" in lesson.missing_parts():
            st.write(f"⏳ {lesson_mod.PART_LABELS['wortschatz']} (eigener Text) …")
            try:
                lesson_mod.generate_part(lesson, "wortschatz", own_text=own_text)
                st.write("✅ Wortschatz")
            except llm.LLMError as e:
                failures["wortschatz"] = e.message

        def progress(part: str, state: str) -> None:
            label = lesson_mod.PART_LABELS[part]
            if state == "start":
                st.write(f"⏳ {label} …")
            elif state == "ok":
                st.write(f"✅ {label}")
            else:
                st.write(f"❌ {label}")

        failures.update(lesson_mod.generate_missing(lesson, progress))
        status.update(label="Fertig" if not failures else "Teilweise fehlgeschlagen",
                      state="complete" if not failures else "error")
    st.session_state.prep_failures = failures
    st.rerun()


# ---------------------------------------------------------------- Fortschritt & Timer
def _overall_progress(d: str, done: set[str]) -> None:
    mins = config.section_minutes()
    total = sum(mins.values()) * 60
    spent = sum(min(db.section_elapsed(d, s), mins[s] * 60) for s in SECTION_KEYS)
    frac = (len(done) / len(SECTION_KEYS)) * 0.5 + (spent / total) * 0.5
    st.progress(min(1.0, frac), text=f"{len(done)}/5 Abschnitte · {fmt_mmss(spent)} von {total // 60} min")


def _timer(d: str, section: str, completed: bool, idx: int) -> None:
    minutes = config.section_minutes()[section]
    state = db.section_state(d, section)
    running = bool(state["running_since"]) and not completed

    @st.fragment(run_every=1.0 if running else None)
    def clock() -> None:
        elapsed = db.section_elapsed(d, section)
        remaining = minutes * 60 - elapsed
        c1, c2 = st.columns([1, 2])
        if completed:
            c1.metric("Zeit", fmt_mmss(elapsed), help="Abschnitt abgeschlossen")
        elif remaining >= 0:
            c1.metric("Verbleibend", fmt_mmss(remaining))
        else:
            c1.metric("Überzogen", "+" + fmt_mmss(-remaining))
        c2.progress(min(1.0, elapsed / (minutes * 60)), text=f"{minutes} min geplant")
        if running:
            tick = st.session_state.get("_hb", 0) + 1
            st.session_state["_hb"] = tick
            if tick % 10 == 0:
                db.heartbeat(d, section)

    clock()
    if completed:
        return
    b1, b2, b3, _ = st.columns([1, 1, 1.4, 2])
    if running:
        if b1.button("Pause", icon=":material/pause:", key=f"pause_{section}"):
            db.pause_section(d, section)
            db.set_lesson_status(d, "pausiert", idx)
            st.rerun()
    else:
        label = "Start" if state["elapsed"] == 0 else "Fortsetzen"
        if b1.button(label, icon=":material/play_arrow:", type="primary", key=f"start_{section}"):
            db.start_section(d, section)
            db.set_lesson_status(d, "laufend", idx)
            st.rerun()
    if b3.button("Abschnitt abschliessen", icon=":material/check:", key=f"done_{section}"):
        db.complete_section(d, section)
        db.set_lesson_status(d, "pausiert", idx + 1)
        st.session_state["_heute_jump"] = True
        st.rerun()
    if not running and state["elapsed"] > 0:
        b2.caption("⏸ pausiert")


# ---------------------------------------------------------------- 1 Wiederholung
def _wiederholung(lesson: Lesson) -> None:
    d = lesson.meta.date
    st.subheader("Deine 3 häufigsten Fehler der letzten Zeit")
    mistakes = db.top_recent_mistakes(3, days=14, before=d)
    if not mistakes:
        st.info("Noch keine Fehler protokolliert – die erscheinen hier ab der zweiten Lektion.")
    for mk in mistakes:
        with st.container(border=True):
            st.markdown(f"**{mk['category']}** · {mk['count']}× in den letzten 14 Tagen")
            st.markdown(f"❌ ~~{mk['example']}~~  \n✅ **{mk['correction']}**")
            if mk.get("reason"):
                st.caption(mk["reason"])

    st.subheader("Vokabeln (Spaced Repetition)")
    rows = db.due_vocab(limit=30)
    if not rows and db.vocab_counts()["total"] == 0:
        st.info("Noch keine Vokabeln. Die Wörter aus dem heutigen Artikel kommen ab morgen hier dran.")
    else:
        flashcards(rows, key=f"rev_{d}", show_topic=True)


# ---------------------------------------------------------------- 2 Wortschatz
def _wortschatz(lesson: Lesson) -> None:
    w = lesson.wortschatz
    assert w
    d = lesson.meta.date
    st.subheader(w.title)
    st.caption("Quelle: " + ("von Claude geschrieben" if w.source == "generiert" else "eigener Text"))
    with st.container(border=True):
        st.markdown(w.article_text)

    with st.expander("Eigenen Artikel stattdessen verwenden"):
        own = st.text_area("Artikeltext einfügen", key="own_article", height=200)
        if st.button("Wortschatz aus diesem Text erstellen", disabled=not own.strip()):
            try:
                with st.spinner("Wörter werden extrahiert …"):
                    lesson_mod.generate_part(lesson, "wortschatz", own_text=own)
                db.save_answer(d, "wortschatz", "luecken", {}, None, None)
                st.rerun()
            except llm.LLMError as e:
                show_error(e)

    st.subheader(f"Schlüsselwörter ({len(w.vocab)})")
    rows = [{
        "Wort": (f"{v.article} " if v.article else "") + v.lemma,
        "Plural": v.plural, "Wortart": v.word_type, "English": v.en, "Français": v.fr,
        "Beispiel": v.example, "🇨🇭": v.swiss_note,
    } for v in w.vocab]
    st.dataframe(rows, hide_index=True, width="stretch")

    st.subheader("Übung: Lückentext")
    saved = db.get_answer(d, "wortschatz", "luecken")
    prev_answers = {int(k): v for k, v in ((saved or {}).get("answer") or {}).items()}
    prev_results = {int(k): v for k, v in ((saved or {}).get("result") or {}).items()}
    with st.form("gaps"):
        answers = {}
        for i, item in enumerate(w.exercise):
            st.markdown(f"**{i + 1}.** {item.sentence}")
            answers[i] = st.text_input(f"Lücke {i + 1}", value=prev_answers.get(i, ""), key=f"gap_{d}_{i}",
                                       label_visibility="collapsed", placeholder=item.hint)
            if i in prev_results:
                if prev_results[i]:
                    st.caption("✅ richtig")
                else:
                    st.caption(f"❌ Lösung: **{item.answer}**")
        submitted = st.form_submit_button("Prüfen", type="primary")
    if submitted:
        res = grading.grade_gaps(lesson, answers)
        st.session_state["gap_score"] = res["score"]
        st.rerun()
    if saved and saved.get("score") is not None:
        st.metric("Ergebnis", f"{round(saved['score'] * 100)} %")


# ---------------------------------------------------------------- 3 Hörverstehen
def _hoeren(lesson: Lesson) -> None:
    h = lesson.hoeren
    assert h
    d = lesson.meta.date
    st.subheader(h.title)
    st.caption(f"{h.genre} · " + ", ".join(f"{s.name} ({s.role})" for s in h.speakers))
    st.info(h.situation)

    audio = lesson_mod.audio_path(lesson)
    if audio:
        st.audio(str(audio), format="audio/mpeg")
    else:
        st.warning("Audio ist noch nicht vorhanden.")
        if st.button("Audio erzeugen", icon=":material/refresh:"):
            try:
                with st.spinner("Audio wird erzeugt …"):
                    lesson_mod.generate_part(lesson, "audio")
                st.rerun()
            except Exception as e:
                show_error(e)

    saved = db.get_answer(d, "hoeren", "fragen")
    answered = bool(saved and saved.get("result"))
    prev = (saved or {}).get("answer") or {"mc": {}, "open": {}}

    with st.form("listening"):
        mc_answers: dict[int, int | None] = {}
        for i, q in enumerate(h.mc_questions):
            prev_idx = prev["mc"].get(str(i))
            mc_answers[i] = st.radio(f"**{i + 1}.** {q.question}", range(4), format_func=lambda k, q=q: q.options[k],
                                     index=prev_idx, key=f"mc_{d}_{i}", disabled=answered)
            if answered:
                ok = saved["result"]["mc"].get(str(i))
                st.caption(("✅ " if ok else f"❌ Richtig: **{q.options[q.correct_index]}** – ") + q.explanation)
        open_answers: dict[int, str] = {}
        for i, q in enumerate(h.open_questions):
            open_answers[i] = st.text_area(f"**Offene Frage {i + 1}.** {q.question}", value=prev["open"].get(str(i), ""),
                                           key=f"open_{d}_{i}", disabled=answered, height=100)
        submitted = st.form_submit_button("Antworten abgeben", type="primary", disabled=answered)

    if submitted:
        payload = {"mc": {str(k): v for k, v in mc_answers.items()}, "open": {str(k): v for k, v in open_answers.items()}}
        db.save_answer(d, "hoeren", "fragen", payload, None, None)
        st.session_state["grade_open_pending"] = True

    if st.session_state.get("grade_open_pending"):
        saved = db.get_answer(d, "hoeren", "fragen")
        payload = saved["answer"]
        try:
            with st.spinner("Offene Antworten werden bewertet …"):
                mc_res = grading.grade_mc(h, {int(k): v for k, v in payload["mc"].items()})
                open_res = grading.grade_open(lesson, {int(k): v for k, v in payload["open"].items()})
            mc_score = sum(mc_res.values())
            open_score = sum(r.score for r in open_res.results)
            score = (mc_score + open_score) / (len(h.mc_questions) + 2 * len(h.open_questions))
            db.save_answer(d, "hoeren", "fragen", payload,
                           {"mc": {str(k): v for k, v in mc_res.items()}, "open": open_res.model_dump()}, score)
            st.session_state["grade_open_pending"] = False
            st.rerun()
        except llm.LLMError as e:
            st.session_state["grade_open_pending"] = False
            st.session_state["grade_open_error"] = e

    if not answered and saved and saved.get("answer") and not st.session_state.get("grade_open_pending"):
        err = st.session_state.get("grade_open_error")
        retry = show_error(err, "Bewertung erneut versuchen", key="retry_open") if err else \
            st.button("Antworten bewerten lassen", key="grade_open_btn", type="primary")
        if retry:
            st.session_state.pop("grade_open_error", None)
            st.session_state["grade_open_pending"] = True
            st.rerun()
        return

    if answered:
        st.metric("Ergebnis", f"{round(saved['score'] * 100)} %")
        for r in saved["result"]["open"]["results"]:
            qi = r["question_index"]
            q = h.open_questions[qi] if qi < len(h.open_questions) else None
            with st.container(border=True):
                st.markdown(f"**Offene Frage {qi + 1}** · {'⭐' * r['score'] or '0 Punkte'} ({r['score']}/2)")
                st.write(r["feedback"])
                if q:
                    st.caption(f"Musterantwort: {q.model_answer}")
                for e in r["language_errors"]:
                    st.markdown(f"- ~~{e['original']}~~ → **{e['correction']}** · _{e['reason']}_")
        with st.expander("Transkript anzeigen", expanded=True):
            st.markdown(h.transcript())
    else:
        st.caption("🔒 Das Transkript wird nach dem Abgeben der Antworten angezeigt.")


# ---------------------------------------------------------------- 4 Grammatik
def _grammatik(lesson: Lesson) -> None:
    g = lesson.grammatik
    assert g
    d = lesson.meta.date
    st.subheader(g.grammar_point + ("  🔁" if g.is_review else ""))
    english_notes_on()
    st.toggle("English notes", key="english_notes")
    st.markdown(g.explanation_de)
    if st.session_state.english_notes:
        st.info(g.english_notes, icon="🇬🇧")
    st.markdown("**Beispiele**")
    for ex in g.examples:
        st.markdown(f"- {ex.sentence}  \n  <small>{ex.note}</small>", unsafe_allow_html=True)

    st.subheader("Übungen")
    saved = db.get_answer(d, "grammatik", "uebungen")
    prev = {int(k): v for k, v in ((saved or {}).get("answer") or {}).items()}
    result = (saved or {}).get("result")
    res_by_id = {r["id"]: r for r in (result or {}).get("results", [])}

    with st.form("grammar"):
        answers: dict[int, str] = {}
        for ex in g.exercises:
            st.markdown(f"**{ex.id}. {ex.type}** – {ex.instruction}  \n{ex.prompt}")
            answers[ex.id] = st.text_input(f"Antwort {ex.id}", value=prev.get(ex.id, ""), key=f"gr_{d}_{ex.id}",
                                           label_visibility="collapsed")
            r = res_by_id.get(ex.id)
            if r:
                if r["correct"]:
                    st.caption(f"✅ {r['explanation_de']}")
                else:
                    st.markdown(f"❌ **{r['corrected_answer']}**  \n<small>{r['explanation_de']}</small>",
                                unsafe_allow_html=True)
                if st.session_state.english_notes and r.get("explanation_en"):
                    st.caption(f"🇬🇧 {r['explanation_en']}")
        submitted = st.form_submit_button("Bewerten lassen" if not result else "Erneut bewerten", type="primary")

    if submitted or st.session_state.get("retry_grammar"):
        st.session_state["retry_grammar"] = False
        if submitted:
            db.save_answer(d, "grammatik", "uebungen", answers, None, None)
        else:
            answers = {int(k): v for k, v in (db.get_answer(d, "grammatik", "uebungen") or {}).get("answer", {}).items()}
        try:
            with st.spinner("Wird bewertet …"):
                grading.grade_grammar(lesson, answers)
            st.session_state.pop("grammar_error", None)
            st.rerun()
        except llm.LLMError as e:
            st.session_state["grammar_error"] = e

    if st.session_state.get("grammar_error"):
        if show_error(st.session_state["grammar_error"], "Bewertung erneut versuchen", key="retry_gr_btn"):
            st.session_state.pop("grammar_error", None)
            st.session_state["retry_grammar"] = True
            st.rerun()

    if result:
        st.metric("Ergebnis", f"{round((saved['score'] or 0) * 100)} %")
        st.info(result.get("summary_de", ""))


# ---------------------------------------------------------------- 5 Sprechen
def _sprechen(lesson: Lesson) -> None:
    sp = lesson.sprechen
    assert sp
    d = lesson.meta.date
    st.caption("Nimm deine Antwort auf (1–2 Minuten). Danach bekommst du Transkript, Korrekturen, "
               "eine C1-Version und eine Nachfrage.")
    labels = [f"Frage {q.id}" for q in sp.questions]
    done_q = {r["question_id"] for r in db.get_recordings(d) if r["feedback"]}
    choice = st.radio("Frage", labels, horizontal=True, key="speak_q", label_visibility="collapsed",
                      format_func=lambda s: s + (" ✓" if int(s.split()[1]) in done_q else ""))
    q = sp.questions[labels.index(choice)]

    st.markdown(f"### „{q.question}“")
    c1, c2 = st.columns(2)
    with c1.popover("Hinweise"):
        st.caption(q.why_asked)
        for ch in q.useful_chunks:
            st.markdown(f"- {ch}")
    with c2.popover("Musterantwort (C1)"):
        st.write(q.model_answer_c1)

    recs = db.get_recordings(d, q.id)
    history: list[dict] = []
    turn = 0
    question_text = q.question
    while True:
        rec = next((r for r in recs if r["turn"] == turn), None)
        if turn > 0:
            st.markdown(f"#### Nachfrage {turn}: „{question_text}“")
        if rec is None:
            _record_turn(lesson, q.id, turn, question_text, history)
            break
        _show_turn(lesson, rec, history)
        fb = rec["feedback"]
        if not fb:
            break
        history.append({"question": question_text, "transcript": rec["transcript"]})
        if turn >= MAX_FOLLOW_UPS:
            st.success("Diese Frage ist fertig. Weiter mit der nächsten!")
            break
        question_text = fb["follow_up_question"]
        turn += 1


def _rec_dir(d: str):
    p = lesson_mod.lesson_dir(d) / "recordings"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _record_turn(lesson: Lesson, qid: int, turn: int, question: str, history: list[dict]) -> None:
    d = lesson.meta.date
    key = f"rec_{d}_{qid}_{turn}"
    audio = st.audio_input("Antwort aufnehmen", key=key)
    with st.expander("Mikrofon funktioniert nicht? Antwort tippen"):
        typed = st.text_area("Antwort", key=f"typed_{key}", height=120)
        use_typed = st.button("Getippte Antwort senden", key=f"send_{key}", disabled=not typed.strip())
    if audio is None and not use_typed:
        return
    path = _rec_dir(d) / f"q{qid}_t{turn}.wav"
    transcript, duration = None, None
    if use_typed:
        transcript, duration = typed.strip(), None
        path = path.with_suffix(".txt")
        path.write_text(transcript, encoding="utf-8")
    else:
        path.write_bytes(audio.getvalue())
        try:
            with st.spinner("Transkription läuft (lokal mit Whisper) …"):
                transcript, duration = stt.transcribe(path)
        except stt.STTError as e:
            db.save_recording(d, qid, turn, question, str(path), None, None)
            show_error(e)
            return
    db.save_recording(d, qid, turn, question, str(path), transcript, duration)
    _request_feedback(lesson, qid, turn, question, transcript, history, str(path), duration)
    st.rerun()


def _request_feedback(lesson: Lesson, qid: int, turn: int, question: str, transcript: str,
                      history: list[dict], path: str, duration: float | None) -> SpeakingFeedback | None:
    d = lesson.meta.date
    try:
        with st.spinner("Feedback wird erstellt …"):
            fb = grading.speaking_feedback(lesson, question, transcript, history)
    except llm.LLMError as e:
        st.session_state[f"fb_err_{d}_{qid}_{turn}"] = e.message
        return None
    st.session_state.pop(f"fb_err_{d}_{qid}_{turn}", None)
    db.save_recording(d, qid, turn, question, path, transcript, duration, fb.model_dump())
    sec = f"sprechen:q{qid}:t{turn}"
    db.clear_errors(d, sec)
    db.log_errors(d, sec, [e.model_dump() for e in fb.errors])
    return fb


def _show_turn(lesson: Lesson, rec: dict, history: list[dict]) -> None:
    d = lesson.meta.date
    qid, turn = rec["question_id"], rec["turn"]
    if rec["audio_path"].endswith(".wav"):
        st.audio(rec["audio_path"], format="audio/wav")

    if rec["transcript"] is None:
        st.warning("Die Aufnahme ist gespeichert, aber die Transkription ist fehlgeschlagen.")
        c1, c2 = st.columns(2)
        if c1.button("Erneut transkribieren", key=f"retx_{qid}_{turn}", icon=":material/refresh:"):
            try:
                with st.spinner("Transkription läuft …"):
                    text, dur = stt.transcribe(rec["audio_path"])
                db.save_recording(d, qid, turn, rec["question"], rec["audio_path"], text, dur)
                _request_feedback(lesson, qid, turn, rec["question"], text, history, rec["audio_path"], dur)
                st.rerun()
            except stt.STTError as e:
                show_error(e)
        if c2.button("Neu aufnehmen", key=f"redo_{qid}_{turn}"):
            _delete_turn(d, qid, turn)
        return

    st.markdown("**(a) Dein Transkript**")
    st.markdown(f"> {rec['transcript']}")
    fb = rec["feedback"]
    if not fb:
        err = st.session_state.get(f"fb_err_{d}_{qid}_{turn}", "Feedback fehlt noch.")
        st.error(err)
        c1, c2 = st.columns(2)
        if c1.button("Feedback anfordern", key=f"refb_{qid}_{turn}", icon=":material/refresh:"):
            _request_feedback(lesson, qid, turn, rec["question"], rec["transcript"], history,
                              rec["audio_path"], rec["duration"])
            st.rerun()
        if c2.button("Neu aufnehmen", key=f"redo2_{qid}_{turn}"):
            _delete_turn(d, qid, turn)
        return

    st.markdown("**(b) Fehler**")
    if not fb["errors"]:
        st.caption("Keine relevanten Fehler gefunden. 👏")
    for e in fb["errors"]:
        st.markdown(f"- ~~{e['original']}~~ → **{e['correction']}** · _{e['reason']}_ <small>({e['category']})</small>",
                    unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("**(c) Korrigierte Version**")
        st.write(fb["corrected_version"])
    with st.container(border=True):
        st.markdown("**(d) C1-Version**")
        st.write(fb["c1_version"])
    st.markdown("**(e) Chunks zum Lernen**")
    for ch in fb["chunks"]:
        st.markdown(f"- **{ch['chunk']}** – {ch['en']}  \n  _{ch['example']}_")
    st.caption(fb.get("overall_comment", ""))
    if st.button("Diese Antwort neu aufnehmen", key=f"redo3_{qid}_{turn}"):
        _delete_turn(d, qid, turn)


def _delete_turn(d: str, qid: int, turn: int) -> None:
    with db.conn() as c:
        c.execute("DELETE FROM recordings WHERE date=? AND question_id=? AND turn>=?", (d, qid, turn))
        for t in range(turn, MAX_FOLLOW_UPS + 1):
            c.execute("DELETE FROM errors WHERE date=? AND section=?", (d, f"sprechen:q{qid}:t{t}"))
    st.session_state.pop(f"rec_{d}_{qid}_{turn}", None)
    st.rerun()
