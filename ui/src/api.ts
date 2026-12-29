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
  kind?: "remake" | "rebuild";
  labels?: { key: string; label: string }[];
  phase?: "study" | "edit" | "render";
  edited?: boolean;
  layers_job?: string | null;
  progress?: Record<string, { progress: number; message: string }>;
  files?: Record<string, boolean>;
}

export interface Clip {
  id: string;
  name: string;
  mb: number;
  removable: boolean;
  fav: boolean;
  never: boolean;
  tags: string[];
}

export interface ClipPrefs {
  fav?: boolean;
  never?: boolean;
  tags?: string[];
}

export interface LinkItem {
  url: string;
  state: "waiting" | "getting" | "done" | "failed";
  error: string | null;
  name: string | null;
  /** which list of the Reel Editor it was pasted into */
  to?: "creators" | "reels";
}

export interface Judge {
  match: number;
  scores: Record<string, number>;
  cant: string[];
  findings: { kind: string; at: number; say: string; severity: number; fixable: boolean }[];
}

export interface Week {
  rounds: number;
  reels: number;
  gain: number;
  avg: number | null;
  was: number | null;
  lessons: number;
  liked: number;
  disliked: number;
}

/** One of your clips on a shot of the reel. start: where it begins, null: the best part. follow: the tool chose the part; at: the moment of
 * the clip for every frame of the shot, when you do in it what is done in the reel. */
export interface Slot {
  clip: string;
  start: number | null;
  seconds: number;
  follow?: boolean;
  at?: number[];
}
/** What the Recreator can be told before it makes the edit. null: as in the reel. */
export interface Ways {
  captions: boolean | null;
  effects: boolean | null;
  sound: "mine" | "reel" | "" | null;
}
export interface ReelText {
  id?: string;
  t: string;
  /** a logo, a photo or an arrow beside the text; t says what it is */
  img?: string | boolean | null;
}
export interface Wish {
  id: string;
  text: string;
  state: "waiting" | "done" | "failed";
  answer: string;
}

export interface ShotListData {
  /** pictures of the reel that could not be cut out */
  left?: string[];
  shots: { start: number; end: number }[];
  kind: { style: "plain" | "song" | null; talked: boolean | null; captions: boolean | null; music: boolean | null };
  chosen: Ways;
  slots: Record<string, { clip: string; start: number | null }>;
  pic: [number, number, number, number]; // the picture inside the video, 0..1: left, top, width, height
}

export interface Parts {
  words: { t: string; start: number }[] | null;
  sounds: string[];
}

export interface Rule {
  id: string;
  when: number;
  say: string;
}

export interface Training {
  status: "training" | "waiting" | "paused" | "idle";
  now: { reel: string; text: string; part: number } | null;
  reels: { name: string; id?: string | null; old?: boolean; state: string; first: number | null; best: number | null; passes: number; loops?: number; want?: number | null; finished?: boolean; begun?: number | null; parts: Record<string, number> | null; error: string | null; result: { score: number; when: number; has?: string[] } | null;
    verdict: { good: boolean; parts: string[]; when: number } | null }[];
  film: { title: string; tip: string; move: boolean; reels: number }[];
  week: Week;
  links: LinkItem[];
  lessons: { when: number; reel: string; text: string }[];
  clips: number;
}

export interface Plan {
  marks: { score: number; first: number; fixed: number } | null;
  has?: string[];
  shots: { i: number; start: number; end: number; option: number | null; options: string[]; reel?: boolean; tr: string | null; zoom: string; fx: string | null; speed?: string }[];
  words: { i: number; t: string; start: number; end: number; behind: boolean }[];
  texts: { id: string; t: string; img?: boolean; start: number; end: number | null }[];
  voice: boolean;
  undo: boolean;
  transitions: string[];
  effects: string[];
}

export interface ShotChange {
  i?: number;
  option?: number;
  tr?: string | null;
  zoom?: string;
  fx?: string | null;
  speed?: string;
}

