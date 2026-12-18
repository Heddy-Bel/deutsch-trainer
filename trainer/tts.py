"""Text-to-Speech mit edge-tts (deutsche und Schweizer Stimmen)."""
from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

from . import config
from .schemas import HoerenSection


class TTSError(Exception):
    pass


def voice_variant_for(d: str) -> str:
    mode = config.settings().get("tts", {}).get("mode", "alternate_days")
    if mode in ("de-DE", "de-CH"):
        return mode
    return "de-CH" if date.fromisoformat(d).toordinal() % 2 else "de-DE"


def _voices_for(section: HoerenSection, variant: str) -> dict[str, str]:
    tcfg = config.settings().get("tts", {})
    voices = tcfg.get("voices", {})
    mode = tcfg.get("mode", "alternate_days")
    fallback = {"f": "de-DE-KatjaNeural", "m": "de-DE-ConradNeural"}
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for i, sp in enumerate(section.speakers):
        v = variant
        if mode == "alternate_turns":
            v = "de-DE" if i % 2 == 0 else "de-CH"
        other = "de-CH" if v == "de-DE" else "de-DE"
        choice = voices.get(v, {}).get(sp.gender) or fallback[sp.gender]
        # Zwei Sprecher gleichen Geschlechts: die zweite Person bekommt die Stimme der anderen Variante
        if choice in used:
            choice = voices.get(other, {}).get(sp.gender, choice)
        used.add(choice)
        mapping[sp.name] = choice
    return mapping


SYNTH_TIMEOUT = 45.0  # Sekunden pro Sprecherbeitrag
SYNTH_ATTEMPTS = 3


async def _synth_once(text: str, voice: str, rate: str) -> bytes:
    import edge_tts

    com = edge_tts.Communicate(text, voice, rate=rate, connect_timeout=15, receive_timeout=30)
    chunks: list[bytes] = []
    async for msg in com.stream():
        if msg["type"] == "audio":
            chunks.append(msg["data"])
    if not chunks:
        raise TTSError(f"Keine Audiodaten für Stimme {voice} erhalten.")
    return b"".join(chunks)


async def _synth(text: str, voice: str, rate: str) -> bytes:
    """edge-tts mit Zeitlimit und Wiederholung – der Dienst hängt gelegentlich."""
    last: Exception | None = None
    for attempt in range(SYNTH_ATTEMPTS):
        try:
            return await asyncio.wait_for(_synth_once(text, voice, rate), timeout=SYNTH_TIMEOUT)
        except (asyncio.TimeoutError, TTSError, OSError) as e:
            last = e
            await asyncio.sleep(1 + attempt * 2)
        except Exception as e:  # z.B. aiohttp-Fehler
            last = e
            await asyncio.sleep(1 + attempt * 2)
    if isinstance(last, asyncio.TimeoutError):
        raise TTSError(f"Zeitüberschreitung bei der Sprachausgabe ({voice}). Bitte erneut versuchen.")
    raise TTSError(f"Sprachausgabe fehlgeschlagen ({voice}): {last}")


async def _synth_all(section: HoerenSection, voices: dict[str, str], rate: str) -> bytes:
    default_voice = next(iter(voices.values()))
    parts = []
    for t in section.turns:
        parts.append(await _synth(t.text, voices.get(t.speaker, default_voice), rate))
    return b"".join(parts)  # MP3-Frames lassen sich direkt aneinanderhängen


def synthesize_listening(section: HoerenSection, lesson_date: str, out_dir: Path) -> Path:
    variant = voice_variant_for(lesson_date)
    voices = _voices_for(section, variant)
    rate = config.settings().get("tts", {}).get("rate", "+0%")
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "hoeren.mp3"
    try:
        audio = asyncio.run(_synth_all(section, voices, rate))
    except TTSError:
        raise
    except Exception as e:  # Netzwerk, ungültige Stimme, …
        raise TTSError(f"Audio konnte nicht erzeugt werden ({type(e).__name__}: {e}). "
                       "Internetverbindung prüfen; edge-tts braucht eine Verbindung zu Microsoft.") from e
    out.write_bytes(audio)
    return out
