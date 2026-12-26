import asyncio
import pytest
import main


@pytest.fixture(autouse=True)
def estado_limpo():
    main.clients.clear()
    main.is_paused = True
    main._auto_stop_task = None
    yield
    t = main._auto_stop_task
    if t is not None and not t.done():
        try:
            t.cancel()
        except RuntimeError:
            pass
    main._auto_stop_task = None
    main.clients.clear()


def _liga():
    q = object()
    main.clients.append(q)
    main._on_member_connected()
    return q


def _desliga(q):
    main.clients.remove(q)
    main._on_member_disconnected()


def test_primeiro_membro_arranca_traducao():
    _liga()
    assert main.is_paused is False


def test_pausa_manual_respeitada_quando_entra_mais_alguem():
    _liga()
    main._pause_translation("operador")
    _liga()  # 2.º membro
    assert main.is_paused is True


@pytest.mark.asyncio
async def test_sem_membros_pausa_apos_atraso(monkeypatch):
    monkeypatch.setattr(main, "AUTO_STOP_DELAY", 0.05)
    q = _liga()
    _desliga(q)
    assert main.is_paused is False      # ainda não passou o atraso
    await asyncio.sleep(0.15)
    assert main.is_paused is True


@pytest.mark.asyncio
async def test_membro_volta_cancela_pausa(monkeypatch):
    monkeypatch.setattr(main, "AUTO_STOP_DELAY", 0.1)
    q = _liga()
    _desliga(q)
    await asyncio.sleep(0.03)
    _liga()                             # voltou antes do atraso
    await asyncio.sleep(0.15)
    assert main.is_paused is False


@pytest.mark.asyncio
async def test_operador_inicia_sem_membros_pausa_apos_atraso(monkeypatch):
    monkeypatch.setattr(main, "AUTO_STOP_DELAY", 0.05)
    await main.control_resume()
    assert main.is_paused is False
    await asyncio.sleep(0.15)
    assert main.is_paused is True


@pytest.mark.asyncio
async def test_pausa_automatica_envia_resumo(monkeypatch):
    enviados = []
    monkeypatch.setattr(main, "AUTO_STOP_DELAY", 0.05)
    monkeypatch.setattr(main, "REPORT_EARLIEST", "12:00")
    monkeypatch.setattr(main.time, "strftime", lambda fmt: "11:00" if fmt == "%H:%M" else "2026-04-12")
    monkeypatch.setattr(main.alerts, "send", lambda msg, **kw: enviados.append(msg))
    q = _liga()
    _desliga(q)
    await asyncio.sleep(0.15)
    assert any("Resumo:" in msg and "Blocos traduzidos" in msg for msg in enviados)


@pytest.mark.asyncio
async def test_pausa_automatica_depois_de_report_earliest_envia_relatorio(monkeypatch):
    enviados = []
    chamados = []
    monkeypatch.setattr(main, "AUTO_STOP_DELAY", 0.05)
    monkeypatch.setattr(main, "REPORT_EARLIEST", "12:00")
    monkeypatch.setattr(main.time, "strftime", lambda fmt: "12:30" if fmt == "%H:%M" else "2026-04-12")
    monkeypatch.setattr(main.alerts, "send", lambda msg, **kw: enviados.append(msg))

    async def fake_send(date_str):
        chamados.append(date_str)

    monkeypatch.setattr(main, "_send_daily_report", fake_send)
    q = _liga()
    _desliga(q)
    await asyncio.sleep(0.15)
    assert chamados == ["2026-04-12"]
    assert not any("Resumo:" in msg for msg in enviados)


def test_drain_audio_queue_apaga_ficheiros_wav(tmp_path):
    wav = tmp_path / "orfao.wav"
    wav.write_bytes(b"RIFF")
    main.audio_queue.put(str(wav))
    removidos = main._drain_audio_queue()
    assert removidos == 1
    assert not wav.exists()
