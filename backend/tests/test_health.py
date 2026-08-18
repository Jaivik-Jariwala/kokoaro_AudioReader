"""
Quick health check for the backend REST endpoints.

Usage: python backend/tests/test_health.py
"""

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
    is_epub = header[:4] == b'PK\x03\x04'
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
