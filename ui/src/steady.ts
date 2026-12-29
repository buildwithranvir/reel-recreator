/** Asks again and again, but never before the last answer is there: a busy computer would only get more to do. Returns how to end it. */
export function steadily(ask: () => Promise<unknown> | unknown, ms: number): () => void {
  let timer = 0;
  let over = false;
  const next = () => {
    if (!over) timer = window.setTimeout(go, ms);
  };
  const go = () => Promise.resolve(ask()).then(next, next);
  next();
  return () => {
    over = true;
    window.clearTimeout(timer);
  };
}
