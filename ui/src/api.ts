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
  options: { mode: string; inpaint: boolean; browser: string | null; motion: boolean | null };
  has_thumb: boolean;
  progress?: Record<string, { progress: number; message: string }>;
  files?: Record<string, boolean>;
  report?: {
    reconstructed: { layer: string; how: string; reliability: string }[];
    not_reconstructed: string[];
    cut_beat_summary: string | null;
    premiere_import: string[];
    timeline_notes: string[];
  };
}

export interface Health {
  version: string;
  device: { kind: string; name: string; vram_gb: number };
  has_gpu: boolean;
  premiere: string[];
  stages: { key: string; label: string }[];
  out_root: string;
  browsers: string[];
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
  health: () => fetch("/api/health").then((r) => handle<Health>(r)),
  jobs: () => fetch("/api/jobs").then((r) => handle<Job[]>(r)),
  job: (id: string) => fetch(`/api/jobs/${id}`).then((r) => handle<Job>(r)),
  logs: (id: string) => fetch(`/api/jobs/${id}/logs`).then((r) => handle<LogRow[]>(r)),
  create: (form: FormData) => fetch("/api/jobs", { method: "POST", body: form }).then((r) => handle<{ id: string }>(r)),
  cancel: (id: string) => fetch(`/api/jobs/${id}/cancel`, { method: "POST" }).then((r) => handle<{ ok: boolean }>(r)),
  remove: (id: string) => fetch(`/api/jobs/${id}`, { method: "DELETE" }).then((r) => handle<{ ok: boolean }>(r)),
  openFolder: (id: string) =>
    fetch(`/api/jobs/${id}/open-folder`, { method: "POST" }).then((r) => handle<{ ok: boolean }>(r)),
  review: (id: string) => fetch(`/api/jobs/${id}/review`).then((r) => handle<Review>(r)),
  saveCorrections: (id: string, c: Corrections) =>
    fetch(`/api/jobs/${id}/corrections`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(c),
    }).then((r) => handle<{ ok: boolean }>(r)),
  regenerate: (id: string) =>
    fetch(`/api/jobs/${id}/regenerate`, { method: "POST" }).then((r) =>
      handle<{ ok: boolean; seconds: number; cut_beat_summary: string | null; labels: string }>(r),
    ),
  fileUrl: (id: string, kind: string, download = false) =>
    `/api/jobs/${id}/file/${kind}${download ? "?download=true" : ""}`,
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
