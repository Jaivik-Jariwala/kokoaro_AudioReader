import logging
import os
import sys
import shutil
from pathlib import Path
from datetime import datetime, timezone

LOG_DIR = Path("logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)
DETAILED_LOG_FILE = LOG_DIR / "detailed_inference.log"

class DetailedFormatter(logging.Formatter):
    """Detailed formatter with high precision timestamps."""
    def formatTime(self, record, datefmt=None):
        dt = datetime.fromtimestamp(record.created, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

# Create a logger specifically for inference details
detailed_log = logging.getLogger("aireader.inference")
detailed_log.setLevel(logging.DEBUG)

if not detailed_log.handlers:
    # Handler for writing to detailed file
    file_handler = logging.FileHandler(DETAILED_LOG_FILE, encoding="utf-8")
    formatter = DetailedFormatter(
        fmt="%(asctime)s [%(levelname)-7s] %(message)s"
    )
    file_handler.setFormatter(formatter)
    detailed_log.addHandler(file_handler)
    
    # Also log to stdout
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    detailed_log.addHandler(console_handler)

detailed_log.propagate = False

# ------------------------------------------------------------------
# SYSTEM STATS RETRIEVER & LOGGER
# ------------------------------------------------------------------

def get_system_stats() -> dict:
    stats = {}
    
    # Storage Stats
    try:
        usage = shutil.disk_usage(".")
        stats["storage"] = {
            "total_gb": round(usage.total / (1024**3), 2),
            "used_gb": round(usage.used / (1024**3), 2),
            "free_gb": round(usage.free / (1024**3), 2),
            "percent_used": round((usage.used / usage.total) * 100, 1) if usage.total > 0 else 0.0
        }
    except Exception:
        stats["storage"] = None

    # Cache Stats
    try:
        cache_dir = Path("cache")
        if cache_dir.exists():
            cache_size = sum(f.stat().st_size for f in cache_dir.glob("*") if f.is_file())
            stats["cache_size_mb"] = round(cache_size / (1024**2), 2)
        else:
            stats["cache_size_mb"] = 0.0
    except Exception:
        stats["cache_size_mb"] = 0.0

    # RAM and CPU Stats (requires psutil)
    try:
        import psutil
        vm = psutil.virtual_memory()
        process = psutil.Process(os.getpid())
        mem_info = process.memory_info()
        stats["ram"] = {
            "system_total_gb": round(vm.total / (1024**3), 2),
            "system_available_gb": round(vm.available / (1024**3), 2),
            "system_percent_used": vm.percent,
            "process_rss_mb": round(mem_info.rss / (1024**2), 2),
        }
        
        # CPU
        stats["cpu"] = {
            "system_percent": psutil.cpu_percent(interval=None),
            "process_percent": process.cpu_percent(interval=None),
        }
    except Exception:
        stats["ram"] = None
        stats["cpu"] = None
        
    return stats

def log_system_stats(label: str = "STATS"):
    stats = get_system_stats()
    parts = []
    
    if stats.get("ram"):
        ram = stats["ram"]
        parts.append(
            f"RAM: Process {ram['process_rss_mb']}MB | System Available {ram['system_available_gb']}GB / {ram['system_total_gb']}GB ({ram['system_percent_used']}% used)"
        )
        
    if stats.get("cpu"):
        cpu = stats["cpu"]
        parts.append(
            f"CPU: Process {cpu['process_percent']}% | System {cpu['system_percent']}%"
        )
        
    if stats.get("storage"):
        storage = stats["storage"]
        parts.append(
            f"Storage: Free {storage['free_gb']}GB / {storage['total_gb']}GB ({storage['percent_used']}% used)"
        )
        
    if stats.get("cache_size_mb") is not None:
        parts.append(
            f"Cache: {stats['cache_size_mb']}MB"
        )
        
    if parts:
        stats_str = " | ".join(parts)
        detailed_log.info(f"[{label}] {stats_str}")

# ------------------------------------------------------------------
# DETAILED EVENTS LOGGING
# ------------------------------------------------------------------

def log_onnx_init(model_path: str, voices_path: str, active_providers: list[str]):
    detailed_log.info(
        f"[INIT] Kokoro ONNX model loaded.\n"
        f"       Model Path: {model_path}\n"
        f"       Voices Path: {voices_path}\n"
        f"       Available Execution Providers: {active_providers}"
    )
    log_system_stats("INIT")

def log_cache_hit(text: str, voice: str, elapsed_ms: float):
    preview = text[:50].replace('\n', ' ') + "..." if len(text) > 50 else text
    detailed_log.info(
        f"[CACHE HIT] Instant playback served from local cache.\n"
        f"            Text: '{preview}' | Voice: {voice}\n"
        f"            Latency: {elapsed_ms:.3f}ms"
    )
    log_system_stats("CACHE HIT")

def log_cache_miss(text: str, voice: str):
    preview = text[:50].replace('\n', ' ') + "..." if len(text) > 50 else text
    detailed_log.info(
        f"[CACHE MISS] No cached file found. Triggering ONNX inference.\n"
        f"             Text: '{preview}' | Voice: {voice}"
    )
    log_system_stats("CACHE MISS")

def log_inference_perf(text: str, elapsed_ms: float, provider: str, audio_duration: float, audio_size_bytes: int):
    preview = text[:50].replace('\n', ' ') + "..." if len(text) > 50 else text
    char_count = len(text)
    word_count = len(text.split())
    cps = char_count / (elapsed_ms / 1000.0) if elapsed_ms > 0 else 0
    rtf = (elapsed_ms / 1000.0) / audio_duration if audio_duration > 0 else 0
    
    detailed_log.info(
        f"[INFERENCE] Completed TTS generation.\n"
        f"            Text: '{preview}' ({char_count} chars, {word_count} words)\n"
        f"            Inference Time: {elapsed_ms:.2f}ms | Throughput: {cps:.2f} chars/sec\n"
        f"            Audio Duration: {audio_duration:.2f}s | Real-Time Factor (RTF): {rtf:.4f}x\n"
        f"            Audio Size: {audio_size_bytes / 1024:.2f} KB | Device: {provider}"
    )
    log_system_stats("INFERENCE")

def log_cache_save(text: str, elapsed_ms: float):
    preview = text[:50].replace('\n', ' ') + "..." if len(text) > 50 else text
    detailed_log.debug(
        f"[CACHE SAVE] Cached audio and timings to disk in {elapsed_ms:.2f}ms.\n"
        f"             Text: '{preview}'"
    )
