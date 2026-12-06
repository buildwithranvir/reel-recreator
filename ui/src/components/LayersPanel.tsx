import { useState } from "react";
import { api, fmtTime, type LayersSummary, type TextLayerSummary } from "../api";

// The rebuilt layers of a finished job: editable text (shown in its own font and colours when that font is
// installed here), overlay cut-outs, masked insets and effects, each on a mini timeline of the reel.

type Tab = "text" | "overlays" | "regions" | "effects";

export default function LayersPanel({ jobId, layers, duration }: { jobId: string; layers: LayersSummary; duration: number }) {
  const counts: Record<Tab, number> = {
    text: layers.text.length,
    overlays: layers.overlays.length,
    regions: layers.regions.length,
    effects: layers.effects.length,
  };
  const first = (Object.keys(counts) as Tab[]).find((k) => counts[k] > 0) ?? "text";
  const [tab, setTab] = useState<Tab>(first);
  const label: Record<Tab, string> = { text: "Text", overlays: "Overlays", regions: "Insets", effects: "Effects" };
  const dur = Math.max(duration, ...layers.text.map((t) => t.end), 0.001);

  return (
    <div data-testid="layers-panel" className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-1 border-b border-neutral-800/80 px-3 py-2">
        {(Object.keys(label) as Tab[]).map((k) => (
          <button
            key={k}
            data-testid={`layers-tab-${k}`}
            onClick={() => setTab(k)}
            className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
              tab === k ? "bg-neutral-800 text-white" : "text-neutral-400 hover:bg-neutral-900 hover:text-neutral-200"
            }`}
          >
            {label[k]}
            <span className={`rounded px-1 tabular-nums ${tab === k ? "bg-neutral-700 text-neutral-200" : "bg-neutral-900 text-neutral-500"}`}>
              {counts[k]}
            </span>
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 space-y-2 overflow-auto p-3">
        {tab === "text" &&
          (layers.text.length ? (
            layers.text.map((t) => <TextCard key={t.id} t={t} dur={dur} />)
          ) : (
            <Empty>No on-screen text could be rebuilt with a confident font match.</Empty>
          ))}
        {tab === "overlays" &&
          (layers.overlays.length ? (
            layers.overlays.map((o) => (
              <div key={o.id} data-testid="overlay-item" className="card flex items-center gap-3 p-3">
                <div className="checker grid h-20 w-12 shrink-0 place-items-center overflow-hidden rounded-md ring-1 ring-neutral-800">
                  <img src={api.layerUrl(jobId, o.image)} alt="" className="h-full w-full object-contain" />
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-neutral-100">{o.id}</span>
                    <span className="chip py-0.5 capitalize">{o.kind}</span>
                    <Conf v={o.confidence} />
                  </div>
                  <div className="font-mono text-[11px] text-neutral-500">exports/layers/{o.image}</div>
                  <Lane dur={dur} start={o.start} end={o.end} tone="sky" />
                </div>
              </div>
            ))
          ) : (
            <Empty>No stickers or logos found. (They need to stay put while the footage behind them changes.)</Empty>
          ))}
        {tab === "regions" &&
          (layers.regions.length ? (
            layers.regions.map((r) => (
              <div key={r.id} data-testid="region-item" className="card flex items-center gap-3 p-3">
                <div className="relative h-20 w-[45px] shrink-0 rounded-md bg-neutral-950 ring-1 ring-neutral-800">
                  <div
                    className="absolute border-2 border-violet-400/80 bg-violet-400/15"
                    style={{
                      left: `${r.bbox.x * 100}%`,
                      top: `${r.bbox.y * 100}%`,
                      width: `${r.bbox.w * 100}%`,
                      height: `${r.bbox.h * 100}%`,
                      borderRadius: r.shape === "ellipse" ? "50%" : r.shape === "rounded_rectangle" ? 4 : 1,
                    }}
                  />
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium capitalize text-neutral-100">{r.kind === "pip" ? "Picture-in-picture" : "Split screen"}</span>
                    <span className="chip py-0.5">{r.shape.replace("_", " ")} mask</span>
                    <Conf v={r.confidence} />
                  </div>
                  <div className="text-[11px] text-neutral-500">{r.detail}</div>
                  <Lane dur={dur} start={r.start} end={r.end} tone="violet" />
                </div>
              </div>
            ))
          ) : (
            <Empty>No picture-in-picture or split-screen regions.</Empty>
          ))}
        {tab === "effects" &&
          (layers.effects.length ? (
            layers.effects.map((e, i) => (
              <div key={i} data-testid="effect-item" className="card flex items-center gap-3 p-3">
                <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-lg text-base ${e.kind === "flash" ? "bg-amber-400/15 text-amber-300" : "bg-sky-400/15 text-sky-300"}`}>
                  {e.kind === "flash" ? "✦" : "❚❚"}
                </span>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium capitalize text-neutral-100">{e.kind === "freeze" ? "Freeze frame" : e.kind}</span>
                    <span className="text-xs tabular-nums text-neutral-500">
                      {fmtTime(e.start)} – {fmtTime(e.end)} · {(e.end - e.start).toFixed(2)} s
                    </span>
                    <Conf v={e.confidence} />
                  </div>
                  <div className="text-[11px] text-neutral-500">{e.detail} · marker in the timeline</div>
                  <Lane dur={dur} start={e.start} end={e.end} tone="amber" />
                </div>
              </div>
            ))
          ) : (
            <Empty>No freeze frames or flashes.</Empty>
          ))}
      </div>
    </div>
  );
}

