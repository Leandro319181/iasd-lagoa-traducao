import asyncio
import json
from unittest.mock import MagicMock
import pytest
import main


@pytest.fixture(autouse=True)
def estado_limpo():
    main.clients.clear()
    main.operator_clients.clear()
    main.is_paused = True
    main.worship_mode = False
    main._worship_task = None
    main._auto_stop_task = None
    main._drain_audio_queue()
    yield
    for t in (main._worship_task, main._auto_stop_task):
        if t is not None and not t.done():
            try:
                t.cancel()
            except RuntimeError:
                pass
    main._worship_task = None
    main._auto_stop_task = None
    main.worship_mode = False
    main.clients.clear()
    main.operator_clients.clear()
    main._drain_audio_queue()


@pytest.mark.asyncio
async def test_worship_mode_nao_chama_transcricao_nem_traducao(monkeypatch, tmp_path):
    mock_transcribe = MagicMock(return_value="Texto de teste")
    mock_translate = MagicMock(return_value="Test text")
    monkeypatch.setattr(main, "transcribe_audio", mock_transcribe)
    monkeypatch.setattr(main.translator, "translate_pt_to_en", mock_translate)

    wav = tmp_path / "louvor.wav"
    wav.write_bytes(b"RIFF")
    main.audio_queue.put(str(wav))
    main.is_paused = False
    main.worship_mode = True

    task = asyncio.create_task(main.process_loop())
    await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    mock_transcribe.assert_not_called()
    mock_translate.assert_not_called()
    assert not wav.exists()


@pytest.mark.asyncio
async def test_worship_timeout_desliga_e_envia_alerta(monkeypatch):
    enviados = []
    monkeypatch.setattr(main, "WORSHIP_MAX_SECONDS", 0.05)
    monkeypatch.setattr(main.alerts, "send", lambda msg, **kw: enviados.append(msg))

    req = MagicMock()

    async def _json():
        return {"on": True}

    req.json = _json
    res = await main.control_worship(req)
    assert res.status_code == 200
    assert main.worship_mode is True

    await asyncio.sleep(0.15)
    assert main.worship_mode is False
    assert any("Modo louvor desligou sozinho" in msg for msg in enviados)


def test_primeiro_membro_nao_desliga_modo_louvor():
    main.is_paused = True
    main.worship_mode = True
    main.clients.append(object())
    main._on_member_connected()
    assert main.is_paused is False
    assert main.worship_mode is True


def test_stop_worship_envia_paused_true_quando_pausado(monkeypatch):
    q = asyncio.Queue()
    monkeypatch.setattr(main, "clients", [q])
    monkeypatch.setattr(main, "operator_clients", [])
    monkeypatch.setattr(main, "is_paused", True)
    monkeypatch.setattr(main, "worship_mode", True)

    main._stop_worship()

    payload = json.loads(q.get_nowait())
    assert payload == {"action": "worship", "on": False, "paused": True}
