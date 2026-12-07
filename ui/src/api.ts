// Typed client for the local ReelForge API (same origin, 127.0.0.1 only).

export type StageStatus = "pending" | "running" | "done" | "skipped" | "failed" | "cancelled";
export type JobStatus = "queued" | "running" | "done" | "failed" | "cancelled";

export interface ApiErrorBody {
  code: string;
  message: string;
  fix: string;
}

export interface StageState {
  status: StageStatus;
  seconds: number;
  summary: string;
  confidence: number | null;
  error?: ApiErrorBody;
  started?: number;
}

export interface Job {
  id: string;
  created: number;
  started: number | null;
  finished: number | null;
  status: JobStatus;
  source: string;
  reel_id: string | null;
  out_dir: string | null;
  title: string | null;
  duration: number | null;
  device: string | null;
  error: ApiErrorBody | null;
  stages: Record<string, StageState>;
  options: {
    mode: string;
    inpaint: boolean | null;
    motion: boolean | null;
    apply_motion: boolean | null;
    text_layers?: boolean | null;
  };
  has_thumb: boolean;
  progress?: Record<string, { progress: number; message: string }>;
  files?: Record<string, boolean>;
  report?: {
    reconstructed: { layer: string; how: string; reliability: string }[];
    not_reconstructed: string[];
    cut_beat_summary: string | null;
    premiere_import: string[];
    filmcraft_import?: string[];
    filmcraft_status?: FilmCraftStatus | null;
    capcut?: CapCutStatus | null;
    timeline_notes: string[];
    layers?: LayersSummary | null;
  };
}

export interface BBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface TextLayerSummary {
  id: string;
  text: string;
  start: number;
  end: number;
  font: string;
  font_match: number;
  source: string;
  alternatives: string[];
  size: number;
  align: "left" | "center" | "right";
  fill: string;
  stroke: string | null;
  stroke_width: number;
  shadow: string | null;
  shadow_distance: number;
  shadow_angle: number;
  background: string | null;
  background_padding: number;
  animation: string;
  keys: number;
  position: [number, number];
  confidence: number;
}

export interface LayersSummary {
  text: TextLayerSummary[];
  overlays: { id: string; kind: string; start: number; end: number; image: string; bbox: BBox; confidence: number }[];
  regions: {
    id: string;
    kind: string;
    shape: string;
    start: number;
    end: number;
    bbox: BBox;
    corner_radius: number;
    confidence: number;
    detail: string;
  }[];
  effects: { kind: string; start: number; end: number; confidence: number; detail: string }[];
}

export interface FilmCraftStatus {
  ok: boolean;
  reason?: string;
  filmcraft?: string;
  linked_media?: number;
  offline_media?: string[];
  warnings?: string[];
  v1_clips?: number;
  transitions?: number;
  caption_tracks?: Record<string, number>;
  text_layers?: number;
  overlays?: number;
  insets?: number;
  keyframes?: number;
  fonts?: Record<string, string>;
}

export interface Health {
  version: string;
  device: { kind: string; name: string; vram_gb: number };
  has_gpu: boolean;
  premiere: string[];
  filmcraft?: string | null;
  capcut?: boolean;
  stages: { key: string; label: string }[];
  out_root: string;
}

export interface LogRow {
  seq: number;
  ts: number;
  level: string;
  message: string;
}

// ---- review payload (subset of analysis models / Timeline)

export interface Boundary {
  frame: number;
  time: number;
  type: "hard" | "gradual";
  confidence: number;
  start_frame: number;
  end_frame: number;
  sources: string[];
}

export interface TextEvent {
  id: string;
  text: string;
  start: number;
  end: number;
  bbox: { x: number; y: number; w: number; h: number };
  color: string;
  font_px: number;
  kind: "caption" | "persistent";
  confidence: number;
}

export interface Caption {
  id: string;
  start: number;
  end: number;
  text: string;
}

export interface Word {
  start: number;
  end: number;
  text: string;
  probability: number;
}

export interface Corrections {
  removed_cuts: number[];
  added_cuts: number[];
  caption_edits: { id: string; text?: string | null; start?: number | null; end?: number | null; deleted?: boolean }[];
  added_captions: { id: string; text: string; start: number; end: number }[];
}

export interface Review {
  timeline: {
    rate: { num: number; den: number };
    duration: number;
    width: number;
    height: number;
    captions: Record<string, Caption[]>;
    video_tracks: { name: string; clips: { name: string; start: number; end: number }[] }[];
  };
  cuts: { boundaries: Boundary[]; accepted_threshold: number; frame_count: number } | null;
  beats: { beats: number[]; downbeats: number[]; bpm: number; engine: string; confidence: number } | null;
  ocr: { events: TextEvent[]; engine: string } | null;
  transcript: { segments: { words: Word[] }[]; language: string } | null;
  probe: { fps_num: number; fps_den: number; duration: number; width: number; height: number };
  corrections: Corrections;
  files: Record<string, boolean>;
}

