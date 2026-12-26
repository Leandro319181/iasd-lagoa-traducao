"""
Histórico de blocos traduzidos em SQLite (arquivo único, sem servidor).
Uso diagnóstico: ver transcrições/traduções e onde o app falha.
"""
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

_db_path: str = "logs/historico.db"
_lock = threading.Lock()


def init_db(path: str = "logs/historico.db"):
    """Cria o arquivo e a tabela se não existirem. Chamar no startup."""
    global _db_path
    _db_path = path
    import os as _os
    _os.makedirs(_os.path.dirname(_db_path), exist_ok=True)
    with _lock:
        with sqlite3.connect(_db_path, timeout=5) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS blocks (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    seq        INTEGER,
                    created_at TEXT NOT NULL,
                    pt_text    TEXT,
                    en_text    TEXT,
                    status     TEXT NOT NULL,
                    has_audio  INTEGER,
                    error      TEXT
                )
            """)
            # Bases de dados antigas não têm a coluna 'error': acrescentar.
            columns = [row[1] for row in conn.execute("PRAGMA table_info(blocks)")]
            if "error" not in columns:
                conn.execute("ALTER TABLE blocks ADD COLUMN error TEXT")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    id         INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    kind       TEXT NOT NULL,
                    detail     TEXT
                )
            """)
    print(f"[HISTÓRICO] SQLite pronto em '{_db_path}'.")


def log_block(seq: Optional[int], pt_text: Optional[str],
              en_text: Optional[str], status: str, error: Optional[str] = None):
    """Grava um bloco. status: 'ok' | 'hallucination' | 'noise' | 'translation_failed'.
    error: motivo da falha do tradutor principal (mesmo que o fallback tenha salvo o bloco)."""
    created_at = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with _lock:
            with sqlite3.connect(_db_path, timeout=5) as conn:
                conn.execute(
                    "INSERT INTO blocks (seq, created_at, pt_text, en_text, status, has_audio, error) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (seq, created_at, pt_text, en_text, status, None, error or None),
                )
    except Exception as e:
        print(f"[HISTÓRICO] ❌ Falha ao gravar bloco: {e}")


def mark_audio(seq: int, ok: bool):
    """Marca se o áudio (TTS) do bloco foi gerado. Atualiza pela seq."""
    try:
        with _lock:
            with sqlite3.connect(_db_path, timeout=5) as conn:
                conn.execute(
                    "UPDATE blocks SET has_audio = ? WHERE seq = ?",
                    (1 if ok else 0, seq),
                )
    except Exception as e:
        print(f"[HISTÓRICO] ❌ Falha ao marcar áudio: {e}")


def log_event(kind: str, detail: Optional[str] = None):
    """Regista um evento operacional (server_start, members, worship_on/off, report_sent)."""
    created_at = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with _lock:
            with sqlite3.connect(_db_path, timeout=5) as conn:
                conn.execute(
                    "INSERT INTO events (created_at, kind, detail) VALUES (?, ?, ?)",
                    (created_at, kind, detail),
                )
    except Exception as e:
        print(f"[HISTÓRICO] ❌ Falha ao gravar evento: {e}")


