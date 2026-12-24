"""A copied `.env.example` must read as "not configured", not as "configured".

`cp .env.example .env` is the documented first step, and every key in that file
is a non-empty template (`xxx`, `sk-xxx`, `sk-ant-xxx`, `re_xxx`, ...). Anything
that only checks truthiness therefore sees a fully configured project and lets
the user reach the network, where the answer is 401 — which reads as "your key
is wrong" when the truth is "you never set one".

Measured before the fix: `_resolve_api_key` returned the literal string `xxx`
for a provider whose env var was copied straight from the example.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.ai.client import _is_placeholder, _resolve_api_key, _missing_api_key_message
from src.models import AIConfig

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "value",
    [
        "xxx",
        "sk-xxx",
        "sk-ant-xxx",
        "re_xxx",
        "ghp_xxx",
        "apify_api_xxx",
        "",
        "   ",
        "none",
        "TODO",
        "your_api_key",
        "changeme",
    ],
)
def test_template_values_are_treated_as_absent(value: str) -> None:
    assert _is_placeholder(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "sk-proj-AbC123xyz",
        "sk-ant-api03-realistic01",
        "dsk_9f2b7c1e4a",
        "ghp_16C7e42F292c6912E7710c838347Ae178B4a",
    ],
)
def test_real_looking_keys_are_not_rejected(value: str) -> None:
    """The check must not fail closed on a legitimate credential."""
    assert _is_placeholder(value) is False


def test_every_key_in_the_env_example_is_recognised_as_a_template() -> None:
    """The file itself is the fixture, so adding a new `foo_xxx` needs no edit here."""
    dotenv = pytest.importorskip("dotenv")
    values = dotenv.dotenv_values(REPO_ROOT / ".env.example")
    keys = {
        name: value
        for name, value in values.items()
        if name.endswith("_API_KEY") and value
    }
    assert len(keys) >= 5, f"expected several keys in .env.example, found {keys}"
    not_detected = {name: value for name, value in keys.items() if not _is_placeholder(value)}
    assert not not_detected, (
        f"these .env.example values would be used as real keys: {not_detected}"
    )


def test_a_copied_env_example_raises_the_setup_message_not_a_401(monkeypatch) -> None:
    """End to end: the failure must be the readable one, and happen before the network."""
    monkeypatch.setenv("AGNES_API_KEY", "xxx")
    config = AIConfig(provider="agnes", model="agnes-2.5-flash", api_key_env="AGNES_API_KEY")

    with pytest.raises(ValueError) as excinfo:
        _resolve_api_key(config)

    message = str(excinfo.value)
    assert "Missing API key" in message, message
    assert "404" not in message and "401" not in message


def test_a_real_key_in_the_environment_still_wins(monkeypatch) -> None:
    monkeypatch.setenv("AGNES_API_KEY", "sk-ant-api03-realistic01")
    config = AIConfig(provider="agnes", model="agnes-2.5-flash", api_key_env="AGNES_API_KEY")
    assert _resolve_api_key(config) == "sk-ant-api03-realistic01"


def test_the_missing_key_message_names_the_variable_to_set(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    config = AIConfig(provider="anthropic", model="claude-3-5-sonnet-20241022",
                      api_key_env="ANTHROPIC_API_KEY")
    message = _missing_api_key_message(config)
    assert "ANTHROPIC_API_KEY" in message, message
