# ReelForge

Turn a reel you have already downloaded (an `.mp4`, `.mov`, `.mkv` or `.webm` file) into an **editable
[FilmCraft](https://github.com/storytold/filmcraft) project** (`.fcproj`), **CapCut desktop draft and Adobe Premiere Pro
sequence**: shots split at the detected cuts, transitions, separated music and vocal stems, beat
markers, captions and a transcript, and the reel's layers rebuilt: **on-screen text as editable text layers** in
the matched font, colours, outline, shadow and box, with its animation keyframed; stickers and logos as cut-out
overlays; picture-in-picture insets as masked clips; freeze frames and flashes as markers. Everything runs locally on your machine. ReelForge does not download anything
from Instagram: you give it the video file.

A reel is one flattened video with one mixed audio track. ReelForge does not recover the creator's project. It
*reconstructs* the structure by analysis, and every layer comes with a confidence score. `report.md` explains what
was rebuilt, how, and how far to trust it.

## What you get

`out/<reel_id>/` contains:

| Path | What |
|---|---|
| `exports/timeline.fcproj` | **FilmCraft project**, built and checked by FilmCraft's own engine (`filmcraft-cli`). Same tracks as below, plus the rebuilt layers: one editable text layer per on-screen text ("Text N" tracks), "Overlay" (stickers/logos) and "Inset video (masked)". A "Speech transcript" caption track, and any on-screen text that could not be rebuilt on a hidden caption track for reference. Written when FilmCraft is installed; `exports/filmcraft_import.json` records what FilmCraft reported. |
| `exports/capcut/<name>/` | **CapCut desktop draft** (also zipped as `exports/capcut_draft.zip`). Listed in CapCut's Projects automatically when CapCut desktop is installed. Same edit: shots on the main track with transitions, the original reel on a hidden reference track, "Inset video (masked)", "Overlay" and "Text" tracks, music / vocals / original audio. Text layers carry the matched font file, colours, outline, shadow, box, spacing and keyframes. `exports/capcut_import.json` records what was written. |
| `exports/timeline.xml` | **Premiere Pro sequence** (FCP7 XML). V1 = shots, V2 = disabled full-reel reference, A1 = music, A2 = vocals, A3 = disabled original audio. Clips are named `S03 \| hard \| 0.97 \| TN+SD` (shot, boundary type, confidence, detectors) and coloured by confidence. |
| `exports/timeline_otio.xml` | Same sequence, written by OpenTimelineIO's FCP7 adapter. Use it if `timeline.xml` fails to import. |
| `exports/captions.srt` | On-screen text found by OCR, as captions |
| `exports/captions_not_rebuilt.srt` | The on-screen text that was *not* rebuilt as a text layer (it stays in the picture) |
| `exports/layers/` | Overlay cut-outs (`overlay_NN.png`, full-frame with transparency) |
| `exports/transcript.srt` | Speech-to-text (Whisper) captions |
| `exports/text_events.json` | Every on-screen text: position, size, colour, timing, confidence |
| `exports/beats.csv` | Beats and downbeats |
| `exports/timeline.otio`, `timeline.fcpxml` | OpenTimelineIO and Final Cut / DaVinci Resolve versions |
| `stems/` | `vocals.wav`, `music.wav`, `drums.wav`, `bass.wav`, `other.wav` (Demucs htdemucs) |
| `media/source.mp4` | The reel itself, plus `clean.mp4`: the footage with the rebuilt text and overlays painted out, so V1 shows them only once |
| `report.md` / `report.json` | Per-stage results, runtime and confidence; cuts vs beats; what was *not* reconstructed |

The sequence also carries markers: beats and downbeats, possible cuts the detectors disagreed on, on-screen text
(name = the text, comment = position, size and colour), and zoom/pan.

## Install

### Windows

```powershell
.\setup.ps1            # asks before each system-wide install
.\setup.ps1 -Yes       # no prompts
.\setup.ps1 -WithInpaint   # also caption removal (ProPainter, ~0.2 GB, non-commercial licence)
```

### macOS / Linux

```bash
./setup.sh [--yes] [--with-inpaint] [--skip-models]
```

Setup is safe to re-run. It:
1. Installs uv, ffmpeg, git and Node LTS if they are missing (Windows: winget; macOS: brew; Linux: apt). It asks
   first unless you pass `-Yes`.
2. Installs Python 3.11 and the pinned environment from `uv.lock`, with CUDA 12.8 PyTorch on Windows and Linux.
3. Builds the web UI.
4. Prints the model download size (about 5 GB, mostly Whisper) and fetches the models into
   `%LOCALAPPDATA%\reelforge\models` (`~/.cache/reelforge/models` on Linux/macOS; set `REELFORGE_HOME` to move it).
5. Runs `reelforge doctor`.

It **never installs GPU drivers or the CUDA toolkit**. An NVIDIA GPU only needs a recent driver. Without a GPU,
everything runs on the CPU, more slowly.

Editable text layers need fonts to identify. `fonts install` does three things, once:

1. Downloads about 60 free (SIL Open Font License) families that reels use most (Montserrat, Poppins, Anton,
   Bebas Neue, Inter, …) and installs them for your Windows user only (no admin rights).
2. Downloads the **whole Google Fonts library** (about 1,300 families, 5,300 faces, ~730 MB) into ReelForge's
   own folder. These are only compared against; a font a reel actually uses is installed for your user when it
   is matched, so FilmCraft can draw it.
3. Builds a glyph index of every candidate face (Google Fonts, the library, the fonts on this PC and your own),
   so each text can be screened against all of them in about a second.

```bash
uv run reelforge fonts install     # resumable; also: fonts status, fonts uninstall (removes only ReelForge's fonts)
uv run reelforge fonts install --no-google   # only the 60-family library
```

Have the exact fonts of a creator (paid fonts, your brand fonts)? Put the `.ttf` / `.otf` files in the custom
fonts folder that `fonts status` prints (`%LOCALAPPDATA%
eelforge\modelsonts\custom`). They are tried
alongside everything else and the index is rebuilt automatically on the next run.

Check the install at any time:

```bash
uv run reelforge doctor
```

## Use

### Quickest way (Windows)

- **Drag your downloaded reel(s) onto `Drop videos here.cmd`.** You can drop several files or a whole folder. Each
  video is processed, and the output folder opens when it is done. Results go to `out/` next to the script.
- **Double-click `ReelForge UI.cmd`** to open the web interface in your browser (close the black window to stop it).

### Web app (hosted)

**https://reelforge-hq.vercel.app** is the same interface, hosted on Vercel. It is only a front end: the
analysis still runs on your computer.
1. Start the engine on your PC: double-click `ReelForge UI.cmd` (or `uv run reelforge ui --no-browser`). Keep that
   window open.
2. Open the web app in Chrome, Edge or Firefox. When the browser asks whether the site may access devices on your
   local network, allow it: that is the engine on your own computer. The header turns to "engine connected".
3. Use it as below. Videos and results never leave your machine.

The engine only accepts that exact site and its own local UI. Other websites, and Vercel preview URLs, are refused
(see `src/reelforge/api/security.py`; extra origins can be allowed with `REELFORGE_ALLOWED_ORIGINS`). Safari cannot
reach local apps from a secure site, so use the local UI there. Pushing to `main` on GitHub redeploys the web app;
build it locally with `cd ui && npm run build:hosted`.

### Web UI (local)

```bash
uv run reelforge ui            # opens http://127.0.0.1:8765
```

1. Drop your downloaded video, or paste its path on disk (Explorer's "Copy as path" works, quotes included). Pick
   fast or full mode and press **Start**. Progress shows per stage, with a live log.
2. When the job is done, click **Review** to compare the result with the reel:
   - stems, with solo and mute;
   - cut, beat, text and word lanes;
   - delete, restore or add cuts;
   - edit or add captions.
3. Press **Save & regenerate** to rewrite the XML and SRTs from your corrections. The analysis is not re-run.
   Corrections are also saved as evaluation labels in `eval/labels/`. Running the same video again reuses its
   output folder and keeps your corrections.

### Command line

```bash
uv run reelforge run "C:\Users\you\Downloads\reel.mp4"
uv run reelforge run reel1.mp4 reel2.mov --mode fast      # several files
uv run reelforge run "D:\reels"                          # every video in a folder (keeps going if one fails)
uv run reelforge run my_clip.mp4 --apply-motion --open
uv run reelforge regenerate out/<reel_id>          # after editing out/<reel_id>/corrections.json
uv run reelforge models list | download
```

| Option | Meaning |
|---|---|
| `--mode full` (default) | Whisper large-v3, OCR at 5 fps, Demucs with shift averaging, zoom/pan estimate |
| `--mode fast` | Whisper large-v3-turbo, OCR at 2 fps, no zoom/pan (about half the time) |
| `--text-layers / --no-text-layers` | Rebuild on-screen text as editable text layers (on by default) |
| `--inpaint / --no-inpaint` | Paint the rebuilt text and overlays out of the footage (`media/clean.mp4`, ProPainter). Default: on whenever something was rebuilt (both modes), a GPU is present and ProPainter is installed. It is the slowest stage (several minutes per reel) |
| `--motion / --no-motion` | Estimate zoom/pan per shot (on by default in full mode) |
| `--apply-motion` | Also write the zoom/pan as Scale/Position keyframes in the XML (experimental) |

## Open the result in FilmCraft

1. In the web UI, press **Open in FilmCraft**: it starts FilmCraft with the project loaded. Or, in FilmCraft,
   **File → Open Project…** → `exports/timeline.fcproj`.
2. The sequence has V1 shots (with the transitions over the cuts, on the cleaned footage), V2 reference (disabled),
   then the rebuilt layers: "Inset video (masked)", "Overlay" and one "Text N" track per text layer. Select a text
   clip to edit its words, font, colours, outline, shadow or box in the inspector; its position, scale and opacity
   keyframes reproduce the reel's animation. A1 music, A2 vocals, A3 original audio (disabled), and beat, text,
   zoom, layer and effect markers.
3. Media is linked by absolute path to the reel's `media/` and `stems/` folders. If you move the output folder,
   relink in FilmCraft.

ReelForge looks for `filmcraft-cli` on `PATH`, in `C:\Program Files\ArtCraft\FilmCraft\`, or at
`REELFORGE_FILMCRAFT_CLI`. Without FilmCraft, everything else is still written, and FilmCraft can import
`exports/timeline.xml` directly. Review → **Save & regenerate** rebuilds the `.fcproj` too.

## Open the result in CapCut

1. Open CapCut desktop: the reel is listed under **Projects** as "ReelForge <reel>" (restart CapCut if it was open
   while the job finished). In the web UI, **Open in CapCut** puts it there again and starts CapCut;
   `reelforge capcut out/<reel_id>` does the same from the command line.
2. The main track holds the shots, cut at the detected edits with the transitions over them. Above it, the original
   reel sits on a hidden track (click its eye to compare), then "Inset video (masked)", "Overlay" and "Text" tracks,
   and the music, vocal and original audio tracks (the original at volume 0 when the stems are there).
3. Click a text clip to edit it. Its font (the matched font file), colour, outline, shadow, background, letter and line
   spacing are set, and its position, scale, rotation and opacity keyframes reproduce the reel's animation.
4. On another computer, unzip `exports/capcut_draft.zip` into CapCut's drafts folder (Windows:
   `%LOCALAPPDATA%\CapCut\User Data\Projects\com.lveditor.draft`, macOS:
   `~/Movies/CapCut/User Data/Projects/com.lveditor.draft`). Media is linked by absolute path: relink if it moved.

Text size and spacing units were measured against CapCut 9.9's own renderer. Set `REELFORGE_CAPCUT_INSTALL=0` to
write the draft without listing it in CapCut.

## Open the result in Premiere Pro

1. **File → Import…** → `exports/timeline.xml`. A bin with the sequence and its media appears.
2. Open the sequence. The tracks are V1 shots, V2 reference (disabled), A1 music, A2 vocals and A3 original audio
   (disabled).
3. Captions: **File → Import…** → `exports/captions.srt` (and `transcript.srt`), then drag each one onto the
   sequence to make a caption track. FCP7 XML cannot carry styled titles, so the editable, styled text layers are
   in the FilmCraft project only. In Premiere, the `Text:` markers carry each text's position, size, colour and
   matched font, so you can restyle the captions to match.
4. If media shows as offline, right-click → **Link Media** and point it at the reel's `media/` and `stems/` folders.
5. If `timeline.xml` fails to import, try `exports/timeline_otio.xml`.

DaVinci Resolve and Final Cut Pro can import `exports/timeline.fcpxml` instead. In that version every transition
becomes a Cross Dissolve (dips to black or white are not kept).

## How it works

| Layer | Method | Confidence comes from |
|---|---|---|
| Cuts | TransNetV2, cross-checked by PySceneDetect; cuts refined to the exact frame | Model score, and whether both detectors agree. Cuts only one detector found become "Possible cut" markers. |
| Transitions | Frame-blend fit and luminance analysis over each gradual boundary → dissolve / dip to black / dip to white | How well the blend fits |
| Stems | Demucs htdemucs | Not measurable without the original multitrack; the report gives vocal activity instead |
| Beats | beat_this (CPJKU); librosa fallback | Beat activation at each beat, and tempo stability |
| Speech | faster-whisper on the vocals stem, with word timestamps | Word probabilities |
| On-screen text | PaddleOCR (EasyOCR fallback). Text is tracked across frames, start/end are refined to the frame by pixel change, and colour is measured. | OCR score and number of frames seen |
| Text styles | Each text's glyphs are measured on the frames where it is at rest (its own OCR time window: the next word of a one-word-at-a-time caption is not mistaken for it). Every indexed face (Google Fonts, the library, this PC's fonts, your custom folder) is screened, the closest 40 plus their families are re-rendered exactly (size, letter spacing, kerning, sub-pixel position, blur) and checked against the pixels; spellings come from the OCR and the transcript ("forthe" is drawn as "for the"). Words of one caption track (same colour and size) are fitted jointly to one font. Family, weight, size, line spacing and letter spacing come from the best fit. Fill, outline, shadow (offset by a correlation fit) and box are measured on the pixels around the glyphs. Animations are tracked frame by frame, then reduced to the fewest keyframes that reproduce them. | Glyph overlap (IoU) of the best font; texts below 45% stay in the picture and get a marker instead |
| Zoom/pan | ORB features + RANSAC similarity fit, every frame against an anchor frame; keyframes where the motion changes | Inlier ratio and residual |
| Overlays | Pixels that stay put while the footage behind them changes across shots → cut out with transparency | How static they are, and how much the background changed |
| Insets (PiP) | Rectangles/ellipses on persistent edges that have a uniform frame or move on their own → masked clip | Edge persistence and border uniformity |
| Freeze frames, flashes | Runs of near-identical frames; brightness spikes. Cuts the detector placed inside them are dropped. | How still / how bright |
| Text and overlay removal | ProPainter, run at reduced resolution and composited back inside the masks only | — (check the result by eye) |

All analysis results are cached in `analysis/*.json`. Writers only read the single `Timeline` model built from
them.

## Limitations

- V1 points at the flattened reel. Effects, transitions, text and colour grading baked into those pixels stay there.
- Styled, editable Premiere titles cannot be written in FCP7 XML: editable text layers are in the FilmCraft project
  and the CapCut draft.
- Fonts are matched against Google Fonts, the free font library, the fonts on this PC and your custom folder. A
  paid font that is in none of them (e.g. Helvetica, Proxima Nova, the platform's own caption font) gets the
  closest face available (Helvetica captions come back as Inter Tight / Arial); the report lists the
  alternatives. Small text (under ~45 px) can come back one weight off, and text under 18 px is only rebuilt on
  a very strong match.
- Script / handwritten fonts with thin, overlapping strokes are identified less reliably than sans and serif
  faces. A caption block whose lines use different fonts is split into one layer per line; a font change inside
  one line is not split.
- A caption word too faint to measure (white on a bright sky) takes the look of its caption track if it was
  spoken (transcript); its own animation is not measured.
- Text opacity is measured against the background around it, so fades are approximate. Gradient fills, per-word
  colours and per-letter animation are not rebuilt.
- An overlay is only found if the footage behind it changes (at least two different shots).
- Speed ramps, colour grades, blur and other filters are not reconstructed.
- Sound effects stay inside the music or vocals stem.
- Whisper has no "Hinglish" language: mixed Hindi/English comes back in Devanagari or romanised form. The report
  shows the detected language and its probability.
- beat_this's best checkpoint (`final0`, 81 MB) is downloaded from the authors' university server, which can be very
  slow. Until it is cached, the small checkpoint (`small0`) is used and the report says so. The download resumes;
  re-run `reelforge models download` to continue it.
- 6 GB GPUs: the models run one at a time and free GPU memory between stages. Inpainting long reels takes several
  minutes.

## Development

```bash
uv run pytest -m "not slow"       # fast unit tests (synthetic clips made with ffmpeg)
uv run pytest -m slow             # needs model weights / GPU
cd ui && npm run dev              # UI dev server (proxies /api to :8765)
cd ui && npm run test:e2e         # Playwright: submit → review → edit → regenerate
uv run python scripts/eval.py --labels eval/labels   # cut F1, beat F-measure, caption CER on your labelled reels
```

Dependencies are pinned in `pyproject.toml` and `uv.lock`.

## Licences and use

ReelForge's own code is for personal use. Third-party models keep their licences:
- **ProPainter** (`--inpaint`): NTU S-Lab License 1.0, **non-commercial use only**.
- Demucs: MIT.
- Whisper: MIT.
- TransNetV2: MIT.
- beat_this: MIT.
- PaddleOCR: Apache-2.0.
- EasyOCR: Apache-2.0.

Only analyse reels you have the right to use.
