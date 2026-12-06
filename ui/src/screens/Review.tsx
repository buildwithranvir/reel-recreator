import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, fmtTime, type ApiErrorBody, type Caption, type Corrections, type Review } from "../api";
import ErrorBox from "../components/ErrorBox";

type Sel = { kind: "cut"; frame: number } | { kind: "caption"; lane: "ocr" | "tr"; id: string } | null;
type CutItem = { frame: number; time: number; conf: number; type: string; state: "auto" | "manual" | "removed" | "candidate"; sources: string[] };
type StemKey = "original" | "music" | "vocals";

const LANE_H = 30;

function confColour(c: number) {
  return c >= 0.8 ? "#34d399" : c >= 0.5 ? "#fbbf24" : "#f87171";
}

function applyCaptionEdits(base: Caption[], corr: Corrections, prefix: string): (Caption & { deleted?: boolean; added?: boolean })[] {
  const out: (Caption & { deleted?: boolean; added?: boolean })[] = base.map((c) => {
    const e = corr.caption_edits.find((x) => x.id === c.id);
    if (!e) return c;
    return {
      ...c,
      text: e.text ?? c.text,
      start: e.start ?? c.start,
      end: e.end ?? c.end,
      deleted: !!e.deleted,
    };
  });
  for (const a of corr.added_captions) if (a.id.startsWith(prefix)) out.push({ ...a, added: true });
  return out.sort((a, b) => a.start - b.start);
}

