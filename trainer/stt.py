"""Speech-to-Text lokal mit faster-whisper."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from . import config


class STTError(Exception):
    pass


@lru_cache(maxsize=2)
def _model(size: str, compute_type: str):
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise STTError("faster-whisper ist nicht installiert (pip install faster-whisper).") from e
    try:
        return WhisperModel(size, device="cpu", compute_type=compute_type)
    except Exception as e:
        raise STTError(f"Whisper-Modell „{size}“ konnte nicht geladen werden: {e}. "
                       "Beim ersten Start wird das Modell heruntergeladen – Internetverbindung prüfen.") from e


def load_model():
    cfg = config.settings().get("stt", {})
    return _model(cfg.get("whisper_model", "small"), cfg.get("compute_type", "int8"))


def _initial_prompt() -> str:
    """Eigennamen aus dem Profil (Firmen, Hochschulen) helfen Whisper, sie richtig zu erkennen."""
    names: list[str] = []
    try:
        import yaml

        prof = yaml.safe_load(config.profile_path().read_text(encoding="utf-8")) or {}
        names += [e.get("company", "") for e in prof.get("experience", []) if isinstance(e, dict)]
        names += [str(x).split(",")[-1].strip() for x in prof.get("education", [])]
    except Exception:
        pass
    names = [n for n in names if n]
    return ("Vorstellungsgespräch auf Deutsch. Data Science, KI, Strategie, Stakeholder. "
            + (", ".join(names) + "." if names else ""))


def transcribe(audio_path: Path, hint: str = "") -> tuple[str, float]:
    """-> (Transkript, Dauer in Sekunden). `hint` = zusätzliche Begriffe für Whisper."""
    cfg = config.settings().get("stt", {})
    model = load_model()
    try:
        segments, info = model.transcribe(
            str(audio_path),
            language=cfg.get("language", "de"),
            beam_size=5,
            vad_filter=True,
            initial_prompt=(_initial_prompt() + " " + hint).strip(),
        )
        text = " ".join(s.text.strip() for s in segments).strip()
    except Exception as e:
        raise STTError(f"Transkription fehlgeschlagen: {e}") from e
    if not text:
        raise STTError("Es wurde keine Sprache erkannt. Bitte näher ans Mikrofon und erneut aufnehmen.")
    return text.replace("ß", "ss"), float(getattr(info, "duration", 0.0) or 0.0)
