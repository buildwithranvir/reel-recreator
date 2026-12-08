import { useEffect, useMemo, useRef } from "react";

/**
 * Plays the edit or the original and keeps the playhead on the timeline. Time never goes through React: the playhead and the
 * clock are moved directly, once per drawn frame and only while something changes, so nothing is redrawn during playback.
 */
export function usePlayer(duration: number) {
  const video = useRef<HTMLVideoElement>(null);
  const head = useRef<HTMLDivElement>(null);
  const clock = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const want = useRef<number | null>(null); // where a drag wants to be while the video is still seeking
  const keep = useRef(0); // where to carry on when the video is swapped
  const length = useRef(duration);
  length.current = duration;

  const p = useMemo(() => {
    const show = (t: number) => {
      const d = length.current || video.current?.duration || 0;
      if (head.current) head.current.style.left = `${d ? Math.min(100, (t / d) * 100) : 0}%`;
      if (clock.current) clock.current.textContent = `${t.toFixed(1)} / ${d.toFixed(1)} s`;
    };
    const draw = () => {
      const v = video.current;
      if (!v) return;
      if (want.current === null) {
        show(v.currentTime);
        if (v.readyState > 0) keep.current = v.currentTime;
      }
      if (button.current) button.current.textContent = v.paused ? "Play" : "Pause";
    };
    return {
      show,
      draw,
      seek(t: number) {
        const v = video.current;
        const to = Math.max(0, Math.min((length.current || v?.duration || 0) - 0.01, t));
        show(to);
        keep.current = to;
        if (!v || v.readyState === 0) return;
        // one seek at a time: the newest wish waits for the running one
        if (v.seeking) want.current = to;
        else v.currentTime = to;
      },
      seeked() {
        const v = video.current;
        const to = want.current;
        want.current = null;
        if (v && to !== null && Math.abs(v.currentTime - to) > 0.01) v.currentTime = to;
        else draw();
      },
      toggle() {
        const v = video.current;
        if (v) void (v.paused ? v.play().catch(() => undefined) : v.pause());
      },
      pause: () => video.current?.pause(),
      ready() {
        const v = video.current;
        if (v && keep.current > 0.01) v.currentTime = keep.current;
        draw();
      },
    };
  }, []);

  useEffect(() => {
    const v = video.current;
    if (!v) return;
    let raf = 0;
    const loop = () => {
      p.draw();
      raf = v.paused ? 0 : requestAnimationFrame(loop);
    };
    const on = { play: () => (cancelAnimationFrame(raf), loop()), pause: p.draw, seeked: p.seeked, loadedmetadata: p.ready };
    for (const [k, f] of Object.entries(on)) v.addEventListener(k, f);
    const key = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, select, textarea, button, a, summary, dialog")) return;
      if (e.code === "Space") {
        e.preventDefault();
        p.toggle();
      } else if (e.code === "ArrowLeft" || e.code === "ArrowRight") p.seek(v.currentTime + (e.code === "ArrowLeft" ? -1 : 1) / 24);
    };
    window.addEventListener("keydown", key);
    return () => {
      cancelAnimationFrame(raf);
      for (const [k, f] of Object.entries(on)) v.removeEventListener(k, f);
      window.removeEventListener("keydown", key);
    };
  }, [p]);

  useEffect(p.draw, [duration, p]);
  return useMemo(() => ({ ...p, video, head, clock, button }), [p]);
}

export type Player = ReturnType<typeof usePlayer>;
