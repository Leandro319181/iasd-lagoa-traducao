import sqlite3
from unittest.mock import patch
import eval_translation as ev
import history


def _db(tmp_path):
    db = str(tmp_path / "logs" / "h.db")
    history.init_db(db)
    history.log_block(None, None, None, "hallucination")
    history.log_block(1, "Bom dia.", "Good morning.", "ok")
    history.log_block(None, "Frase perdida.", None, "translation_failed", "429")
    history.log_block(2, "Amém.", "Amen.", "ok")
    return db


def test_carrega_so_frases_com_texto_por_ordem(tmp_path):
    frases = ev.load_sentences(_db(tmp_path), 10, False)
    assert [f["pt_text"] for f in frases] == ["Bom dia.", "Frase perdida.", "Amém."]


def test_limit_fica_com_as_mais_recentes(tmp_path):
    frases = ev.load_sentences(_db(tmp_path), 2, False)
    assert [f["pt_text"] for f in frases] == ["Frase perdida.", "Amém."]


def test_only_failed(tmp_path):
    frases = ev.load_sentences(_db(tmp_path), 10, True)
    assert [f["pt_text"] for f in frases] == ["Frase perdida."]


def test_evaluate_classifica_resultados(tmp_path):
    frases = ev.load_sentences(_db(tmp_path), 10, False)
    with patch.object(ev.translator, "translate_pt_to_en", side_effect=["Good morning.", None, ""]):
        res = ev.evaluate(frases, "modelo-x", delay=0)
    assert [r["resultado"] for r in res] == ["ok", "falhou", "ruído"]
    assert res[1]["en_antigo"] == "(translation_failed)"
    resumo = ev.summarize(res)
    assert resumo["frases"] == 3 and resumo["ok"] == 1 and resumo["falhou"] == 1


def test_summarize_vazio():
    assert ev.summarize([])["frases"] == 0