export interface WordChange {
  i?: number;
  t?: string;
  spot?: number | null;
  deleted?: boolean;
}

export interface ShelfItem {
  done?: boolean; // its project was ended
  example?: boolean; // only to train on
  id: string;
  name: string;
  /** what it is called on the website it came from */
  title?: string | null;
  kind: "talking" | "extra" | null;
  seconds: number | null;
  shape: "wide" | "tall" | "square" | null;
  problem: string | null;
  ready: boolean;
  missing: boolean;
  copied: boolean;
  /** how many videos are made from it */
  used?: number;
  /** put away: not shown, still used */
  old?: boolean;
  /** its graphics were studied */
  learned?: boolean;
  /** how far Gemma's training on this video is */
  training?: { loops: number; want: number | null; finished: boolean; mark: number | null; begun: number | null; moments: number } | null;
  style?: Style | null;
}

export interface Brand {
  name: string;
  handle: string;
  accent: string;
  mode: "light" | "dark";
  ending: string;
  words: string[];
  logos: { light: number; dark: number };
}

/** The AI models on this computer and their size in GB; null: not there. */
export interface Helpers {
  gemma: number | null;
  qwen: number | null;
  whisper: number | null;
}

/** One piece of work that runs at this moment. Times are seconds since 1970. */
export interface LiveJob {
  id: string;
  title: string;
  since: number | null;
  what: string;
  about: string;
  detail: string;
  /** which AI or program does it */
  by: string;
  at: number | null;
  n: number | null;
  of: number | null;
  /** 0 to 1; null: it cannot be told */
  done: number | null;
  part: string;
  /** training: the reel or YouTube video it learns from */
  source: string;
  /** every graphic of the video and how far it is */
  pieces: { state: "waiting" | "making" | "done" | "empty"; text: string }[];
  video: string | null;
  /** started outside the app */
  outside: boolean;
}
/** How far one of the two trainings is. left: seconds, or null while new videos are still looked at. */
export interface TrainingRun {
  who: "gemma" | "copier";
  state: "running" | "waiting" | "paused" | "finished";
  done: number;
  of: number;
  ready: number;
  all: number;
  left: number | null;
}

export interface Going {
  training?: TrainingRun[];
  at: number;
  jobs: LiveJob[];
  feed: { what: string; about: string | null; result: string | null; at: number; took: number; by: string | null; graphic: number | null; source: string | null; from: string }[];
  practice: "on" | "off" | "waits" | "starts" | "finished";
  /** null: the program that runs the AI does not answer */
  models: { name: string; gb: number; card: number }[] | null;
  card: { busy: number; used: number; room: number; heat: number } | null;
}

export type Shelf = "clips" | "creators" | "reels";
export interface Director {
  clips: ShelfItem[];
  creators: ShelfItem[];
  /** upright and short: upright videos follow them */
  reels: ShelfItem[];
  links: LinkItem[];
  brand: Brand;
  /** something was put away */
  fresh?: boolean;
  videos: MadeVideo[];
  learning: Learning;
  /** work that was started outside the app and runs now */
  outside?: string[];
}

/** What the tool has learned so far, and what it trains on right now. */
export interface Learning {
  on: boolean;
  working: boolean;
  /** everything it was given has had its loops: it stopped by itself */
  finished?: boolean;
  waiting: boolean;
  now: { what?: string; about?: string; detail?: string };
  practised: number;
  videos: number;
  good: number;
  studied: number;
  reels: number;
  notes: { full: string[]; beside: string[]; tall_full: string[]; tall_beside: string[] };
  mistakes: { do: string; n: number }[];
  wishes: string[];
  before: number | null;
  after: number | null;
  train?: Schooling;
}

