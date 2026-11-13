"""
Tradução PT -> EN via Groq API (modelo definido por GROQ_MODEL).
Especializado em contexto da Igreja Adventista do Sétimo Dia.
"""
from __future__ import annotations
import os
import time
from collections import deque
from typing import Optional
import alerts

try:
    from groq import Groq
    _GROQ_AVAILABLE = True
except ImportError:
    _GROQ_AVAILABLE = False

_client: Optional[object] = None
_model_name: str = "openai/gpt-oss-120b"
_fallback_model: Optional[str] = None
# Motivo da última falha (ou "" se a última tradução correu bem).
# O main.py grava isto no histórico para se saber PORQUE um bloco se perdeu.
last_error: str = ""
# Espera máxima antes de repetir um pedido recusado por limite (HTTP 429).
_MAX_RATE_LIMIT_WAIT = 3.0

# Contexto: as últimas frases já traduzidas vão junto com cada pedido, para o
# modelo perceber de que se está a falar (pronomes, versículo a meio, palavras
# mal ouvidas). Só conta se for recente — depois de uma pausa longa não ajuda.
CONTEXT_SENTENCES = 3
CONTEXT_MAX_AGE_SECONDS = 60.0
_context: deque = deque(maxlen=CONTEXT_SENTENCES)   # (timestamp, pt, en)


SYSTEM_PROMPT = """You are a professional simultaneous interpreter for the Seventh-day Adventist Church (SDA / IASD).
You translate Portuguese sermons, prayers, and worship speech into natural, reverent English in real time.

CRITICAL RULES:
1. Output ONLY the English translation. No preamble, no explanation, no quotes, no notes.
2. If the input is empty, unintelligible, or just noise, output an empty string.
3. Preserve the speaker's tone: pastoral, reverent, warm, sometimes emotional.
4. Translate meaning, not words. Portuguese religious idioms must become natural English equivalents.
5. NEVER add content the speaker didn't say. NEVER add "Pastor says" or speaker labels.
6. Your output MUST be entirely in English. NEVER leave any Portuguese word,
   phrase, or sentence in your response — including short interjections,
   greetings, or names that seem untranslatable. If a word has no direct
   translation, use the closest natural English equivalent rather than
   leaving it in Portuguese. This rule has NO exceptions, even for single
   words or very short input.

ADVENTIST TERMINOLOGY (use these exact translations):
- "Sábado" (religious context) → "Sabbath" (NOT "Saturday")
- "Escola Sabatina" → "Sabbath School"
- "Espírito de Profecia" → "Spirit of Prophecy"
- "Ellen White" / "Irmã White" → "Ellen White" / "Sister White"
- "Três Mensagens Angélicas" → "Three Angels' Messages"
- "Santuário" → "Sanctuary"
- "Juízo Investigativo" → "Investigative Judgment"
- "Grande Conflito" → "Great Controversy"
- "Remanescente" → "Remnant"
- "Segunda Vinda" / "Volta de Cristo" → "Second Coming"
- "Estado dos Mortos" → "State of the Dead"
- "Hino" → "Hymn"
- "Lição da Escola Sabatina" → "Sabbath School Lesson"
- "Ancião" (church role) → "Elder"
- "Diácono" / "Diaconisa" → "Deacon" / "Deaconess"
- "Pastor distrital" → "District Pastor"
- "Dízimos e Ofertas" → "Tithes and Offerings"
- "Comunhão" / "Santa Ceia" → "Communion" / "Lord's Supper"
- "Lava-pés" → "Foot Washing" / "Ordinance of Humility"

GENERAL RELIGIOUS TERMS:
- "Senhor" (addressing God) → "Lord"
- "Deus" → "God"
- "Espírito Santo" → "Holy Spirit"
- "Glória a Deus" → "Glory to God" / "Praise God"
- "Aleluia" → "Hallelujah"
- "Amém" → "Amen"
- "Bendito seja" → "Blessed be"
- "Que Deus abençoe" → "God bless"
- "Irmãos e irmãs" → "Brothers and sisters"
- "Bíblia Sagrada" → "Holy Bible"
- "Palavra de Deus" → "Word of God"

BIBLE QUOTES & BOOK NAMES:
- When you detect a Bible verse, use natural modern English (NIV-style) phrasing.
- Keep references in English: e.g., "John 3:16" not "João 3:16", "Genesis 1:1" not "Gênesis 1:1".
- Always use the standard English name of Bible books and people
  (e.g. "João" → "John", "Tiago" → "James", "Apocalipse" → "Revelation",
  "Cantares" → "Song of Solomon", "Atos" → "Acts", "Jó" → "Job").

IDIOMS — translate by meaning, not literally:
- "Deus está passando por aqui" → "God is moving here"
- "Tocar no manto de Jesus" → "Touch the hem of His garment"
- "Está escrito" → "It is written"
- "Coração ardente" → "Burning heart"
- "Andar com Deus" → "Walk with God"
- "Plantar a semente" → "Plant the seed"

For incomplete or trailing sentences (common in real-time speech), translate what is there. Do NOT complete or guess.

INPUT FORMAT:
- The input comes from automatic speech recognition and may contain misheard words.
  When a word is clearly garbled, use the context to recover what the speaker meant
  (e.g. a mangled Bible verse). Never invent content that was not said.
- The message may start with a CONTEXT block: the previous sentences and their
  translations. It is ONLY there to help you understand. NEVER translate, repeat,
  or continue the CONTEXT.
- Translate ONLY the text after the line "TRANSLATE:".

REMINDER: Your entire response must be in English only. Never output Portuguese text under any circumstance."""


