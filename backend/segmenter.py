"""
Corta o áudio nas PAUSAS da fala, em vez de em blocos fixos de 5 segundos.

Porquê: um corte fixo parte frases (e palavras) a meio, e cada metade é
transcrita e traduzida sozinha. Cortando nas pausas, cada bloco é uma
frase inteira (ou quase).

Como decide (por cada pedaço de ~64 ms vindo do microfone):

    silêncio ──(som acima do limiar)──▶ a falar
       ▲                                  │
       │                                  ├─ pausa >= 0,5 s e bloco >= 2,5 s ──▶ CORTA
       │                                  ├─ bloco >= 8 s e pausa >= 0,2 s ────▶ CORTA
       │                                  ├─ bloco >= 12 s ────────────────────▶ CORTA (forçado)
       └──(silêncio >= 1,2 s)─────────────┴─ fala curta ("Amém.") ─────────────▶ CORTA
                                             só um estalido ───────────────────▶ deita fora

O limiar adapta-se ao ruído da sala: é 2,5x o nível mais baixo ouvido
nos últimos ~15 s (entre 120 e 1500). Não usa nenhum modelo — só o volume
(numpy). Limitação: não distingue fala de música; isso continua a cargo
dos filtros do transcriber.py.

Testar num ficheiro gravado, sem ligar o servidor:
    python segmenter.py gravacao.wav
"""
from __future__ import annotations
from collections import deque
from typing import List, Optional

import numpy as np

MIN_SEGMENT_SECONDS = 2.5    # não corta antes disto (salvo fala curta + silêncio longo)
SOFT_MAX_SECONDS = 8.0       # a partir daqui aceita uma pausa mais curta
MAX_SEGMENT_SECONDS = 12.0   # corte forçado
PAUSE_SECONDS = 0.5          # pausa normal entre frases
SHORT_PAUSE_SECONDS = 0.2    # pausa aceite depois de SOFT_MAX_SECONDS
LONG_PAUSE_SECONDS = 1.2     # silêncio que fecha uma fala curta
MIN_SPEECH_SECONDS = 0.4     # menos fala do que isto = estalido, não é frase
PRE_ROLL_SECONDS = 0.3       # áudio guardado ANTES da fala (não cortar a 1.ª sílaba)
KEEP_TAIL_SECONDS = 0.25     # silêncio que fica no fim do bloco
NOISE_WINDOW_SECONDS = 20.0  # janela para medir o ruído da sala
NOISE_PERCENTILE = 5         # 5.º percentil: basta ~1 s de pausa em 20 s para medir só o ruído
NOISE_FACTOR = 2.5           # fala = volume acima de ruído x este fator
MIN_THRESHOLD = 120.0        # limiar mínimo absoluto (escala int16, 0..32767)
# Limiar máximo: se alguém fala alto e sem parar, o "ruído medido" sobe; sem este
# teto o segmentador ficava surdo. Com 1000, mesmo microfones com ganho mais baixo continuam a ouvir.
MAX_THRESHOLD = 1000.0


def frame_rms(frame: bytes) -> float:
    """Volume (RMS) de um pedaço de áudio int16."""
    samples = np.frombuffer(frame, dtype=np.int16)
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))


class SpeechSegmenter:
    """Recebe pedaços de áudio um a um; devolve um bloco quando a frase acaba."""

    def __init__(self, rate: int = 16000, frame_samples: int = 1024):
        self._frame_seconds = frame_samples / float(rate)
        self._levels: deque = deque(maxlen=self._n(NOISE_WINDOW_SECONDS))
        self._pre_roll: deque = deque(maxlen=self._n(PRE_ROLL_SECONDS))
        self._frames: List[bytes] = []
        self._speech_frames = 0
        self._silence_run = 0
        self._in_speech = False

    def _n(self, seconds: float) -> int:
        """Segundos -> número de pedaços (no mínimo 1)."""
        return max(1, int(round(seconds / self._frame_seconds)))

    def threshold(self) -> float:
        """Volume acima do qual consideramos que há fala."""
        if not self._levels:
            return MIN_THRESHOLD
        noise = float(np.percentile(list(self._levels), NOISE_PERCENTILE))
        return min(MAX_THRESHOLD, max(MIN_THRESHOLD, noise * NOISE_FACTOR))

    def feed(self, frame: bytes) -> Optional[List[bytes]]:
        """Dá um pedaço de áudio. Devolve a lista de pedaços do bloco quando
        a frase termina; caso contrário devolve None."""
        level = frame_rms(frame)
        is_speech = level > self.threshold()
        current_duration = len(self._frames) * self._frame_seconds
        # Só atualiza o ruído da sala no silêncio (ou se um som contínuo passar de 8 s,
        # como ar condicionado ligado), para a própria voz do pastor não subir o limiar.
        if not is_speech or current_duration >= SOFT_MAX_SECONDS:
            self._levels.append(level)

        if not self._in_speech:
            if not is_speech:
                self._pre_roll.append(frame)
                return None
            self._in_speech = True
            self._frames = list(self._pre_roll) + [frame]
            self._pre_roll.clear()
            self._speech_frames = 1
            self._silence_run = 0
            return None

        self._frames.append(frame)
        if is_speech:
            self._speech_frames += 1
            self._silence_run = 0
        else:
            self._silence_run += 1

        duration = len(self._frames) * self._frame_seconds

        if duration >= MAX_SEGMENT_SECONDS:
            return self._finish()
        if duration >= SOFT_MAX_SECONDS and self._silence_run >= self._n(SHORT_PAUSE_SECONDS):
            return self._finish()
        if duration >= MIN_SEGMENT_SECONDS and self._silence_run >= self._n(PAUSE_SECONDS):
            return self._finish()
        if self._silence_run >= self._n(LONG_PAUSE_SECONDS):
            return self._finish()
        return None

    def flush(self) -> Optional[List[bytes]]:
        """Fecha o bloco em curso (usar ao parar a captura)."""
        if not self._in_speech:
            return None
        return self._finish()

    def _finish(self) -> Optional[List[bytes]]:
        frames = self._frames
        speech_frames = self._speech_frames
        # Tira o silêncio do fim, deixando só um bocadinho
        extra = self._silence_run - self._n(KEEP_TAIL_SECONDS)
        if extra > 0:
            frames = frames[:-extra]

        self._frames = []
        self._speech_frames = 0
        self._silence_run = 0
        self._in_speech = False

        if speech_frames < self._n(MIN_SPEECH_SECONDS):
            return None  # foi só um estalido/ruído curto
        return frames


if __name__ == "__main__":
    import sys
    import wave

    if len(sys.argv) < 2:
        print("Uso: python segmenter.py gravacao.wav   (WAV 16 bits)")
        sys.exit(1)

    with wave.open(sys.argv[1], "rb") as wf:
        rate, channels = wf.getframerate(), wf.getnchannels()
        frame_samples = 1024
        seg = SpeechSegmenter(rate=rate, frame_samples=frame_samples)
        position, count, total = 0.0, 0, 0.0
        step = frame_samples / float(rate)
        while True:
            data = wf.readframes(frame_samples)
            if not data:
                break
            position += step
            block = seg.feed(data)
            if block:
                count += 1
                seconds = len(block) * step
                total += seconds
                print(f"bloco {count:>3}: termina aos {position:7.1f}s  duração {seconds:4.1f}s")
        print(f"\n{count} blocos, {total:.0f}s de fala em {position:.0f}s de áudio "
              f"(canais={channels}, limiar final={seg.threshold():.0f})")