/** Its training against the videos the user likes: it designs their moments itself and is compared with them. Marks go from 0 to 10. */
export interface Schooling {
  progress?: {
    now: { what: string; title: string; why: string; step: string; done: number; left: number } | null;
    next: { what: string; title: string; minutes: number }[];
  };
  moments: number;
  rounds: number;
  sat: number;
  rules: string[];
  marks: { mark: number; kept: boolean }[];
  exams: { at: string; what: "start" | "again" | "new" | "without"; rule: string; mark: number; was: number; kept: boolean; us: number; them: number }[];
  hands: number;
  first: number | null;
  now: number | null;
  won: number;
  of: number;
  last: { mark: number; us: number; them: number; at: string } | null;
}

export interface MadeVideo {
  id: string;
  made: number;
  state: "waiting" | "working" | "done" | "stopped" | "failed";
  done: number;
  doing: string;
  name: string;
  seconds: number | null;
  raw: number | null;
  since: number | null;
  notes: string[] | null;
  error: string | null;
  graphics: number;
  broll: number | null;
  progress: Progress | null;
  /** connections to other computers open right now; null: not known */
  outside: number | null;
  /** name of the finished file: changes with every new version */
  file: string;
  shapes: VideoShape[];
  files: VideoShape[];
  /** has an animated opening or closing screen; older videos do not say */
  start?: boolean;
  beat?: boolean;
  end?: boolean;
  /** the reel it was made after */
  like?: { id: string; title: string; there: boolean } | null;
  /** how close it came: lines that say the same, and how much each copied thing looks like the original, 0 to 100 */
  /** the same for everything made from the same clips */
  set?: string;
  post?: Partial<Record<PostKind | "tags", string[]>> | null;
  copied?: { matched: number; lines: number; same: Record<string, number> } | null;
}
/** What goes when a project is done. */
export type Goes = { versions: number; bytes: number; clips: number; originals: number; drafts: string[]; exports: string[]; original_bytes: number; folders: string[]; capcut_bytes: number; finished: boolean; saved: boolean };
export type PostKind = "captions" | "titles" | "descriptions";
export type Step = "hear" | "plan" | "graphics" | "film" | "check";
export interface BoardLine { id: string; ids: string[]; text: string; clip: number; from: number; keep: boolean; wanted: boolean; why: string; at: number | null }
export interface BoardGraphic {
  /** reel: copied from the reel that is made again */
  place?: string;
  id: string;
  a: number;
  b: number;
  text: string;
  state: "waiting" | "making" | "done" | "empty" | "gone";
  leaving: boolean;
  see: string;
  note: string;
  words: Record<string, string>;
  asked?: string[];
  files: Partial<Record<VideoShape, string>>;
}
/** Everything the timeline shows. All times count from the first spoken moment, so the start screen lies before 0. */
export interface VideoBoard {
  seconds: number;
  /** seconds the finished video has before and after the speech (start and end screen); missing: none */
  lead?: Partial<Record<VideoShape, number>>;
  tail?: Partial<Record<VideoShape, number>>;
  clips: string[];
  film: { clip: number; from: number; a: number; b: number }[];
  wave: number[];
  lines: BoardLine[];
  graphics: BoardGraphic[];
  subtitles?: Partial<Record<VideoShape, { a: number; b: number; text: string; ids: string[] }[]>>;
  subtitles_on: boolean;
  broll?: { a: number; b: number; name: string }[];
  /** text that stands on the picture, as in the reel */
  texts?: { id: string; t: string; img?: string | null }[];
  requests: { id: string; text: string; state: "waiting" | "done" | "failed"; answer: string }[];
  /** v: changes so far; made: how many of them are in the finished video */
  v: number;
  made: number;
  undo: boolean;
}
export type EditOp =
  | { do: "undo" }
  | { do: "line"; id: string; keep: boolean }
  | { do: "graphic_gone"; id: string; gone: boolean }
  | { do: "graphic_ask"; id: string; text: string }
  | { do: "graphic_new"; id: string }
  | { do: "graphic_words"; id: string; words: Record<string, string> }
  | { do: "add"; line: string; text: string }
  | { do: "words"; ids: string[]; text: string }
  | { do: "subtitles"; on: boolean }
  | { do: "text"; act: "change_text"; number: number; to: string }
  | { do: "text"; act: "remove_text"; number: number }
  | { do: "text"; act: "add_text"; text: string; place: string };
