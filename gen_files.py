import base64, os

files = {}

# websockets.py
files['backend/app/api/routes/websockets.py'] = r"""import json
import asyncio
import websockets as ws_client
from websockets.exceptions import ConnectionClosed, WebSocketException
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.services.tts_service import TTSService
from app.core.config import settings
from app.core.logger import get_logger

log = get_logger(__name__)
router = APIRouter()
tts_service = TTSService()

BACKOFF_INITIAL    = 1.0
BACKOFF_MULTIPLIER = 2.0
BACKOFF_MAX        = 8.0
MAX_RETRIES        = 4
HEARTBEAT_INTERVAL = 15
_session_counter   = 0


async def _forward_with_heartbeat(websocket: WebSocket, remote_ws, session_id: str):
    async def forward_to_remote():
        try:
            while True:
                data = await websocket.receive_text()
                try:
                    parsed = json.loads(data)
                    if parsed.get('type') == 'pong':
                        log.debug('Pong from client sid=%s', session_id)
                        continue
                    log.debug('Client->Kaggle sid=%s para=%s req=%s',
                              session_id, parsed.get('paragraph_id'), parsed.get('request_id'))
                except json.JSONDecodeError:
                    pass
                await remote_ws.send(data)
        except WebSocketDisconnect:
            log.info('Client disconnected forward_to_remote sid=%s', session_id)
        except Exception as e:
            log.warning('Error forwarding to remote sid=%s: %s', session_id, e)

    async def forward_to_local():
        bytes_received = 0
        json_received  = 0
        try:
            while True:
                message = await remote_ws.recv()
                if isinstance(message, bytes):
                    bytes_received += len(message)
                    log.debug('Kaggle->client binary sid=%s: %d bytes session_total=%d',
                              session_id, len(message), bytes_received)
                    await websocket.send_bytes(message)
                else:
                    json_received += 1
                    try:
                        parsed = json.loads(message)
                        mtype  = parsed.get('type')
                        if mtype == 'timestamps':
                            log.info(
                                'Kaggle timestamps sid=%s para=%s req=%s chunk=%s last=%s words=%d',
                                session_id,
                                parsed.get('paragraph_id'),
                                parsed.get('request_id'),
                                parsed.get('chunk_index'),
                                parsed.get('is_last_chunk'),
                                len(parsed.get('words', [])),
                            )
                        elif mtype == 'error':
                            log.error('Kaggle ERROR sid=%s code=%s: %s',
                                      session_id, parsed.get('code'), parsed.get('message'))
                        elif mtype == 'ping':
                            log.debug('Kaggle ping sid=%s', session_id)
                        else:
                            log.debug('Kaggle JSON sid=%s type=%s', session_id, mtype)
                    except json.JSONDecodeError:
                        log.warning('Kaggle non-JSON sid=%s: %s', session_id, message[:120])
                    await websocket.send_text(message)
        except (ConnectionClosed, WebSocketException) as e:
            log.warning('Remote closed sid=%s: %s', session_id, e)
        except Exception as e:
            log.error('Recv error sid=%s: %s', session_id, e)
        finally:
            log.info('forward_to_local done sid=%s json=%d bytes=%d',
                     session_id, json_received, bytes_received)

    async def heartbeat():
        try:
            while True:
                await asyncio.sleep(HEARTBEAT_INTERVAL)
                await websocket.send_text(json.dumps({'type': 'ping'}))
                log.debug('Heartbeat ping sid=%s', session_id)
        except Exception:
            pass

    await asyncio.gather(
        forward_to_remote(),
        forward_to_local(),
        heartbeat(),
        return_exceptions=True,
    )
    log.info('Forwarding session ended sid=%s', session_id)


async def handle_proxy(websocket: WebSocket, remote_url: str, session_id: str):
    delay = BACKOFF_INITIAL
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            log.info('Connecting to Kaggle sid=%s attempt %d/%d: %s',
                     session_id, attempt, MAX_RETRIES, remote_url)
            async with ws_client.connect(
                remote_url,
                ping_interval=None,
                open_timeout=10,
                extra_headers={'ngrok-skip-browser-warning': 'true'},
            ) as remote_ws:
                log.info('Connected to Kaggle sid=%s attempt %d', session_id, attempt)
                await _forward_with_heartbeat(websocket, remote_ws, session_id)
                log.info('Clean disconnect sid=%s', session_id)
                return
        except (ConnectionClosed, WebSocketException, OSError) as e:
            log.warning('Attempt %d failed sid=%s: %s', attempt, session_id, e)
            if attempt < MAX_RETRIES:
                log.info('Retrying in %.0fs sid=%s', delay, session_id)
                await asyncio.sleep(delay)
                delay = min(delay * BACKOFF_MULTIPLIER, BACKOFF_MAX)
            else:
                log.error('All %d retries exhausted sid=%s', MAX_RETRIES, session_id)
                try:
                    await websocket.send_text(json.dumps({
                        'type': 'error',
                        'code': 'tunnel_down',
                        'message': (
                            'Could not connect to the Kaggle AI server after '
                            f'{MAX_RETRIES} attempts. Is the notebook running and '
                            'is the Ngrok URL set correctly?'
                        ),
                    }))
                except Exception:
                    pass
                await websocket.close()
        except Exception as e:
            log.exception('Unexpected error sid=%s attempt %d: %s', session_id, attempt, e)
            break
    await websocket.close()


@router.websocket('/stream-speech')
async def websocket_stream_speech(websocket: WebSocket):
    global _session_counter
    _session_counter += 1
    session_id = f'S{_session_counter:04d}'

    await websocket.accept()
    client_host = websocket.client.host if websocket.client else 'unknown'
    log.info('Client connected sid=%s from %s kaggle_url=%s',
             session_id, client_host, settings.KAGGLE_NGROK_URL or 'NONE')

    if settings.KAGGLE_NGROK_URL:
        log.info('Routing to Kaggle proxy sid=%s: %s', session_id, settings.KAGGLE_NGROK_URL)
        await handle_proxy(websocket, settings.KAGGLE_NGROK_URL, session_id)
        return

    log.info('Using local TTS fallback sid=%s', session_id)
    try:
        while True:
            data_text = await websocket.receive_text()
            try:
                data = json.loads(data_text)
            except json.JSONDecodeError:
                log.warning('Invalid JSON sid=%s: %s', session_id, data_text[:100])
                await websocket.send_text(json.dumps({
                    'type': 'error', 'code': 'invalid_json',
                    'message': 'Request is not valid JSON.',
                }))
                continue

            if data.get('type') == 'pong':
                continue

            text         = data.get('text', '')
            paragraph_id = data.get('paragraph_id', 0)
            request_id   = data.get('request_id')
            voice        = data.get('voice', 'af_bella')

            if not text:
                continue

            log.info('Local TTS sid=%s para=%s req=%s voice=%s len=%d',
                     session_id, paragraph_id, request_id, voice, len(text))

            async for word_timings, audio_chunk, chunk_idx, is_last in tts_service.generate_speech_stream(
                text=text, voice=voice
            ):
                log.debug('Chunk sid=%s idx=%d bytes=%d last=%s',
                          session_id, chunk_idx, len(audio_chunk), is_last)
                await websocket.send_bytes(audio_chunk)
                await websocket.send_text(json.dumps({
                    'type': 'timestamps',
                    'paragraph_id': paragraph_id,
                    'request_id':   request_id,
                    'words':        word_timings,
                    'chunk_index':  chunk_idx,
                    'is_last_chunk': is_last,
                }))

    except WebSocketDisconnect:
        log.info('Client disconnected local TTS sid=%s', session_id)
    except Exception as e:
        log.exception('Unhandled WS error sid=%s: %s', session_id, e)
        try:
            await websocket.send_text(json.dumps({
                'type': 'error', 'code': 'internal_error', 'message': str(e),
            }))
            await websocket.close()
        except Exception:
            pass
"""

for path, code in files.items():
    with open(path, 'w', encoding='utf-8') as f:
        f.write(code.lstrip('\n'))
    print(f'OK: {path} ({len(code)} chars)')
