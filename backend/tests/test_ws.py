"""
Standalone WebSocket test client for the AI Reader proxy.

Usage:
  python backend/tests/test_ws.py [ngrok_url]

If ngrok_url is omitted it uses the saved config.json value.
If that is also empty it connects directly to ws://localhost:8000/ws/stream-speech
"""

import asyncio
import json
import os
import sys
import time
import struct

# ── Sample paragraphs ────────────────────────────────────────────────────────
TEST_PARAGRAPHS = [
    (
        'This is paragraph one. It contains several sentences. '
        'The quick brown fox jumps over the lazy dog. '
        'Testing audio generation pipeline end to end.'
    ),
    (
        'Paragraph two is slightly longer. We want to verify chunking works correctly. '
        'Every word should receive a timestamp with start and end times. '
        'The audio bytes should form a valid WAV file.'
    ),
]


def _is_valid_wav(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WAVE'


def _wav_duration(data: bytes) -> float:
    if not _is_valid_wav(data):
        return 0.0
    try:
        # PCM WAV: sample_rate at offset 24, num_channels at 22, bits at 34
        num_channels  = struct.unpack_from('<H', data, 22)[0]
        sample_rate   = struct.unpack_from('<I', data, 24)[0]
        bits_per_sample = struct.unpack_from('<H', data, 34)[0]
        data_size     = struct.unpack_from('<I', data, 40)[0]
        duration      = data_size / (sample_rate * num_channels * bits_per_sample // 8)
        return round(duration, 3)
    except Exception:
        return -1.0


async def run_test(ws_url: str):
    try:
        import websockets
    except ImportError:
        print('[FAIL] websockets package not installed. Run: pip install websockets')
        sys.exit(1)

    print('=' * 60)
    print(f'TEST TARGET: {ws_url}')
    print('=' * 60)

    results = []

    try:
        async with websockets.connect(
            ws_url,
            ping_interval=None,
            open_timeout=10,
            additional_headers={'ngrok-skip-browser-warning': 'true'},
        ) as ws:
            print('[OK ] Connected')

            for p_idx, paragraph in enumerate(TEST_PARAGRAPHS):
                req_id = p_idx + 1
                request = {
                    'text':         paragraph,
                    'paragraph_id': p_idx,
                    'request_id':   req_id,
                    'voice':        'af_bella',
                }
                print(f'\n--- Paragraph {p_idx} (req={req_id}) ---')
                print(f'     Text preview: {paragraph[:60]}...')
                await ws.send(json.dumps(request))

                t0            = time.perf_counter()
                pending_blob  = None
                chunk_count   = 0
                total_bytes   = 0
                all_words     = []
                is_done       = False

                while not is_done:
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=30)
                    except asyncio.TimeoutError:
                        print('[FAIL] Timeout waiting for server response')
                        results.append({'para': p_idx, 'status': 'TIMEOUT'})
                        is_done = True
                        break

                    if isinstance(msg, bytes):
                        pending_blob = msg
                        total_bytes += len(msg)
                        wav_ok = _is_valid_wav(msg)
                        dur    = _wav_duration(msg)
                        print(f'[AUDIO] chunk blob {len(msg)} bytes | '
                              f'valid_wav={wav_ok} duration={dur}s')
                    else:
                        data = json.loads(msg)
                        mtype = data.get('type')

                        if mtype == 'ping':
                            await ws.send(json.dumps({'type': 'pong'}))
                            continue

                        if mtype == 'error':
                            print(f'[ERR ] Server error code={data.get("code")}: {data.get("message")}')
                            results.append({'para': p_idx, 'status': 'SERVER_ERROR', 'detail': data})
                            is_done = True
                            break

                        if mtype == 'timestamps':
                            words         = data.get('words', [])
                            chunk_idx     = data.get('chunk_index', 0)
                            is_last       = data.get('is_last_chunk', False)
                            from_cache    = data.get('from_cache', False)
                            all_words.extend(words)
                            chunk_count   += 1
                            elapsed       = time.perf_counter() - t0
                            print(f'[META] chunk={chunk_idx} words={len(words)} '
                                  f'last={is_last} cache={from_cache} '
                                  f'elapsed={elapsed:.2f}s')
                            # Validate word timing structure
                            for w in words:
                                assert 'word'  in w, f'Missing word key: {w}'
                                assert 'start' in w, f'Missing start: {w}'
                                assert 'end'   in w, f'Missing end: {w}'
                                assert w['end'] >= w['start'], f'end < start: {w}'

                            if is_last:
                                is_done = True

                total_elapsed = time.perf_counter() - t0
                status = 'PASS' if chunk_count > 0 and total_bytes > 0 else 'FAIL'
                print(f'\n[{status}] Para {p_idx}: chunks={chunk_count} words={len(all_words)} '
                      f'bytes={total_bytes} time={total_elapsed:.2f}s')
                results.append({
                    'para':    p_idx,
                    'status':  status,
                    'chunks':  chunk_count,
                    'words':   len(all_words),
                    'bytes':   total_bytes,
                    'elapsed': round(total_elapsed, 2),
                })

            # Final summary
            print('\n' + '=' * 60)
            print('SUMMARY')
            print('=' * 60)
            passed = sum(1 for r in results if r['status'] == 'PASS')
            print(f'Passed: {passed}/{len(results)}')
            for r in results:
                icon = 'PASS' if r['status'] == 'PASS' else 'FAIL'
                print(f'  [{icon}] {r}')

            return all(r['status'] == 'PASS' for r in results)

    except Exception as e:
        print(f'[FAIL] Connection/test error: {e}')
        import traceback; traceback.print_exc()
        return False


def main():
    # Resolve URL: CLI arg > config.json > localhost fallback
    ws_url = None
    if len(sys.argv) > 1:
        ws_url = sys.argv[1]

    if not ws_url:
        config_path = os.path.join(os.path.dirname(__file__), '../../config.json')
        config_path = os.path.normpath(config_path)
        try:
            with open(config_path) as f:
                cfg = json.load(f)
            raw = cfg.get('kaggle_ngrok_url', '')
            if raw:
                # Route through our local proxy (which in turn proxies to Kaggle)
                ws_url = 'ws://localhost:8000/ws/stream-speech'
                print(f'[INFO] Kaggle URL found in config.json; using local proxy: {ws_url}')
                print(f'[INFO] (which will proxy to: {raw})')
        except FileNotFoundError:
            pass

    if not ws_url:
        ws_url = 'ws://localhost:8000/ws/stream-speech'
        print('[INFO] No config found. Using direct localhost connection.')

    ok = asyncio.run(run_test(ws_url))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
