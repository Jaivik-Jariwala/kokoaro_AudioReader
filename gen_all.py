import os, json, sys

# ── 1. API endpoint: /api/logs  ──────────────────────────────────────────────
logs_route = """import os
from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse, JSONResponse
from app.core.logger import get_logger, get_log_path

log = get_logger(__name__)
router = APIRouter()

@router.get('/tail', response_class=PlainTextResponse)
def tail_logs(n: int = Query(200, description='Number of lines from the end')):
    \"\"\"Return the last N lines of the backend log file.\"\"\"
    log_path = get_log_path()
    if not log_path.exists():
        return PlainTextResponse('No log file found yet.', status_code=404)
    with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
        lines = f.readlines()
    return PlainTextResponse(''.join(lines[-n:]))


@router.get('/stats')
def log_stats():
    \"\"\"Return meta-info about the log file.\"\"\"
    log_path = get_log_path()
    if not log_path.exists():
        return JSONResponse({'exists': False})
    stat = log_path.stat()
    return {
        'exists':    True,
        'path':      str(log_path),
        'size_kb':   round(stat.st_size / 1024, 1),
        'modified':  stat.st_mtime,
    }


@router.delete('/clear')
def clear_logs():
    \"\"\"Truncate the log file (useful for testing).\"\"\"
    log_path = get_log_path()
    if log_path.exists():
        with open(log_path, 'w', encoding='utf-8') as f:
            f.write('')
        log.warning('Log file cleared via API')
        return {'status': 'cleared'}
    return {'status': 'not_found'}
"""

# ── 2. Standalone WS test script  ───────────────────────────────────────────
ws_test = """\"\"\"
Standalone WebSocket test client for the AI Reader proxy.

Usage:
  python backend/tests/test_ws.py [ngrok_url]

If ngrok_url is omitted it uses the saved config.json value.
If that is also empty it connects directly to ws://localhost:8000/ws/stream-speech
\"\"\"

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
            extra_headers={'ngrok-skip-browser-warning': 'true'},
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
                print(f'\\n--- Paragraph {p_idx} (req={req_id}) ---')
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
                print(f'\\n[{status}] Para {p_idx}: chunks={chunk_count} words={len(all_words)} '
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
            print('\\n' + '=' * 60)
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
"""

# ── 3. Backend health-check test  ───────────────────────────────────────────
health_test = """\"\"\"
Quick health check for the backend REST endpoints.

Usage: python backend/tests/test_health.py
\"\"\"

import sys
try:
    import requests
except ImportError:
    print('[FAIL] requests not installed. Run: pip install requests')
    sys.exit(1)

BASE_URL = 'http://localhost:8000'
TESTS    = []
PASSED   = 0

def check(name, fn):
    global PASSED
    try:
        fn()
        print(f'[PASS] {name}')
        TESTS.append((name, True))
        PASSED += 1
    except AssertionError as e:
        print(f'[FAIL] {name}: {e}')
        TESTS.append((name, False))
    except Exception as e:
        print(f'[ERR ] {name}: {e}')
        TESTS.append((name, False))


def test_root():
    r = requests.get(f'{BASE_URL}/')
    assert r.status_code == 200, f'status={r.status_code}'
    assert 'message' in r.json(), 'No message key'


def test_get_config():
    r = requests.get(f'{BASE_URL}/api/config/')
    assert r.status_code == 200, f'status={r.status_code}'
    data = r.json()
    assert 'kaggle_ngrok_url' in data, 'Missing kaggle_ngrok_url'
    print(f'       kaggle_ngrok_url = {repr(data["kaggle_ngrok_url"][:60])}')


def test_log_stats():
    r = requests.get(f'{BASE_URL}/api/logs/stats')
    assert r.status_code == 200, f'status={r.status_code}'
    data = r.json()
    assert 'exists' in data, 'Missing exists key'
    print(f'       log exists={data["exists"]} size={data.get("size_kb","?")} KB')


def test_log_tail():
    r = requests.get(f'{BASE_URL}/api/logs/tail?n=20')
    assert r.status_code in (200, 404), f'Unexpected status={r.status_code}'
    if r.status_code == 200:
        lines = r.text.splitlines()
        print(f'       last 20 lines returned ({len(lines)} lines)')


def test_epub_serve():
    r = requests.get(f'{BASE_URL}/api/books/pg79336-images-3.epub', stream=True)
    assert r.status_code == 200, f'status={r.status_code}'
    header = next(r.iter_content(12))
    is_epub = header[:4] == b'PK\\x03\\x04'
    print(f'       epub header valid={is_epub}')


if __name__ == '__main__':
    print('=' * 50)
    print('Backend Health Check')
    print(f'Target: {BASE_URL}')
    print('=' * 50)

    check('GET / (root)', test_root)
    check('GET /api/config/', test_get_config)
    check('GET /api/logs/stats', test_log_stats)
    check('GET /api/logs/tail', test_log_tail)
    check('GET /api/books/pg79336-images-3.epub', test_epub_serve)

    print()
    print(f'Results: {PASSED}/{len(TESTS)} passed')
    sys.exit(0 if PASSED == len(TESTS) else 1)
"""

