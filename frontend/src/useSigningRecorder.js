import { useEffect, useRef, useState } from "react";

/**
 * Records the signing ceremony: webcam video composited with the live
 * trajectory overlay canvas and a timestamp, via MediaRecorder.
 *
 * - start(videoEl, overlayCanvas) begins a segment; segments roll over
 *   every SEGMENT_MS so a long session never produces an oversized file,
 *   and only the latest segment (the one containing the sign action) is kept.
 * - stop() resolves { blob, durationMs, contentType } or null when
 *   recording is unavailable (no MediaRecorder, no stream, empty capture).
 *   Signing must never depend on this succeeding.
 */
const SEGMENT_MS = 110_000; // under the server 120s duration cap
const WIDTH = 1280;
const HEIGHT = 720;

function pickMimeType() {
  if (typeof MediaRecorder === "undefined") return null;
  const candidates = [
    "video/webm;codecs=vp9",
    "video/webm;codecs=vp8",
    "video/webm",
    "video/mp4",
  ];
  return candidates.find((t) => {
    try { return MediaRecorder.isTypeSupported(t); } catch { return false; }
  }) || null;
}

export function useSigningRecorder() {
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const stateRef = useRef(null);

  const supported = typeof MediaRecorder !== "undefined"
    && typeof HTMLCanvasElement !== "undefined"
    && !!HTMLCanvasElement.prototype.captureStream;

  const stopSegment = () => new Promise((resolve) => {
    const s = stateRef.current;
    if (!s || !s.recorder || s.recorder.state === "inactive") {
      resolve(null);
      return;
    }
    s.recorder.onstop = () => {
      const blob = s.chunks.length
        ? new Blob(s.chunks, { type: s.contentType })
        : null;
      resolve(blob && blob.size > 0
        ? { blob, durationMs: Date.now() - s.startedAt,
            contentType: s.contentType }
        : null);
    };
    try { s.recorder.stop(); } catch { resolve(null); }
  });

  const startSegment = (s) => {
    s.chunks = [];
    s.startedAt = Date.now();
    const recorder = new MediaRecorder(s.canvasStream, {
      mimeType: s.mimeType,
      videoBitsPerSecond: 1_500_000,
    });
    recorder.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) s.chunks.push(e.data);
    };
    s.recorder = recorder;
    recorder.start(1000);
    clearTimeout(s.rollTimer);
    s.rollTimer = setTimeout(async () => {
      // Roll to a fresh segment; the previous one is discarded so the
      // uploaded recording always covers the final sign action.
      await stopSegment();
      if (stateRef.current === s) startSegment(s);
    }, SEGMENT_MS);
  };

  const start = (videoEl, overlayCanvas) => {
    if (!supported || !videoEl || stateRef.current) return false;
    const mimeType = pickMimeType();
    if (!mimeType) return false;
    const canvas = document.createElement("canvas");
    canvas.width = WIDTH;
    canvas.height = HEIGHT;
    const ctx = canvas.getContext("2d");
    let raf = 0;
    const paint = () => {
      // Mirror the webcam to match the on-screen preview; the overlay
      // canvas already uses mirrored coordinates.
      ctx.save();
      ctx.translate(WIDTH, 0);
      ctx.scale(-1, 1);
      try { ctx.drawImage(videoEl, 0, 0, WIDTH, HEIGHT); } catch { /* frame not ready */ }
      ctx.restore();
      if (overlayCanvas) {
        try { ctx.drawImage(overlayCanvas, 0, 0, WIDTH, HEIGHT); } catch { /* ignore */ }
      }
      // Timestamp and recording marker burned into the recording itself.
      ctx.fillStyle = "rgba(0,0,0,0.55)";
      ctx.fillRect(0, HEIGHT - 44, 430, 44);
      ctx.fillStyle = "#fff";
      ctx.font = "600 22px system-ui, sans-serif";
      ctx.fillText(`AirAuth signing  ${new Date().toISOString()}`, 16, HEIGHT - 16);
      ctx.beginPath();
      ctx.arc(WIDTH - 36, 36, 12, 0, Math.PI * 2);
      ctx.fillStyle = "#d33";
      ctx.fill();
      raf = requestAnimationFrame(paint);
    };
    paint();
    const s = {
      canvas,
      canvasStream: canvas.captureStream(30),
      mimeType,
      contentType: mimeType.split(";")[0],
      chunks: [],
      recorder: null,
      startedAt: Date.now(),
      rollTimer: null,
      stopPaint: () => cancelAnimationFrame(raf),
      tick: setInterval(() => {
        if (stateRef.current) {
          setElapsed(Math.floor((Date.now() - stateRef.current.startedAt) / 1000));
        }
      }, 500),
    };
    stateRef.current = s;
    try {
      startSegment(s);
    } catch {
      cleanup();
      return false;
    }
    setRecording(true);
    setElapsed(0);
    return true;
  };

  const cleanup = () => {
    const s = stateRef.current;
    if (!s) return;
    clearTimeout(s.rollTimer);
    clearInterval(s.tick);
    s.stopPaint();
    s.canvasStream?.getTracks?.().forEach((t) => t.stop());
    stateRef.current = null;
    setRecording(false);
    setElapsed(0);
  };

  /** Stop and return the captured segment, or null if unavailable. */
  const stop = async () => {
    if (!stateRef.current) return null;
    const result = await stopSegment();
    cleanup();
    return result;
  };

  /** Stop and throw the capture away (failed signing, mode switch). */
  const discard = async () => {
    if (!stateRef.current) return;
    await stopSegment();
    cleanup();
  };

  useEffect(() => () => {
    const s = stateRef.current;
    if (s) {
      clearTimeout(s.rollTimer);
      clearInterval(s.tick);
      s.stopPaint();
      try { s.recorder?.stop(); } catch { /* already stopped */ }
      s.canvasStream?.getTracks?.().forEach((t) => t.stop());
      stateRef.current = null;
    }
  }, []);

  return { supported, recording, elapsed, start, stop, discard };
}