export default function ReviewScreen({ id }: { id: string }) {
  const [data, setData] = useState<Review | null>(null);
  const [corr, setCorr] = useState<Corrections | null>(null);
  const [err, setErr] = useState<ApiErrorBody | null>(null);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [zoom, setZoom] = useState(120);
  const [sel, setSel] = useState<Sel>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [regenMsg, setRegenMsg] = useState<string | null>(null);
  const [stems, setStems] = useState<Record<StemKey, boolean>>({ original: true, music: false, vocals: false });
  const video = useRef<HTMLVideoElement>(null);
  const audios = useRef<Record<StemKey, HTMLAudioElement | null>>({ original: null, music: null, vocals: null });
  const strip = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const r = await api.review(id);
      setData(r);
      setCorr(r.corrections);
      setDirty(false);
    } catch (e) {
      setErr(e instanceof ApiError ? e.body : { code: "network", message: String(e), fix: "" });
    }
  }, [id]);
  useEffect(() => {
    load();
  }, [load]);

  const fps = data ? data.probe.fps_num / data.probe.fps_den : 30;
  const duration = data ? data.timeline.duration / fps : 0;
  const hasStems = !!data && data.files.music && data.files.vocals && data.files.original;

  // ------------------------------------------------------------------ playback + stem sync
  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const v = video.current;
      if (v) setTime(v.currentTime);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);

  useEffect(() => {
    if (!hasStems) return;
    const t = setInterval(() => {
      const v = video.current;
      if (!v) return;
      for (const k of ["original", "music", "vocals"] as StemKey[]) {
        const a = audios.current[k];
        if (!a) continue;
        a.muted = !stems[k];
        if (!v.paused && Math.abs(a.currentTime - v.currentTime) > 0.06) a.currentTime = v.currentTime;
      }
    }, 200);
    return () => clearInterval(t);
  }, [hasStems, stems]);

  function eachAudio(fn: (a: HTMLAudioElement) => void) {
    if (!hasStems) return;
    for (const k of ["original", "music", "vocals"] as StemKey[]) {
      const a = audios.current[k];
      if (a) fn(a);
    }
  }
  function seek(t: number) {
    const v = video.current;
    if (!v) return;
    const tt = Math.max(0, Math.min(duration - 0.001, t));
    v.currentTime = tt;
    eachAudio((a) => (a.currentTime = tt));
    setTime(tt);
  }
  function toggle() {
    const v = video.current;
    if (!v) return;
    if (v.paused) {
      eachAudio((a) => {
        a.currentTime = v.currentTime;
        a.play().catch(() => undefined);
      });
      v.play();
      setPlaying(true);
    } else {
      v.pause();
      eachAudio((a) => a.pause());
      setPlaying(false);
    }
  }
  const step = (n: number) => seek((Math.round(time * fps) + n) / fps + 0.0001);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input,textarea")) return;
      if (e.code === "Space") {
        e.preventDefault();
        toggle();
      } else if (e.code === "ArrowLeft") step(-1);
      else if (e.code === "ArrowRight") step(1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // keep playhead visible
  useEffect(() => {
    const el = strip.current;
    if (!el || !playing) return;
    const x = time * zoom;
    if (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth - 40) el.scrollLeft = x - 40;
  }, [time, zoom, playing]);

  // ------------------------------------------------------------------ derived data
  const cuts: CutItem[] = useMemo(() => {
    if (!data || !corr) return [];
    const thr = data.cuts?.accepted_threshold ?? 0.5;
    const near = (a: number, b: number) => Math.abs(a - b) <= 1;
    const items: CutItem[] = (data.cuts?.boundaries ?? []).map((b) => ({
      frame: b.frame,
      time: b.frame / fps,
      conf: b.confidence,
      type: b.type,
      sources: b.sources,
      state: corr.removed_cuts.some((r) => near(r, b.frame)) ? "removed" : corr.added_cuts.some((a) => near(a, b.frame)) ? "manual" : b.confidence >= thr ? "auto" : "candidate",
    }));
    for (const f of corr.added_cuts)
      if (!items.some((i) => near(i.frame, f))) items.push({ frame: f, time: f / fps, conf: 1, type: "hard", sources: ["manual"], state: "manual" });
    return items.sort((a, b) => a.frame - b.frame);
  }, [data, corr, fps]);
  const activeCuts = cuts.filter((c) => c.state === "auto" || c.state === "manual");

  const ocrCaps = useMemo(() => {
    if (!data || !corr) return [];
    const base: Caption[] = (data.ocr?.events ?? []).filter((e) => e.kind === "caption").map((e) => ({ id: e.id, start: e.start, end: e.end, text: e.text }));
    return applyCaptionEdits(base, corr, "ocr");
  }, [data, corr]);
  const trCaps = useMemo(() => {
    if (!data || !corr) return [];
    return applyCaptionEdits(data.timeline.captions["Transcript"] ?? [], corr, "tr");
  }, [data, corr]);
  const words = useMemo(() => (data?.transcript?.segments ?? []).flatMap((s) => s.words), [data]);
  const beats = data?.beats?.beats ?? [];
  const downs = useMemo(() => new Set((data?.beats?.downbeats ?? []).map((d) => d.toFixed(3))), [data]);

  const offsets = useMemo(
    () =>
      activeCuts.map((c) => {
        let best: number | null = null;
        for (const b of beats) if (best === null || Math.abs(b - c.time) < Math.abs(best - c.time)) best = b;
        return { cut: c, beat: best, ms: best === null ? null : (c.time - best) * 1000, down: best !== null && downs.has(best.toFixed(3)) };
      }),
    [activeCuts, beats, downs],
  );
  const within = offsets.filter((o) => o.ms !== null && Math.abs(o.ms) <= 50).length;

  // ------------------------------------------------------------------ edits
  function update(fn: (c: Corrections) => Corrections) {
    setCorr((c) => (c ? fn(structuredClone(c)) : c));
    setDirty(true);
  }
  function deleteCut(item: CutItem) {
    update((c) => {
      if (item.state === "manual" && item.sources.includes("manual")) c.added_cuts = c.added_cuts.filter((f) => Math.abs(f - item.frame) > 1);
      else if (item.state === "manual") c.added_cuts = c.added_cuts.filter((f) => Math.abs(f - item.frame) > 1);
      else c.removed_cuts.push(item.frame);
      return c;
    });
  }
  function restoreCut(item: CutItem) {
    update((c) => ({ ...c, removed_cuts: c.removed_cuts.filter((f) => Math.abs(f - item.frame) > 1) }));
  }
  function addCut(frame: number) {
    if (frame <= 0 || frame >= (data?.timeline.duration ?? 0)) return;
    if (activeCuts.some((c) => Math.abs(c.frame - frame) <= 1)) return;
    update((c) => {
      c.removed_cuts = c.removed_cuts.filter((f) => Math.abs(f - frame) > 1);
      c.added_cuts.push(frame);
      return c;
    });
    setSel({ kind: "cut", frame });
  }
  function editCaption(capId: string, patch: { text?: string; start?: number; end?: number; deleted?: boolean }) {
    update((c) => {
      const added = c.added_captions.find((a) => a.id === capId);
      if (added) {
        if (patch.deleted) c.added_captions = c.added_captions.filter((a) => a.id !== capId);
        else Object.assign(added, Object.fromEntries(Object.entries(patch).filter(([, v]) => v !== undefined)));
        return c;
      }
      let e = c.caption_edits.find((x) => x.id === capId);
      if (!e) {
        e = { id: capId };
        c.caption_edits.push(e);
      }
      Object.assign(e, Object.fromEntries(Object.entries(patch).filter(([, v]) => v !== undefined)));
      return c;
    });
  }
  function addCaption(lane: "ocr" | "tr") {
    const capId = `${lane}_new_${Date.now().toString(36)}`;
    update((c) => {
      c.added_captions.push({ id: capId, text: "New caption", start: +time.toFixed(3), end: +Math.min(duration, time + 1.5).toFixed(3) });
      return c;
    });
    setSel({ kind: "caption", lane, id: capId });
  }

  async function save() {
    if (!corr) return;
    setBusy("Saving…");
    try {
      await api.saveCorrections(id, corr);
      setDirty(false);
    } catch (e) {
      setErr(e instanceof ApiError ? e.body : null);
    } finally {
      setBusy(null);
    }
  }
  async function regenerate() {
    if (!corr) return;
    setBusy("Regenerating…");
    setRegenMsg(null);
    try {
      await api.saveCorrections(id, corr);
      const r = await api.regenerate(id);
      setRegenMsg(`Regenerated in ${r.seconds}s. ${r.cut_beat_summary ?? ""}. Labels: ${r.labels}`);
      await load();
    } catch (e) {
      setErr(e instanceof ApiError ? e.body : { code: "network", message: String(e), fix: "" });
    } finally {
      setBusy(null);
    }
  }

  if (!data || !corr) return <div className="p-6">{err ? <ErrorBox error={err} /> : "Loading review…"}</div>;

  const width = Math.max(1, duration * zoom);
  const selCut = sel?.kind === "cut" ? cuts.find((c) => Math.abs(c.frame - sel.frame) <= 1) : undefined;
  const selCap = sel?.kind === "caption" ? (sel.lane === "ocr" ? ocrCaps : trCaps).find((c) => c.id === sel.id) : undefined;
  const ticks = Math.max(0.5, Math.pow(2, Math.round(Math.log2(80 / zoom))));

  return (
    <div className="flex h-full flex-col" data-testid="review">
      {/* top: video + side panels */}
      <div className="grid min-h-0 flex-1 grid-cols-[auto_1fr_320px] gap-0">
        <div className="flex flex-col items-center gap-2 border-r border-neutral-800 p-3">
          <video
            ref={video}
            src={api.fileUrl(id, data.files.clean ? "clean" : "source")}
            className="max-h-[52vh] rounded bg-black"
            muted={hasStems}
            onPause={() => setPlaying(false)}
            onPlay={() => setPlaying(true)}
            onClick={toggle}
            preload="auto"
          />
          {hasStems &&
            (["original", "music", "vocals"] as StemKey[]).map((k) => (
              <audio key={k} ref={(el) => void (audios.current[k] = el)} src={api.fileUrl(id, k)} preload="auto" />
            ))}
          <div className="flex items-center gap-2">
            <button className="w-8 rounded border border-neutral-700 py-0.5" onClick={() => step(-1)} title="Previous frame (←)">
              ‹
            </button>
            <button data-testid="play" className="w-16 rounded border border-neutral-700 py-0.5" onClick={toggle} title="Space">
              {playing ? "Pause" : "Play"}
            </button>
            <button className="w-8 rounded border border-neutral-700 py-0.5" onClick={() => step(1)} title="Next frame (→)">
              ›
            </button>
            <span className="font-mono tabular-nums text-neutral-300">
              {fmtTime(time)} · f{Math.round(time * fps)}
            </span>
          </div>
          {hasStems ? (
            <div className="w-full space-y-1 rounded border border-neutral-800 p-2" data-testid="stem-player">
              <div className="text-xs text-neutral-500">Stems (synced to video)</div>
              {(["original", "music", "vocals"] as StemKey[]).map((k) => (
                <div key={k} className="flex items-center gap-2">
                  <label className="flex flex-1 items-center gap-1.5">
                    <input type="checkbox" checked={stems[k]} onChange={(e) => setStems({ ...stems, [k]: e.target.checked })} />
                    {k === "original" ? "Original mix" : k === "music" ? "Music" : "Vocals"}
                  </label>
                  <button
                    className="rounded border border-neutral-700 px-1.5 text-xs hover:border-neutral-500"
                    onClick={() => setStems({ original: false, music: false, vocals: false, [k]: true } as Record<StemKey, boolean>)}
                  >
                    solo
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-neutral-500">No stems for this job (playing the video's own audio).</div>
          )}
        </div>

        {/* editor panel */}
        <div className="min-w-0 space-y-3 overflow-auto p-3">
          <div className="flex flex-wrap items-center gap-2">
            <button data-testid="add-cut" className="rounded border border-neutral-700 px-2 py-1 hover:border-neutral-500" onClick={() => addCut(Math.round(time * fps))}>
              + Cut at playhead
            </button>
            <button className="rounded border border-neutral-700 px-2 py-1 hover:border-neutral-500" onClick={() => addCaption("ocr")}>
              + Caption at playhead
            </button>
            <span className="flex-1" />
            <span className="text-xs text-neutral-500">{busy ?? (dirty ? "unsaved changes" : "saved")}</span>
            <button data-testid="save" className="rounded border border-neutral-700 px-2 py-1 hover:border-neutral-500 disabled:opacity-40" disabled={!dirty || !!busy} onClick={save}>
              Save
            </button>
            <button data-testid="regenerate" className="rounded bg-ember-600 px-3 py-1 font-medium text-white hover:bg-ember-500 disabled:opacity-50" disabled={!!busy} onClick={regenerate}>
              Regenerate timeline
            </button>
          </div>
          {regenMsg && (
            <div data-testid="regen-ok" className="rounded border border-emerald-900 bg-emerald-950/40 px-3 py-2 text-emerald-200">
              {regenMsg}
            </div>
          )}
          <ErrorBox error={err} />

          {selCut && (
            <div className="space-y-2 rounded border border-neutral-800 p-3" data-testid="cut-editor">
              <div className="text-white">
                Cut at {fmtTime(selCut.time)} · frame {selCut.frame}
              </div>
              <div className="text-xs text-neutral-400">
                {selCut.type} · conf {selCut.conf.toFixed(2)} · {selCut.sources.join(" + ")} · {selCut.state}
              </div>
              <div className="flex gap-2">
                {selCut.state === "removed" ? (
                  <button className="rounded border border-neutral-700 px-2 py-1" onClick={() => restoreCut(selCut)}>
                    Restore cut
                  </button>
                ) : selCut.state === "candidate" ? (
                  <button className="rounded border border-neutral-700 px-2 py-1" onClick={() => addCut(selCut.frame)}>
                    Accept as cut
                  </button>
                ) : (
                  <button data-testid="delete-cut" className="rounded border border-red-900 px-2 py-1 text-red-300" onClick={() => deleteCut(selCut)}>
                    Delete cut
                  </button>
                )}
              </div>
            </div>
          )}

          {selCap && sel?.kind === "caption" && (
            <CaptionEditor
              key={selCap.id}
              cap={selCap}
              lane={sel.lane}
              time={time}
              onChange={(p) => editCaption(selCap.id, p)}
              onSeek={seek}
            />
          )}
          {!sel && <div className="text-neutral-500">Click a cut, caption or word on the timeline to inspect it. Space plays, ←/→ step one frame.</div>}
        </div>

        {/* cut-to-beat */}
        <div className="min-h-0 overflow-auto border-l border-neutral-800 p-3" data-testid="cut-beat-panel">
          <div className="mb-1 text-white">Cuts vs beats</div>
          <div className="mb-2 text-xs text-neutral-400">
            {beats.length ? `${within} of ${offsets.length} cuts within 50 ms of a beat · ${data.beats?.bpm.toFixed(1)} BPM (${data.beats?.engine})` : "No beats detected."}
          </div>
          <table className="w-full text-xs">
            <thead className="text-neutral-500">
              <tr>
                <th className="text-left">Cut</th>
                <th className="text-right">Beat</th>
                <th className="text-right">Offset</th>
              </tr>
            </thead>
            <tbody>
              {offsets.map((o) => (
                <tr key={o.cut.frame} className="cursor-pointer hover:bg-neutral-900" onClick={() => (seek(o.cut.time), setSel({ kind: "cut", frame: o.cut.frame }))}>
                  <td className="py-0.5 tabular-nums">{fmtTime(o.cut.time)}</td>
                  <td className="text-right tabular-nums text-neutral-400">
                    {o.beat === null ? "-" : fmtTime(o.beat)}
                    {o.down ? " ▼" : ""}
                  </td>
                  <td className={`text-right tabular-nums ${o.ms !== null && Math.abs(o.ms) <= 50 ? "text-emerald-400" : "text-amber-400"}`}>
                    {o.ms === null ? "-" : `${o.ms > 0 ? "+" : ""}${o.ms.toFixed(0)} ms`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* timeline strip */}
      <div className="border-t border-neutral-800">
        <div className="flex items-center gap-3 px-3 py-1 text-xs text-neutral-500">
          <span>Zoom</span>
          <input type="range" min={20} max={800} value={zoom} onChange={(e) => setZoom(+e.target.value)} />
          <span>{zoom}px/s</span>
          <span className="ml-4 flex items-center gap-1"><i className="inline-block h-2 w-2 bg-emerald-400" /> ≥0.8</span>
          <span className="flex items-center gap-1"><i className="inline-block h-2 w-2 bg-amber-400" /> ≥0.5</span>
          <span className="flex items-center gap-1"><i className="inline-block h-2 w-2 bg-red-400" /> candidate</span>
        </div>
        <div className="flex">
          <div className="w-24 shrink-0 text-xs text-neutral-500">
            {["", "Cuts", "Beats", "OCR captions", "Transcript", "Words"].map((l) => (
              <div key={l} style={{ height: l ? LANE_H : 18 }} className="flex items-center border-b border-neutral-900 px-2">
                {l}
              </div>
            ))}
          </div>
          <div ref={strip} className="relative min-w-0 flex-1 overflow-x-auto overflow-y-hidden" data-testid="timeline-strip">
            <div className="relative" style={{ width, height: 18 + LANE_H * 5 }}>
              {/* ruler */}
              <div
                className="absolute inset-x-0 top-0 cursor-pointer border-b border-neutral-900"
                style={{ height: 18 }}
                onClick={(e) => seek((e.clientX - (e.currentTarget.getBoundingClientRect().left)) / zoom)}
              >
                {Array.from({ length: Math.floor(duration / ticks) + 1 }, (_, i) => (
                  <div key={i} className="absolute top-0 h-full border-l border-neutral-800 pl-0.5 text-[10px] text-neutral-600" style={{ left: i * ticks * zoom }}>
                    {(i * ticks).toFixed(ticks < 1 ? 1 : 0)}s
                  </div>
                ))}
              </div>
              {/* cuts */}
              <Lane top={18}>
                {cuts.map((c) => {
                  const isSel = selCut && selCut.frame === c.frame;
                  const colr = c.state === "candidate" ? "#f87171" : c.state === "manual" ? "#38bdf8" : confColour(c.conf);
                  return (
                    <button
                      key={`${c.frame}-${c.state}`}
                      data-testid="cut-item"
                      title={`${c.type} · ${c.conf.toFixed(2)} · ${c.state}`}
                      onClick={() => (seek(c.time + 0.0001), setSel({ kind: "cut", frame: c.frame }))}
                      className="absolute top-1 h-[22px] w-2 -translate-x-1/2"
                      style={{ left: c.time * zoom }}
                    >
                      <span
                        className="block h-full w-[3px] mx-auto"
                        style={{
                          background: c.state === "removed" ? "transparent" : colr,
                          border: c.state === "removed" || c.state === "candidate" ? `1px dashed ${c.state === "removed" ? "#71717a" : colr}` : undefined,
                          outline: isSel ? "2px solid white" : undefined,
                        }}
                      />
                    </button>
                  );
                })}
              </Lane>
              {/* beats */}
              <Lane top={18 + LANE_H}>
                {beats.map((b, i) => {
                  const d = downs.has(b.toFixed(3));
                  return (
                    <button
                      key={i}
                      title={`${d ? "downbeat" : "beat"} ${b.toFixed(3)}s`}
                      onClick={() => seek(b)}
                      className="absolute w-1.5 -translate-x-1/2"
                      style={{ left: b * zoom, top: d ? 3 : 10, height: d ? 24 : 12 }}
                    >
                      <span className="mx-auto block h-full w-px" style={{ background: d ? "#e879f9" : "#a1a1aa" }} />
                    </button>
                  );
                })}
              </Lane>
              <CaptionLane top={18 + LANE_H * 2} caps={ocrCaps} zoom={zoom} sel={sel} lane="ocr" testid="ocr-caption" onPick={(c) => (seek(c.start + 0.001), setSel({ kind: "caption", lane: "ocr", id: c.id }))} />
              <CaptionLane top={18 + LANE_H * 3} caps={trCaps} zoom={zoom} sel={sel} lane="tr" testid="tr-caption" onPick={(c) => (seek(c.start + 0.001), setSel({ kind: "caption", lane: "tr", id: c.id }))} />
              <Lane top={18 + LANE_H * 4}>
                {words.map((w, i) => (
                  <button
                    key={i}
                    onClick={() => seek(w.start + 0.001)}
                    title={`${w.text} (${w.probability.toFixed(2)})`}
                    className="absolute top-1 h-[22px] overflow-hidden rounded-sm border border-neutral-700 bg-neutral-800 px-0.5 text-left text-[10px] text-neutral-300"
                    style={{ left: w.start * zoom, width: Math.max(2, (w.end - w.start) * zoom), opacity: 0.4 + 0.6 * w.probability }}
                  >
                    {w.text}
                  </button>
                ))}
              </Lane>
              {/* playhead */}
              <div className="pointer-events-none absolute top-0 bottom-0 w-px bg-white" style={{ left: time * zoom }} />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function Lane({ top, children }: { top: number; children: React.ReactNode }) {
  return (
    <div className="absolute inset-x-0 border-b border-neutral-900" style={{ top, height: LANE_H }}>
      {children}
    </div>
  );
}

function CaptionLane({
  top, caps, zoom, sel, lane, onPick, testid,
}: {
  top: number;
  caps: (Caption & { deleted?: boolean; added?: boolean })[];
  zoom: number;
  sel: Sel;
  lane: "ocr" | "tr";
  onPick: (c: Caption) => void;
  testid: string;
}) {
  return (
    <Lane top={top}>
      {caps.map((c) => {
        const isSel = sel?.kind === "caption" && sel.lane === lane && sel.id === c.id;
        return (
          <button
            key={c.id}
            data-testid={testid}
            onClick={() => onPick(c)}
            title={c.text}
            className={`absolute top-1 h-[22px] overflow-hidden whitespace-nowrap rounded-sm border px-1 text-left text-[11px] ${
              c.deleted ? "border-neutral-700 text-neutral-600 line-through" : lane === "ocr" ? "border-cyan-700 bg-cyan-950 text-cyan-100" : "border-violet-700 bg-violet-950 text-violet-100"
            } ${isSel ? "ring-2 ring-white" : ""}`}
            style={{ left: c.start * zoom, width: Math.max(4, (c.end - c.start) * zoom) }}
          >
            {c.text.replace(/\n/g, " / ")}
          </button>
        );
      })}
    </Lane>
  );
}

function CaptionEditor({
  cap, lane, time, onChange, onSeek,
}: {
  cap: Caption & { deleted?: boolean };
  lane: "ocr" | "tr";
  time: number;
  onChange: (p: { text?: string; start?: number; end?: number; deleted?: boolean }) => void;
  onSeek: (t: number) => void;
}) {
  const [text, setText] = useState(cap.text);
  const [start, setStart] = useState(cap.start.toFixed(3));
  const [end, setEnd] = useState(cap.end.toFixed(3));
  const bad = !(+start < +end);
  return (
    <div className="space-y-2 rounded border border-neutral-800 p-3" data-testid="caption-editor">
      <div className="flex items-center gap-2 text-white">
        {lane === "ocr" ? "OCR caption" : "Transcript caption"} <span className="font-mono text-xs text-neutral-500">{cap.id}</span>
        {cap.deleted && <span className="text-xs text-red-400">deleted</span>}
      </div>
      <textarea data-testid="caption-text" className="h-16 w-full rounded border border-neutral-800 bg-neutral-900 p-2" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <label>
          start{" "}
          <input className="w-20 rounded border border-neutral-800 bg-neutral-900 px-1 py-0.5 tabular-nums" value={start} onChange={(e) => setStart(e.target.value)} />
        </label>
        <button className="rounded border border-neutral-700 px-1.5" onClick={() => setStart(time.toFixed(3))}>
          = playhead
        </button>
        <label>
          end{" "}
          <input className="w-20 rounded border border-neutral-800 bg-neutral-900 px-1 py-0.5 tabular-nums" value={end} onChange={(e) => setEnd(e.target.value)} />
        </label>
        <button className="rounded border border-neutral-700 px-1.5" onClick={() => setEnd(time.toFixed(3))}>
          = playhead
        </button>
        <button className="rounded border border-neutral-700 px-1.5" onClick={() => onSeek(+start)}>
          ▶ go
        </button>
      </div>
      {bad && <div className="text-xs text-red-400">End must be after start.</div>}
      <div className="flex gap-2">
        <button
          data-testid="caption-apply"
          disabled={bad}
          className="rounded bg-neutral-200 px-2 py-1 font-medium text-neutral-900 disabled:opacity-40"
          onClick={() => onChange({ text, start: +(+start).toFixed(3), end: +(+end).toFixed(3), deleted: false })}
        >
          Apply
        </button>
        {cap.deleted ? (
          <button className="rounded border border-neutral-700 px-2 py-1" onClick={() => onChange({ deleted: false })}>
            Restore
          </button>
        ) : (
          <button className="rounded border border-red-900 px-2 py-1 text-red-300" onClick={() => onChange({ deleted: true })}>
            Delete caption
          </button>
        )}
      </div>
    </div>
  );
}
