import io
import re
import numpy as np
import soundfile as sf
from typing import List, Dict, Any, Tuple, AsyncGenerator
from app.core.config import settings
from app.core.logger import get_logger
from app.services.cache_service import CacheService

log = get_logger(__name__)

# Target chunk size (characters). Small enough to generate fast, large enough
# to avoid too-short bursts that sound choppy.
_CHUNK_TARGET  = 120
_CHUNK_HARD_MAX = 200


class TTSService:
    def __init__(self):
        self.kokoro = None
        self.cache = CacheService()

    def _init_kokoro(self):
        if self.kokoro is None:
            try:
                import os
                import sys
                from pathlib import Path
                
                # Preload CUDA & cuDNN DLLs from Python site-packages nvidia packages on Windows
                try:
                    venv_base = Path(sys.executable).parent.parent
                    nvidia_dir = venv_base / "Lib" / "site-packages" / "nvidia"
                    if nvidia_dir.exists():
                        paths = [str(p) for p in nvidia_dir.glob("**/bin") if p.is_dir()]
                        for p in paths:
                            try:
                                os.add_dll_directory(p)
                            except Exception:
                                pass
                        # Prepend to PATH so that ONNX Runtime's C++ code resolves dependencies
                        if paths:
                            os.environ["PATH"] = ";".join(paths) + ";" + os.environ["PATH"]
                except Exception:
                    pass

                # Set ONNX_PROVIDER to CPUExecutionProvider to run on CPU only
                os.environ["ONNX_PROVIDER"] = "CPUExecutionProvider"
                
                from kokoro_onnx import Kokoro
                self.kokoro = Kokoro(settings.KOKORO_MODEL_PATH, settings.KOKORO_VOICES_PATH)
                
                # Check active execution providers
                active_providers = []
                if hasattr(self.kokoro, 'sess') and hasattr(self.kokoro.sess, 'get_providers'):
                    active_providers = self.kokoro.sess.get_providers()
                
                from app.core.detailed_logger import log_onnx_init
                log_onnx_init(settings.KOKORO_MODEL_PATH, settings.KOKORO_VOICES_PATH, active_providers)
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
        samples: np.ndarray = None,
        sample_rate: int = 24000,
    ) -> List[Dict[str, Any]]:
        """
        Generate proportional, pause-aware, and silence-compensated word-timing dicts.
        *global_start_index* is the index of chunk_words[0] in the full paragraph.
        """
        leading_silence = 0.0
        trailing_silence = 0.0
        speech_duration = total_duration

        if samples is not None and len(samples) > 0:
            abs_samples = np.abs(samples)
            threshold = 0.005  # 0.5% amplitude threshold
            above_threshold = np.where(abs_samples > threshold)[0]
            if len(above_threshold) > 0:
                start_idx = above_threshold[0]
                end_idx = above_threshold[-1]
                leading_silence = start_idx / sample_rate
                trailing_silence = (len(samples) - 1 - end_idx) / sample_rate
                speech_duration = (end_idx - start_idx) / sample_rate

        if speech_duration <= 0:
            speech_duration = total_duration

        # Clean words from punctuation for syllable count estimation, and determine pause weights
        def count_syllables(word: str) -> int:
            word = word.lower()
            clean = re.sub(r"[^a-z]", "", word)
            if not clean:
                return 1
            vowels = "aeiouy"
            count = 0
            if clean[0] in vowels:
                count += 1
            for index in range(1, len(clean)):
                if clean[index] in vowels and clean[index - 1] not in vowels:
                    count += 1
            if clean.endswith("e"):
                count -= 1
            if clean.endswith("le") and len(clean) > 2 and clean[-3] not in vowels:
                count += 1
            return max(1, count)

        weights = []
        pauses = []
        for w in chunk_words:
            # Base weight on syllable count instead of raw character length
            w_clean = re.sub(r'[^\w\s]', '', w)
            syl_count = count_syllables(w_clean)
            word_weight = max(1.0, syl_count * 3.0)  # Scale to balance with pause weights
            
            # Punctuation pause weight
            pause_weight = 0.0
            if w.endswith(('.', '!', '?')):
                pause_weight = 8.0  # sentence boundary pause weight (roughly equivalent to 8 chars)
            elif w.endswith((',', ';', ':', '—', '-')):
                pause_weight = 4.0  # clause boundary pause weight (roughly equivalent to 4 chars)
                
            weights.append(word_weight)
            pauses.append(pause_weight)

        total_weight = sum(weights) + sum(pauses)
        timings: List[Dict[str, Any]] = []
        current_time = leading_silence

        for local_idx, w in enumerate(chunk_words):
            w_weight = weights[local_idx]
            p_weight = pauses[local_idx]

            word_dur = (w_weight / total_weight) * speech_duration if total_weight > 0 else 0.0
            pause_dur = (p_weight / total_weight) * speech_duration if total_weight > 0 else 0.0

            timings.append({
                "word":  w,
                "index": global_start_index + local_idx,  # global position in paragraph
                "start": round(current_time, 3),
                "end":   round(current_time + word_dur, 3),
            })
            current_time += word_dur + pause_dur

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
                import time
                from app.core.detailed_logger import log_cache_hit, log_cache_miss, log_inference_perf, log_cache_save
                
                t_lookup_start = time.perf_counter()
                cached_audio, cached_timings = self.cache.get(chunk_text, voice)
                t_lookup_elapsed_ms = (time.perf_counter() - t_lookup_start) * 1000.0
                
                if cached_audio is not None and cached_timings is not None:
                    # Cache Hit!
                    log_cache_hit(chunk_text, voice, t_lookup_elapsed_ms)
                    
                    # Re-align cached timing indices relative to the current global_word_index
                    word_timings = []
                    for idx, t in enumerate(cached_timings):
                        patched_t = dict(t)
                        patched_t["index"] = global_word_index + idx
                        word_timings.append(patched_t)
                        
                    audio_bytes = cached_audio
                else:
                    # Cache Miss!
                    log_cache_miss(chunk_text, voice)
                    try:
                        t_inf_start = time.perf_counter()
                        
                        samples, sample_rate = self.kokoro.create(
                            chunk_text, voice=voice, speed=1.0, lang="en-us"
                        )
                        
                        t_inf_elapsed_ms = (time.perf_counter() - t_inf_start) * 1000.0
                        total_duration = len(samples) / sample_rate
                        
                        word_timings = self._word_timings(
                            chunk_words, global_word_index, total_duration, samples, sample_rate
                        )

                        buf = io.BytesIO()
                        sf.write(buf, samples, sample_rate, format="WAV", subtype="PCM_16")
                        audio_bytes = buf.getvalue()
                        
                        # Find the active execution provider
                        active_provider = "CPU"
                        if hasattr(self.kokoro, 'sess') and hasattr(self.kokoro.sess, 'get_providers'):
                            providers = self.kokoro.sess.get_providers()
                            if providers:
                                active_provider = providers[0]
                                
                        log_inference_perf(
                            chunk_text, 
                            t_inf_elapsed_ms, 
                            active_provider, 
                            total_duration, 
                            len(audio_bytes)
                        )
                        
                        # Save to disk cache
                        t_save_start = time.perf_counter()
                        self.cache.set(chunk_text, voice, audio_bytes, word_timings)
                        t_save_elapsed_ms = (time.perf_counter() - t_save_start) * 1000.0
                        log_cache_save(chunk_text, t_save_elapsed_ms)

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
