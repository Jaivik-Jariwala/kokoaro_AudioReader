import json
import asyncio
from typing import Optional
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


# ──────────────────────────────────────────────────────────────────────────────
# KAGGLE PROXY SESSION
# Replaces the old concurrent forward_to_remote / forward_to_local design with
# a serial split-and-stream approach:
#
#   1. Read one client TTS request.
#   2. Split its text into small sub-chunks (sentence / clause boundaries).
#   3. For each sub-chunk, send it to Kaggle and wait for the full response
#      (one or more binary+timestamps pairs, depending on Kaggle's own chunking).
#   4. Relay every (bytes, timestamps) pair to the client immediately, patching
#      chunk_index and is_last_chunk so the client sees a single monotonic stream.
#
# A heartbeat coroutine runs concurrently to keep the client connection alive.
# ──────────────────────────────────────────────────────────────────────────────

async def _proxy_session(websocket: WebSocket, remote_ws, session_id: str):
    """Drive one Kaggle proxy session with chunk-split streaming."""

    async def handle_requests():
        try:
            while True:
                # ── Read one client message ──────────────────────────────────
                data = await websocket.receive_text()
                try:
                    parsed = json.loads(data)
                except json.JSONDecodeError:
                    # Non-JSON → forward as-is (shouldn't normally happen)
                    await remote_ws.send(data)
                    continue

                if parsed.get('type') == 'pong':
                    log.debug('Pong from client sid=%s', session_id)
                    continue

                text = parsed.get('text', '')
                if not text:
                    # Unknown / keep-alive message; forward transparently
                    await remote_ws.send(data)
                    continue

                paragraph_id = parsed.get('paragraph_id')
                request_id   = parsed.get('request_id')

                # ── Split into small, fast-to-infer sub-chunks ───────────────
                sub_chunks = tts_service._split_into_chunks(text)
                if not sub_chunks:
                    continue

                n_sub = len(sub_chunks)
                # Monotonic chunk counter across ALL Kaggle responses for this
                # paragraph, so the client's queue gets chunk_index 0, 1, 2 …
                global_chunk_index = 0

                log.info(
                    'Proxy split sid=%s para=%s req=%s chars=%d → %d sub-chunk(s)',
                    session_id, paragraph_id, request_id, len(text), n_sub,
                )

                # ── Process each sub-chunk serially ──────────────────────────
                for sub_idx, sub_text in enumerate(sub_chunks):
                    is_last_sub = (sub_idx == n_sub - 1)

                    # Send this sub-chunk to Kaggle
                    sub_request = dict(parsed)
                    sub_request['text'] = sub_text
                    log.debug(
                        'Kaggle← sid=%s sub=%d/%d para=%s chars=%d',
                        session_id, sub_idx + 1, n_sub, paragraph_id, len(sub_text),
                    )
                    await remote_ws.send(json.dumps(sub_request))

                    # Collect Kaggle's response(s) for this sub-chunk.
                    # Kaggle sends: bytes (audio) … then JSON (timestamps).
                    # If Kaggle itself chunks further, it sets is_last_chunk=False
                    # until the final pair.
                    pending_bytes: Optional[bytes] = None

                    while True:
                        msg = await remote_ws.recv()

                        # ── Binary frame: audio data ─────────────────────────
                        if isinstance(msg, bytes):
                            # Buffer; the timestamps JSON always follows immediately.
                            pending_bytes = msg
                            log.debug(
                                'Kaggle→ sid=%s binary %d bytes sub=%d',
                                session_id, len(msg), sub_idx,
                            )
                            continue

                        # ── Text / JSON frame ────────────────────────────────
                        try:
                            kaggle_msg = json.loads(msg)
                        except json.JSONDecodeError:
                            log.warning('Kaggle non-JSON sid=%s: %s', session_id, msg[:120])
                            await websocket.send_text(msg)
                            break

                        mtype = kaggle_msg.get('type')

                        if mtype == 'ping':
                            # Kaggle keepalive — silently ignored (no reply needed)
                            continue

                        if mtype == 'error':
                            log.error(
                                'Kaggle ERROR sid=%s code=%s: %s',
                                session_id, kaggle_msg.get('code'), kaggle_msg.get('message'),
                            )
                            await websocket.send_text(msg)
                            # Abort remaining sub-chunks for this paragraph
                            break

                        if mtype == 'timestamps':
                            kaggle_is_last = kaggle_msg.get('is_last_chunk', True)

                            # Send the buffered audio blob first …
                            if pending_bytes is not None:
                                await websocket.send_bytes(pending_bytes)
                                pending_bytes = None

                            # … then the timestamps JSON, with patched metadata.
                            # is_last_chunk is only True when BOTH Kaggle says so
                            # AND this is the final sub-chunk of the paragraph.
                            kaggle_msg['chunk_index']   = global_chunk_index
                            kaggle_msg['is_last_chunk'] = kaggle_is_last and is_last_sub
                            global_chunk_index += 1

                            log.info(
                                'Kaggle→client sid=%s para=%s chunk=%d last=%s words=%d',
                                session_id,
                                kaggle_msg.get('paragraph_id'),
                                kaggle_msg['chunk_index'],
                                kaggle_msg['is_last_chunk'],
                                len(kaggle_msg.get('words', [])),
                            )
                            await websocket.send_text(json.dumps(kaggle_msg))

                            if kaggle_is_last:
                                # Kaggle finished this sub-chunk → move to next
                                break
                            # else: Kaggle sends more (bytes, timestamps) pairs
                            # for this same sub-chunk → keep looping

                        else:
                            # Unknown message type — forward transparently
                            log.debug('Kaggle JSON sid=%s type=%s', session_id, mtype)
                            await websocket.send_text(msg)

        except WebSocketDisconnect:
            log.info('Client disconnected sid=%s', session_id)
        except (ConnectionClosed, WebSocketException) as e:
            log.warning('Kaggle connection closed sid=%s: %s', session_id, e)
        except Exception as e:
            log.error('Proxy session error sid=%s: %s', session_id, e)

    async def heartbeat():
        try:
            while True:
                await asyncio.sleep(HEARTBEAT_INTERVAL)
                await websocket.send_text(json.dumps({'type': 'ping'}))
                log.debug('Heartbeat ping sid=%s', session_id)
        except Exception:
            pass

    await asyncio.gather(handle_requests(), heartbeat(), return_exceptions=True)
    log.info('Proxy session ended sid=%s', session_id)


# ──────────────────────────────────────────────────────────────────────────────
# CONNECTION RETRY WRAPPER (unchanged)
# ──────────────────────────────────────────────────────────────────────────────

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
                additional_headers={'ngrok-skip-browser-warning': 'true'},
            ) as remote_ws:
                log.info('Connected to Kaggle sid=%s attempt %d', session_id, attempt)
                await _proxy_session(websocket, remote_ws, session_id)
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


# ──────────────────────────────────────────────────────────────────────────────
# WEBSOCKET ENDPOINT
# ──────────────────────────────────────────────────────────────────────────────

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

    # ── Local TTS fallback (already chunks via generate_speech_stream) ────────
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
                    'type':          'timestamps',
                    'paragraph_id':  paragraph_id,
                    'request_id':    request_id,
                    'words':         word_timings,
                    'chunk_index':   chunk_idx,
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