def _parse_ts(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")


def daily_report(date_str: str) -> Optional[dict]:
    """Calcula as métricas do culto para date_str (AAAA-MM-DD).
    Devolve None se já foi enviado relatório nesse dia ou se não houve blocos."""
    day_prefix = f"{date_str}%"
    try:
        with _lock:
            with sqlite3.connect(_db_path, timeout=5) as conn:
                already_sent = conn.execute(
                    "SELECT 1 FROM events WHERE kind = 'report_sent' AND detail = ? LIMIT 1",
                    (date_str,),
                ).fetchone()
                if already_sent is not None:
                    return None

                by_status = {
                    row[0]: row[1]
                    for row in conn.execute(
                        "SELECT status, COUNT(*) FROM blocks WHERE created_at LIKE ? GROUP BY status",
                        (day_prefix,),
                    )
                }
                if not by_status:
                    return None

                whisper_fallbacks = conn.execute(
                    "SELECT COUNT(*) FROM blocks "
                    "WHERE created_at LIKE ? AND status = 'ok' AND error IS NOT NULL",
                    (day_prefix,),
                ).fetchone()[0]

                tts_failures = conn.execute(
                    "SELECT COUNT(*) FROM blocks "
                    "WHERE created_at LIKE ? AND has_audio = 0",
                    (day_prefix,),
                ).fetchone()[0]

                first_ok, last_ok = conn.execute(
                    "SELECT MIN(created_at), MAX(created_at) FROM blocks "
                    "WHERE created_at LIKE ? AND status = 'ok'",
                    (day_prefix,),
                ).fetchone()

                top_errors = [
                    (row[0], row[1])
                    for row in conn.execute(
                        "SELECT error, COUNT(*) AS cnt FROM blocks "
                        "WHERE created_at LIKE ? AND error IS NOT NULL AND error != '' "
                        "GROUP BY error ORDER BY cnt DESC, error ASC LIMIT 3",
                        (day_prefix,),
                    )
                ]

                server_starts = conn.execute(
                    "SELECT COUNT(*) FROM events "
                    "WHERE created_at LIKE ? AND kind = 'server_start'",
                    (day_prefix,),
                ).fetchone()[0]

                peak_row = conn.execute(
                    "SELECT MAX(CAST(detail AS INTEGER)) FROM events "
                    "WHERE created_at LIKE ? AND kind = 'members'",
                    (day_prefix,),
                ).fetchone()[0]
                peak_members = peak_row or 0

                day_events = conn.execute(
                    "SELECT created_at, kind FROM events "
                    "WHERE created_at LIKE ? ORDER BY created_at ASC, id ASC",
                    (day_prefix,),
                ).fetchall()

        worship_count = 0
        worship_seconds = 0.0
        open_worship_start: Optional[datetime] = None
        for created_at, kind in day_events:
            if kind == "worship_on":
                worship_count += 1
                if open_worship_start is None:
                    open_worship_start = _parse_ts(created_at)
            elif kind == "worship_off":
                if open_worship_start is not None:
                    delta = (_parse_ts(created_at) - open_worship_start).total_seconds()
                    if delta > 0:
                        worship_seconds += delta
                    open_worship_start = None
        if open_worship_start is not None and day_events:
            delta = (_parse_ts(day_events[-1][0]) - open_worship_start).total_seconds()
            if delta > 0:
                worship_seconds += delta

        return {
            "date": date_str,
            "by_status": by_status,
            "ok": by_status.get("ok", 0),
            "whisper_fallbacks": whisper_fallbacks,
            "translation_failed": by_status.get("translation_failed", 0),
            "filtered": by_status.get("hallucination", 0) + by_status.get("noise", 0),
            "tts_failures": tts_failures,
            "first_ok": first_ok,
            "last_ok": last_ok,
            "top_errors": top_errors,
            "server_starts": server_starts,
            "peak_members": peak_members,
            "worship_count": worship_count,
            "worship_minutes": int(round(worship_seconds / 60)),
        }
    except Exception as e:
        print(f"[HISTÓRICO] ❌ Falha ao gerar relatório diário: {e}")
        return None


def pending_report_dates(today: str, days: int = 7) -> list:
    """Devolve datas (AAAA-MM-DD) nos últimos `days` dias antes de `today`
    que têm blocos e ainda não têm evento 'report_sent' com detail igual à data."""
    try:
        dt_today = datetime.strptime(today, "%Y-%m-%d")
        start_date = (dt_today - timedelta(days=days)).strftime("%Y-%m-%d")
        with _lock:
            with sqlite3.connect(_db_path, timeout=5) as conn:
                rows = conn.execute(
                    "SELECT DISTINCT substr(created_at, 1, 10) AS d FROM blocks "
                    "WHERE substr(created_at, 1, 10) >= ? "
                    "  AND substr(created_at, 1, 10) < ? "
                    "  AND substr(created_at, 1, 10) NOT IN ("
                    "      SELECT detail FROM events WHERE kind = 'report_sent' AND detail IS NOT NULL"
                    "  ) "
                    "ORDER BY d ASC",
                    (start_date, today),
                ).fetchall()
        return [row[0] for row in rows]
    except Exception as e:
        print(f"[HISTÓRICO] ❌ Falha ao procurar relatórios pendentes: {e}")
        return []
