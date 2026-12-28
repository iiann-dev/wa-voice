"""Lune Live is the source of truth for the model and voice; WA Voice mirrors its last pick."""

from __future__ import annotations

import json

from conftest import FakeCtx


def _lune_pick(
    home, model="gemini-4-live", voice="Laomedeia", persona_name="Ellena", persona_text="You are warm and mischievous."
):
    path = home / "cache" / "lune-live-last-choice.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "choice": {
                    "model": model,
                    "voice": voice,
                    "persona": "hermes",
                    "persona_name": persona_name,
                    "persona_text": persona_text,
                },
                "base": {},
            }
        )
    )
    return path


def test_identity_follows_lune_live(plugin, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sc = plugin.sidecar_client
    _lune_pick(tmp_path / "hermes")
    ident = sc.voice_identity(FakeCtx(voice_model="gemini-3.8-live", voice="Kore"))
    assert ident == {"model": "gemini-4-live", "voice": "Laomedeia", "source": "lune-live"}


def test_identity_respects_sync_off(plugin, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sc = plugin.sidecar_client
    _lune_pick(tmp_path / "hermes")
    ident = sc.voice_identity(FakeCtx(voice_model="gemini-3.8-live", voice="Kore", voice_sync=False))
    assert ident == {"model": "gemini-3.8-live", "voice": "Kore", "source": "wa-voice"}


def test_identity_falls_back_when_lune_has_nothing_usable(plugin, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sc = plugin.sidecar_client
    ctx = FakeCtx(voice_model="gemini-3.8-live", voice="Kore")
    # No file yet.
    assert sc.voice_identity(ctx)["source"] == "wa-voice"
    # A malformed pick is ignored rather than handed to Gemini.
    _lune_pick(tmp_path / "hermes", model="not a model", voice="Kore")
    assert sc.voice_identity(ctx) == {"model": "gemini-3.8-live", "voice": "Kore", "source": "wa-voice"}
    (tmp_path / "hermes" / "cache" / "lune-live-last-choice.json").write_text("{bad")
    assert sc.voice_identity(ctx)["source"] == "wa-voice"


def test_sidecar_env_carries_the_synced_identity(plugin, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sc = plugin.sidecar_client
    choice = _lune_pick(tmp_path / "hermes")
    ctx = FakeCtx(owner_number="+15551234567", voice_model="gemini-3.8-live", voice="Kore")
    env = sc.sidecar_env(ctx)
    assert (env["HWV_MODEL"], env["HWV_VOICE"]) == ("gemini-4-live", "Laomedeia")
    assert env["HWV_LUNE_CHOICE"] == str(choice)
    assert (env["HWV_ANSWER_DELAY"], env["HWV_ANSWER_DELAY_JITTER"]) == ("3", "2")

    ctx = FakeCtx(owner_number="+155****4567", voice_model="gemini-3.8-live", voice="Kore", voice_sync=False)
    env = sc.sidecar_env(ctx)
    assert (env["HWV_MODEL"], env["HWV_VOICE"]) == ("gemini-3.8-live", "Kore")
    assert env["HWV_LUNE_CHOICE"] == ""


def test_persona_is_read_from_the_lune_pick(plugin, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sc = plugin.sidecar_client
    _lune_pick(tmp_path / "hermes")
    assert sc.lune_live_persona() == {"name": "Ellena", "text": "You are warm and mischievous."}

    # Files written before persona sync carried no persona text: nothing to apply.
    _lune_pick(tmp_path / "hermes", persona_text="")
    assert sc.lune_live_persona() == {}

    # A broken cache file never becomes a persona.
    (tmp_path / "hermes" / "cache" / "lune-live-last-choice.json").write_text("{bad")
    assert sc.lune_live_persona() == {}
