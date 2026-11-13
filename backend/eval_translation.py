"""
Avalia o tradutor com frases REAIS do histórico (logs/historico.db).

Volta a traduzir as frases em português que já passaram pelo sistema e
compara com a tradução antiga. Serve para responder, com dados:
  - o prompt/modelo novo traduz melhor ou pior?
  - quantas frases falham? quanto tempo demora cada uma?
  - vale a pena trocar de modelo?

Uso (dentro da pasta backend, com o .env configurado):
    python eval_translation.py                       # 30 frases, modelo do .env
    python eval_translation.py --limit 100
    python eval_translation.py --model openai/gpt-oss-120b --model qwen/qwen3.6-27b
    python eval_translation.py --only-failed         # só as que falharam ao vivo

Gera um CSV em logs/ para abrir no Excel/Numbers e ler lado a lado.
ATENÇÃO: cada frase gasta um pedido ao Groq (conta para o limite diário).
"""
from __future__ import annotations
import argparse
import csv
import os
import sqlite3
import time
from typing import List, Optional

from dotenv import load_dotenv

load_dotenv()

import translator  # noqa: E402  (tem de vir depois do load_dotenv)

SESSION_GAP_SECONDS = 120  # intervalo maior do que isto = outra parte do culto


def load_sentences(db_path: str, limit: int, only_failed: bool) -> List[dict]:
    """Lê as frases PT do histórico, da mais antiga para a mais recente."""
    statuses = ("translation_failed",) if only_failed else ("ok", "translation_failed")
    marks = ",".join("?" for _ in statuses)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"SELECT id, created_at, pt_text, en_text, status FROM blocks "
        f"WHERE pt_text IS NOT NULL AND status IN ({marks}) "
        f"ORDER BY id DESC LIMIT ?", (*statuses, limit)).fetchall()
    conn.close()
    return [dict(r) for r in reversed(rows)]


def _to_epoch(created_at: str) -> float:
    return time.mktime(time.strptime(created_at, "%Y-%m-%d %H:%M:%S"))


def evaluate(sentences: List[dict], model: str, delay: float) -> List[dict]:
    """Traduz todas as frases com um modelo. Devolve uma linha por frase."""
    translator._model_name = model
    translator.reset_context()
    results = []
    previous_ts: Optional[float] = None
    for i, row in enumerate(sentences, 1):
        ts = _to_epoch(row["created_at"])
        if previous_ts is not None and ts - previous_ts > SESSION_GAP_SECONDS:
            translator.reset_context()
        previous_ts = ts

        start = time.time()
        new_en = translator.translate_pt_to_en(row["pt_text"])
        seconds = time.time() - start

        if new_en is None:
            outcome = "falhou"
        elif new_en == "":
            outcome = "ruído"
        else:
            outcome = "ok"
        results.append({
            "id": row["id"], "modelo": model, "resultado": outcome,
            "segundos": round(seconds, 2), "pt": row["pt_text"],
            "en_antigo": row["en_text"] or f"({row['status']})",
            "en_novo": new_en or "", "erro": translator.last_error,
        })
        print(f"[{i}/{len(sentences)}] {outcome:<6} {seconds:4.1f}s  {row['pt_text'][:50]}")
        if delay:
            time.sleep(delay)
    return results


def summarize(results: List[dict]) -> dict:
    times = sorted(r["segundos"] for r in results)
    n = len(results)
    return {
        "frases": n,
        "ok": sum(r["resultado"] == "ok" for r in results),
        "falhou": sum(r["resultado"] == "falhou" for r in results),
        "ruído": sum(r["resultado"] == "ruído" for r in results),
        "tempo_médio": round(sum(times) / n, 2) if n else 0,
        "tempo_p95": times[min(n - 1, int(n * 0.95))] if n else 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Avalia o tradutor com o histórico real.")
    parser.add_argument("--db", default="logs/historico.db")
    parser.add_argument("--limit", type=int, default=30, help="n.º de frases (as mais recentes)")
    parser.add_argument("--model", action="append", help="modelo Groq; pode repetir")
    parser.add_argument("--only-failed", action="store_true")
    parser.add_argument("--delay", type=float, default=2.0,
                        help="segundos entre pedidos (respeitar o limite por minuto)")
    args = parser.parse_args()

    models = args.model or [os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")]
    if not translator.init_translator(os.getenv("GROQ_API_KEY"), models[0]):
        raise SystemExit("Groq não configurado (falta GROQ_API_KEY no .env).")

    sentences = load_sentences(args.db, args.limit, args.only_failed)
    if not sentences:
        raise SystemExit(f"Sem frases em '{args.db}'.")

    all_results: List[dict] = []
    for model in models:
        print(f"\n=== {model} ({len(sentences)} frases) ===")
        results = evaluate(sentences, model, args.delay)
        all_results.extend(results)
        print(f"RESUMO {model}: {summarize(results)}")

    os.makedirs("logs", exist_ok=True)
    out = os.path.join("logs", f"avaliacao-{time.strftime('%Y%m%d-%H%M%S')}.csv")
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(all_results[0].keys()))
        writer.writeheader()
        writer.writerows(all_results)
    print(f"\nCSV gravado em: {os.path.abspath(out)}")


if __name__ == "__main__":
    main()
