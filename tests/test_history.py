import sqlite3
import history


def _linhas(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM blocks ORDER BY id").fetchall()
    conn.close()
    return rows


def test_grava_motivo_da_falha(tmp_path):
    db = str(tmp_path / "logs" / "h.db")
    history.init_db(db)
    history.log_block(None, "Bom dia.", None, "translation_failed", "RateLimitError: 429")
    history.log_block(1, "Amém.", "Amen.", "ok")
    rows = _linhas(db)
    assert rows[0]["error"] == "RateLimitError: 429"
    assert rows[1]["error"] is None


def test_base_de_dados_antiga_ganha_coluna_error(tmp_path):
    """Uma base criada antes desta versão (sem coluna 'error') continua a funcionar."""
    pasta = tmp_path / "logs"
    pasta.mkdir()
    db = str(pasta / "h.db")
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE blocks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, seq INTEGER, created_at TEXT NOT NULL,
        pt_text TEXT, en_text TEXT, status TEXT NOT NULL, has_audio INTEGER)""")
    conn.execute("INSERT INTO blocks (seq, created_at, status) VALUES (1, 'x', 'ok')")
    conn.commit()
    conn.close()

    history.init_db(db)
    history.init_db(db)  # repetir não pode falhar
    history.log_block(2, "a", "b", "ok", "motivo")
    rows = _linhas(db)
    assert len(rows) == 2
    assert rows[0]["error"] is None
    assert rows[1]["error"] == "motivo"


def test_daily_report_devolve_none_sem_blocos(tmp_path):
    db = str(tmp_path / "logs" / "h.db")
    history.init_db(db)
    history.log_event("server_start")
    assert history.daily_report("2026-04-12") is None


def test_daily_report_conta_blocos_e_agrupa_motivos(tmp_path):
    db = str(tmp_path / "logs" / "h.db")
    history.init_db(db)
    conn = sqlite3.connect(db)
    rows = [
        (1, "2026-04-12 09:30:00", "pt1", "en1", "ok", 1, None),
        (2, "2026-04-12 10:15:00", "pt2", "en2", "ok", 0, "RateLimitError: 429"),
        (3, "2026-04-12 11:45:00", "pt3", "en3", "ok", 1, "Timeout"),
        (None, "2026-04-12 10:20:00", "pt4", None, "translation_failed", None, "RateLimitError: 429"),
        (None, "2026-04-12 10:25:00", "pt5", None, "translation_failed", None, "RateLimitError: 429"),
        (None, "2026-04-12 10:30:00", "pt6", None, "translation_failed", None, "Timeout"),
        (None, "2026-04-12 10:35:00", "pt7", None, "translation_failed", None, "AuthError"),
        (None, "2026-04-12 10:40:00", "pt8", None, "translation_failed", None, "OtherError"),
        (None, "2026-04-12 10:45:00", None, None, "hallucination", None, None),
        (None, "2026-04-12 10:50:00", "hmm", None, "noise", None, None),
        # Outro dia — não deve entrar
        (4, "2026-04-13 09:00:00", "pt9", "en9", "ok", 1, None),
    ]
    conn.executemany(
        "INSERT INTO blocks (seq, created_at, pt_text, en_text, status, has_audio, error) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()

    rep = history.daily_report("2026-04-12")
    assert rep is not None
    assert rep["ok"] == 3
    assert rep["whisper_fallbacks"] == 2
    assert rep["translation_failed"] == 5
    assert rep["filtered"] == 2
    assert rep["tts_failures"] == 1
    assert rep["first_ok"] == "2026-04-12 09:30:00"
    assert rep["last_ok"] == "2026-04-12 11:45:00"
    # Top 3 motivos ordenados por contagem descendente
    assert rep["top_errors"] == [
        ("RateLimitError: 429", 3),
        ("Timeout", 2),
        ("AuthError", 1),
    ]


def test_daily_report_louvor_e_pico_de_irmaos(tmp_path):
    db = str(tmp_path / "logs" / "h.db")
    history.init_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO blocks (seq, created_at, pt_text, en_text, status, has_audio, error) "
        "VALUES (1, '2026-04-12 09:30:00', 'Olá', 'Hello', 'ok', 1, NULL)"
    )
    events = [
        ("2026-04-12 09:00:00", "server_start", None),
        ("2026-04-12 09:10:00", "members", "2"),
        ("2026-04-12 09:20:00", "members", "11"),
        ("2026-04-12 09:25:00", "members", "5"),
        # 1.º louvor: 5 minutos (com off)
        ("2026-04-12 09:30:00", "worship_on", None),
        ("2026-04-12 09:35:00", "worship_off", None),
        # 2.º louvor: sem off — conta até ao último evento do dia (10:10 → 10 min)
        ("2026-04-12 10:00:00", "worship_on", None),
        ("2026-04-12 10:10:00", "server_start", None),
    ]
    conn.executemany(
        "INSERT INTO events (created_at, kind, detail) VALUES (?, ?, ?)",
        events,
    )
    conn.commit()
    conn.close()

    rep = history.daily_report("2026-04-12")
    assert rep is not None
    assert rep["server_starts"] == 2
    assert rep["peak_members"] == 11
    assert rep["worship_count"] == 2
    assert rep["worship_minutes"] == 15


def test_daily_report_devolve_none_apos_report_sent(tmp_path):
    db = str(tmp_path / "logs" / "h.db")
    history.init_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO blocks (seq, created_at, pt_text, en_text, status, has_audio, error) "
        "VALUES (1, '2026-04-12 10:00:00', 'Amém', 'Amen', 'ok', 1, NULL)"
    )
    conn.commit()
    conn.close()

    assert history.daily_report("2026-04-12") is not None

    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO events (created_at, kind, detail) VALUES ('2026-04-13 09:00:05', 'report_sent', '2026-04-12')"
    )
    conn.commit()
    conn.close()

    assert history.daily_report("2026-04-12") is None


def test_pending_report_dates_encontra_pendente_e_ignora_enviado(tmp_path):
    db = str(tmp_path / "logs" / "h.db")
    history.init_db(db)
    conn = sqlite3.connect(db)
    conn.executemany(
        "INSERT INTO blocks (seq, created_at, pt_text, en_text, status, has_audio, error) "
        "VALUES (?, ?, 'Olá', 'Hello', 'ok', 1, NULL)",
        [
            (1, "2026-04-01 10:00:00"),  # fora da janela de 7 dias
            (2, "2026-04-10 10:00:00"),  # já enviado
            (3, "2026-04-11 10:00:00"),  # pendente
            (4, "2026-04-12 10:00:00"),  # hoje (não entra nos atrasados)
        ],
    )
    conn.execute(
        "INSERT INTO events (created_at, kind, detail) VALUES ('2026-04-11 09:00:00', 'report_sent', '2026-04-10')"
    )
    conn.commit()
    conn.close()

    assert history.pending_report_dates("2026-04-12", days=7) == ["2026-04-11"]
