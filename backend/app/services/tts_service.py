import io
import re
import numpy as np
import soundfile as sf
from typing import List, Dict, Any, Tuple, AsyncGenerator
from app.core.config import settings
from app.core.logger import get_logger

log = get_logger(__name__)

# Target chunk size (characters). Small enough to generate fast, large enough
# to avoid too-short bursts that sound choppy.
_CHUNK_TARGET  = 120
_CHUNK_HARD_MAX = 200


class TTSService:
    def __init__(self):
        self.kokoro = None

    def _init_kokoro(self):
        if self.kokoro is None:
            try:
                from kokoro_onnx import Kokoro
                self.kokoro = Kokoro(settings.KOKORO_MODEL_PATH, settings.KOKORO_VOICES_PATH)
                log.info("Kokoro ONNX loaded successfully.")
            except ImportError as e:
                log.warning("Kokoro ONNX not available (%s). Using mock TTS.", e)
                self.kokoro = "mock"
            except Exception as e:
                log.exception("Failed to load Kokoro ONNX: %s", e)
                self.kokoro = "mock"

    # ------------------------------------------------------------------
    # TEXT SPLITTING
    # ------------------------------------------------------------------

    def _split_into_chunks(self, text: str) -> List[str]:
        """
        Split *text* into small, fast-to-infer chunks at natural speech boundaries.

        Strategy (in priority order):
          1. Sentence-ending punctuation  (.  !  ?)
          2. Clause-separating punctuation (,  ;  :  —)
          3. Hard split by word count if a unit still exceeds _CHUNK_HARD_MAX.

        Target chunk length: ≤ _CHUNK_TARGET chars.
        Adjacent short units are merged up to that limit.
        """
        # Step 1 – split at sentence boundaries, keeping the punctuation.
        sentences = re.split(r'(?<=[.!?])\s+', text.strip())

        # Step 2 – for each long sentence, further split at clause boundaries.
        units: List[str] = []
        for s in sentences:
            s = s.strip()
            if not s:
                continue
            if len(s) <= _CHUNK_TARGET:
                units.append(s)
            else:
                clauses = re.split(r'(?<=[,;:\u2014])\s+', s)
                for clause in clauses:
                    clause = clause.strip()
                    if not clause:
                        continue
                    if len(clause) <= _CHUNK_HARD_MAX:
                        units.append(clause)
                    else:
                        # Step 3 – hard split by words for extremely long clauses.
                        words = clause.split()
                        buf = ""
                        for w in words:
                            candidate = (buf + " " + w).strip() if buf else w
                            if len(candidate) <= _CHUNK_TARGET:
                                buf = candidate
                            else:
                                if buf:
                                    units.append(buf)
                                buf = w
                        if buf:
                            units.append(buf)

        # Step 4 – merge adjacent short units up to _CHUNK_TARGET.
        merged: List[str] = []
        accumulator = ""
        for unit in units:
            candidate = (accumulator + " " + unit).strip() if accumulator else unit
            if len(candidate) <= _CHUNK_TARGET:
                accumulator = candidate
            else:
                if accumulator:
                    merged.append(accumulator)
                accumulator = unit
        if accumulator:
            merged.append(accumulator)

        return [c for c in merged if c.strip()]

    # ------------------------------------------------------------------
    # WORD TIMINGS (proportional, within a chunk)
    # ------------------------------------------------------------------

    def _word_timings(
        self,
        chunk_words: List[str],
        global_start_index: int,
        total_duration: float,
    ) -> List[Dict[str, Any]]:
        """
        Generate proportional word-timing dicts.
        *global_start_index* is the index of chunk_words[0] in the full paragraph.
        """
        total_chars = sum(len(w) for w in chunk_words)
        timings: List[Dict[str, Any]] = []
        current_time = 0.0
        for local_idx, w in enumerate(chunk_words):
            dur = (len(w) / total_chars) * total_duration if total_chars > 0 else 0.0
            timings.append({
                "word":  w,
                "index": global_start_index + local_idx,  # global position in paragraph
                "start": round(current_time, 3),
                "end":   round(current_time + dur, 3),
            })
            current_time += dur
        return timings

    # ------------------------------------------------------------------
    # MAIN STREAMING GENERATOR
    # ------------------------------------------------------------------

    async def generate_speech_stream(
        self,
        text: str,
        voice: str,
    ) -> AsyncGenerator[Tuple[List[Dict[str, Any]], bytes, int, bool], None]:
        """
        Yield (word_timings, audio_bytes, chunk_index, is_last_chunk) for each
        small chunk of *text*.

        The backend splits *text* into sentence-sized pieces and generates TTS for
        each independently, streaming results as soon as they are ready.
        This lets the frontend start playing almost immediately (low first-byte
        latency) and queue subsequent chunks so playback is seamless.
        """
        self._init_kokoro()

        chunks = self._split_into_chunks(text)
        if not chunks:
            return

        num_chunks        = len(chunks)
        global_word_index = 0          # tracks word position across the full paragraph

        log.debug("TTS split into %d chunk(s) for text len=%d", num_chunks, len(text))

        for chunk_idx, chunk_text in enumerate(chunks):
            chunk_words = chunk_text.split()
            is_last     = (chunk_idx == num_chunks - 1)

            if self.kokoro == "mock":
                word_timings, audio_bytes = self._mock_chunk(chunk_words, global_word_index)
            else:
                try:
                    samples, sample_rate = self.kokoro.create(
                        chunk_text, voice=voice, speed=1.0, lang="en-us"
                    )
                    total_duration = len(samples) / sample_rate
                    word_timings   = self._word_timings(chunk_words, global_word_index, total_duration)

                    buf = io.BytesIO()
                    sf.write(buf, samples, sample_rate, format="WAV", subtype="PCM_16")
                    audio_bytes = buf.getvalue()

                except Exception as e:
                    log.exception("TTS failed for chunk %d: %s", chunk_idx, e)
                    word_timings, audio_bytes = self._mock_chunk(chunk_words, global_word_index)

            global_word_index += len(chunk_words)

            log.debug(
                "chunk %d/%d words=%d audio=%d bytes last=%s",
                chunk_idx + 1, num_chunks, len(chunk_words), len(audio_bytes), is_last,
            )
            yield word_timings, audio_bytes, chunk_idx, is_last

    # ------------------------------------------------------------------
    # MOCK GENERATOR (used when Kokoro is unavailable)
    # ------------------------------------------------------------------

    def _mock_chunk(
        self,
        chunk_words: List[str],
        global_start_index: int,
    ) -> Tuple[List[Dict[str, Any]], bytes]:
        """
        Generate silent audio with proportional word timings.
        Duration is estimated at ~0.25 s per word + 0.05 s pause.
        """
        word_timings: List[Dict[str, Any]] = []
        current_time = 0.0
        for local_idx, w in enumerate(chunk_words):
            duration = len(w) * 0.05 + 0.15   # rough phoneme estimate
            word_timings.append({
                "word":  w,
                "index": global_start_index + local_idx,
                "start": round(current_time, 3),
                "end":   round(current_time + duration, 3),
            })
            current_time += duration + 0.04    # tiny inter-word gap

        sample_rate = 24000
        num_samples = max(1, int(current_time * sample_rate))
        audio_data  = np.zeros(num_samples, dtype=np.float32)
        buf = io.BytesIO()
        sf.write(buf, audio_data, sample_rate, format="WAV", subtype="PCM_16")
        return word_timings, buf.getvalue()
