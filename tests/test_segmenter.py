import numpy as np
import segmenter
from segmenter import SpeechSegmenter

RATE = 16000
FRAME = 1024
PASSO = FRAME / float(RATE)   # ~64 ms


def _pedacos(segundos, volume, seed=0):
    """Gera 'segundos' de ruído branco com o volume (RMS) pedido, em pedaços."""
    rng = np.random.RandomState(seed)
    n = int(round(segundos / PASSO))
    return [(rng.randn(FRAME) * volume).astype(np.int16).tobytes() for _ in range(n)]


def _corre(seg, *partes):
    """Passa as partes pelo segmentador; devolve a duração (s) de cada bloco."""
    blocos = []
    for parte in partes:
        for p in parte:
            b = seg.feed(p)
            if b:
                blocos.append(len(b) * PASSO)
    return blocos


SILENCIO, FALA = 20, 3000


def test_silencio_nao_gera_blocos():
    assert _corre(SpeechSegmenter(), _pedacos(20, SILENCIO)) == []


def test_frase_seguida_de_pausa_gera_um_bloco():
    seg = SpeechSegmenter()
    blocos = _corre(seg, _pedacos(1, SILENCIO), _pedacos(4, FALA), _pedacos(2, SILENCIO))
    assert len(blocos) == 1
    # ~4 s de fala + um pouco antes e depois; o silêncio a mais é cortado
    assert 4.0 <= blocos[0] <= 4.8


def test_duas_frases_dao_dois_blocos():
    seg = SpeechSegmenter()
    blocos = _corre(seg, _pedacos(1, SILENCIO), _pedacos(3, FALA), _pedacos(0.8, SILENCIO),
                    _pedacos(4, FALA), _pedacos(2, SILENCIO))
    assert len(blocos) == 2
    assert 3.0 <= blocos[0] <= 3.8
    assert 4.0 <= blocos[1] <= 4.8


def test_pausa_curta_no_meio_nao_parte_a_frase():
    """Uma respiração de 0,25 s não corta a frase."""
    seg = SpeechSegmenter()
    blocos = _corre(seg, _pedacos(1, SILENCIO), _pedacos(2, FALA), _pedacos(0.25, SILENCIO),
                    _pedacos(2, FALA), _pedacos(2, SILENCIO))
    assert len(blocos) == 1
    assert blocos[0] >= 4.2


def test_fala_sem_pausas_corta_no_maximo():
    seg = SpeechSegmenter()
    blocos = _corre(seg, _pedacos(1, SILENCIO), _pedacos(30, FALA))
    assert len(blocos) == 2
    for b in blocos:
        assert b <= segmenter.MAX_SEGMENT_SECONDS + PASSO


def test_frase_longa_corta_numa_pausa_curta_depois_dos_8s():
    seg = SpeechSegmenter()
    blocos = _corre(seg, _pedacos(1, SILENCIO), _pedacos(9, FALA), _pedacos(0.3, SILENCIO),
                    _pedacos(2, FALA), _pedacos(2, SILENCIO))
    assert len(blocos) == 2
    assert 9.0 <= blocos[0] <= 9.8


def test_fala_curta_tipo_amem_nao_se_perde():
    seg = SpeechSegmenter()
    blocos = _corre(seg, _pedacos(1, SILENCIO), _pedacos(0.8, FALA), _pedacos(3, SILENCIO))
    assert len(blocos) == 1
    assert 0.8 <= blocos[0] <= 1.6


def test_estalido_e_deitado_fora():
    seg = SpeechSegmenter()
    blocos = _corre(seg, _pedacos(1, SILENCIO), _pedacos(0.13, FALA), _pedacos(3, SILENCIO))
    assert blocos == []


def test_adapta_se_a_sala_com_ruido_de_fundo():
    """Com ruído constante (ex.: ar condicionado), o limiar sobe e só a fala conta."""
    seg = SpeechSegmenter()
    ruido = 400
    blocos = _corre(seg, _pedacos(16, ruido), _pedacos(4, 4000), _pedacos(2, ruido, seed=1))
    assert seg.threshold() > ruido
    # O arranque (antes de conhecer a sala) pode gerar blocos; o último é a frase
    assert 4.0 <= blocos[-1] <= 4.8
    assert _corre(seg, _pedacos(10, ruido, seed=2)) == []


def test_flush_devolve_o_bloco_em_curso():
    seg = SpeechSegmenter()
    assert _corre(seg, _pedacos(1, SILENCIO), _pedacos(2, FALA)) == []
    assert seg.flush() is not None
    assert seg.flush() is None


def test_fala_continua_com_volume_baixo_nao_ensurdece():
    """Se o som da mesa vier baixo (ex.: 500) e o pastor falar quase sem parar
    (frases de 6 s com pausas curtas de 0,6 s), o limiar não pode subir acima da voz."""
    seg = SpeechSegmenter()
    voz_baixa = 500
    partes = [_pedacos(1, SILENCIO)]
    for i in range(5):
        partes.append(_pedacos(6, voz_baixa, seed=10 + i))
        partes.append(_pedacos(0.6, SILENCIO, seed=20 + i))
    blocos = _corre(seg, *partes)
    assert len(blocos) == 5
    assert seg.threshold() < voz_baixa


def test_frame_vazio_nao_rebenta():
    assert segmenter.frame_rms(b"") == 0.0
