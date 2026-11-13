import pytest
from transcriber import _is_hallucination


@pytest.mark.parametrize("texto", [
    "Aplausos",
    "A Aplausos.",
    "Música",
    "Obrigado por assistir!",
    "Acesse o nosso site www.sertimus.com.br.",
    "Acesse o nosso site [www.mesmerism.com.br](https://www.mesmerism.com.br).",
    "Legendas pela comunidade Amara.org",
    "Se inscreva no canal e deixe seu like",
])
def test_alucinacoes_conhecidas_sao_filtradas(texto):
    filtrado, motivo = _is_hallucination(texto, 0.0)
    assert filtrado is True, f"Devia filtrar: {texto}"


@pytest.mark.parametrize("texto", [
    "Faz saber ao Rei de Israel as palavras que falas.",
    "Irmãos, abram as vossas Bíblias no livro de Salmos.",
    "Ele era um inimigo do povo de Deus.",
    "Glória a Deus, aleluia!",
    "Hoje vamos estudar a lição da Escola Sabatina.",
])
def test_frases_de_sermao_passam(texto):
    filtrado, motivo = _is_hallucination(texto, 0.0)
    assert filtrado is False, f"Não devia filtrar: {texto} ({motivo})"


def test_texto_vazio_ou_curto_e_filtrado():
    assert _is_hallucination("", 0.0)[0] is True
    assert _is_hallucination("ok", 0.0)[0] is True


def test_no_speech_alto_e_filtrado():
    assert _is_hallucination("Irmãos, abram as Bíblias.", 0.9)[0] is True


class _Erro429(Exception):
    status_code = 429


def test_transcribe_groq_repete_uma_vez_em_429(tmp_path):
    from unittest.mock import MagicMock, patch
    import transcriber

    wav = tmp_path / "fala.wav"
    wav.write_bytes(b"RIFF0000WAVEfmt ")

    mock_client = MagicMock()
    mock_client.audio.transcriptions.create.side_effect = [
        _Erro429("rate limit"),
        "Irmãos, abram as vossas Bíblias em Salmos.",
    ]
    with patch.object(transcriber, "_groq_client", mock_client), patch("transcriber.time.sleep") as dorme:
        res = transcriber.transcribe_audio(str(wav))
    assert res == "Irmãos, abram as vossas Bíblias em Salmos."
    assert mock_client.audio.transcriptions.create.call_count == 2
    assert dorme.call_count == 1
