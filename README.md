<div align="center">

# ReelForge

### Drop a reel. Film what's missing. Get the same edit, starring you.

[**Open the app**](https://cutlikethis.vercel.app) · [Install](#install) · [How it works](#how-it-works) · [Layers](#separate-the-layers) · [Command line](#command-line)

![Python 3.11](https://img.shields.io/badge/Python-3.11-ffd23f?labelColor=132b25)
![React 19](https://img.shields.io/badge/React-19-ffd23f?labelColor=132b25)
![Runs locally](https://img.shields.io/badge/Runs-on%20your%20computer-ffd23f?labelColor=132b25)
![GPU](https://img.shields.io/badge/GPU-NVIDIA%206%20GB-ffd23f?labelColor=132b25)

</div>

---

ReelForge does two things with a reel you have downloaded:

| | What you get |
|---|---|
| **Recreate it** | The same song, cuts, zooms, transitions and captions, edited with **your own clips**. A finished video and a CapCut project. |
| **Separate it** | The original in pieces: music, vocals, captions as editable text in the matching font, and every shot on a timeline for CapCut, Premiere Pro, Resolve or FilmCraft. |

Both live in one app, in one project per reel. Everything runs on your own computer: no video is uploaded anywhere.

```mermaid
flowchart TB
    A([Drop a reel]) --> B[ReelForge takes it apart]
    B --> C{What do you want?}
    C -->|The same edit, with me| D[Shot list:<br/>what to film]
    D --> E[Add your clips]
    E --> F[ReelForge edits]
    F --> G([Video + CapCut project])
    C -->|The pieces| H[Separate the layers]
    H --> I([Music, vocals, text,<br/>shots, timelines])
    G --> J[Rate it, change it]
    J -. it learns .-> F

    classDef go fill:#ffd23f,stroke:#132b25,color:#231d10
    classDef step fill:#132b25,stroke:#55746a,color:#f1f6ee
    class A,G,I go
    class B,C,D,E,F,H,J step
```

## Contents

- [How to use it](#how-to-use-it)
- [How it works](#how-it-works): [finding cuts](#finding-fast-cuts), [the shot list](#the-shot-list), [planning an edit](#planning-the-edit), [learning](#learning-your-taste)
- [Separate the layers](#separate-the-layers)
- [Install](#install)
- [The web app](#the-web-app)
- [Command line](#command-line)
- [Inside the code](#inside-the-code)
- [Limits](#limits)

---

## How to use it

```mermaid
sequenceDiagram
    actor You
    participant App as ReelForge app
    participant PC as Engine on your PC
    You->>App: Drop a reel
    App->>PC: Take it apart
    PC-->>App: Shots, scenes, captions, beats
    App-->>You: "Film 6 clips", with how to film each one
    You->>App: Add the clips, press Edit it
    App->>PC: Plan and render
    PC-->>App: Finished video + CapCut project
    You->>App: Swap a clip, fix a word, rate it
    App->>PC: Learn, and render again
```

1. **Drop a reel** on the home page. Within a minute or so you see every shot on a strip of film.
2. **Read the shot list.** It groups shots that were filmed in one go, shows which ones your clips already cover, and tells you how to film the rest. *Copy the list for my phone* puts it on the clipboard.
3. **Add your clips**, one per scene. Scenes you skip are filled from your other clips.
4. **Press Edit it.** You get a video, a CapCut project, and a side-by-side comparison with the reel.
5. **Change anything**: swap a clip, pick another transition, zoom or effect, fix or move a caption.
6. **Rate it.** The next edit is planned with what you said.

| Tab | What it holds |
|---|---|
| **Shot list** | The reel's shots, what to film, and your clips |
| **Edit** | Your version, its CapCut project, and every control to change it |
| **Layers** | The original's music, vocals, text and timelines |

---

## How it works

```mermaid
flowchart TB
    subgraph S["1 · Take it apart"]
        direction LR
        S1[Find every cut] --> S2[Measure zooms<br/>and transitions] --> S3[Separate<br/>vocals] --> S4[Hear the words] --> S5[Read the captions]
    end
    subgraph P["2 · Plan"]
        direction LR
        P1[Watch your clips] --> P2[Match clips<br/>to shots] --> P3[Place the words] --> P4[Choose transitions<br/>and effects]
    end
    subgraph R["3 · Make"]
        direction LR
        R1[Steady, frame<br/>and grade] --> R2[Zoom and<br/>transitions] --> R3[Mask the person] --> R4[Draw the words] --> R5[Video and<br/>CapCut project]
    end
    S ==> P ==> R
    R -->|your ratings and changes| T[(Your taste)]
    T -. guides the next plan .-> P

    classDef step fill:#132b25,stroke:#55746a,color:#f1f6ee
    classDef store fill:#ffd23f,stroke:#132b25,color:#231d10
    class S1,S2,S3,S4,S5,P1,P2,P3,P4,R1,R2,R3,R4,R5 step
    class T store
```

### Finding fast cuts

Reels cut every three or four frames, which ordinary shot detectors miss. ReelForge first crops away the black bars, then asks two detectors and adds its own check: *can each piece of this frame be found again, close by, in the next one?* In a camera move it can. Over a cut it cannot.

```mermaid
flowchart LR
    V[Reel] --> C[Crop to the picture]
    C --> N[TransNetV2]
    C --> F["Block match:<br/>has the content moved, or gone?"]
    V --> D[PySceneDetect]
    N --> M{Agree?}
    D --> M
    F --> M
    M -->|yes| K([Cut])
    M -->|only a flash| X([Not a cut])

    classDef go fill:#ffd23f,stroke:#132b25,color:#231d10
    classDef step fill:#132b25,stroke:#55746a,color:#f1f6ee
    class K go
    class V,C,N,F,D,M,X step
```

### The shot list

Every shot becomes a CLIP fingerprint. Shots that look alike are one scene, so a reel with 19 shots may only need 13 scenes. Each scene is named by what is in it ("hands on the keyboard", "you in a car") and compared with your clips. Scenes on screen for a blink are marked optional.

### Planning the edit

```mermaid
flowchart LR
    R[Shot in the reel] --> Q{Best moment<br/>in your clips}
    C[Your clips] --> Q
    Q -->|looks alike, has you in it, sharp| Y([Use it])
    Q -->|upside down, blurred, the floor,<br/>just used| N([Skip])

    classDef go fill:#ffd23f,stroke:#132b25,color:#231d10
    classDef step fill:#132b25,stroke:#55746a,color:#f1f6ee
    class Y go
    class R,C,Q,N step
```

| Decision | Rule |
|---|---|
| Framing | As wide as the clip allows: the background stays in the picture |
| Zoom | Copied from the reel shot by shot, and kept small |
| Words | Kept off faces, in a few fixed spots, and where the last word was unless moving is clearly better |
| Misread lyrics | Corrected from the speech |
| Key words | Large, see-through or chrome; one or two per reel set behind your head |
| Transitions | The reel's own where they can be recognised, otherwise picked by your taste |
| Effects | White or soft flashes on only you, on the cut |

### Learning your taste

```mermaid
flowchart LR
    A[You rate an edit] --> T[(taste.json)]
    B[You swap a clip] --> T
    C[You change a transition,<br/>zoom or effect] --> T
    D[An edit is finished] -->|these moments were used| T
    T --> E([The next edit])

    classDef go fill:#ffd23f,stroke:#132b25,color:#231d10
    classDef step fill:#132b25,stroke:#55746a,color:#f1f6ee
    class T,E go
    class A,B,C,D step
```

Ratings and changes shift how often each transition, effect and text style is used, how strong the zooms are, and which moments of your clips get picked. The **Learning** page shows all of it and can reset it. It tunes choices; it does not invent new effects or rewrite its own code.

---

## Separate the layers

The **Layers** tab rebuilds the original's structure. A reel is one flattened video, so this is a reconstruction, with a confidence score per layer in `report.md`.

```mermaid
flowchart LR
    V[Reel] --> A[Sound] & B[Picture] & C[Text]
    A --> A1[Vocals] & A2[Music, drums, bass] & A3[Beats] & A4[Transcript]
    B --> B1[Shots and transitions] & B2[Stickers, insets, effects] & B3[Zoom and pan]
    C --> C1[Font, colour, outline, shadow] & C2[Animation keyframes] & C3["Text removed from<br/>the video (optional)"]
    A1 & A2 & A3 & A4 & B1 & B2 & B3 & C1 & C2 & C3 --> T[One timeline]
    T --> X1([CapCut]) & X2([Premiere Pro]) & X3([Resolve, Final Cut]) & X4([FilmCraft])

    classDef go fill:#ffd23f,stroke:#132b25,color:#231d10
    classDef step fill:#132b25,stroke:#55746a,color:#f1f6ee
    class X1,X2,X3,X4 go
    class V,A,B,C,A1,A2,A3,A4,B1,B2,B3,C1,C2,C3,T step
```

| Layer | Method |
|---|---|
| Cuts | TransNetV2, PySceneDetect and block matching |
| Sound | Demucs htdemucs (vocals, drums, bass, other) |
| Beats | beat_this, with librosa as a fallback |
| Speech | faster-whisper large-v3 with word timings |
| On-screen text | PaddleOCR or EasyOCR, tracked across frames and checked against the speech |
| Fonts | Every Google Fonts face is compared with the letters on screen, then re-rendered and fitted |
| Text removal | ProPainter (GPU) |

<details>
<summary><b>Every file it writes</b></summary>

| Path in `out/<reel>/` | What |
|---|---|
| `exports/capcut/` , `capcut_draft.zip` | CapCut project: shots, editable text with fonts and keyframes, stems |
| `exports/timeline.xml` | Premiere Pro sequence (File → Import) |
| `exports/timeline_otio.xml` | The same, written by OpenTimelineIO. Use it if the first fails to import |
| `exports/timeline.fcpxml`, `timeline.otio` | DaVinci Resolve, Final Cut Pro, OpenTimelineIO |
| `exports/timeline.fcproj` | FilmCraft project, when FilmCraft is installed |
| `exports/captions.srt`, `transcript.srt` | On-screen captions, spoken words |
| `exports/layers/` | Stickers and logos, cut out with transparency |
| `exports/beats.csv`, `text_events.json` | Beat times, every text with its position and style |
| `stems/` | `vocals`, `music`, `drums`, `bass`, `other` as .wav |
| `media/clean.mp4` | The video with its text painted out |
| `report.md`, `report.json` | What was rebuilt, how, and how far to trust it |

</details>

**Check and correct** opens the review screen: solo the stems, delete or add cuts, fix captions, and write every project again without analysing the reel a second time.

---

## Install

You need a Windows PC. An NVIDIA card with 6 GB or more is needed for recreating reels; separating layers also works without one, more slowly.

```powershell
git clone https://github.com/buildwithranvir/reelforge.git
cd reelforge
.\setup.ps1
uv run reelforge fonts install
```

```mermaid
flowchart LR
    A["setup.ps1"] --> B[uv, ffmpeg, git, Node<br/>if missing] --> C[Python 3.11<br/>and packages] --> D[Models<br/>about 5 GB] --> E[Check it all] --> F([ReelForge icon<br/>on your desktop])

    classDef go fill:#ffd23f,stroke:#132b25,color:#231d10
    classDef step fill:#132b25,stroke:#55746a,color:#f1f6ee
    class F go
    class A,B,C,D,E step
```

- Setup asks before each system-wide install (`-Yes` skips the questions) and is safe to run again.
- It never installs graphics drivers or the CUDA toolkit.
- `fonts install` fetches Google Fonts (about 730 MB), used both to recognise a reel's fonts and to draw captions.
- The models for recreating reels (about 450 MB) download the first time you use them.
- `uv run reelforge doctor` checks everything at any time.

Then **double-click the ReelForge icon**. It opens in your browser at `http://127.0.0.1:8765`.

## The web app

**[cutlikethis.vercel.app](https://cutlikethis.vercel.app)** is the same app, hosted. The page comes from the web; the work happens on your computer.

```mermaid
flowchart LR
    W["cutlikethis.vercel.app<br/>(the page only)"] <-->|your browser| E["ReelForge on your PC<br/>127.0.0.1:8765"]
    E --- G[GPU] & F[Your videos]
    O[Any other website] -. refused .-x E

    classDef go fill:#ffd23f,stroke:#132b25,color:#231d10
    classDef step fill:#132b25,stroke:#55746a,color:#f1f6ee
    class W go
    class E,G,F,O step
```

1. Start ReelForge on your computer (the desktop icon).
2. Open the web app in Chrome, Edge or Firefox. If the browser asks to reach your local network, allow it.

The engine only listens on your own computer and only answers this site and its own page (`src/reelforge/api/security.py`). Safari blocks secure sites from reaching local apps, so use the local address there.

## Command line

```bash
uv run reelforge ui                          # the app, at http://127.0.0.1:8765
uv run reelforge remake reel.mp4             # recreate a reel with your clips
uv run reelforge remake reel.mp4 --render-only    # render again after editing plan.json
uv run reelforge run reel.mp4                # separate the layers
uv run reelforge run "D:\reels" --mode fast  # a whole folder, quicker
uv run reelforge regenerate out/<reel>       # rewrite the projects after corrections
uv run reelforge capcut out/<reel>           # put the layers in CapCut
uv run reelforge doctor                      # check the install
```

<details>
<summary><b>Options of <code>reelforge run</code></b></summary>

| Option | Meaning |
|---|---|
| `--mode full` / `fast` | Best quality, or about half the time |
| `--inpaint` / `--no-inpaint` | Paint the text out of the video (slowest step, needs a GPU) |
| `--text-layers` / `--no-text-layers` | Rebuild on-screen text as editable layers |
| `--motion` / `--no-motion` | Measure zoom and pan |
| `--apply-motion` | Also write them as keyframes (experimental) |

</details>

---

## Inside the code

```mermaid
flowchart TB
    UI["ui/ · React, TypeScript, Tailwind"] -->|HTTP + live events| API["api/ · FastAPI, one worker, SQLite"]
    CLI["cli.py"] --> ED & PI
    API --> ED["editor/ · recreate a reel"]
    API --> PI["pipeline.py · separate layers"]
    ED --> AN["analyzers/ · cuts, stems, speech, text, beats"]
    PI --> AN
    PI --> TL["timeline/ · one model"]
    TL --> WR["writers/ · CapCut, Premiere, FCPXML, FilmCraft"]
    ED --> WR

    classDef step fill:#132b25,stroke:#55746a,color:#f1f6ee
    class UI,CLI,API,ED,PI,AN,TL,WR step
```

| Folder | What it does |
|---|---|
| `src/reelforge/editor/study.py` | Measures the reference: picture area, zooms, transitions |
| `src/reelforge/editor/library.py` | Looks through your clips once and remembers |
| `src/reelforge/editor/needs.py` | The shot list |
| `src/reelforge/editor/plan.py` | Chooses clips, places words, picks effects |
| `src/reelforge/editor/engine.py` | Camera, transitions, masks, text, rendering |
| `src/reelforge/editor/taste.py` | What it has learned |
| `src/reelforge/analyzers/` | Cuts, stems, beats, speech, captions, fonts, layers |
| `src/reelforge/writers/` | One file per editing program |
| `docs/editing-lessons.md` | Every editing rule and where it came from |

```bash
uv run pytest -m "not slow"     # quick tests
uv run pytest                   # everything (needs the models and a GPU)
cd ui && npm run dev            # the UI, reloading as you type
cd ui && npm run test:e2e       # the whole app in a real browser
```

## Limits

- An edit can only be as good as its clips. A few clips will repeat over a long reel.
- In a recreated CapCut project, words, zooms and transitions are part of the clips: move, trim or delete them there, or change them in ReelForge.
- Reading captions is the slow step. A short reel takes minutes; a 30 second one can take 15 or more.
- Very stylised or handwritten captions can be misread. Fix them under *Captions* in the Edit tab.
- Paid fonts come back as their closest free match.
- Layers are a reconstruction: colour grades, speed ramps and baked-in effects stay in the picture.

## Use it fairly

Only use reels, songs and clips you have the right to use. ReelForge does not download anything from Instagram.

Models and libraries keep their own licences: Demucs, Whisper, TransNetV2, beat_this and CLIP are MIT; PaddleOCR and EasyOCR are Apache-2.0; Robust Video Matting is GPL-3.0; ProPainter is for non-commercial use only.

---

<div align="center">

Made by **[Ranvir](https://github.com/buildwithranvir)**

</div>
