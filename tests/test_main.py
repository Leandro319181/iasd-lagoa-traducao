import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock
import json


@pytest.fixture
def client():
    with patch("main.start_capture", return_value=MagicMock()), \
         patch("history.init_db"):
        import main
        main.clients.clear()
        main.operator_clients.clear()
        main.audio_files.clear()
        main.is_paused = False
        main.stats.update({"chunks_processed": 0, "last_text": "", "last_error": "", "tts_failures": 0})
        with TestClient(main.app) as c:
            yield c


def test_audio_inexistente_retorna_erro(client):
    """GET /audio/id-inexistente deve retornar JSON com 'error'."""
    response = client.get("/audio/id-que-nao-existe-99999")
    assert response.status_code == 200
    data = response.json()
    assert "error" in data


def test_audio_path_traversal_retorna_erro(client):
    """GET /audio/ com path traversal deve retornar erro."""
    response = client.get("/audio/../backend/main.py")
    assert response.status_code in [200, 404, 422]
    if response.status_code == 200:
        data = response.json()
        assert "error" in data


@pytest.mark.skip(
    reason="SSE endpoint streams indefinitely — sync TestClient hangs. "
    "Verify manually: start server and check http://localhost:8000/events"
)
def test_events_retorna_event_stream(client):
    """GET /events deve retornar status 200 e content-type text/event-stream."""
    with client.stream("GET", "/events") as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]


@pytest.fixture
def client_v2():
    """Fixture com estado limpo para testes dos endpoints de controlo."""
    with patch("main.start_capture", return_value=MagicMock()), \
         patch("history.init_db"):
        import main
        main.clients.clear()
        main.operator_clients.clear()
        main.audio_files.clear()
        main.is_paused = False
        main.stats.update({"chunks_processed": 0, "last_text": "", "last_error": "", "tts_failures": 0})
        with TestClient(main.app) as c:
            yield c


def test_status_retorna_json(client_v2):
    """/status deve retornar JSON com campos esperados."""
    res = client_v2.get("/status")
    assert res.status_code == 200
    data = res.json()
    assert "is_paused" in data
    assert "clients" in data
    assert "voice" in data
    assert "chunks_processed" in data


def test_pause_e_resume(client_v2):
    """/control/pause deve pausar e /control/resume deve retomar."""
    import main
    assert main.is_paused is False

    res = client_v2.post("/control/pause")
    assert res.status_code == 200
    assert res.json()["paused"] is True
    assert main.is_paused is True

    res = client_v2.post("/control/resume")
    assert res.status_code == 200
    assert res.json()["paused"] is False
    assert main.is_paused is False


def test_set_voice_invalida_retorna_400(client_v2):
    """/set-voice com gender inválido deve retornar 400."""
    res = client_v2.post(
        "/set-voice",
        json={"gender": "robot"},
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 400


def test_update_status_retorna_json(client_v2):
    """GET /update-status retorna JSON com campo has_update."""
    import unittest.mock as mock
    with mock.patch("main.updater.check_for_updates", return_value={
        "has_update": False, "commits_behind": 0,
        "current_version": "abc1234", "latest_message": "", "error": ""
    }):
        response = client_v2.get("/update-status")
    assert response.status_code == 200
    data = response.json()
    assert "has_update" in data
    assert data["has_update"] is False

def test_apply_update_sucesso(client_v2):
    """POST /control/apply-update retorna success=True quando git pull funciona."""
    import unittest.mock as mock
    with mock.patch("main.updater.apply_update", return_value={
        "success": True, "output": "Already up to date.", "error": ""
    }):
        response = client_v2.post("/control/apply-update")
    assert response.status_code == 200
    assert response.json()["success"] is True

def test_apply_update_falha(client_v2):
    """POST /control/apply-update retorna success=False quando git pull falha."""
    import unittest.mock as mock
    with mock.patch("main.updater.apply_update", return_value={
        "success": False, "output": "", "error": "not a git repository"
    }):
        response = client_v2.post("/control/apply-update")
    assert response.status_code == 200
    assert response.json()["success"] is False


def test_format_daily_report_omite_linhas_a_zero(tmp_path):
    """A mensagem do relatório diário omite linhas a 0 (exceto Blocos traduzidos)."""
    import sqlite3
    import history
    import main

    db = str(tmp_path / "logs" / "h.db")
    history.init_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO blocks (seq, created_at, pt_text, en_text, status, has_audio, error) "
        "VALUES (1, '2026-04-12 09:30:00', 'Olá', 'Hello', 'ok', 1, NULL)"
    )
    conn.execute(
        "INSERT INTO blocks (seq, created_at, pt_text, en_text, status, has_audio, error) "
        "VALUES (2, '2026-04-12 11:05:00', 'Amém', 'Amen', 'ok', 1, NULL)"
    )
    conn.commit()
    conn.close()

    rep = history.daily_report("2026-04-12")
    msg = main._format_daily_report(rep)

    assert "📊 Relatório do culto — Dom 12/04" in msg
    assert "⏱ Tradução: 09:30 → 11:05 (1h35)" in msg
    assert "✅ Blocos traduzidos: 2" in msg
    assert "👥 Pico de irmãos" not in msg
    assert "🔁 Refeitos com Whisper" not in msg
    assert "❌ Perdidos" not in msg
    assert "🌫 Ruído/alucinações filtrados" not in msg
    assert "🔇 Sem voz" not in msg
    assert "🎵 Louvor" not in msg
    assert "🔄 Arranques do servidor" not in msg
    assert "Motivos das falhas" not in msg


