import json

import pytest
from pydantic import ValidationError

from trainer.schemas import (
    GrammatikSection,
    HoerenSection,
    Lesson,
    SpeakingFeedback,
    WortschatzSection,
    swiss_spelling,
    to_api_schema,
)
from tests.sample_data import sample_lesson


def _walk(node, fn):
    """Besucht alle Schema-Knoten (Feldnamen unter properties/$defs sind keine Schlüsselwörter)."""
    fn(node)
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("properties", "$defs"):
                for sub in v.values():
                    _walk(sub, fn)
            else:
                _walk(v, fn)
    elif isinstance(node, list):
        for v in node:
            _walk(v, fn)


@pytest.mark.parametrize("model", [WortschatzSection, HoerenSection, GrammatikSection, SpeakingFeedback])
def test_api_schema_is_strict(model):
    schema = to_api_schema(model, categories=["Kasus", "Sonstiges"])
    json.dumps(schema)  # serialisierbar

    def check(n):
        if isinstance(n, dict) and n.get("type") == "object":
            assert n["additionalProperties"] is False
            assert set(n["required"]) == set(n.get("properties", {}))
        if isinstance(n, dict):
            for bad in ("minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems", "title", "default"):
                assert bad not in n

    _walk(schema, check)


def test_category_enum_injected():
    schema = to_api_schema(SpeakingFeedback, categories=["Kasus", "Sonstiges"])
    err = schema["$defs"]["LoggedError"]["properties"]["category"]
    assert err["enum"] == ["Kasus", "Sonstiges"]


def test_sample_lesson_validates_and_roundtrips():
    lesson = Lesson.model_validate(sample_lesson())
    again = Lesson.model_validate_json(lesson.model_dump_json())
    assert again == lesson
    assert lesson.missing_parts() == ["audio"]


def test_wrong_option_count_rejected():
    data = sample_lesson()["hoeren"]
    data["mc_questions"][0]["options"] = ["a", "b", "c"]
    with pytest.raises(ValidationError):
        HoerenSection.model_validate(data)


def test_grammar_needs_ten_exercises():
    data = sample_lesson()["grammatik"]
    data["exercises"] = data["exercises"][:9]
    with pytest.raises(ValidationError):
        GrammatikSection.model_validate(data)


def test_extra_fields_rejected():
    data = sample_lesson()["sprechen"]
    data["unexpected"] = 1
    from trainer.schemas import SprechenSection

    with pytest.raises(ValidationError):
        SprechenSection.model_validate(data)


def test_swiss_spelling():
    assert swiss_spelling({"a": ["Maßnahme", "groß"]}) == {"a": ["Massnahme", "gross"]}
