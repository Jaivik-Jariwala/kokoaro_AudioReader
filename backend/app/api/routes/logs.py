import os
from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse, JSONResponse
from app.core.logger import get_logger, get_log_path

log = get_logger(__name__)
router = APIRouter()

@router.get('/tail', response_class=PlainTextResponse)
def tail_logs(n: int = Query(200, description='Number of lines from the end')):
    """Return the last N lines of the backend log file."""
    log_path = get_log_path()
    if not log_path.exists():
        return PlainTextResponse('No log file found yet.', status_code=404)
    with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
        lines = f.readlines()
    return PlainTextResponse(''.join(lines[-n:]))


@router.get('/stats')
def log_stats():
    """Return meta-info about the log file."""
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
    """Truncate the log file (useful for testing)."""
    log_path = get_log_path()
    if log_path.exists():
        with open(log_path, 'w', encoding='utf-8') as f:
            f.write('')
        log.warning('Log file cleared via API')
        return {'status': 'cleared'}
    return {'status': 'not_found'}