function TextCard({ t, dur }: { t: TextLayerSummary; dur: number }) {
  const family = t.font.replace(/ (Thin|ExtraLight|Light|Regular|Medium|SemiBold|Bold|ExtraBold|Black)$/, "");
  const weight = { Thin: 100, ExtraLight: 200, Light: 300, Regular: 400, Medium: 500, SemiBold: 600, Bold: 700, ExtraBold: 800, Black: 900 }[
    t.font.split(" ").pop() ?? "Regular"
  ] ?? 400;
  const rad = ((t.shadow_angle - 90) * Math.PI) / 180;
  const k = 0.32; // preview scale
  const shadow = t.shadow
    ? `${(Math.cos(rad) * t.shadow_distance * k).toFixed(1)}px ${(Math.sin(rad) * t.shadow_distance * k).toFixed(1)}px 0 ${t.shadow}`
    : undefined;
  return (
    <div data-testid="text-layer" className="card overflow-hidden">
      <div
        className="checker flex min-h-16 items-center px-3 py-3"
        style={{ justifyContent: t.align === "left" ? "flex-start" : t.align === "right" ? "flex-end" : "center" }}
      >
        <span
          className="whitespace-pre-line leading-tight"
          style={{
            fontFamily: `"${family}", "${t.font}", system-ui`,
            fontWeight: weight,
            fontSize: Math.min(40, Math.max(14, t.size * k)),
            color: t.fill,
            textAlign: t.align,
            WebkitTextStroke: t.stroke ? `${Math.max(1, t.stroke_width * k).toFixed(1)}px ${t.stroke}` : undefined,
            paintOrder: "stroke fill",
            textShadow: shadow,
            background: t.background ?? undefined,
            padding: t.background ? `${Math.max(2, t.background_padding * k)}px` : undefined,
          }}
        >
          {t.text}
        </span>
      </div>
      <div className="space-y-2 border-t border-neutral-800 px-3 py-2.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-medium text-neutral-100">{t.font}</span>
          <span className="text-neutral-500">{t.size.toFixed(0)} px · {t.align}</span>
          <span className={`chip py-0.5 ${t.font_match >= 0.75 ? "text-emerald-300" : t.font_match >= 0.55 ? "text-amber-300" : "text-red-300"}`} title={t.alternatives.length ? `Alternatives: ${t.alternatives.join(", ")}` : undefined}>
            match {(t.font_match * 100).toFixed(0)}%
          </span>
          {t.keys > 0 ? (
            <span className="chip border-ember-500/30 py-0.5 text-ember-300">
              {t.animation} · {t.keys} keys
            </span>
          ) : (
            <span className="chip py-0.5">static</span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[11px] text-neutral-400">
          <Swatch label="Fill" c={t.fill} />
          {t.stroke && <Swatch label={`Outline ${t.stroke_width.toFixed(0)}px`} c={t.stroke} />}
          {t.shadow && <Swatch label={`Shadow ${t.shadow_distance.toFixed(0)}px`} c={t.shadow} />}
          {t.background && <Swatch label="Box" c={t.background} />}
          <span className="ml-auto tabular-nums text-neutral-500">
            {fmtTime(t.start)} – {fmtTime(t.end)}
          </span>
        </div>
        <Lane dur={dur} start={t.start} end={t.end} tone="ember" />
      </div>
    </div>
  );
}

function Lane({ dur, start, end, tone }: { dur: number; start: number; end: number; tone: "ember" | "sky" | "violet" | "amber" }) {
  const bg = { ember: "bg-ember-500/70", sky: "bg-sky-400/70", violet: "bg-violet-400/70", amber: "bg-amber-400/80" }[tone];
  return (
    <div className="relative h-1.5 w-full rounded-full bg-neutral-800">
      <div
        className={`absolute h-1.5 rounded-full ${bg}`}
        style={{ left: `${(start / dur) * 100}%`, width: `${Math.max(0.8, ((end - start) / dur) * 100)}%` }}
      />
    </div>
  );
}

function Swatch({ label, c }: { label: string; c: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="h-3 w-3 rounded-sm ring-1 ring-white/15" style={{ background: c }} />
      {label} <span className="font-mono text-neutral-500">{c}</span>
    </span>
  );
}

function Conf({ v }: { v: number }) {
  return (
    <span className={`text-[11px] tabular-nums ${v >= 0.8 ? "text-emerald-400" : v >= 0.5 ? "text-amber-400" : "text-red-400"}`}>
      {(v * 100).toFixed(0)}%
    </span>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="rounded-lg border border-dashed border-neutral-800 px-4 py-8 text-center text-xs text-neutral-500">{children}</div>;
}