/** One thing the tool did or is doing (live). */
export interface Doing {
  what: string;
  about?: string;
  detail?: string;
  result?: string;
  /** which program does it */
  by?: string;
  n?: number;
  of?: number;
  at: number;
  took: number;
  live?: boolean;
  graphic?: number;
  shape?: VideoShape;
}
/** What is being done for a video right now. Times in seconds. */
export interface Progress {
  step: Step | "";
  since: number;
  took: Partial<Record<Step, number>>;
  /** how long each finished graphic of this video took */
  each: number[];
  log: Doing[];
  raw?: number;
  cut?: number;
  shape?: VideoShape;
  clip?: { n: number; of: number; name: string };
  graphic?: { n: number; of: number; at: number; total: number; text: string; stage: string; idea: string; shape: VideoShape };
}
export type VideoShape = "wide" | "tall";

/** How a creator edits, in numbers. */
export interface Style {
  cut_every: number;
  graphic_every: number | null;
  share: { face: number; graphic: number; screen: number; footage: number };
  mode: "light" | "dark" | null;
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
/** What is asked again and again gives up after a while, so that one lost answer does not stop the page. */
const soon = (): RequestInit => ({ signal: AbortSignal.timeout(20000) });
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

export const netError = (e: unknown): ApiErrorBody =>
  e instanceof ApiError ? e.body : { code: "network", message: "Reel Recreator isn’t answering.", fix: "Double-click its icon on your desktop to start it." };

const json = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
type Ok = { ok: boolean };

export const api = {
  jobs: () => rf("/api/jobs").then((r) => handle<Job[]>(r)),
  job: (id: string) => rf(`/api/jobs/${id}`).then((r) => handle<Job>(r)),
  remake: (form: FormData) => rf("/api/remake", { method: "POST", body: form }).then((r) => handle<{ id: string }>(r)),
  adopt: (id: string) => rf(`/api/jobs/${id}/adopt`, { method: "POST" }).then((r) => handle<{ id: string }>(r)),
  cancel: (id: string) => rf(`/api/jobs/${id}/cancel`, { method: "POST" }).then((r) => handle<Ok>(r)),
  remove: (id: string) => rf(`/api/jobs/${id}`, { method: "DELETE" }).then((r) => handle<Ok>(r)),
  jobGoes: (id: string) => rf(`/api/jobs/${id}/done`, soon()).then((r) => handle<Goes>(r)),
  jobDone: (id: string, x: { save: boolean; capcut: boolean; originals: boolean; name: string }) => rf(`/api/jobs/${id}/done`, json("POST", x)).then((r) => handle<{ freed: number; left: number }>(r)),
  saveFinished: (id: string, name: string) => rf(`/api/jobs/${id}/desktop`, json("POST", { name })).then((r) => handle<{ name: string }>(r)),
  openCapcut: (id: string) => rf(`/api/jobs/${id}/open-capcut`, { method: "POST" }).then((r) => handle<Ok & { draft: string }>(r)),
  clips: () => rf("/api/clips").then((r) => handle<Clip[]>(r)),
  addClips: (form: FormData) => rf("/api/clips", { method: "POST", body: form }).then((r) => handle<{ ids: string[] }>(r)),
  clipPrefs: (id: string, p: ClipPrefs) => rf(`/api/clips/${id}/prefs`, json("POST", p)).then((r) => handle<ClipPrefs>(r)),
  judge: (name: string, good: boolean, parts: string[]) =>
    rf(`/api/training/reels/${encodeURIComponent(name)}/verdict`, json("POST", { good, parts })).then((r) => handle<{ learned: string[] }>(r)),
  addLinks: (text: string) => rf("/api/training/links", json("POST", { text })).then((r) => handle<{ added: number }>(r)),
  settings: () => rf("/api/settings").then((r) => handle<{ browser_login: boolean }>(r)),
  setSettings: (s: { browser_login: boolean }) => rf("/api/settings", json("POST", s)).then((r) => handle<{ browser_login: boolean }>(r)),
  backups: () => rf("/api/backups").then((r) => handle<{ days: { id: string; when: number }[] }>(r)),
  restore: (id: string) => rf(`/api/backups/${encodeURIComponent(id)}/restore`, { method: "POST" }).then((r) => handle<Ok>(r)),
  removeClip: (id: string) => rf(`/api/clips/${id}`, { method: "DELETE" }).then((r) => handle<Ok>(r)),
  shotList: (id: string) => rf(`/api/jobs/${id}/shotlist`).then((r) => handle<ShotListData>(r)),
  startEdit: (id: string, b: { slots: Record<string, Slot> } & Ways) =>
    rf(`/api/jobs/${id}/edit`, json("POST", b)).then((r) => handle<Ok>(r)),
  place: (id: string, shot: number, clip: string, best: boolean) =>
    rf(`/api/jobs/${id}/place?shot=${shot}&clip=${encodeURIComponent(clip)}&best=${best}`).then((r) => handle<{ seconds: number; start: number; at: number[] }>(r)),
  startLayers: (id: string, removeText: boolean) => rf(`/api/jobs/${id}/layers`, json("POST", { remove_text: removeText })).then((r) => handle<{ id: string }>(r)),
  retry: (id: string) => rf(`/api/jobs/${id}/retry`, { method: "POST" }).then((r) => handle<Ok>(r)),
  parts: (id: string) => rf(`/api/jobs/${id}/parts`).then((r) => handle<Parts>(r)),
  ask: (id: string, text: string) => rf(`/api/jobs/${id}/ask`, json("POST", { text })).then((r) => handle<{ waiting: boolean }>(r)),
  asks: (id: string) => rf(`/api/jobs/${id}/asks`).then((r) => handle<Wish[]>(r)),
  undo: (id: string) => rf(`/api/jobs/${id}/undo`, { method: "POST" }).then((r) => handle<Ok>(r)),
  pictureUrl: (id: string, picture: string) => u(`/api/jobs/${id}/picture/${picture}`),
  texts: (id: string) => rf(`/api/jobs/${id}/texts`).then((r) => handle<ReelText[]>(r)),
  saveTexts: (id: string, texts: ReelText[]) => rf(`/api/jobs/${id}/texts`, json("PUT", { texts })).then((r) => handle<Ok>(r)),
  memory: () => rf("/api/memory").then((r) => handle<Rule[]>(r)),
  forget: (id: string) => rf(`/api/memory/${id}`, { method: "DELETE" }).then((r) => handle<Ok>(r)),
  training: () => rf("/api/training").then((r) => handle<Training>(r)),
  trainingJudge: (name: string) => rf(`/api/training/judge/${encodeURIComponent(name)}`).then((r) => handle<Judge>(r)),
  trainingStill: (name: string, side: "reel" | "edit", ms: number) => u(`/api/training/still/${encodeURIComponent(name)}/${side}/${ms}`),
  jobJudge: (id: string) => rf(`/api/jobs/${id}/judge`).then((r) => handle<Judge>(r)),
  jobStill: (id: string, side: "reel" | "edit", ms: number) => u(side === "reel" ? `/api/jobs/${id}/ref/${ms}` : `/api/jobs/${id}/edit-still/${ms}`),
  trainingThumb: (name: string) => u(`/api/training/reels/${encodeURIComponent(name)}/thumb`),
  trainingVideo: (name: string, which: "reel" | "result", v = 0) => u(`/api/training/reels/${encodeURIComponent(name)}/${which}?v=${v}`),
  addTraining: (form: FormData) => rf("/api/training/reels", { method: "POST", body: form }).then((r) => handle<{ added: number }>(r)),
  removeTraining: (name: string) => rf(`/api/training/reels/${encodeURIComponent(name)}`, { method: "DELETE" }).then((r) => handle<Ok>(r)),
  pauseTraining: (on: boolean) => rf("/api/training/pause", json("POST", { on })).then((r) => handle<Ok>(r)),
  plan: (id: string) => rf(`/api/jobs/${id}/plan`).then((r) => handle<Plan>(r)),
  savePlan: (id: string, c: { shots: ShotChange[]; words: WordChange[]; texts?: ReelText[] }) => rf(`/api/jobs/${id}/plan`, json("PUT", c)).then((r) => handle<Ok>(r)),
  director: () => rf("/api/director", soon()).then((r) => handle<Director>(r)),
  directorAdd: (to: Shelf, form: FormData) => rf(`/api/director/${to}/files`, { method: "POST", body: form }).then((r) => handle<{ added: number }>(r)),
  directorChoose: (to: Shelf) => rf(`/api/director/${to}/choose`, { method: "POST" }).then((r) => handle<{ added: number }>(r)),
  directorLinks: (text: string, to: "creators" | "reels") => rf("/api/director/links", json("POST", { text, to })).then((r) => handle<{ added: number }>(r)),
  trainPicture: (which: "ours" | "theirs", at: string) => u(`/api/director/learning/${which}.jpg?t=${encodeURIComponent(at)}`),
  shutDown: () => rf("/api/shutdown", { method: "POST" }).then((r) => handle<Ok>(r)),
  live: () => rf("/api/director/live", soon()).then((r) => handle<Going>(r)),
  helpers: () => rf("/api/director/helpers").then((r) => handle<Helpers>(r)),
  beatUrl: (clips: string) => u(`/api/director/beat.wav?c=${encodeURIComponent(clips)}`),
  learnAgain: (videos: string[], loops: number | null) => rf("/api/director/learning/again", json("POST", { videos, loops })).then((r) => handle<{ videos: number }>(r)),
  trainAgain: (reels: string[], loops: number | null) => rf("/api/training/again", json("POST", { reels, loops })).then((r) => handle<{ reels: number }>(r)),
  reelFilm: (id: string) => u(`/api/director/reels/${id}/film`),
  learning: (on: boolean) => rf("/api/director/learning", json("POST", { on })).then((r) => handle<Learning>(r)),
  /** takes videos off the pages, all or some, and trains on them no more. What was learned stays. */
  putAway: (which?: { creators?: string[]; reels?: string[]; copier?: string[] }) => rf("/api/director/fresh", json("POST", { on: true, end: true, which })).then((r) => handle<{ on: boolean }>(r)),
  showAll: () => rf("/api/director/fresh", json("POST", { on: false })).then((r) => handle<{ on: boolean }>(r)),
  directorOrder: (to: Shelf, ids: string[]) => rf(`/api/director/${to}/order`, json("PUT", { ids })).then((r) => handle<Ok>(r)),
  directorKind: (id: string, kind: "talking" | "extra") => rf(`/api/director/clips/${id}/kind`, json("POST", { kind })).then((r) => handle<Ok>(r)),
  directorRemove: (from: Shelf, id: string) => rf(`/api/director/${from}/${id}`, { method: "DELETE" }).then((r) => handle<Ok>(r)),
  makeVideo: (o: { shapes: VideoShape[]; subtitles: boolean; start: boolean; end: boolean; beat: boolean; like?: string | null }) =>
    rf("/api/director/videos", json("POST", { shapes: o.shapes, subtitles: o.subtitles, start: o.start, end: o.end, beat: o.beat, like: o.like ?? null })).then((r) => handle<{ id: string }>(r)),
  videoDo: (id: string, what: "start" | "stop") => rf(`/api/director/videos/${id}/${what}`, { method: "POST" }).then((r) => handle<Ok>(r)),
  videoDesktop: (id: string, shape: VideoShape) => rf(`/api/director/videos/${id}/desktop?shape=${shape}`, { method: "POST" }).then((r) => handle<{ name: string }>(r)),
  videoCapcut: (id: string, shape: VideoShape) => rf(`/api/director/videos/${id}/capcut?shape=${shape}`, { method: "POST" }).then((r) => handle<{ name: string }>(r)),
  videoTexts: (id: string) => rf(`/api/director/videos/${id}/texts`, { method: "POST" }).then((r) => handle<Record<PostKind, string[]>>(r)),
  videoTags: (id: string, title: string) => rf(`/api/director/videos/${id}/tags`, json("POST", { title })).then((r) => handle<{ tags: string[] }>(r)),
  videoGoes: (id: string) => rf(`/api/director/videos/${id}/done`, soon()).then((r) => handle<Goes>(r)),
  videoDone: (id: string, x: { save: boolean; capcut: boolean; originals: boolean }) => rf(`/api/director/videos/${id}/done`, json("POST", x)).then((r) => handle<{ freed: number; left: number }>(r)),
  videoKeep: (id: string, others: string[]) => rf(`/api/director/videos/${id}/keep`, json("POST", { others })).then((r) => handle<{ gone: number }>(r)),
  videoName: (id: string, name: string) => rf(`/api/director/videos/${id}/name`, json("POST", { name })).then((r) => handle<Ok>(r)),
  videoRemove: (id: string) => rf(`/api/director/videos/${id}`, { method: "DELETE" }).then((r) => handle<Ok>(r)),
  videoUrl: (id: string, shape: VideoShape, save = false, file = "") => u(`/api/director/videos/${id}/${shape}.mp4?${save ? "save=true" : `f=${file}`}`),
  videoBoard: (id: string) => rf(`/api/director/videos/${id}/board`).then((r) => handle<VideoBoard>(r)),
  videoEdit: (id: string, op: EditOp) => rf(`/api/director/videos/${id}/edit`, json("POST", op)).then((r) => handle<VideoBoard>(r)),
  videoAsk: (id: string, text: string) => rf(`/api/director/videos/${id}/ask`, json("POST", { text })).then((r) => handle<VideoBoard>(r)),
  videoFrame: (id: string, clip: number, at: number) => u(`/api/director/videos/${id}/frame?clip=${clip}&at=${at}`),
  videoGraphic: (id: string, graphic: string, shape: VideoShape, file: string) => u(`/api/director/videos/${id}/graphic?id=${encodeURIComponent(graphic)}&shape=${shape}&f=${file}`),
  directorThumb: (from: Shelf, id: string) => u(`/api/director/${from}/${id}/thumb`),
  saveBrand: (b: Partial<Omit<Brand, "words">> & { words?: string }) => rf("/api/director/brand", json("PUT", b)).then((r) => handle<Brand>(r)),
  saveLogo: (which: "light" | "dark", form: FormData) => rf(`/api/director/brand/logo/${which}`, { method: "POST", body: form }).then((r) => handle<Brand>(r)),
  dropLogo: (which: "light" | "dark") => rf(`/api/director/brand/logo/${which}`, { method: "DELETE" }).then((r) => handle<Brand>(r)),
  logoUrl: (which: "light" | "dark", v: number) => u(`/api/director/brand/logo/${which}?v=${v}`),
  clipThumb: (id: string) => u(`/api/clips/${id}/thumb`),
  clipPreview: (id: string) => u(`/api/clips/${id}/preview`),
  refUrl: (id: string, ms: number) => u(`/api/jobs/${id}/ref/${ms}`),
  shotUrl: (id: string, i: number, k: number) => u(`/api/jobs/${id}/shot/${i}/${k}`),
  previewUrl: (id: string, which: "source" | "final") => u(`/api/jobs/${id}/preview/${which}`),
  fileUrl: (id: string, kind: string, download = false) => u(`/api/jobs/${id}/file/${kind}${download ? "?download=true" : ""}`),
  eventsUrl: (id: string) => u(`/api/jobs/${id}/events`),
};