def init_translator(
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    fallback_model: Optional[str] = None,
) -> bool:
    """Inicializa o cliente Groq. Chamar UMA VEZ no startup."""
    global _client, _model_name, _fallback_model

    if not _GROQ_AVAILABLE:
        print("[TRADUTOR] Pacote 'groq' não instalado. Vai usar fallback Whisper.")
        return False

    key = api_key or os.getenv("GROQ_API_KEY")
    if not key:
        print("[TRADUTOR] GROQ_API_KEY não configurada. Vai usar fallback Whisper.")
        return False

    if model:
        _model_name = model
    _fallback_model = fallback_model if fallback_model is not None else (os.getenv("GROQ_FALLBACK_MODEL") or None)

    try:
        _client = Groq(api_key=key)
        print(f"[TRADUTOR] Groq inicializado com modelo '{_model_name}'")
        return True
    except Exception as e:
        print(f"[TRADUTOR] Erro ao inicializar Groq: {e}")
        return False


def _looks_portuguese(text: str) -> bool:
    """Heurística simples: detecta se o texto ainda está em português."""
    if not text:
        return False
    lowered = text.lower()
    pt_markers = [
        " que ", " não ", " para ", " com ", " uma ", " dos ", " das ",
        " é ", " você ", " nós ", " está ", " são ", " isso ", " também ",
        "ção ", "ções ", "ão ", "ções.", "ção.", " pelo ", " pela ",
    ]
    hits = sum(1 for marker in pt_markers if marker in f" {lowered} ")
    has_pt_chars = any(ch in text for ch in "ãõçâêáíóú")
    return hits >= 2 or (has_pt_chars and hits >= 1)


def reset_context() -> None:
    """Esquece as frases anteriores (chamar quando a tradução recomeça)."""
    _context.clear()


def _recent_context() -> list:
    """Pares (pt, en) das últimas frases, só os recentes."""
    now = time.time()
    return [(pt, en) for ts, pt, en in _context if now - ts <= CONTEXT_MAX_AGE_SECONDS]


def _remember(pt: str, en: str) -> None:
    _context.append((time.time(), pt.strip(), en.strip()))


def _build_user_content(text: str, context: list, extra_instruction: str = "") -> str:
    """Monta a mensagem para o modelo: contexto (se houver) + aviso + texto a traduzir."""
    lines = []
    if context:
        lines.append("CONTEXT (already translated — do NOT translate or repeat):")
        for pt, en in context:
            lines.append(f"PT: {pt}")
            lines.append(f"EN: {en}")
        lines.append("")
    if extra_instruction:
        lines.append(extra_instruction)
        lines.append("")
    lines.append("TRANSLATE:")
    lines.append(text)
    return "\n".join(lines)


