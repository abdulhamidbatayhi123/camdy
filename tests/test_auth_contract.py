"""Tests for BaseAgent authentication contract (ADC-first with controlled fallback)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import src.agents.base as base_module


class _DummyClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


def _settings(*, auth_mode: str, api_key: str, adc_fallback: bool, adc_path: Path | None):
    return SimpleNamespace(
        pro_model="gemini-pro",
        flash_model="gemini-flash",
        temperature=0.3,
        gemini_api_key=api_key,
        auth_mode=auth_mode,
        adc_fallback_to_api_key=adc_fallback,
        google_cloud_project="test-project",
        google_cloud_location="us-central1",
        resolve_adc_credentials_path=lambda: adc_path,
    )


def test_auto_mode_falls_back_to_api_key_when_adc_not_found(monkeypatch):
    calls: list[dict] = []

    def _client_factory(**kwargs):
        calls.append(kwargs)
        return _DummyClient(**kwargs)

    monkeypatch.setattr(base_module, "get_settings", lambda: _settings(
        auth_mode="auto",
        api_key="my-key",
        adc_fallback=True,
        adc_path=None,
    ))
    monkeypatch.setattr(base_module.genai, "Client", _client_factory)

    agent = base_module.BaseAgent("test", "prompt", use_pro_model=False)

    assert agent.auth_source == "api_key"
    assert len(calls) == 1
    assert calls[0]["api_key"] == "my-key"


def test_adc_mode_uses_vertex_when_client_initializes(monkeypatch, tmp_path):
    calls: list[dict] = []
    fake_adc = tmp_path / "application_default_credentials.json"
    fake_adc.write_text("{}", encoding="utf-8")

    def _client_factory(**kwargs):
        calls.append(kwargs)
        return _DummyClient(**kwargs)

    monkeypatch.setattr(base_module, "get_settings", lambda: _settings(
        auth_mode="adc",
        api_key="",
        adc_fallback=False,
        adc_path=fake_adc,
    ))
    monkeypatch.setattr(base_module.genai, "Client", _client_factory)

    agent = base_module.BaseAgent("test", "prompt", use_pro_model=False)

    assert agent.auth_source == "adc"
    assert len(calls) == 1
    assert calls[0]["vertexai"] is True
    assert calls[0]["project"] == "test-project"
    assert calls[0]["location"] == "us-central1"


def test_adc_mode_raises_when_no_fallback_and_initialization_fails(monkeypatch):
    def _failing_client(**kwargs):
        raise RuntimeError("ADC credentials unavailable")

    monkeypatch.setattr(base_module, "get_settings", lambda: _settings(
        auth_mode="adc",
        api_key="",
        adc_fallback=False,
        adc_path=None,
    ))
    monkeypatch.setattr(base_module.genai, "Client", _failing_client)

    with pytest.raises(RuntimeError, match="ADC authentication is enabled"):
        base_module.BaseAgent("test", "prompt", use_pro_model=False)


def test_api_key_mode_requires_key(monkeypatch):
    monkeypatch.setattr(base_module, "get_settings", lambda: _settings(
        auth_mode="api_key",
        api_key="",
        adc_fallback=True,
        adc_path=None,
    ))

    with pytest.raises(RuntimeError, match="AUTH_MODE=api_key requires GEMINI_API_KEY"):
        base_module.BaseAgent("test", "prompt", use_pro_model=False)