export class ApiError extends Error {
  body: ApiErrorBody;
  constructor(body: ApiErrorBody) {
    super(body.message);
    this.body = body;
  }
}

// ---- engine address
// The local UI (served by `reelforge ui`) talks to its own origin. The hosted build (Vercel, VITE_HOSTED=1) is a
// static site that talks to the ReelForge engine running on the user's own computer.
export const HOSTED = import.meta.env.VITE_HOSTED === "1";
export const DEFAULT_ENGINE = "http://127.0.0.1:8765";
export const REPO_URL: string = import.meta.env.VITE_REPO_URL || "";
const ENGINE_KEY = "reelforge.engine";

export function engineUrl(): string {
  if (!HOSTED) return "";
  return (localStorage.getItem(ENGINE_KEY) || DEFAULT_ENGINE).trim().replace(/\/+$/, "");
}

export function setEngineUrl(url: string): void {
  const v = url.trim().replace(/\/+$/, "");
  if (!v || v === DEFAULT_ENGINE) localStorage.removeItem(ENGINE_KEY);
  else localStorage.setItem(ENGINE_KEY, v);
}

const u = (path: string) => engineUrl() + path;

// Every call carries this header. The engine refuses state-changing requests without it; because it is a custom
// header, browsers must ask the engine first (CORS preflight), so other websites cannot drive your local engine.
const rf = (path: string, init: RequestInit = {}) =>
  fetch(u(path), { ...init, headers: { ...(init.headers as Record<string, string> | undefined), "X-ReelForge": "1" } });

async function handle<T>(r: Response): Promise<T> {
  if (r.ok) return (await r.json()) as T;
  let body: ApiErrorBody = { code: `http_${r.status}`, message: `${r.status} ${r.statusText}`, fix: "" };
  try {
    const j = await r.json();
    if (j.error) body = j.error;
    else if (j.detail) body = { code: `http_${r.status}`, message: String(j.detail), fix: "" };
  } catch {
    /* not json */
  }
  throw new ApiError(body);
}

export const api = {
  health: () => rf("/api/health").then((r) => handle<Health>(r)),
  jobs: () => rf("/api/jobs").then((r) => handle<Job[]>(r)),
  job: (id: string) => rf(`/api/jobs/${id}`).then((r) => handle<Job>(r)),
  logs: (id: string) => rf(`/api/jobs/${id}/logs`).then((r) => handle<LogRow[]>(r)),
  create: (form: FormData) => rf("/api/jobs", { method: "POST", body: form }).then((r) => handle<{ id: string }>(r)),
  cancel: (id: string) => rf(`/api/jobs/${id}/cancel`, { method: "POST" }).then((r) => handle<{ ok: boolean }>(r)),
  remove: (id: string) => rf(`/api/jobs/${id}`, { method: "DELETE" }).then((r) => handle<{ ok: boolean }>(r)),
  openFolder: (id: string) =>
    rf(`/api/jobs/${id}/open-folder`, { method: "POST" }).then((r) => handle<{ ok: boolean }>(r)),
  openCapcut: (id: string) =>
    rf(`/api/jobs/${id}/open-capcut`, { method: "POST" }).then((r) => handle<{ ok: boolean; draft: string }>(r)),
  openFilmcraft: (id: string) =>
    rf(`/api/jobs/${id}/open-filmcraft`, { method: "POST" }).then((r) => handle<{ ok: boolean }>(r)),
  review: (id: string) => rf(`/api/jobs/${id}/review`).then((r) => handle<Review>(r)),
  saveCorrections: (id: string, c: Corrections) =>
    rf(`/api/jobs/${id}/corrections`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(c),
    }).then((r) => handle<{ ok: boolean }>(r)),
  regenerate: (id: string) =>
    rf(`/api/jobs/${id}/regenerate`, { method: "POST" }).then((r) =>
      handle<{ ok: boolean; seconds: number; cut_beat_summary: string | null; labels: string }>(r),
    ),
  fileUrl: (id: string, kind: string, download = false) =>
    u(`/api/jobs/${id}/file/${kind}${download ? "?download=true" : ""}`),
  eventsUrl: (id: string) => u(`/api/jobs/${id}/events`),
  layerUrl: (id: string, name: string) => u(`/api/jobs/${id}/layer/${name}`),
};

export function fmtTime(s: number | null | undefined): string {
  if (s == null || !isFinite(s)) return "-";
  const m = Math.floor(s / 60);
  const sec = s - m * 60;
  return `${m}:${sec.toFixed(2).padStart(5, "0")}`;
}

export function fmtDate(ts: number | null | undefined): string {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleString();
}

export interface CapCutStatus {
  ok: boolean;
  reason?: string;
  name?: string;
  installed?: string;
  v1_clips?: number;
  transitions?: number;
  text_layers?: number;
  keyframes?: number;
  overlays?: number;
  insets?: number;
  audio_tracks?: number;
  warnings?: string[];
  steps?: string[];
}
