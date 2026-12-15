import pytest
from unittest.mock import patch, MagicMock
import translator


@pytest.fixture(autouse=True)
def sem_contexto():
    """Cada teste começa sem frases anteriores."""
    translator.reset_context()
    yield
    translator.reset_context()

PT_LONGO = ("Irmãos, abram as vossas Bíblias no livro de Salmos, "
            "capítulo vinte e três, que nós vamos ler juntos agora.")


def _resp(content):
    r = MagicMock()
    r.choices = [MagicMock()]
    r.choices[0].message.content = content
    return r


def _client(*conteudos):
    c = MagicMock()
    c.chat.completions.create.side_effect = [_resp(x) for x in conteudos]
    return c


def test_traducao_normal():
    c = _client("Brothers, open your Bibles to Psalms.")
    with patch.object(translator, "_client", c):
        r = translator.translate_pt_to_en("Irmãos, abram as Bíblias em Salmos.")
    assert r == "Brothers, open your Bibles to Psalms."


def test_vazio_devolve_string_vazia_sem_retry():
    c = _client("")
    with patch.object(translator, "_client", c):
        r = translator.translate_pt_to_en("Aplausos e barulho")
    assert r == ""
    assert c.chat.completions.create.call_count == 1


def test_erro_do_groq_devolve_none():
    c = MagicMock()
    c.chat.completions.create.side_effect = RuntimeError("rate limit")
    with patch.object(translator, "_client", c):
        r = translator.translate_pt_to_en("Bom dia, irmãos.")
    assert r is None


def test_saida_em_portugues_faz_retry():
    c = _client(PT_LONGO, "Brothers, open your Bibles to Psalms 23.")
    with patch.object(translator, "_client", c):
        r = translator.translate_pt_to_en(PT_LONGO)
    assert r == "Brothers, open your Bibles to Psalms 23."
    assert c.chat.completions.create.call_count == 2


def test_portugues_duas_vezes_descarta():
    c = _client(PT_LONGO, PT_LONGO)
    with patch.object(translator, "_client", c):
        r = translator.translate_pt_to_en(PT_LONGO)
    assert r is None


def test_remove_aspas_a_volta():
    c = _client('"Hello, brothers and sisters."')
    with patch.object(translator, "_client", c):
        r = translator.translate_pt_to_en("Olá, irmãos e irmãs.")
    assert r == "Hello, brothers and sisters."


class _Erro429(Exception):
    status_code = 429


def test_limite_429_repete_uma_vez_e_recupera():
    c = MagicMock()
    c.chat.completions.create.side_effect = [_Erro429("rate limit"), _resp("Good morning.")]
    with patch.object(translator, "_client", c), patch("translator.time.sleep") as dorme:
        r = translator.translate_pt_to_en("Bom dia.")
    assert r == "Good morning."
    assert c.chat.completions.create.call_count == 2
    assert dorme.call_count == 1
    assert translator.last_error == ""


def test_limite_429_duas_vezes_desiste_e_guarda_motivo():
    c = MagicMock()
    c.chat.completions.create.side_effect = _Erro429("rate limit")
    with patch.object(translator, "_client", c), patch("translator.time.sleep"):
        r = translator.translate_pt_to_en("Bom dia.")
    assert r is None
    assert c.chat.completions.create.call_count == 2
    assert "_Erro429" in translator.last_error


def test_erro_normal_nao_repete_e_guarda_motivo():
    c = MagicMock()
    c.chat.completions.create.side_effect = TimeoutError("timed out")
    with patch.object(translator, "_client", c), patch("translator.time.sleep") as dorme:
        r = translator.translate_pt_to_en("Bom dia.")
    assert r is None
    assert c.chat.completions.create.call_count == 1
    assert dorme.call_count == 0
    assert "TimeoutError" in translator.last_error


def test_sucesso_limpa_motivo_anterior():
    translator.last_error = "erro antigo"
    with patch.object(translator, "_client", _client("Amen.")):
        translator.translate_pt_to_en("Amém.")
    assert translator.last_error == ""


def test_sem_groq_guarda_motivo():
    with patch.object(translator, "_client", None):
        assert translator.translate_pt_to_en("Bom dia.") is None
    assert translator.last_error == "Groq não configurado"


def test_portugues_duas_vezes_guarda_motivo():
    with patch.object(translator, "_client", _client(PT_LONGO, PT_LONGO)):
        translator.translate_pt_to_en(PT_LONGO)
    assert "português" in translator.last_error


def test_portugues_duas_vezes_devolve_none_e_define_pt_output_error():
    with patch.object(translator, "_client", _client(PT_LONGO, PT_LONGO)), \
         patch.object(translator.alerts, "send") as mock_alert:
        r = translator.translate_pt_to_en(PT_LONGO)
    assert r is None
    assert translator.last_error == translator.PT_OUTPUT_ERROR
    mock_alert.assert_not_called()


