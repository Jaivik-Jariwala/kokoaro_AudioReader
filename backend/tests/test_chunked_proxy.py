# -*- coding: utf-8 -*-
"""
Standalone test: send a long paragraph to the FastAPI backend (which proxies to
Kaggle via the new chunked split logic), and verify:
  - Multiple chunks arrive (chunk_index 0, 1, 2 ...)
  - Each chunk has a binary audio blob followed by a timestamps JSON
  - The final chunk has is_last_chunk == True
  - Word timings are present on each chunk

Run from the backend directory with the FastAPI server already running:
    python tests/test_chunked_proxy.py
"""

import asyncio
import json
import sys

# Force UTF-8 output on Windows so tick/cross chars print correctly
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

try:
    import websockets
except ImportError:
    print("ERROR: 'websockets' package not installed. Run: pip install websockets")
    sys.exit(1)

# ── Config ──────────────────────────────────────────────────────────────────
LOCAL_WS_URL = "ws://localhost:8000/ws/stream-speech"

# A paragraph long enough to be split into several sub-chunks (> 120 chars each)
LONG_TEXT = (
    "The quick brown fox jumps over the lazy dog near the riverbank. "
    "It was a bright cold day in April, and the clocks were striking thirteen. "
    "To be or not to be, that is the question that haunts every thoughtful mind. "
    "In the beginning was the Word, and the Word was with God, and the Word was God."
)

# ── Test ─────────────────────────────────────────────────────────────────────
async def run_test():
    print(f"\n{'='*60}")
    print(f"Connecting to local FastAPI backend: {LOCAL_WS_URL}")
    print(f"Text length: {len(LONG_TEXT)} chars")
    print(f"{'='*60}\n")

    chunks_received = []
    pending_bytes   = None

    try:
        async with websockets.connect(LOCAL_WS_URL, open_timeout=10) as ws:
            print("✓ Connected to local backend\n")

            # Send the long paragraph
            request = {
                "text":         LONG_TEXT,
                "paragraph_id": 0,
                "request_id":   1,
                "voice":        "af_bella",
            }
            await ws.send(json.dumps(request))
            print(f"→ Sent request (para=0, {len(LONG_TEXT)} chars)\n")

            # Collect responses until is_last_chunk=True
            while True:
                msg = await asyncio.wait_for(ws.recv(), timeout=60)

                if isinstance(msg, bytes):
                    pending_bytes = msg
                    print(f"  ← binary blob: {len(msg):,} bytes")
                    continue

                try:
                    parsed = json.loads(msg)
                except json.JSONDecodeError:
                    print(f"  ← non-JSON: {msg[:80]}")
                    continue

                mtype = parsed.get("type")

                if mtype == "ping":
                    await ws.send(json.dumps({"type": "pong"}))
                    print("  ↔ ping/pong")
                    continue

                if mtype == "error":
                    print(f"\n✗ Server error: [{parsed.get('code')}] {parsed.get('message')}")
                    return False

                if mtype == "timestamps":
                    chunk_idx   = parsed.get("chunk_index", "?")
                    is_last     = parsed.get("is_last_chunk", False)
                    words       = parsed.get("words", [])
                    blob_size   = len(pending_bytes) if pending_bytes else 0

                    chunks_received.append({
                        "chunk_index": chunk_idx,
                        "is_last":     is_last,
                        "words":       len(words),
                        "blob_bytes":  blob_size,
                    })
                    pending_bytes = None

                    print(f"  ← timestamps chunk={chunk_idx} last={is_last} "
                          f"words={len(words)} audio={blob_size:,}B")

                    if is_last:
                        break

                else:
                    print(f"  ← unknown type: {mtype}")

    except ConnectionRefusedError:
        print("✗ Could not connect — is the FastAPI backend running on :8000?")
        return False
    except asyncio.TimeoutError:
        print("✗ Timed out waiting for Kaggle response (60 s)")
        return False
    except Exception as e:
        print(f"✗ Unexpected error: {e}")
        return False

    # ── Results ──────────────────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"RESULTS — {len(chunks_received)} chunk(s) received")
    print(f"{'='*60}")
    for c in chunks_received:
        status = "✓" if c["blob_bytes"] > 0 and c["words"] > 0 else "⚠"
        print(f"  {status} chunk {c['chunk_index']:>2}  "
              f"words={c['words']:>3}  audio={c['blob_bytes']:>8,}B  last={c['is_last']}")

    ok = (
        len(chunks_received) > 1                    # actually split
        and chunks_received[-1]["is_last"] is True  # final flag set
        and all(c["blob_bytes"] > 0 for c in chunks_received)  # all have audio
        and all(c["words"] > 0 for c in chunks_received)       # all have timings
    )

    print(f"\n{'='*60}")
    if ok:
        print("✓ ALL CHECKS PASSED — chunked proxy is working correctly!")
    else:
        if len(chunks_received) == 1:
            print("⚠ Only 1 chunk received — text may not have been split.")
            print("  (This can happen if Kaggle itself already chunks and the text")
            print("   is short enough to collapse into a single sub-chunk.)")
        else:
            print("✗ Some checks failed — see details above.")
    print(f"{'='*60}\n")
    return ok


if __name__ == "__main__":
    result = asyncio.run(run_test())
    sys.exit(0 if result else 1)
