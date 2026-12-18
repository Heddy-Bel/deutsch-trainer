"""Anthropic-API-Aufrufe mit strukturierter JSON-Ausgabe und Pydantic-Validierung."""
from __future__ import annotations

import json
import logging
import os
from typing import TypeVar

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

from . import config, prompts
from .schemas import swiss_spelling, to_api_schema

load_dotenv(config.ROOT / ".env")
log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# Modelle, die den serverseitigen Fallback `fallbacks: "default"` unterstützen
_FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(Exception):
    """Fehler mit verständlicher deutscher Meldung für die Oberfläche."""

    def __init__(self, message: str, retryable: bool = True, detail: str = ""):
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.detail = detail


_client: anthropic.Anthropic | None = None


def has_key() -> bool:
    """Ist ein API-Schlüssel gesetzt? Sonst laufen die Interview-Seiten im Offline-Modus."""
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise LLMError(
                "Kein API-Schlüssel gefunden. Lege eine Datei .env mit ANTHROPIC_API_KEY=... im Projektordner an "
                "und starte die App neu.",
                retryable=False,
            )
        _client = anthropic.Anthropic(max_retries=3, timeout=600.0)
    return _client


def structured(
    user_prompt: str,
    model_cls: type[T],
    *,
    purpose: str = "generation",
    categories: list[str] | None = None,
    attempts: int = 2,
    system: str | None = None,
    history: list[dict] | None = None,
) -> T:
    """Ein Aufruf -> validiertes Pydantic-Objekt.

    Bei Validierungsfehlern wird bis zu `attempts`-mal neu angefragt, mit dem
    Fehler als Hinweis. `system` ersetzt den Standard-Systemprompt; `history`
    sind frühere Nachrichten (Gesprächsverlauf) vor `user_prompt`.
    """
    cfg = config.settings().get("llm", {})
    model = cfg.get("model", "claude-sonnet-5-5")
    effort = cfg.get("effort_generation" if purpose == "generation" else "effort_grading", "medium")
    schema = to_api_schema(model_cls, categories)

    base = list(history or [])
    messages: list[dict] = base + [{"role": "user", "content": user_prompt}]
    last_error = ""
    for attempt in range(attempts):
        text = _call(model, effort, cfg, messages, schema, system)
        try:
            data = json.loads(text)
            data = swiss_spelling(data)
            return model_cls.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as e:
            last_error = str(e)
            log.warning("Validierung fehlgeschlagen (Versuch %s): %s", attempt + 1, last_error)
            messages = base + [
                {"role": "user", "content": user_prompt},
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": "Deine Ausgabe hat die Validierung nicht bestanden:\n"
                    f"{last_error[:2000]}\nBitte gib das vollständige JSON korrigiert erneut aus.",
                },
            ]
    raise LLMError("Die Antwort des Modells hatte ein ungültiges Format.", retryable=True, detail=last_error)


def _call(model: str, effort: str, cfg: dict, messages: list[dict], schema: dict, system: str | None = None) -> str:
    kwargs: dict = dict(
        model=model,
        max_tokens=int(cfg.get("max_tokens", 32000)),
        system=system if system is not None else prompts.system_prompt(),
        messages=messages,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    )
    use_fallback = cfg.get("use_fallbacks", True) and model in _FALLBACK_MODELS
    try:
        if use_fallback:
            with client().beta.messages.stream(betas=[_FALLBACK_BETA], fallbacks="default", **kwargs) as stream:
                msg = stream.get_final_message()
        else:
            with client().messages.stream(**kwargs) as stream:
                msg = stream.get_final_message()
    except LLMError:
        raise
    except anthropic.AuthenticationError as e:
        raise LLMError("API-Schlüssel ungültig. Bitte ANTHROPIC_API_KEY in .env prüfen.", retryable=False, detail=str(e))
    except anthropic.PermissionDeniedError as e:
        raise LLMError("Der API-Schlüssel hat keine Berechtigung für dieses Modell.", retryable=False, detail=str(e))
    except anthropic.NotFoundError as e:
        raise LLMError(f"Modell „{model}“ nicht gefunden. Bitte in den Einstellungen prüfen.", retryable=False, detail=str(e))
    except anthropic.BadRequestError as e:
        msg_txt = getattr(e, "message", str(e))
        if "credit" in msg_txt.lower() or "billing" in msg_txt.lower():
            raise LLMError("Kein API-Guthaben mehr. Bitte in der Anthropic Console aufladen.", retryable=False, detail=msg_txt)
        raise LLMError("Ungültige Anfrage an die API.", retryable=False, detail=msg_txt)
    except anthropic.RateLimitError as e:
        raise LLMError("Rate-Limit erreicht. Bitte einen Moment warten und erneut versuchen.", detail=str(e))
    except anthropic.APIStatusError as e:
        raise LLMError(f"Serverfehler bei Anthropic ({e.status_code}). Bitte erneut versuchen.", detail=str(e))
    except anthropic.APIConnectionError as e:
        raise LLMError("Keine Verbindung zur Anthropic API. Internetverbindung prüfen.", detail=str(e))

    log.info("LLM %s: in=%s out=%s stop=%s req=%s", model, msg.usage.input_tokens, msg.usage.output_tokens,
             msg.stop_reason, getattr(msg, "_request_id", ""))
    _track_usage(msg.usage.input_tokens, msg.usage.output_tokens)

    if msg.stop_reason == "refusal":
        raise LLMError("Das Modell hat die Anfrage abgelehnt. Bitte erneut versuchen oder Text anpassen.", retryable=True)
    if msg.stop_reason == "max_tokens":
        raise LLMError("Die Antwort wurde abgeschnitten (max_tokens). In settings.yaml max_tokens erhöhen.", retryable=True)
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    if not text.strip():
        raise LLMError("Leere Antwort vom Modell erhalten.", retryable=True)
    return text


def _track_usage(inp: int, out: int) -> None:
    try:
        from . import db

        db.add_usage(inp, out)
    except Exception:  # Statistik darf nie den Ablauf stören
        log.debug("Usage tracking failed", exc_info=True)