def test_prompt_cabe_no_limite_gratuito():
    """O prompt vai em TODOS os blocos: mantê-lo curto evita rebentar o limite de tokens/min."""
    assert len(translator.SYSTEM_PROMPT) < 4200
    for termo in ("Sabbath", "Revelation", "James", "Investigative Judgment"):
        assert termo in translator.SYSTEM_PROMPT


def _mensagem_enviada(c, chamada=-1):
    return c.chat.completions.create.call_args_list[chamada].kwargs["messages"][1]["content"]


def test_primeira_frase_vai_sem_contexto():
    c = _client("Good morning.")
    with patch.object(translator, "_client", c):
        translator.translate_pt_to_en("Bom dia.")
    assert _mensagem_enviada(c) == "TRANSLATE:\nBom dia."


def test_frase_seguinte_leva_as_anteriores_como_contexto():
    c = _client("Open your Bibles to Isaiah 43.", "I have called you by name; you are mine.")
    with patch.object(translator, "_client", c):
        translator.translate_pt_to_en("Abram as Bíblias em Isaías 43.")
        translator.translate_pt_to_en("Chamei-te pelo teu nome, tu és meu.")
    msg = _mensagem_enviada(c)
    assert "PT: Abram as Bíblias em Isaías 43." in msg
    assert "EN: Open your Bibles to Isaiah 43." in msg
    assert msg.endswith("TRANSLATE:\nChamei-te pelo teu nome, tu és meu.")


def test_contexto_guarda_so_as_ultimas_tres():
    c = _client("One.", "Two.", "Three.", "Four.", "Five.")
    with patch.object(translator, "_client", c):
        for pt in ("Um.", "Dois.", "Três.", "Quatro.", "Cinco."):
            translator.translate_pt_to_en(pt)
    msg = _mensagem_enviada(c)
    assert "PT: Um." not in msg
    assert "PT: Dois." in msg and "PT: Quatro." in msg


def test_contexto_antigo_e_ignorado():
    c = _client("Good morning.", "Amen.")
    with patch.object(translator, "_client", c):
        with patch("translator.time.time", return_value=1000.0):
            translator.translate_pt_to_en("Bom dia.")
        with patch("translator.time.time", return_value=1000.0 + 61):
            translator.translate_pt_to_en("Amém.")
    assert _mensagem_enviada(c) == "TRANSLATE:\nAmém."


def test_falha_e_ruido_nao_entram_no_contexto():
    c = MagicMock()
    c.chat.completions.create.side_effect = [RuntimeError("boom"), _resp(""), _resp("Amen.")]
    with patch.object(translator, "_client", c):
        translator.translate_pt_to_en("Frase que falha.")
        translator.translate_pt_to_en("Ruído.")
        translator.translate_pt_to_en("Amém.")
    assert _mensagem_enviada(c) == "TRANSLATE:\nAmém."


def test_reset_context_esquece_tudo():
    c = _client("Good morning.", "Amen.")
    with patch.object(translator, "_client", c):
        translator.translate_pt_to_en("Bom dia.")
        translator.reset_context()
        translator.translate_pt_to_en("Amém.")
    assert _mensagem_enviada(c) == "TRANSLATE:\nAmém."


def test_retry_portugues_coloca_aviso_depois_do_contexto():
    """O aviso de retry não deve ficar antes do bloco CONTEXT."""
    c = _client("Good morning.", PT_LONGO, "Brothers, open your Bibles to Psalms 23.")
    with patch.object(translator, "_client", c):
        translator.translate_pt_to_en("Bom dia.")
        r = translator.translate_pt_to_en(PT_LONGO)
    assert r == "Brothers, open your Bibles to Psalms 23."
    msg_retry = _mensagem_enviada(c, -1)
    assert msg_retry.startswith("CONTEXT (already translated")
    assert msg_retry.index("CONTEXT") < msg_retry.index("IMPORTANT: Your previous response")
    assert msg_retry.index("IMPORTANT: Your previous response") < msg_retry.index("TRANSLATE:")


def test_fallback_modelo_secundario_quando_principal_falha():
    """Se o modelo principal falhar e houver _fallback_model configurado, tenta o secundário."""
    c = MagicMock()
    c.chat.completions.create.side_effect = [RuntimeError("falha no principal"), _resp("Amen.")]
    with patch.object(translator, "_client", c), patch.object(translator, "_fallback_model", "qwen/qwen3.6-27b"):
        r = translator.translate_pt_to_en("Amém.")
    assert r == "Amen."
    assert c.chat.completions.create.call_count == 2
    assert c.chat.completions.create.call_args_list[1].kwargs["model"] == "qwen/qwen3.6-27b"
    assert translator.last_error == ""
