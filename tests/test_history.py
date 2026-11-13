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
