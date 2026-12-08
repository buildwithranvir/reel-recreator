<div align="center">

# REEL RECREATOR

### Any reel. Your clips.

[**Open the app**](https://reelrecreator.vercel.app) · [Install](#install) · [How it works](#how-it-works) · [Layers](#separate-the-layers) · [Command line](#command-line)

![Python 3.11](https://img.shields.io/badge/Python-3.11-ffd22e?labelColor=2a3cff)
![React 19](https://img.shields.io/badge/React-19-ffd22e?labelColor=2a3cff)
![Runs locally](https://img.shields.io/badge/Runs-on%20your%20computer-ffd22e?labelColor=2a3cff)
![GPU](https://img.shields.io/badge/GPU-NVIDIA%206%20GB-ffd22e?labelColor=2a3cff)

</div>

---

Reel Recreator does two things with a reel you have downloaded:

| | What you get |
|---|---|
| **Recreate it** | The same song, cuts, zooms, transitions and captions, edited with **your own clips**. A finished video and a CapCut project. |
| **Separate it** | The original in pieces: music, vocals, captions as editable text in the matching font, and every shot on a timeline for CapCut, Premiere Pro, Resolve or FilmCraft. |

Both live on one page. Everything runs on your own computer: no video is uploaded anywhere.

```mermaid
flowchart TB
    A(["1 · Drop a reel"]) --> B["2 · It gets separated:<br/>shots, sound, captions"]
    B --> C["3 · It tells you which clips to film"]
    C --> D["It edits, then checks its own work"]
    D --> E(["4 · Your edit"])
    E -->|"you write: less zoom, bigger captions"| M[(Its memory)]
    M -->|every edit from now on| D
    T["Train the model:<br/>give it reels, it practises alone"] --> M

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class A,E,M go
    class B,C,D,T step
```

## Contents

- [How to use it](#how-to-use-it)
- [How it works](#how-it-works): [finding cuts](#finding-fast-cuts), [the shot list](#the-shot-list), [planning an edit](#planning-the-edit), [checking its own work](#checking-its-own-work), [memory](#telling-it-what-to-change)
- [Train the model](#train-the-model)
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
    participant App as Reel Recreator
    You->>App: Drop a reel
    App-->>You: Every shot, the vocals, the music, the captions
    App-->>You: "You need 6 more clips", with how to film each one
    You->>App: Add them, press Make my edit
    App->>App: Edit, look for mistakes, fix them
    App-->>You: Your edit
    You->>App: "less zoom and bigger captions"
    App->>App: Change it, and remember it
    App-->>You: Your edit, changed
```

| Step | What you see |
|---|---|
| **1 · Drop** (blue) | One big place to drop the reel |
| **2 · Separated** (black) | Every shot, the vocals and music, the captions. Optionally the whole original as a CapCut or Premiere Pro project |
| **3 · Add clips** (yellow) | How many clips you need, each next to the shot it is for. Skip any you like |
| **4 · Your edit** (white) | Watch it, compare it with the original, write what to change, or click a shot or word on the timeline |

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
    subgraph K["3 · Check"]
        direction LR
        K1[Small test edit] --> K2[Mark every shot<br/>and caption] --> K3[Fix the worst] --> K4[Keep what<br/>got better]
    end
    subgraph R["4 · Make"]
        direction LR
        R1[Steady, frame<br/>and grade] --> R2[Zoom and<br/>transitions] --> R3[Mask the person] --> R4[Draw the words] --> R5[Video and<br/>CapCut project]
    end
    S ==> P ==> K ==> R
    R -->|your ratings and changes| T[(Your taste)]
    T -. guides the next plan .-> P
    K -->|what worked| T

    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    classDef store fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    class S1,S2,S3,S4,S5,P1,P2,P3,P4,K1,K2,K3,K4,R1,R2,R3,R4,R5 step
    class T store
```

### Finding fast cuts

Reels cut every three or four frames, which ordinary shot detectors miss. Reel Recreator first crops away the black bars, then asks two detectors and adds its own check: *can each piece of this frame be found again, close by, in the next one?* In a camera move it can. Over a cut it cannot.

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

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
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

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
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

### Checking its own work

Before you see an edit, it makes a small one and marks it.

| It looks at | And asks |
|---|---|
| Each shot | Does it look like the reel's shot? As bright? Filmed on purpose, not blurred or upside down? Not just seen? |
| Each caption | Can a text reader read it? Is it clear of faces and of other captions? |

```mermaid
flowchart LR
    A[Test edit] --> B[Mark every shot and caption]
    B --> C{Good enough?}
    C -->|no| D[Change the worst:<br/>other clip, brightness,<br/>bigger or clearer words]
    D --> E[Test again]
    E --> F{Better?}
    F -->|yes| G[Keep it]
    F -->|no| H[Undo it]
    G --> C
    H --> C
    C -->|yes| I([Your edit])

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class I go
    class A,B,C,D,E,F,G,H step
```

The score out of 100 says how well an edit passes these checks. It is not a measure of taste, which is what you are for.

### Telling it what to change

Write it your way: *"less zoom and bigger captions"*, *"no spins"*, *"captions at the bottom"*, *"too dark"*, *"swap shot 4"*, *"change tryna to trying"*. Spelling mistakes are fine. It runs on your computer and needs no account.

```mermaid
flowchart LR
    A["less zoom, bigger captions"] --> B{Understood?}
    B -->|yes| C[Changes this edit]
    B -->|yes| D[(Saved to memory)]
    D --> E([Every edit from now on])
    B -->|no| F[Says so, and gives examples]

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class D,E go
    class A,B,C,F step
```

Wishes about one shot, or that say *"only this reel"*, are not remembered. Everything it remembers is listed under **Train the model**, with a Forget button.

---

## Train the model

Drop in reels you like, and your raw clips. It starts by itself, keeps going without you, steps aside the moment you edit something, and picks up where it was after a restart.

```mermaid
flowchart TB
    A([Reels you drop in]) --> B[Take one apart]
    B --> C[Edit it with your clips]
    C --> D[Find its mistakes]
    D --> E[Fix them, keep what got better]
    E -->|up to 5 rounds| D
    E --> F[(What it learned)]
    F --> G{More reels, or still improving?}
    G -->|yes| B
    G -->|no| H([Waits for new reels])

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class A,F,H go
    class B,C,D,E,G step
```

| It learns | How |
|---|---|
| Which clips to choose | When one clip beats another, what it was like counts for more next time |
| Which moments to avoid | Moments that lost are picked less |
| How captions should look | If many were hard to read, they get bigger or clearer |
| How to see cuts | It knows exactly where the cuts of its own edits are, so it checks its cut finder on them. New settings are used only if they do no worse on reels marked by hand |

It stops when a whole pass over the reels brings almost nothing. Then new reels, or new clips, are what helps. It tunes how it edits. It cannot invent effects it does not have.

---

## Separate the layers

*Get the original as an editable project*, in step 2, rebuilds the original's structure. A reel is one flattened video, so this is a reconstruction, with a confidence score per layer in `report.md`.

```mermaid
flowchart LR
    V[Reel] --> A[Sound] & B[Picture] & C[Text]
    A --> A1[Vocals] & A2[Music, drums, bass] & A3[Beats] & A4[Transcript]
    B --> B1[Shots and transitions] & B2[Stickers, insets, effects] & B3[Zoom and pan]
    C --> C1[Font, colour, outline, shadow] & C2[Animation keyframes] & C3["Text removed from<br/>the video (optional)"]
    A1 & A2 & A3 & A4 & B1 & B2 & B3 & C1 & C2 & C3 --> T[One timeline]
    T --> X1([CapCut]) & X2([Premiere Pro]) & X3([Resolve, Final Cut]) & X4([FilmCraft])

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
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

---

## Install

You need a Windows PC. An NVIDIA card with 6 GB or more is needed for recreating reels; separating layers also works without one, more slowly.

```powershell
git clone https://github.com/buildwithranvir/reel-recreator.git
cd reel-recreator
.\setup.ps1
uv run reelforge fonts install
```

```mermaid
flowchart LR
    A["setup.ps1"] --> B[uv, ffmpeg, git, Node<br/>if missing] --> C[Python 3.11<br/>and packages] --> D[Models<br/>about 5 GB] --> E[Check it all] --> F([Reel Recreator icon<br/>on your desktop])

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class F go
    class A,B,C,D,E step
```

- Setup asks before each system-wide install (`-Yes` skips the questions) and is safe to run again.
- It never installs graphics drivers or the CUDA toolkit.
- `fonts install` fetches Google Fonts (about 730 MB), used both to recognise a reel's fonts and to draw captions.
- The models for recreating reels (about 450 MB) download the first time you use them.
- `uv run reelforge doctor` checks everything at any time.

Then **double-click the Reel Recreator icon**. It opens in your browser at `http://127.0.0.1:8765`.

## The web app

**[reelrecreator.vercel.app](https://reelrecreator.vercel.app)** is the same app, hosted. The page comes from the web; the work happens on your computer.

```mermaid
flowchart LR
    W["reelrecreator.vercel.app<br/>(the page only)"] <-->|your browser| E["Reel Recreator on your PC<br/>127.0.0.1:8765"]
    E --- G[GPU] & F[Your videos]
    O[Any other website] -. refused .-x E

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class W go
    class E,G,F,O step
```

1. Start Reel Recreator on your computer (the desktop icon).
2. Open the web app in Chrome, Edge or Firefox. If the browser asks to reach your local network, allow it.

The engine only listens on your own computer and only answers this site and its own page (`src/reelforge/api/security.py`). Safari blocks secure sites from reaching local apps, so use the local address there.

## Command line

The engine inside is called `reelforge`, and so is its command.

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

    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class UI,CLI,API,ED,PI,AN,TL,WR step
```

| Folder | What it does |
|---|---|
| `src/reelforge/editor/study.py` | Measures the reference: picture area, zooms, transitions |
| `src/reelforge/editor/library.py` | Looks through your clips once and remembers |
| `src/reelforge/editor/needs.py` | The shot list |
| `src/reelforge/editor/plan.py` | Chooses clips, places words, picks effects |
| `src/reelforge/editor/engine.py` | Camera, transitions, masks, text, rendering |
| `src/reelforge/editor/critic.py` | Finds and fixes its own mistakes |
| `src/reelforge/editor/trainer.py` | Train the model |
| `src/reelforge/editor/memory.py` | Understands changes written in plain words |
| `src/reelforge/editor/taste.py` | What it remembers |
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
- In a recreated CapCut project, words, zooms and transitions are part of the clips: move, trim or delete them there, or change them in Reel Recreator.
- Reading captions is the slow step. A short reel takes minutes; a 30 second one can take 15 or more.
- Very stylised or handwritten captions can be misread. Click the word on the timeline to fix it.
- Paid fonts come back as their closest free match.
- Layers are a reconstruction: colour grades, speed ramps and baked-in effects stay in the picture.

## Use it fairly

Only use reels, songs and clips you have the right to use. Reel Recreator does not download anything from Instagram.

Models and libraries keep their own licences: Demucs, Whisper, TransNetV2, beat_this and CLIP are MIT; PaddleOCR and EasyOCR are Apache-2.0; Robust Video Matting is GPL-3.0; ProPainter is for non-commercial use only.

---

<div align="center">

Made by **[Ranvir](https://github.com/buildwithranvir)**

</div>
