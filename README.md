# ReelForge

Turn a reel you have already downloaded (an `.mp4`, `.mov`, `.mkv` or `.webm` file) into an **editable
[FilmCraft](https://github.com/storytold/filmcraft) project** (`.fcproj`) **and Adobe Premiere Pro sequence**: shots split at the detected cuts, transitions, separated music and vocal stems, beat
markers, captions and a transcript. Everything runs locally on your machine. ReelForge does not download anything
from Instagram: you give it the video file.

A reel is one flattened video with one mixed audio track. ReelForge does not recover the creator's project. It
*reconstructs* the structure by analysis, and every layer comes with a confidence score. `report.md` explains what
was rebuilt, how, and how far to trust it.

## What you get

`out/<reel_id>/` contains:

| Path | What |
|---|---|
| `exports/timeline.fcproj` | **FilmCraft project**, built and checked by FilmCraft's own engine (`filmcraft-cli`). Same tracks as below, plus two named caption tracks: "On-screen text (OCR)" and "Speech transcript". Written when FilmCraft is installed; `exports/filmcraft_import.json` records what FilmCraft reported. |
| `exports/timeline.xml` | **Premiere Pro sequence** (FCP7 XML). V1 = shots, V2 = disabled full-reel reference, A1 = music, A2 = vocals, A3 = disabled original audio. Clips are named `S03 \| hard \| 0.97 \| TN+SD` (shot, boundary type, confidence, detectors) and coloured by confidence. |
| `exports/timeline_otio.xml` | Same sequence, written by OpenTimelineIO's FCP7 adapter. Use it if `timeline.xml` fails to import. |
| `exports/captions.srt` | On-screen text found by OCR, as captions |
| `exports/transcript.srt` | Speech-to-text (Whisper) captions |
| `exports/text_events.json` | Every on-screen text: position, size, colour, timing, confidence |
| `exports/beats.csv` | Beats and downbeats |
| `exports/timeline.otio`, `timeline.fcpxml` | OpenTimelineIO and Final Cut / DaVinci Resolve versions |
| `stems/` | `vocals.wav`, `music.wav`, `drums.wav`, `bass.wav`, `other.wav` (Demucs htdemucs) |
| `media/source.mp4` | The reel itself, plus `clean.mp4` when `--inpaint` was used |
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

**https://reelforge-mu-bice.vercel.app** is the same interface, hosted on Vercel. It is only a front end: the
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
uv run reelforge run my_clip.mp4 --inpaint --apply-motion --open
uv run reelforge regenerate out/<reel_id>          # after editing out/<reel_id>/corrections.json
uv run reelforge models list | download
```

| Option | Meaning |
|---|---|
| `--mode full` (default) | Whisper large-v3, OCR at 5 fps, Demucs with shift averaging, zoom/pan estimate |
| `--mode fast` | Whisper large-v3-turbo, OCR at 2 fps, no zoom/pan (about half the time) |
| `--inpaint` | Writes `media/clean.mp4` with the burned-in captions painted out (ProPainter, GPU) |
| `--motion / --no-motion` | Estimate zoom/pan per shot (on by default in full mode) |
| `--apply-motion` | Also write the zoom/pan as Scale/Position keyframes in the XML (experimental) |

## Open the result in FilmCraft

1. In the web UI, press **Open in FilmCraft**: it starts FilmCraft with the project loaded. Or, in FilmCraft,
   **File → Open Project…** → `exports/timeline.fcproj`.
2. The sequence has V1 shots (with the transitions over the cuts), V2 reference (disabled), A1 music, A2 vocals,
   A3 original audio (disabled), beat/text/zoom markers, and two caption tracks ready to restyle.
3. Media is linked by absolute path to the reel's `media/` and `stems/` folders. If you move the output folder,
   relink in FilmCraft.

ReelForge looks for `filmcraft-cli` on `PATH`, in `C:\Program Files\ArtCraft\FilmCraft\`, or at
`REELFORGE_FILMCRAFT_CLI`. Without FilmCraft, everything else is still written, and FilmCraft can import
`exports/timeline.xml` directly. Review → **Save & regenerate** rebuilds the `.fcproj` too.

## Open the result in Premiere Pro

1. **File → Import…** → `exports/timeline.xml`. A bin with the sequence and its media appears.
2. Open the sequence. The tracks are V1 shots, V2 reference (disabled), A1 music, A2 vocals and A3 original audio
   (disabled).
3. Captions: **File → Import…** → `exports/captions.srt` (and `transcript.srt`), then drag each one onto the
   sequence to make a caption track. The `Text:` markers carry each text's position, size and colour, so you can
   restyle the captions to match.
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
| Zoom/pan | ORB features + RANSAC similarity fit per shot | Inlier ratio and residual |
| Caption removal | ProPainter, run at reduced resolution and composited back inside the text boxes only | — (check the result by eye) |

All analysis results are cached in `analysis/*.json`. Writers only read the single `Timeline` model built from
them.

## Limitations

- V1 points at the flattened reel. Effects, transitions, text and colour grading baked into those pixels stay there.
- Styled, editable Premiere titles cannot be written in FCP7 XML, so captions come as SRT.
- Font faces, text animations, stickers, speed ramps and colour grades are not reconstructed.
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