# ── 4. Updated books.py with logging  ───────────────────────────────────────
books_route = """import os
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from app.core.logger import get_logger

log = get_logger(__name__)
router = APIRouter()

BOOKS_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), '../../../../test_data')
)


@router.get('/{book_id}')
def get_book(book_id: str):
    book_path = os.path.join(BOOKS_DIR, book_id)
    if not os.path.exists(book_path):
        log.warning('Book not found: %s (looked in %s)', book_id, BOOKS_DIR)
        raise HTTPException(status_code=404, detail=f'Book not found: {book_id}')
    log.info('Serving book: %s (%d bytes)', book_id, os.path.getsize(book_path))
    return FileResponse(
        book_path,
        media_type='application/epub+zip',
        headers={'Content-Disposition': f'inline; filename={book_id}'},
    )


@router.get('/')
def list_books():
    if not os.path.isdir(BOOKS_DIR):
        log.error('BOOKS_DIR does not exist: %s', BOOKS_DIR)
        raise HTTPException(status_code=500, detail='Books directory not configured.')
    books = [f for f in os.listdir(BOOKS_DIR) if f.endswith('.epub')]
    log.info('Listing %d books from %s', len(books), BOOKS_DIR)
    return {'books': books}
"""

# ── 5. Updated main.py with logs router  ────────────────────────────────────
main_py = """from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.core.logger import get_logger
from app.api.routes.websockets import router as websockets_router
from app.api.routes.config import router as config_router
from app.api.routes.books import router as books_router
from app.api.routes.logs import router as logs_router

log = get_logger(__name__)

app = FastAPI(title=settings.PROJECT_NAME)

app.add_middleware(
    CORSMiddleware,
    allow_origins=['*'],
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)

app.include_router(websockets_router, prefix='/ws',         tags=['WebSockets'])
app.include_router(config_router,     prefix='/api/config', tags=['Config'])
app.include_router(books_router,      prefix='/api/books',  tags=['Books'])
app.include_router(logs_router,       prefix='/api/logs',   tags=['Logs'])


@app.on_event('startup')
async def on_startup():
    log.info('AI Reader Backend starting up | kaggle_url=%s',
             settings.KAGGLE_NGROK_URL or 'NONE')


@app.on_event('shutdown')
async def on_shutdown():
    log.info('AI Reader Backend shutting down')


@app.get('/')
def read_root():
    return {'message': f'{settings.PROJECT_NAME} is running'}
"""

writes = [
    ('backend/app/api/routes/logs.py',   logs_route),
    ('backend/app/api/routes/books.py',  books_route),
    ('backend/app/main.py',              main_py),
    ('backend/tests/__init__.py',        ''),
    ('backend/tests/test_ws.py',         ws_test),
    ('backend/tests/test_health.py',     health_test),
]

os.makedirs('backend/tests', exist_ok=True)
for path, code in writes:
    with open(path, 'w', encoding='utf-8') as f:
        f.write(code.lstrip('\n'))
    print(f'OK: {path}')

print('ALL DONE')
