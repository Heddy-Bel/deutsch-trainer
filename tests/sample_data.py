"""Gültige Beispiellektion für Tests (ohne API)."""


def sample_lesson(d: str = "2026-11-01") -> dict:
    vocab = [{
        "lemma": f"Begriff{i}", "article": "der", "plural": f"die Begriffe{i}", "word_type": "Nomen",
        "en": "term", "fr": "terme", "example": f"Das ist Begriff{i}.", "swiss_note": "",
    } for i in range(16)]
    return {
        "meta": {"date": d, "topic": "Sich vorstellen / Werdegang", "grammar_point": "Relativsätze",
                 "grammar_is_review": False, "model": "claude-sonnet-5-5", "created_at": f"{d}T08:00:00",
                 "voice_variant": "de-CH"},
        "wortschatz": {
            "title": "Der rote Faden im Lebenslauf", "article_text": "Text …", "source": "generiert",
            "vocab": vocab,
            "exercise": [{"sentence": "Ich habe ___ übernommen.", "answer": "Verantwortung",
                          "alternatives": ["die Verantwortung"], "hint": "responsibility"}] * 8,
        },
        "hoeren": {
            "title": "Erstgespräch", "genre": "Interview", "situation": "HR-Gespräch bei einer Versicherung.",
            "speakers": [{"name": "Frau Meier", "role": "HR", "gender": "f"},
                         {"name": "Herr Dubois", "role": "Kandidat", "gender": "m"}],
            "turns": [{"speaker": "Frau Meier", "text": "Grüezi, erzählen Sie von sich."},
                      {"speaker": "Herr Dubois", "text": "Gerne, ich bin Statistiker."}],
            "mc_questions": [{"question": f"Frage {i}?", "options": ["a", "b", "c", "d"], "correct_index": 1,
                              "explanation": "Weil."} for i in range(5)],
            "open_questions": [{"question": "Warum?", "model_answer": "Darum."},
                               {"question": "Wie?", "model_answer": "So."}],
        },
        "grammatik": {
            "grammar_point": "Relativsätze", "is_review": False, "explanation_de": "Erklärung",
            "english_notes": "Notes",
            "examples": [{"sentence": "Das Team, das ich leite, …", "note": "Nominativ"}] * 3,
            "exercises": [{"id": i, "type": "Umformung", "instruction": "Verbinden Sie.", "prompt": "A. B.",
                           "model_answer": "A, die B."} for i in range(1, 11)],
        },
        "sprechen": {"questions": [{"id": i, "question": f"Frage {i}?", "why_asked": "Motivation",
                                    "useful_chunks": ["ich bringe … mit"], "model_answer_c1": "Antwort"}
                                   for i in range(1, 5)]},
        "audio_file": None,
    }
