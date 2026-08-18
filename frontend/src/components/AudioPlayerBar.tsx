"use client";

import { Play, Pause, AlignLeft, Bookmark, MoreHorizontal, SkipBack, SkipForward } from "lucide-react";

interface AudioPlayerBarProps {
  isPlaying: boolean;
  isGenerating?: boolean;   // show spinner overlay on play button
  togglePlay: () => void;
  onSkipBack?: () => void;
  onSkipForward?: () => void;
  playbackSpeed: number;
  setPlaybackSpeed: (speed: number) => void;
  progress: number;         // 0–100
  currentParagraph?: number;
  totalParagraphs?: number;
  bookTitle?: string;
  bookAuthor?: string;
}

export function AudioPlayerBar({
  isPlaying,
  isGenerating = false,
  togglePlay,
  onSkipBack,
  onSkipForward,
  playbackSpeed,
  setPlaybackSpeed,
  progress,
  currentParagraph = 0,
  totalParagraphs = 0,
  bookTitle = "Chapter 1",
  bookAuthor = "Unknown Author",
}: AudioPlayerBarProps) {
  const speeds = [0.75, 1.0, 1.25, 1.5, 2.0];

  return (
    <div className="fixed bottom-8 left-1/2 -translate-x-1/2 w-[92%] max-w-2xl z-50">
      <div className="bg-[var(--color-brand-bg-alt)] rounded-3xl shadow-xl shadow-black/5 border border-[var(--color-brand-border)]/40 px-6 py-5 flex flex-col gap-4">

        {/* Progress Track */}
        <div className="flex items-center gap-3 w-full">
          <span className="text-[11px] text-[var(--color-brand-text-muted)] font-mono w-16 text-right tabular-nums">
            {currentParagraph > 0 ? `Para ${currentParagraph}` : "--"}
          </span>
          <div className="flex-1 h-1.5 bg-[var(--color-brand-border)]/40 rounded-full overflow-hidden cursor-pointer relative group">
            <div
              className="bg-black h-full rounded-full transition-all duration-300"
              style={{ width: `${progress}%` }}
            />
            {/* Hover thumb */}
            <div
              className="absolute top-1/2 -translate-y-1/2 w-3 h-3 bg-black rounded-full opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none"
              style={{ left: `calc(${progress}% - 6px)` }}
            />
          </div>
          <span className="text-[11px] text-[var(--color-brand-text-muted)] font-mono w-16 tabular-nums">
            {totalParagraphs > 0 ? `/ ${totalParagraphs}` : "--"}
          </span>
        </div>

        {/* Controls Row */}
        <div className="flex items-center justify-between w-full mt-1">

          {/* Left: Book info */}
          <div className="flex items-center gap-3 w-1/3 min-w-0">
            <div className="flex flex-col min-w-0">
              <h4 className="font-semibold text-[13px] leading-tight truncate">{bookTitle}</h4>
              <p className="text-[11px] text-[var(--color-brand-text-muted)] font-medium truncate">{bookAuthor}</p>
            </div>
          </div>

          {/* Center: Skip Back + Play/Pause + Skip Forward */}
          <div className="flex items-center justify-center gap-3 w-1/3">
            {/* Skip Back */}
            <button
              id="skip-back-btn"
              onClick={onSkipBack}
              disabled={!onSkipBack}
              className="w-9 h-9 flex items-center justify-center rounded-full
                         text-[var(--color-brand-text-muted)] hover:text-black hover:bg-black/5
                         transition disabled:opacity-30 disabled:cursor-not-allowed"
              title="Previous paragraph"
            >
              <SkipBack size={20} strokeWidth={2} />
            </button>

            {/* Play / Pause */}
            <button
              id="play-pause-btn"
              onClick={togglePlay}
              className="relative bg-black text-white w-[56px] h-[56px] rounded-full flex items-center justify-center
                         hover:scale-105 transition-transform active:scale-95 shadow-lg shadow-black/20"
              title={isPlaying ? "Pause" : "Play"}
            >
              {/* Generating spinner ring */}
              {isGenerating && (
                <span className="absolute inset-0 rounded-full border-2 border-white/30 border-t-white animate-spin" />
              )}
              {isPlaying ? (
                <Pause size={24} fill="currentColor" />
              ) : (
                <Play size={24} className="ml-1" fill="currentColor" />
              )}
            </button>

            {/* Skip Forward */}
            <button
              id="skip-forward-btn"
              onClick={onSkipForward}
              disabled={!onSkipForward}
              className="w-9 h-9 flex items-center justify-center rounded-full
                         text-[var(--color-brand-text-muted)] hover:text-black hover:bg-black/5
                         transition disabled:opacity-30 disabled:cursor-not-allowed"
              title="Next paragraph"
            >
              <SkipForward size={20} strokeWidth={2} />
            </button>
          </div>

          {/* Right: Auxiliary controls */}
          <div className="flex items-center justify-end gap-1 w-1/3">
            {/* Speed selector */}
            <select
              className="appearance-none bg-transparent text-[13px] font-semibold text-[var(--color-brand-text)]
                         hover:bg-black/5 rounded-full px-3 py-2 outline-none cursor-pointer transition text-center"
              value={playbackSpeed}
              onChange={(e) => setPlaybackSpeed(Number(e.target.value))}
              title="Playback speed"
            >
              {speeds.map(s => <option key={s} value={s}>{s}x</option>)}
            </select>

            <button
              className="w-9 h-9 flex items-center justify-center rounded-full
                         text-[var(--color-brand-text-muted)] hover:text-black hover:bg-black/5 transition"
              title="Font / View"
            >
              <AlignLeft size={17} />
            </button>

            <button
              className="w-9 h-9 hidden sm:flex items-center justify-center rounded-full
                         text-[var(--color-brand-text-muted)] hover:text-black hover:bg-black/5 transition"
              title="Bookmark"
            >
              <Bookmark size={17} />
            </button>

            <button
              className="w-9 h-9 flex items-center justify-center rounded-full
                         text-[var(--color-brand-text-muted)] hover:text-black hover:bg-black/5 transition"
              title="More options"
            >
              <MoreHorizontal size={19} />
            </button>
          </div>

        </div>
      </div>
    </div>
  );
}