def test_format_daily_report_mantem_blocos_traduzidos_quando_zero():
    """Mesmo com 0 blocos traduzidos, a linha 'Blocos traduzidos' aparece."""
    import main

    msg = main._format_daily_report({
        "date": "2026-04-12",
        "ok": 0,
        "whisper_fallbacks": 0,
        "translation_failed": 2,
        "filtered": 0,
        "tts_failures": 0,
        "first_ok": None,
        "last_ok": None,
        "top_errors": [("Timeout", 2)],
        "server_starts": 1,
        "peak_members": 0,
        "worship_count": 0,
        "worship_minutes": 0,
    })

    assert "✅ Blocos traduzidos: 0" in msg
    assert "❌ Perdidos: 2" in msg
    assert "🔄 Arranques do servidor: 1" in msg
    assert "Motivos das falhas:\n• Timeout (2)" in msg
    assert "⏱ Tradução" not in msg
    assert "👥 Pico de irmãos" not in msg


def test_cache_control_frontend_assets(client_v2):
    """Assets JS/HTML e rotas de página devolvem Cache-Control: no-cache; imagens não."""
    res_js = client_v2.get("/static/operator.js")
    assert res_js.status_code == 200
    assert res_js.headers.get("cache-control") == "no-cache"

    res_op = client_v2.get("/operador")
    assert res_op.status_code == 200
    assert res_op.headers.get("cache-control") == "no-cache"

    res_img = client_v2.get("/static/icon-512.png")
    assert res_img.status_code == 200
    assert res_img.headers.get("cache-control") != "no-cache"
    assert "cache-control" not in res_img.headers


def test_shutdown_envia_relatorio_e_chama_exit(client_v2, monkeypatch):
    """POST /control/shutdown com blocos envia relatório com wait=True, regista report_sent e chama os._exit."""
    import time
    import main

    enviados = []
    eventos = []
    exits = []
    sample_report = {
        "date": "2026-04-12",
        "ok": 5,
        "whisper_fallbacks": 0,
        "translation_failed": 0,
        "filtered": 0,
        "tts_failures": 0,
        "first_ok": "2026-04-12 09:30:00",
        "last_ok": "2026-04-12 11:00:00",
        "top_errors": [],
        "server_starts": 1,
        "peak_members": 3,
        "worship_count": 0,
        "worship_minutes": 0,
    }

    real_strftime = time.strftime
    monkeypatch.setattr(main, "_SHUTDOWN_EXIT_DELAY", 0.01)
    monkeypatch.setattr(main.time, "strftime", lambda fmt, *a: real_strftime(fmt, *a) if a else "2026-04-12")
    monkeypatch.setattr(main.history, "daily_report", lambda d: sample_report)
    monkeypatch.setattr(main.history, "log_event", lambda kind, detail=None: eventos.append((kind, detail)))
    monkeypatch.setattr(main.alerts, "send", lambda msg, *a, **kw: enviados.append((msg, kw.get("wait"))))
    monkeypatch.setattr(main.os, "_exit", lambda code: exits.append(code))

    res = client_v2.post("/control/shutdown")
    assert res.status_code == 200
    assert res.json() == {"ok": True, "report_sent": True}
    assert any("Relatório do culto" in msg and wait is True for msg, wait in enviados)
    assert ("report_sent", "2026-04-12") in eventos
    assert ("shutdown", "operador") in eventos

    time.sleep(0.05)
    assert exits == [0]


def test_shutdown_sem_relatorio_envia_mensagem_simples(client_v2, monkeypatch):
    """POST /control/shutdown com relatório já enviado (None) envia aviso simples e não repete relatório."""
    import time
    import main

    enviados = []
    eventos = []
    exits = []

    monkeypatch.setattr(main, "_SHUTDOWN_EXIT_DELAY", 0.01)
    monkeypatch.setattr(main.time, "strftime", lambda fmt: "2026-04-12")
    monkeypatch.setattr(main.history, "daily_report", lambda d: None)
    monkeypatch.setattr(main.history, "log_event", lambda kind, detail=None: eventos.append((kind, detail)))
    monkeypatch.setattr(main.alerts, "send", lambda msg, *a, **kw: enviados.append((msg, kw.get("wait"))))
    monkeypatch.setattr(main.os, "_exit", lambda code: exits.append(code))

    res = client_v2.post("/control/shutdown")
    assert res.status_code == 200
    assert res.json() == {"ok": True, "report_sent": False}
    assert enviados == [("⏹ Culto terminado pelo operador.", True)]
    assert not any(kind == "report_sent" for kind, _ in eventos)
    assert ("shutdown", "operador") in eventos

    time.sleep(0.05)
    assert exits == [0]


def test_control_bloqueia_ip_remoto_e_permite_local(client_v2):
    """Endpoints /control/ devolvem 403 para IPs remotos e funcionam no TestClient local."""
    import main

    async def remote_app(scope, receive, send):
        scope = dict(scope, client=("192.168.1.50", 50000))
        await main.app(scope, receive, send)

    remote = TestClient(remote_app)
    res_remote = remote.post("/control/pause")
    assert res_remote.status_code == 403
    assert res_remote.json() == {"error": "Apenas no computador da igreja"}

    res_local = client_v2.post("/control/pause")
    assert res_local.status_code == 200
    assert res_local.json()["paused"] is True
