import pytest
import audio_capture


@pytest.mark.parametrize("valor,esperado", [
    ("8", 8), ("5", 5), ("abc", 5), ("", 5), ("0", 5), ("60", 5),
])
def test_chunk_seconds_do_env(monkeypatch, valor, esperado):
    monkeypatch.setenv("CHUNK_SECONDS", valor)
    assert audio_capture._chunk_seconds() == esperado


def test_chunk_seconds_sem_env(monkeypatch):
    monkeypatch.delenv("CHUNK_SECONDS", raising=False)
    assert audio_capture._chunk_seconds() == 5


@pytest.mark.parametrize("valor,esperado", [
    ("1", True), ("0", False), ("false", False), ("off", False), ("", True),
])
def test_vad_enabled_do_env(monkeypatch, valor, esperado):
    monkeypatch.setenv("VAD_ENABLED", valor)
    assert audio_capture._vad_enabled() is esperado


def test_vad_ligado_por_omissao(monkeypatch):
    monkeypatch.delenv("VAD_ENABLED", raising=False)
    assert audio_capture._vad_enabled() is True
