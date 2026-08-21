"use client";
import { useEffect, useState, useRef, useCallback } from "react";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, Share, MoreHorizontal, Bug, X, Navigation } from "lucide-react";
import { AudioPlayerBar } from "@/components/AudioPlayerBar";
import ePub from "epubjs";

const getApiUrl = (path: string) => {
  const baseUrl = process.env.NEXT_PUBLIC_API_URL || "";
  if (baseUrl) {
    const cleanBaseUrl = baseUrl.replace(/\/$/, "");
    return `${cleanBaseUrl}${path}`;
  }
  if (typeof window !== "undefined") {
    return `http://${window.location.hostname}:8000${path}`;
  }
  return `http://localhost:8000${path}`;
};

// ============================================================
// STRUCTURED FRONT-END LOGGER
// ============================================================
type LogLevel = "DEBUG" | "INFO" | "WARN" | "ERROR";
interface LogEntry { ts: string; level: LogLevel; msg: string; }

const _logBuffer: LogEntry[] = [];
let   _logListeners: Array<(e: LogEntry) => void> = [];

function frontLog(level: LogLevel, msg: string, ...args: unknown[]) {
  const formatted = args.length
    ? msg + " " + args.map(a => typeof a === "object" ? JSON.stringify(a) : String(a)).join(" ")
    : msg;
  const entry: LogEntry = { ts: new Date().toISOString().slice(11, 23), level, msg: formatted };
  _logBuffer.push(entry);
  if (_logBuffer.length > 200) _logBuffer.shift();
  _logListeners.forEach(fn => fn(entry));
  const consoleFn = level === "ERROR" ? console.error
                  : level === "WARN"  ? console.warn
                  : level === "DEBUG" ? console.debug
                  : console.info;
  consoleFn(`[${entry.ts}] [${level}] ${formatted}`);
}

const log = {
  debug: (msg: string, ...a: unknown[]) => frontLog("DEBUG", msg, ...a),
  info:  (msg: string, ...a: unknown[]) => frontLog("INFO",  msg, ...a),
  warn:  (msg: string, ...a: unknown[]) => frontLog("WARN",  msg, ...a),
  error: (msg: string, ...a: unknown[]) => frontLog("ERROR", msg, ...a),
};

// ============================================================
// TYPES
// ============================================================
type PlayerState = "idle" | "loading" | "playing" | "paused" | "buffering" | "error";

interface WordTiming {
  word: string;
  index: number;   // global word index in the paragraph (0-based)
  start: number;
  end: number;
}

interface AudioChunk {
  blob: Blob;
  paragraphId: number;
  requestId: number;
  words: WordTiming[];
  chunkIndex?: number;
  isLastChunk?: boolean;
}

// ============================================================
// HELPERS
// ============================================================

/** Binary search: find word active at `currentTime`. Returns array index or -1. */
function findActiveWordIndex(words: WordTiming[], currentTime: number): number {
  if (!words || words.length === 0) return -1;
  let lo = 0, hi = words.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if      (currentTime < words[mid].start) hi = mid - 1;
    else if (currentTime > words[mid].end)   lo = mid + 1;
    else                                     return mid;
  }
  return Math.max(0, hi);
}

