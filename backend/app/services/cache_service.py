import os
import json
import hashlib
from pathlib import Path
from typing import Tuple, List, Dict, Any, Optional

CACHE_DIR = Path("cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

class CacheService:
    def __init__(self, cache_dir: Path = CACHE_DIR):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _get_key(self, text: str, voice: str) -> str:
        """Generate a unique MD5 key based on the text content and the selected voice."""
        raw = f"{voice}:{text.strip()}"
        return hashlib.md5(raw.encode('utf-8')).hexdigest()

    def get(self, text: str, voice: str) -> Tuple[Optional[bytes], Optional[List[Dict[str, Any]]]]:
        """
        Check if the text has been cached for the given voice.
        Returns:
            Tuple (audio_bytes, word_timings) if hit, else (None, None).
        """
        key = self._get_key(text, voice)
        wav_path = self.cache_dir / f"{key}.wav"
        json_path = self.cache_dir / f"{key}.json"

        if wav_path.exists() and json_path.exists():
            try:
                # Read audio file bytes
                with open(wav_path, "rb") as f:
                    audio_bytes = f.read()
                
                # Read timings json
                with open(json_path, "r", encoding="utf-8") as f:
                    word_timings = json.load(f)
                
                return audio_bytes, word_timings
            except Exception:
                # If corruption or reading error occurs, treat as miss
                return None, None
        return None, None

    def set(self, text: str, voice: str, audio_bytes: bytes, word_timings: List[Dict[str, Any]]):
        """Save generated audio bytes and word timings to local disk cache."""
        key = self._get_key(text, voice)
        wav_path = self.cache_dir / f"{key}.wav"
        json_path = self.cache_dir / f"{key}.json"

        try:
            # Write audio bytes
            with open(wav_path, "wb") as f:
                f.write(audio_bytes)
            
            # Write word timings json
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(word_timings, f, indent=2)
                
            # Enforce size limits dynamically on every save
            self._enforce_limit()
        except Exception:
            # Fail silently to avoid interrupting execution flow if write permissions fail
            pass

    def _enforce_limit(self):
        """
        Check the total size of the cache directory.
        If it exceeds MAX_CACHE_SIZE_BYTES (1.4 GB = 1GB + 40%), evict the oldest files (LRU)
        until the total size is below TARGET_CACHE_SIZE_BYTES (1.0 GB).
        """
        MAX_CACHE_SIZE_BYTES = int(1.4 * 1024 * 1024 * 1024)      # 1.4 GB
        TARGET_CACHE_SIZE_BYTES = int(1.0 * 1024 * 1024 * 1024)   # 1.0 GB (eviction target)

        try:
            # Calculate total size and gather file stats
            files = list(self.cache_dir.glob("*"))
            total_size = sum(f.stat().st_size for f in files if f.is_file())

            if total_size > MAX_CACHE_SIZE_BYTES:
                from app.core.detailed_logger import detailed_log
                detailed_log.info(
                    f"[CACHE CLEANUP] Cache size ({total_size / (1024*1024):.2f} MB) "
                    f"exceeds limit ({MAX_CACHE_SIZE_BYTES / (1024*1024):.2f} MB). Running LRU eviction..."
                )

                # Gather all cache keys and their access times.
                # Since each cached item has a .wav and .json file, group by key.
                # Key is the file stem (filename without extension).
                cache_items = {}
                for f in files:
                    if f.is_file() and f.suffix in (".wav", ".json"):
                        key = f.stem
                        stat = f.stat()
                        atime = stat.st_atime
                        size = stat.st_size
                        
                        if key not in cache_items:
                            cache_items[key] = {"atime": atime, "files": [f], "size": size}
                        else:
                            cache_items[key]["atime"] = max(cache_items[key]["atime"], atime)
                            cache_items[key]["files"].append(f)
                            cache_items[key]["size"] += size

                # Sort keys by last access time (oldest first)
                sorted_keys = sorted(cache_items.keys(), key=lambda k: cache_items[k]["atime"])

                evicted_count = 0
                for key in sorted_keys:
                    if total_size <= TARGET_CACHE_SIZE_BYTES:
                        break
                    
                    item = cache_items[key]
                    for f in item["files"]:
                        try:
                            if f.exists():
                                f.unlink()
                        except Exception:
                            pass
                    
                    total_size -= item["size"]
                    evicted_count += 1
                
                detailed_log.info(
                    f"[CACHE CLEANUP] Evicted {evicted_count} old cache entries. "
                    f"New cache size: {total_size / (1024*1024):.2f} MB."
                )
        except Exception:
            # Prevent cache cleanup errors from disrupting main app execution
            pass
