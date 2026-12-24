import { useLayoutEffect, useRef, type RefObject } from "react";
import { flushSync } from "react-dom";

/** Things that arrive slow down into place; things that travel ease on both ends. */
export const OUT = "cubic-bezier(0.23, 1, 0.32, 1)";
export const MOVE = "cubic-bezier(0.77, 0, 0.175, 1)";
export const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

let last: ViewTransition | null = null;
/**
 * Changes the page and lets what stays the same travel to its new place. The film on the stage ([data-film]) is one such
 * thing; `from` is the picture that was pressed, and it grows into the film.
 */
export function morph(change: () => void, from?: HTMLElement | null, kind = "swap") {
  if (calm() || document.hidden || !document.startViewTransition) return change();
  const film = document.querySelector<HTMLElement>("[data-film]");
  if (from) {
    if (film) film.style.viewTransitionName = "none";
    from.style.viewTransitionName = "film";
  }
  const root = document.documentElement;
  root.dataset.move = kind;
  const t = document.startViewTransition(() => {
    if (from) from.style.viewTransitionName = "";
    if (film) film.style.viewTransitionName = "";
    flushSync(change);
  });
  last = t;
  t.ready.catch(() => undefined); // skipped by the next one, which is fine
  t.finished
    .catch(() => undefined)
    .finally(() => {
      if (last === t) delete root.dataset.move;
    });
}

/** Everything marked data-flip inside the box glides when its place changes, and comes in softly when it is new. */
export function useFlip(box: RefObject<HTMLElement | null>) {
  const was = useRef<{ w: number; at: Map<string, [number, number]> } | null>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) {
      was.current = null;
      return;
    }
    const kids = [...el.querySelectorAll<HTMLElement>("[data-flip]")];
    const old = was.current;
    const at = new Map(kids.map((k) => [k.dataset.flip!, [k.offsetLeft, k.offsetTop] as [number, number]]));
    was.current = { w: el.clientWidth, at };
    if (!old || old.w !== el.clientWidth || calm()) return;
    for (const k of kids) {
      const a = old.at.get(k.dataset.flip!);
      if (!a) {
        k.animate([{ opacity: 0, transform: "scale(0.96)" }, { opacity: 1, transform: "none" }], { duration: 220, easing: OUT });
        continue;
      }
      const dx = a[0] - k.offsetLeft;
      const dy = a[1] - k.offsetTop;
      if (!dx && !dy) continue;
      const m = new DOMMatrix(getComputedStyle(k).transform); // it may still be on its way
      k.animate([{ transform: `translate(${dx + m.e}px, ${dy + m.f}px)` }, { transform: "none" }], { duration: 260, easing: OUT });
    }
  });
}