// ============================================================
// COMPONENT
// ============================================================
export default function ReaderWorkspace() {
  const params   = useParams();
  const router   = useRouter();
  const bookId   = params.bookId as string;

  // --- Book Content ---
  const [textContent, setTextContent]   = useState<string[]>([]);
  const [isLoading, setIsLoading]       = useState(true);
  const [bookTitle, setBookTitle]       = useState(bookId);
  const [bookAuthor, setBookAuthor]     = useState("Unknown Author");

  // --- Player State ---
  const [playerState, setPlayerState]         = useState<PlayerState>("idle");
  const [playbackSpeed, setPlaybackSpeed]     = useState(1.0);
  const [activeWordId, setActiveWordId]       = useState<string | null>(null);
  const [activeParagraphId, setActiveParagraphId] = useState<number | null>(null);
  const [smoothProgress, setSmoothProgress]   = useState(0);

  // --- WebSocket ---
  const [wsStatus, setWsStatus] = useState<"connecting" | "connected" | "error" | "offline">("connecting");

  // --- Debug Overlay ---
  const [showDebug, setShowDebug] = useState(false);
  const [debugLogs, setDebugLogs] = useState<LogEntry[]>([]);

  // ── Stable Refs ──────────────────────────────────────────────────────────
  const wsRef              = useRef<WebSocket | null>(null);
  const currentAudioRef    = useRef<HTMLAudioElement | null>(null);
  const rafRef             = useRef<number | null>(null);
  const textContentRef     = useRef<string[]>([]);

  // Double-queue structure for autonomous gapless playback
  const playQueueRef       = useRef<AudioChunk[]>([]);
  const prefetchQueueRef   = useRef<AudioChunk[]>([]);

  // Track active vs prefetched request IDs
  const activeRequestIdRef   = useRef<number | null>(null);
  const prefetchRequestIdRef = useRef<number | null>(null);

  // Dequeue lock: true while the audio.onended chain is active.
  const isDequeueingRef    = useRef(false);
  // Pending raw blob, waiting for its matching timestamps JSON message.
  const pendingBlobRef     = useRef<Blob | null>(null);
  // Highest paragraph index already dispatched to the backend.
  const requestedUpToRef   = useRef(-1);
  // Monotonic counter for request IDs (for logging/debugging only).
  const requestIdCounterRef = useRef(0);

  // Stable value refs (avoid stale closures in effects & callbacks)
  const playbackSpeedRef   = useRef(1.0);
  const playerStateRef     = useRef<PlayerState>("idle");

  // Active playback metadata for the RAF word-highlight loop
  const activeTimingsRef        = useRef<WordTiming[]>([]);
  const activeParagraphIdRef    = useRef<number | null>(null);

  // Ref to always-current dequeueAndPlay (so WS useEffect never goes stale)
  const dequeueAndPlayRef  = useRef<() => void>(() => {});

  // Sync state to smooth progress initial value when paragraph changes
  useEffect(() => {
    if (activeParagraphId !== null && textContent.length > 0) {
      setSmoothProgress((activeParagraphId / textContent.length) * 100);
    } else {
      setSmoothProgress(0);
    }
  }, [activeParagraphId, textContent.length]);

  // ── Sync state → refs ────────────────────────────────────────────────────
  useEffect(() => { textContentRef.current  = textContent;  }, [textContent]);
  useEffect(() => { playbackSpeedRef.current = playbackSpeed; }, [playbackSpeed]);
  useEffect(() => { playerStateRef.current  = playerState;  }, [playerState]);

  // ── Debug overlay subscription ──────────────────────────────────────────
  useEffect(() => {
    const handler = (entry: LogEntry) => setDebugLogs(prev => {
      const next = [...prev, entry];
      return next.length > 120 ? next.slice(-120) : next;
    });
    _logListeners.push(handler);
    setDebugLogs([..._logBuffer]);
    return () => { _logListeners = _logListeners.filter(fn => fn !== handler); };
  }, []);

  // ── Keyboard shortcut: Ctrl+Shift+D → toggle debug ──────────────────────
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "d") {
        e.preventDefault();
        setShowDebug(p => !p);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // ============================================================
  // RAF HIGHLIGHT LOOP
  // Reads audio.currentTime 60×/s and highlights the active word.
  // Uses the word's .index (global position in paragraph) not the
  // chunk-local array index, so highlighting is always correct.
  // ============================================================
  const startRafLoop = useCallback((audio: HTMLAudioElement, paragraphId: number, words: WordTiming[]) => {
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    activeTimingsRef.current     = words;
    activeParagraphIdRef.current = paragraphId;

    const tick = () => {
      const idx = findActiveWordIndex(activeTimingsRef.current, audio.currentTime);
      if (idx >= 0) {
        const pid         = activeParagraphIdRef.current;
        const globalIdx   = activeTimingsRef.current[idx].index; // ← global word position
        setActiveWordId(`w-${pid}-${globalIdx}`);

        // Smooth progress calculation
        if (textContentRef.current.length > 0 && pid !== null) {
          const totalWords = activeTimingsRef.current.length || 1;
          const wordFraction = globalIdx / totalWords;
          const pProgress = ((pid + wordFraction) / textContentRef.current.length) * 100;
          setSmoothProgress(pProgress);
        }
      }
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
  }, []);

  const stopRafLoop = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
  }, []);

  // ============================================================
  // REQUEST PARAGRAPH
  // Sends one paragraph to the backend for TTS generation.
  // Guards against duplicate requests with requestedUpToRef.
  // ============================================================
  const requestParagraph = useCallback((pIndex: number) => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      log.warn("WS not open — cannot request para=%d", pIndex);
      if (playerStateRef.current !== "paused") setPlayerState("error");
      return null;
    }
    if (!textContentRef.current[pIndex]) {
      log.debug("No text for para=%d — end of book", pIndex);
      return null;
    }
    if (requestedUpToRef.current >= pIndex) {
      log.debug("Already requested para=%d — skipping", pIndex);
      return null;
    }

    requestedUpToRef.current = pIndex;
    const reqId = ++requestIdCounterRef.current;

    // Show loading indicator only on the first request of a new session.
    if (playerStateRef.current === "idle" || playerStateRef.current === "error") {
      setPlayerState("loading");
    }

    log.info("→ WS para=%d req=%d chars=%d", pIndex, reqId, textContentRef.current[pIndex].length);
    wsRef.current.send(JSON.stringify({
      text:         textContentRef.current[pIndex],
      paragraph_id: pIndex,
      request_id:   reqId,
      voice:        "af_bella",
    }));
    return reqId;
  }, []);

  // ============================================================
  // DEQUEUE AND PLAY
  // The single driver of all playback. Pops one AudioChunk from
  // playQueueRef and plays it. When that audio ends, it chains
  // immediately to the next chunk — across paragraph boundaries,
  // with zero gap, entirely without user interaction.
  // ============================================================
  const dequeueAndPlay = useCallback(() => {
    // Queue empty → enter buffering state and wait for more chunks to arrive.
    if (playQueueRef.current.length === 0) {
      isDequeueingRef.current = false;
      if (playerStateRef.current === "playing") {
        log.debug("Queue empty, entering buffering state");
        setPlayerState("buffering");
      }
      return;
    }

    isDequeueingRef.current = true;
    const chunk = playQueueRef.current.shift()!;

    // Tear down previous audio element cleanly.
    if (currentAudioRef.current) {
      currentAudioRef.current.onended = null;
      currentAudioRef.current.pause();
      URL.revokeObjectURL(currentAudioRef.current.src);
      currentAudioRef.current = null;
    }
    stopRafLoop();

    const audioUrl = URL.createObjectURL(chunk.blob);
    const audio    = new Audio(audioUrl);
    audio.playbackRate     = playbackSpeedRef.current;
    currentAudioRef.current = audio;

    setActiveParagraphId(chunk.paragraphId);
    activeParagraphIdRef.current = chunk.paragraphId;
    setPlayerState("playing");

    // Start word-highlight loop for this chunk.
    startRafLoop(audio, chunk.paragraphId, chunk.words);

    // Auto-scroll to keep the active paragraph centred.
    document.querySelector(`[data-paragraph-id="${chunk.paragraphId}"]`)
      ?.scrollIntoView({ behavior: "smooth", block: "center" });

    log.info("▶ para=%d chunk=%d blob=%d bytes", chunk.paragraphId, chunk.chunkIndex ?? 0, chunk.blob.size);

    audio.play().catch(e => {
      log.error("audio.play() failed: %s", String(e));
      setPlayerState("error");
      isDequeueingRef.current = false;
      stopRafLoop();
    });

    // When this chunk ends, immediately chain to the next.
    audio.onended = () => {
      URL.revokeObjectURL(audioUrl);
      stopRafLoop();

      // If playing queue is empty, check if we have prefetched chunks to transition to
      if (playQueueRef.current.length === 0 && prefetchQueueRef.current.length > 0) {
        log.info("Transitioning to prefetched paragraph %d", prefetchQueueRef.current[0].paragraphId);
        
        // Swap prefetchQueueRef to playQueueRef
        playQueueRef.current = [...prefetchQueueRef.current];
        prefetchQueueRef.current = [];
        
        // Update request IDs
        activeRequestIdRef.current = prefetchRequestIdRef.current;
        prefetchRequestIdRef.current = null;

        // Trigger prefetch for the next paragraph
        const currentPara = playQueueRef.current[0].paragraphId;
        const nextPara = currentPara + 1;
        if (nextPara < textContentRef.current.length) {
          log.info("↑ prefetch next para=%d after transition", nextPara);
          const prefetchReqId = requestParagraph(nextPara);
          prefetchRequestIdRef.current = prefetchReqId;
        }
      }

      dequeueAndPlayRef.current(); // always calls latest version
    };
  }, [startRafLoop, stopRafLoop, requestParagraph]);

  // Keep the ref in sync so the WS closure always has the latest version.
  dequeueAndPlayRef.current = dequeueAndPlay;

  // ============================================================
  // WEBSOCKET SETUP
  // ============================================================
  useEffect(() => {
    const getWsUrl = () => {
      const baseUrl = process.env.NEXT_PUBLIC_API_URL;
      if (baseUrl) {
        const wsProtocol = baseUrl.startsWith("https") ? "wss:" : "ws:";
        const host = baseUrl.replace(/^https?:\/\//, "").replace(/\/$/, "");
        return `${wsProtocol}//${host}/ws/stream-speech`;
      }
      if (typeof window !== "undefined") {
        const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
        return `${protocol}//${window.location.host}/ws/stream-speech`;
      }
      return "ws://localhost:8000/ws/stream-speech";
    };
    const wsUrl = getWsUrl();
    log.info("WS connecting → %s", wsUrl);
    wsRef.current = new WebSocket(wsUrl);
    wsRef.current.binaryType = "blob";

    wsRef.current.onopen = () => {
      setWsStatus("connected");
      log.info("WS connected (%s)", wsUrl);
    };

    // NOTE: WebSocket onerror fires an Event (no .message), so we log readyState and event type.
    wsRef.current.onerror = (e) => {
      log.error("WS connection error (readyState=%s) type=%s", wsRef.current?.readyState ?? "?", (e as Event).type ?? "unknown");
      setWsStatus("error");
      setPlayerState("error");
    };

    wsRef.current.onclose = (e) => {
      log.warn("WS closed code=%d reason=%s", e.code, e.reason || "(none)");
      setWsStatus("offline");
      if (playerStateRef.current !== "idle" && playerStateRef.current !== "paused") {
        setPlayerState("error");
      }
    };

    wsRef.current.onmessage = async (event) => {
      // ── Binary: audio blob ─────────────────────────────────────────────
      if (event.data instanceof Blob) {
        log.debug("← blob %d bytes", event.data.size);
        pendingBlobRef.current = event.data;
        return;
      }

      // ── JSON messages ───────────────────────────────────────────────────
      if (typeof event.data !== "string") return;
      let msg: any;
      try { msg = JSON.parse(event.data); }
      catch { log.warn("← non-JSON: %s", event.data.slice(0, 80)); return; }

      if (msg.type === "ping") {
        wsRef.current?.send(JSON.stringify({ type: "pong" }));
        log.debug("ping/pong");
        return;
      }

      if (msg.type === "error") {
        log.error("Server error code=%s: %s", msg.code, msg.message);
        setPlayerState("error");
        setWsStatus(msg.code === "tunnel_down" ? "offline" : "error");
        return;
      }

      if (msg.type === "timestamps") {
        if (!pendingBlobRef.current) {
          log.warn("timestamps without blob para=%d chunk=%d", msg.paragraph_id, msg.chunk_index);
          return;
        }

        const reqId = msg.request_id as number;

        // Discard stale chunks
        if (reqId !== activeRequestIdRef.current && reqId !== prefetchRequestIdRef.current) {
          log.debug("Discarding stale chunk for reqId=%d (active=%s, prefetch=%s)", 
            reqId, activeRequestIdRef.current, prefetchRequestIdRef.current);
          pendingBlobRef.current = null;
          return;
        }

        const chunk: AudioChunk = {
          blob:        pendingBlobRef.current,
          paragraphId: msg.paragraph_id,
          requestId:   reqId,
          words:       msg.words ?? [],
          chunkIndex:  msg.chunk_index,
          isLastChunk: msg.is_last_chunk,
        };
        pendingBlobRef.current = null;

        log.info("← para=%d chunk=%d last=%s words=%d blob=%d req=%d",
          msg.paragraph_id, msg.chunk_index, msg.is_last_chunk,
          chunk.words.length, chunk.blob.size, reqId);

        if (reqId === activeRequestIdRef.current) {
          // Push to active play queue
          playQueueRef.current.push(chunk);

          // If this is the last chunk, prefetch the next paragraph (if not already prefetched)
          if (chunk.isLastChunk) {
            const nextP = chunk.paragraphId + 1;
            if (nextP < textContentRef.current.length && prefetchRequestIdRef.current === null) {
              log.info("↑ prefetching para=%d", nextP);
              const prefetchReqId = requestParagraph(nextP);
              prefetchRequestIdRef.current = prefetchReqId;
            }
          }

          // Kick off dequeueing
          if (!isDequeueingRef.current) {
            dequeueAndPlayRef.current();
          }
        } else if (reqId === prefetchRequestIdRef.current) {
          const isCurrentlyPlaying = playQueueRef.current.length > 0 || isDequeueingRef.current;
          
          if (isCurrentlyPlaying) {
            prefetchQueueRef.current.push(chunk);
            log.info("Prefetched chunk added to prefetchQueue (size=%d)", prefetchQueueRef.current.length);
          } else {
            log.info("Transitioning immediately to prefetched paragraph %d", chunk.paragraphId);
            playQueueRef.current.push(chunk);
            activeRequestIdRef.current = prefetchRequestIdRef.current;
            prefetchRequestIdRef.current = null;

            // Trigger prefetch for the NEXT paragraph
            const nextPara = chunk.paragraphId + 1;
            if (nextPara < textContentRef.current.length) {
              log.info("↑ prefetch next para=%d after immediate transition", nextPara);
              const prefetchReqId = requestParagraph(nextPara);
              prefetchRequestIdRef.current = prefetchReqId;
            }

            dequeueAndPlayRef.current();
          }
        }
      }
    };

    return () => {
      stopRafLoop();
      if (wsRef.current) wsRef.current.close();
      if (currentAudioRef.current) {
        currentAudioRef.current.onended = null;
        currentAudioRef.current.pause();
        URL.revokeObjectURL(currentAudioRef.current.src);
        currentAudioRef.current = null;
      }
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keep playbackRate in sync when speed changes mid-playback.
  useEffect(() => {
    if (currentAudioRef.current) currentAudioRef.current.playbackRate = playbackSpeed;
  }, [playbackSpeed]);

  // ============================================================
  // LOAD EPUB
  // ============================================================
  useEffect(() => {
    async function loadBook() {
      setIsLoading(true);
      try {
        const bookUrl = getApiUrl(`/api/books/${bookId}`);
        const book    = ePub(bookUrl);
        await book.ready;

        try {
          const metadata = await book.loaded.metadata;
          if (metadata?.title)   setBookTitle(metadata.title);
          if (metadata?.creator) setBookAuthor(metadata.creator);
        } catch { /* metadata optional */ }

        await book.locations.generate(1600);

        const paragraphs: string[] = [];
        for (let i = 2; i < Math.min(10, (book.spine as any).length); i++) {
          const item = book.spine.get(i);
          if (item) {
            const doc = await item.load(book.load.bind(book));
            doc.querySelectorAll("p, div").forEach((node: any) => {
              const text = node.textContent?.trim();
              if (text && text.length > 30) paragraphs.push(text);
            });
          }
        }

        if (paragraphs.length === 0) {
          paragraphs.push(
            "The book could not be parsed or has no text. This is a fallback test paragraph for Kokoro to read.",
            "This is the second fallback paragraph. The weather is very nice today, perfect for reading."
          );
        }
        setTextContent(paragraphs);
      } catch (err) {
        console.error("Error loading book:", err);
        setTextContent(["Error loading EPUB. Ensure the file exists on the server."]);
      }
      setIsLoading(false);
    }
    loadBook();
  }, [bookId]);

  // ============================================================
  // USER INTERACTIONS
  // ============================================================

  /** Halt all audio and clear all queues. Call before starting a fresh session. */
  const stopAll = useCallback(() => {
    if (currentAudioRef.current) {
      currentAudioRef.current.onended = null;
      currentAudioRef.current.pause();
      URL.revokeObjectURL(currentAudioRef.current.src);
      currentAudioRef.current = null;
    }
    stopRafLoop();
    playQueueRef.current      = [];
    prefetchQueueRef.current  = [];
    activeRequestIdRef.current   = null;
    prefetchRequestIdRef.current = null;
    pendingBlobRef.current   = null;
    isDequeueingRef.current  = false;
  }, [stopRafLoop]);

  /** Clicking a word seeks to that paragraph and restarts from there. */
  const handleWordClick = useCallback((pIndex: number) => {
    stopAll();
    requestedUpToRef.current = pIndex - 1; // allow requestParagraph to send pIndex
    setActiveParagraphId(pIndex);
    const reqId = requestParagraph(pIndex);
    activeRequestIdRef.current = reqId;
  }, [stopAll, requestParagraph]);

  const handleTogglePlay = useCallback(() => {
    // IDLE / ERROR → start from the active paragraph (or para 0)
    if (playerState === "idle" || playerState === "error") {
      stopAll();
      requestedUpToRef.current = -1;
      const startPara = activeParagraphId ?? 0;
      const reqId = requestParagraph(startPara);
      activeRequestIdRef.current = reqId;
      return;
    }

    // PAUSED → resume
    if (playerState === "paused") {
      if (currentAudioRef.current) {
        // Resume the audio element that was paused mid-chunk.
        currentAudioRef.current.play()
          .catch(e => log.error("resume failed: %s", String(e)));
        setPlayerState("playing");
        if (activeParagraphIdRef.current !== null && activeTimingsRef.current.length > 0) {
          startRafLoop(currentAudioRef.current!, activeParagraphIdRef.current, activeTimingsRef.current);
        }
        isDequeueingRef.current = true;
      } else {
        // Audio was discarded somehow — re-request from last position.
        stopAll();
        requestedUpToRef.current = (activeParagraphId ?? 0) - 1;
        const reqId = requestParagraph(activeParagraphId ?? 0);
        activeRequestIdRef.current = reqId;
      }
      return;
    }

    // PLAYING / LOADING / BUFFERING → pause
    if (playerState === "playing" || playerState === "loading" || playerState === "buffering") {
      if (currentAudioRef.current) currentAudioRef.current.pause();
      stopRafLoop();
      isDequeueingRef.current = false;
      setPlayerState("paused");
    }
  }, [playerState, activeParagraphId, stopAll, requestParagraph, startRafLoop, stopRafLoop]);

  /** Skip to the previous paragraph. */
  const handleSkipBack = useCallback(() => {
    const prev = (activeParagraphId ?? 0) - 1;
    if (prev < 0) return;
    stopAll();
    requestedUpToRef.current = prev - 1;
    setActiveParagraphId(prev);
    const reqId = requestParagraph(prev);
    activeRequestIdRef.current = reqId;
  }, [activeParagraphId, stopAll, requestParagraph]);

  /** Skip to the next paragraph. */
  const handleSkipForward = useCallback(() => {
    const next = (activeParagraphId ?? -1) + 1;
    if (next >= textContentRef.current.length) return;
    stopAll();
    requestedUpToRef.current = next - 1;
    setActiveParagraphId(next);
    const reqId = requestParagraph(next);
    activeRequestIdRef.current = reqId;
  }, [activeParagraphId, stopAll, requestParagraph]);

  // ============================================================
  // RENDER
  // ============================================================
  const isPlaying = playerState === "playing" || playerState === "buffering" || playerState === "loading";

  const renderParagraph = (text: string, pIndex: number) => {
    const words = text.split(" ");
    return (
      <p
        key={`p-${pIndex}`}
        data-paragraph-id={pIndex}
        className={`mb-8 text-[21px] leading-[2.2] tracking-reading font-medium transition-all duration-500 ${
          activeParagraphId === pIndex
            ? "paragraph-highlight"
            : (isPlaying ? "paragraph-blur" : "text-[var(--color-brand-text-muted)]")
        }`}
      >
        {words.map((word, wIndex) => {
          const wId     = `w-${pIndex}-${wIndex}`;
          const isActive = activeWordId === wId;
          return (
            <span
              key={wId}
              id={wId}
              data-word={word}
              className={`inline-block mr-[0.3em] cursor-pointer ${
                isActive ? "word-highlight" : "hover:text-black transition-colors"
              }`}
              onClick={() => handleWordClick(pIndex)}
            >
              {word}
            </span>
          );
        })}
      </p>
    );
  };

  return (
    <div className="min-h-screen bg-[var(--color-brand-bg)] text-[var(--color-brand-text)] pb-[250px] font-sans selection:bg-black/10">

      {/* Top Header */}
      <header className="sticky top-0 z-40 bg-[var(--color-brand-bg)]/90 backdrop-blur-md py-4 px-6 flex items-center justify-between border-b border-transparent transition-all">
        <div className="flex items-center gap-6">
          <button
            onClick={() => router.push("/")}
            className="hover:bg-black/5 p-2 rounded-full transition text-[var(--color-brand-text-muted)] hover:text-black"
          >
            <ArrowLeft size={24} strokeWidth={1.5} />
          </button>
          <div className="flex flex-col">
            <h1 className="font-semibold text-[15px] tracking-tight line-clamp-1">{bookTitle}</h1>
            <span className="text-[12px] text-[var(--color-brand-text-muted)] font-medium line-clamp-1">{bookAuthor}</span>
          </div>
        </div>

        <div className="flex items-center gap-2 text-[var(--color-brand-text-muted)]">
          <button className="hover:bg-black/5 hover:text-black p-2 rounded-full transition">
            <Share size={20} strokeWidth={1.5} />
          </button>
          <button className="hover:bg-black/5 hover:text-black p-2 rounded-full transition">
            <MoreHorizontal size={20} strokeWidth={1.5} />
          </button>
          {/* WS Status Dot */}
          <span
            title={`WebSocket: ${wsStatus}`}
            className={`w-2 h-2 rounded-full ml-1 transition-colors ${
              wsStatus === "connected"  ? "bg-green-500"
              : wsStatus === "connecting" ? "bg-yellow-400 animate-pulse"
              : "bg-red-500"
            }`}
          />
          {/* Debug Toggle */}
          <button
            id="debug-toggle-btn"
            onClick={() => setShowDebug(p => !p)}
            title="Toggle Debug Overlay (Ctrl+Shift+D)"
            className={`hover:bg-black/5 p-2 rounded-full transition ${
              showDebug ? "text-blue-600" : "text-[var(--color-brand-text-muted)] hover:text-black"
            }`}
          >
            <Bug size={18} strokeWidth={1.5} />
          </button>
        </div>
      </header>

      {/* Connection Error Banner */}
      {(wsStatus === "error" || wsStatus === "offline") && (
        <div className="bg-red-500 text-white text-center py-2 px-4 text-sm font-medium z-50 relative">
          {wsStatus === "offline"
            ? "Lost connection to AI server — Ngrok tunnel may be down. Check your URL."
            : "Cannot reach local backend. Make sure the FastAPI server is running on :8000."}
        </div>
      )}

      {/* Generating / Buffering Banner */}
      {(playerState === "loading" || playerState === "buffering") && (
        <div className="bg-blue-500/90 text-white text-center py-1.5 px-4 text-xs font-medium z-50 relative animate-pulse">
          {playerState === "buffering" ? "Buffering next passage…" : "Generating audio…"}
        </div>
      )}

      {/* ── DEBUG OVERLAY ───────────────────────────────────────── */}
      {showDebug && (
        <div
          id="debug-overlay"
          className="fixed top-16 right-4 z-[100] w-[480px] max-h-[70vh] flex flex-col
                     bg-gray-950/95 text-gray-100 rounded-2xl shadow-2xl border border-gray-700
                     backdrop-blur-sm overflow-hidden"
        >
          <div className="flex items-center justify-between px-4 py-3 border-b border-gray-700 flex-shrink-0">
            <div className="flex items-center gap-2">
              <Bug size={14} className="text-blue-400" />
              <span className="text-xs font-bold tracking-widest uppercase text-gray-300">Debug Console</span>
            </div>
            <div className="flex items-center gap-2">
              <span className={`text-[10px] font-mono px-2 py-0.5 rounded-full ${
                wsStatus === "connected"   ? "bg-green-500/20 text-green-400"
                : wsStatus === "connecting" ? "bg-yellow-500/20 text-yellow-400"
                : "bg-red-500/20 text-red-400"
              }`}>WS:{wsStatus}</span>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-blue-500/20 text-blue-400">
                {playerState}
              </span>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-purple-500/20 text-purple-400">
                Q:{playQueueRef.current.length + prefetchQueueRef.current.length}
              </span>
              <button onClick={() => setShowDebug(false)} className="text-gray-500 hover:text-gray-200 transition ml-1">
                <X size={14} />
              </button>
            </div>
          </div>

          <div id="debug-log-stream" className="flex-1 overflow-y-auto p-3 font-mono text-[10.5px] leading-5 space-y-0.5">
            {debugLogs.length === 0 && <div className="text-gray-500 italic">No log entries yet…</div>}
            {debugLogs.map((e, i) => (
              <div key={i} className={`flex gap-2 ${
                e.level === "ERROR" ? "text-red-400"
                : e.level === "WARN"  ? "text-yellow-400"
                : e.level === "DEBUG" ? "text-gray-500"
                : "text-gray-200"
              }`}>
                <span className="text-gray-600 flex-shrink-0">{e.ts}</span>
                <span className={`flex-shrink-0 w-[36px] ${
                  e.level === "ERROR" ? "text-red-500"
                  : e.level === "WARN"  ? "text-yellow-500"
                  : e.level === "DEBUG" ? "text-gray-600"
                  : "text-blue-400"
                }`}>{e.level}</span>
                <span className="break-all">{e.msg}</span>
              </div>
            ))}
          </div>

          <div className="flex items-center justify-between px-4 py-2 border-t border-gray-700 bg-gray-900/50 flex-shrink-0">
            <span className="text-[10px] text-gray-500">{debugLogs.length} entries | Ctrl+Shift+D</span>
            <div className="flex gap-3">
              <a href={getApiUrl("/api/logs/tail?n=100")} target="_blank" rel="noreferrer"
                 className="text-[10px] text-blue-400 hover:underline">Backend Logs</a>
              <button onClick={() => setDebugLogs([])} className="text-[10px] text-gray-500 hover:text-gray-300">Clear</button>
            </div>
          </div>
        </div>
      )}

      {/* Reader Canvas */}
      <main className="max-w-[720px] mx-auto px-8 pt-16 pb-[250px]">
        {isLoading ? (
          <div className="text-center py-20 text-[var(--color-brand-text-muted)]">Loading book…</div>
        ) : (
          textContent.map((text, i) => renderParagraph(text, i))
        )}
      </main>

      {/* Back to Current — shown only when paused/idle */}
      {activeParagraphId !== null && !isPlaying && playerState !== "idle" && (
        <div className="fixed bottom-36 left-1/2 -translate-x-1/2 z-50">
          <button
            onClick={() => {
              document.querySelector(`[data-paragraph-id="${activeParagraphId}"]`)
                ?.scrollIntoView({ behavior: "smooth", block: "center" });
            }}
            className="flex items-center gap-2 bg-black text-white font-medium px-5 py-3 rounded-full shadow-xl hover:scale-105 transition-transform"
          >
            <Navigation size={18} className="rotate-45" strokeWidth={2} />
            <span className="text-[13px]">Back to current</span>
          </button>
        </div>
      )}

      {/* Audio Player Bar */}
      <AudioPlayerBar
        isPlaying={isPlaying}
        isGenerating={playerState === "loading" || playerState === "buffering"}
        togglePlay={handleTogglePlay}
        onSkipBack={handleSkipBack}
        onSkipForward={handleSkipForward}
        playbackSpeed={playbackSpeed}
        setPlaybackSpeed={setPlaybackSpeed}
        progress={smoothProgress}
        currentParagraph={activeParagraphId !== null ? activeParagraphId + 1 : 0}
        totalParagraphs={textContent.length}
        bookTitle={bookTitle}
        bookAuthor={bookAuthor}
      />
    </div>
  );
}