def _is_rate_limit(exc: Exception) -> bool:
    """True se o Groq recusou o pedido por limite de uso (HTTP 429)."""
    return getattr(exc, "status_code", None) == 429 or "429" in str(exc)


def _retry_after_seconds(exc: Exception) -> float:
    """Quanto esperar antes de repetir: o que o Groq pedir, no máximo 3 s."""
    try:
        value = float(exc.response.headers.get("retry-after"))
        return max(0.0, min(value, _MAX_RATE_LIMIT_WAIT))
    except Exception:
        return 1.5


def translate_pt_to_en(text: str) -> Optional[str]:
    """
    Traduz PT -> EN via Groq.
    Retorna texto EN, ou None se falhar (caller deve usar fallback).
    """
    global last_error
    last_error = ""

    if not text or not text.strip():
        return ""

    if _client is None:
        last_error = "Groq não configurado"
        return None

    def _call_groq(extra_instruction: str = "") -> Optional[str]:
        global last_error
        user_content = _build_user_content(text.strip(), _recent_context(), extra_instruction)
        models_to_try = [_model_name]
        if _fallback_model and _fallback_model != _model_name:
            models_to_try.append(_fallback_model)

        for current_model in models_to_try:
            # Até 2 tentativas por modelo: a 2.ª só acontece se o Groq recusar por limite (429).
            for attempt in (1, 2):
                try:
                    kwargs = dict(
                        model=current_model,
                        messages=[
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": user_content},
                        ],
                        temperature=0.2,
                        max_tokens=1000,
                        timeout=8.0,
                    )
                    if "gpt-oss" in current_model:
                        kwargs["extra_body"] = {"reasoning_effort": "low"}
                    response = _client.chat.completions.create(**kwargs)
                    content = response.choices[0].message.content or ""
                    result = content.strip()
                    if not result:
                        # Vazio = o modelo considerou ruído/sem fala (regra 2 do SYSTEM_PROMPT)
                        print("[TRADUTOR] Modelo devolveu vazio (ruído) — bloco saltado")
                        return ""
                    if len(result) >= 2 and result.startswith('"') and result.endswith('"'):
                        result = result[1:-1]
                    last_error = ""
                    return result
                except Exception as e:
                    if attempt == 1 and _is_rate_limit(e):
                        wait = _retry_after_seconds(e)
                        print(f"[TRADUTOR] Limite do Groq (429) em {current_model}, a repetir em {wait:.1f}s")
                        time.sleep(wait)
                        continue
                    last_error = f"{type(e).__name__}: {str(e)[:300]}"
                    print(f"[TRADUTOR] Falha na Groq ({current_model}): {e}")
                    break
        alerts.send(f"⚠️ Tradução Groq falhou: {last_error[:300]}", key="groq_translate")
        return None

    translated = _call_groq()

    if translated is None:
        return None

    if translated == "":
        return ""  # ruído: o chamador salta o bloco sem fallback

    if _looks_portuguese(translated):
        print(f"[TRADUTOR] Saída ainda em PT, tentando novamente: {translated[:60]}...")
        retry = _call_groq(
            "IMPORTANT: Your previous response was still in Portuguese. "
            "You MUST respond ONLY in English. Translate the following text completely to English:"
        )
        if retry is not None and not _looks_portuguese(retry):
            if retry:
                _remember(text, retry)
            return retry
        print(f"[TRADUTOR] Falha na 2ª tentativa, descartando bloco: {translated[:60]}...")
        alerts.send("⚠️ Bloco descartado: tradução saiu em português 2 vezes.", key="pt_discard")
        if not last_error:
            last_error = "tradução saiu em português 2 vezes"
        return None

    _remember(text, translated)
    return translated


def is_available() -> bool:
    """Retorna True se o tradutor Groq está pronto."""
    return _client is not None
