# Deutsch-Trainer 🇨🇭

A personal Streamlit app for learning **business German** (B1/B2 → C1), built to prepare for
job interviews and work conversations in **German-speaking Switzerland**. It generates a fresh
two-hour lesson every day with the Claude API, and it has a dedicated section for rehearsing
job interviews question by question.

All content uses Swiss Standard German spelling (“ss”, never “ß”). The user interface is in German.

<!-- Screenshot placeholder: add an image at docs/screenshot.png and uncomment the next line. -->
<!-- ![Deutsch-Trainer screenshot](docs/screenshot.png) -->
> 📸 *Screenshot coming soon.*

## Features

### Daily lesson (“Heute”)
Each day the app builds one lesson around a business topic, with five timed sections:

| # | Section | Default | What happens |
|---|---------|---------|--------------|
| 1 | Review | 10 min | due vocabulary (SM-2 spaced repetition) + your 3 most frequent mistakes |
| 2 | Vocabulary | 30 min | an article (or your own text), 15–20 chunks with article/plural/EN/FR, gap-fill |
| 3 | Listening | 25 min | a generated dialogue as audio (German and Swiss voices), multiple choice + open questions |
| 4 | Grammar | 25 min | one grammar point, examples, 10 exercises graded by the AI |
| 5 | Speaking | 30 min | record answers to interview questions → transcript, corrections, C1 version, follow-up question |

Lessons are generated once and cached, so reloading costs no tokens. Timers and progress survive
closing the app. The grammar plan is **adaptive**: a point that keeps showing up in your mistakes
is scheduled for review before the progression moves on.

### Other pages
- **Vokabeltrainer**: flashcards with SM-2 spaced repetition, search in German/English/French
- **Fehlerprotokoll**: mistake log by category, with trends
- **Fortschritt**: streak, study time, lessons, learned words, scores, estimated API cost
- **Archiv**: past lessons with audio, answers, recordings and feedback
- **Einstellungen**: model, effort, voices, Whisper size, topic and grammar lists, profile

### Interview preparation (“Vorstellungsgespräche”, in progress)
- **Fragenbank**: interview questions in six categories (motivation, technical, leadership,
  data modelling, practicalities, your own questions to the interviewer), as flashcards in random,
  sequential or “weakest first” order
- Answer by **recording yourself** (transcribed locally with Whisper, editable) or by typing
- **AI feedback** in four parts: marked corrections, up to 3 grammar notes, structure check
  (clear? concrete? STAR for experience questions), and a better B2-level version to learn,
  plus a length check against a 45–90 second target
- **Offline mode**: without an API key you compare your answer with your model answer and rate
  yourself
- Every attempt is saved with score and recording; weak questions come first when reviewing

All interview content (profile facts, questions, model answers) lives in editable YAML files.
The AI is instructed to use only the facts in your profile and never invent any.

## Tech stack

- **Python 3.11**, **Streamlit** (`st.audio_input` for recording, `st.fragment` for timers)
- **Anthropic API** via the official `anthropic` SDK, with structured JSON output validated by
  **Pydantic** models (automatic retry on invalid output)
- **faster-whisper** for local speech-to-text (CPU, int8)
- **edge-tts** for German and Swiss German voices (needs internet)
- **SQLite** for lessons, vocabulary, answers, mistakes, recordings and interview history
- **YAML** for all configuration and content, **Markdown** prompt templates
- **pytest** for tests

## Setup

Requirements: Python 3.11+, an [Anthropic API key](https://console.anthropic.com/) (optional for
the interview pages, required for daily lessons). Tested on macOS; it should also run on Linux.

```bash
git clone https://github.com/Heddy-Bel/deutsch-trainer.git
cd deutsch-trainer

python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# then put your own key into .env:  ANTHROPIC_API_KEY=sk-ant-...
```

## Run

```bash
streamlit run app.py
```

The app opens at <http://localhost:8501>. On first use of speech recognition, faster-whisper
downloads its model (size “small” ≈ 480 MB); you can do that in advance under
*Einstellungen → Whisper-Modell laden*.

Run the tests with:

```bash
python -m pytest -q
```

## Your own data

The repository ships with **demo data for a fictional person** (“Alex Muster”) and a fictional
company (“Beispiel AG”). To use your own, create these files. They are listed in `.gitignore`
and are never committed:

| Your file | Start from | Used for |
|-----------|------------|----------|
| `config/profile.local.yaml` | `config/profile.yaml` | your background, used in daily lessons (also editable under *Einstellungen → Profil*) |
| `data/interview/` | `examples/interview/` | your interview profile and one folder per company (`questions.yaml`, `company.yaml`) |
| `.env` | `.env.example` | your API key |

If the private versions exist, the app uses them instead of the demo files. Everything the app
records (database, lessons, audio, logs) is stored under `data/`, which is also git-ignored.

## Configuration

| File | Purpose |
|------|---------|
| `config/settings.yaml` | model (default `claude-sonnet-5-5`), effort, voices, Whisper, section lengths, interview settings |
| `config/topics.yaml` | lesson topics, used in rotation |
| `config/grammar.yaml` | grammar progression and the adaptive review rule |
| `prompts/*.md` | all LLM prompts, freely editable (placeholders `{{name}}`) |
| `examples/interview/<company>/questions.yaml` | questions, answer cues, model answers (`status: Platzhalter / Entwurf / Fertig`) |

## Project structure

```
app.py                 navigation
views/                 one module per page (iv_* = interview pages)
trainer/schemas.py     Pydantic schemas + API schema generation
trainer/llm.py         API calls and error handling
trainer/lesson.py      daily lesson generation and cache
trainer/curriculum.py  topic/grammar selection, adaptive review
trainer/grading.py     grading (local + LLM), mistake log
trainer/interview*.py  interview content loading, scoring, AI feedback
trainer/srs.py         SM-2 spaced repetition
trainer/db.py          SQLite storage
trainer/tts.py, stt.py audio (text-to-speech, speech-to-text)
prompts/               prompt templates
examples/              demo interview content
tests/                 pytest suite
```

## Cost

A daily lesson takes 4 API calls to generate plus a few grading calls. With Claude Sonnet 5.5 that
is typically a few cents up to about USD 0.30 per day.
The *Fortschritt* page shows an estimate of your usage.

## License

[MIT](LICENSE)
