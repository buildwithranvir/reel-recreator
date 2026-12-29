<div align="center">

# REEL RECREATOR

### Any reel. Your clips.

[Install](#install) · [Recreator](#the-recreator) · [Editor](#the-editor) · [Layers](#separate-the-layers) · [Command line](#command-line)

![Python 3.11](https://img.shields.io/badge/Python-3.11-ffd22e?labelColor=2a3cff)
![React 19](https://img.shields.io/badge/React-19-ffd22e?labelColor=2a3cff)
![Runs locally](https://img.shields.io/badge/Runs-on%20your%20computer-ffd22e?labelColor=2a3cff)
![GPU](https://img.shields.io/badge/GPU-NVIDIA%206%20GB-ffd22e?labelColor=2a3cff)

</div>

---

Give it a reel you like and your own clips. It builds that reel again, with you in it.

![The start page: drop a reel](.github/home.png)

There are two tools in it:

| | Recreator | Editor |
|---|---|---|
| **For** | Reels with cuts, text and side clips | Reels with motion graphics and screen recordings as well |
| **Your clips** | Stand on the shots you choose | Stand wherever the creator is seen |
| **The reel's side clips** | Every shot you leave alone stays as it is | Come along at their moment, with their own sound if they had one |
| **Text and pictures on the screen** | Written again in the same place, letters and colours. Captions only if the reel has them | The same |
| **Cuts, zooms, transitions, song** | As in the reel | As in the reel, set to what you say |
| **Graphics, logos, app windows** | Small pictures beside the text | Drawn again, or invented for what you say |

It can also [take a reel apart](#separate-the-layers): music, vocals, editable captions and every shot on a timeline for CapCut, Premiere Pro, Resolve or FilmCraft.

In the Editor the finished reel gets a name of its own, 10 captions, 10 YouTube titles, 10 YouTube descriptions and a set of YouTube tags in the language you speak, with a little humour and emojis, and goes to your desktop or into CapCut with one button.

The creator's face, voice, @name and own logo stay out of your lines. Side clips, recordings and an opening that the reel itself shows are used as they are, and the page tells you where. They are somebody else's film: make sure you may use them. Everything runs on your own computer: no video is uploaded anywhere.

```mermaid
flowchart TB
    A(["1 · Choose a reel"]) --> B["It is measured: every card, logo<br/>and subtitle, where, when and how"]
    C(["2 · Add your clips"]) --> D["Mistakes and pauses are cut out"]
    B --> E["Your lines are matched to the reel's"]
    D --> E
    E --> F["Everything is drawn again in its place<br/>and compared with the original"]
    F --> G(["3 · Your reel, next to the original"])
    G -->|"you write what to change"| F

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class A,C,G go
    class B,D,E,F step
```

## Contents

- [How to use it](#how-to-use-it)
- [The Recreator](#the-recreator): [your clips on the timeline](#your-clips-on-the-timeline), [text on the screen](#text-on-the-screen), [finding cuts](#finding-fast-cuts), [planning an edit](#planning-the-edit), [checking its own work](#checking-its-own-work), [changes in your words](#telling-it-what-to-change)
- [The Editor](#the-editor)
- [Training](#training)
- [Separate the layers](#separate-the-layers)
- [Install](#install)
- [Command line](#command-line)
- [Inside the code](#inside-the-code)
- [Limits](#limits)

---

## How to use it

| Page | What it is for |
|---|---|
| **Recreate a reel** | The Recreator: drop a reel, put your clips on its timeline, get your edit |
| **My videos** | The Editor: choose a reel, add your clips and recordings, press one button |
| **My brand** | Your name, colours and logo. They stand where the creator's stood |
| **Training** | One place for example reels. Both tools train on them |

In both, write what should change in your own words. A request is never turned away: while a video is being made it waits, and it is carried out as soon as that one is done.

---

## The Recreator

You talk in your clips: your voice carries the edit, pauses and mistakes are cut out. Nobody talks: the reel's song and its exact cuts do.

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

### Your clips on the timeline

The page **Add clips** shows the whole reel, cut into its shots, on a timeline that plays. Every shot is the reel's own until you put a clip on it. Black screens and film scenes stay where they are.

| You do | What happens |
|---|---|
| Click a shot, or drop a video on it | Your clip stands there, and the timeline plays with it |
| Move *Start of my clip* | Your clip plays from there. *Find the best part again* undoes it |
| *Back to the reel's clip* | The shot is the reel's again |

**You move when the reel moves.** A small model on your computer follows the head, shoulders and hands in the reel and in your clip. If you act the same thing, your hands go up when the hands in the reel go up, and the waiting before, after and in between is left out. For a hand on a keyboard or a thing on a table the movement in the picture is compared instead. If the clip does not have the move, its best part is taken: sharp, the right way up, close to what the reel shows. When you move the slider, your clip plays from there at its own speed.

A fade through black is measured and laid over your clip as well, and the cut goes to the black frame, so nothing of the shot you replaced shines through. An email address on a screen that you filmed is blurred.

A clip shorter than its shot is slowed down, to half speed at most. A shot of the reel in which somebody talks keeps its sound.

### Text on the screen

A headline or a list stands still while captions follow the voice, and the two are kept apart. Text is read once, measured (letters, size, colour, edge, place, when it comes and goes) and written again. It moves below your chin if it would cover your face. A reel without captions gets none.

Logos, photos, stickers and arrows beside the text are found by the AI on your computer and cut out by their pixels: everything that belongs to one picture comes and goes at the same moment. Something that moves by itself is left out, and the page says so.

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

Write it your way, in English or Hindi: *"no captions, only the text"*, *"number 3 should say coffee"*, *"list ko thoda chhota karo"*, *"take the arrow away"*, *"cut the first two seconds"*, *"my voice louder"*, *"swap shot 4"*. Several wishes at once are fine, and **Undo the last change** takes one back.

```mermaid
flowchart LR
    A["no captions,<br/>make the text bigger"] --> B[Read by the AI<br/>on your computer] --> C{Can it be done?}
    C -->|yes| D([Done, and told<br/>in one line])
    C -->|no| E[Says what is not possible,<br/>and what is]
    F["from now on<br/>no flashes"] --> G[(Remembered for<br/>every edit)]

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class D,G go
    class A,B,C,E,F step
```

A wish counts for the reel it was made for. Only what you say with *always*, *never again* or *from now on* is remembered, and it is listed under **Training** with a Forget button.

---

## The Editor

| Step | How |
|---|---|
| **Read the reel** | Cards, logos, windows and subtitles are found by comparing frames. Place, size, round corners, colours, typeface, and how each one arrives and leaves are measured |
| **Match the words** | A language model on your computer pairs your sentences with the reel's. Something shown on a word appears when you say that word |
| **Draw it again** | Cards and subtitles are drawn new in the measured place. Tool logos are cut out of the reel, also when you never say the name |
| **Fill the screens** | Your own screen recording stands in the reel's window. Without one, the recording is taken from the reel and placed on the line of yours that it fits |
| **Talking reels** | A reel with a speaker, a window and titles keeps that build: subtitles in two colours in its own letters, moved clear of the window and of your face |
| **Compare** | Each copied thing is laid next to the original and gets a likeness from 0 to 100, shown on the page |

**When it is done**

| Button | What happens |
|---|---|
| **Save to my desktop** | The video, named after its subject. Nothing on your desktop is replaced |
| **Open in CapCut** | A project with every cut as its own clip. In a talking reel the subtitles are text you can change. It is made ready in the background right after the reel; close CapCut before you press the button |
| **This project is done** | Deletes the project's videos, working files and texts, and shows how much room that frees. What was learned from it stays, and the finished reel lies in the folder Finished Reel on your desktop. Its CapCut projects, what you exported into the folder CapCut Projects, your recordings and the sample go to the recycle bin; untick what you want to keep |
| **Keep Version 2** | When a reel was made more than once, all versions are listed. The one you keep stays, the others are deleted. Your clips are not touched |
| **Write new ones** | New captions, titles and descriptions, written from what you say. Numbers, links and promises that are not in your script are thrown out |

Prices and numbers that you did not say are marked for you to check. If you talk about something quite different, only order and look are followed.

---

## Training

Drop example reels in one place, as files or as links. The Recreator and the Editor both train on them; long YouTube videos train the Editor only. Training steps aside the moment you make a video, and picks up where it was after a restart.

**End training** stops it and takes the trained videos off the page. To clear only some, tick them and press **Remove from page**. What was learned from them stays in use, and **Show them again** under *Put away* brings them back.

```mermaid
flowchart LR
    A([A reel or video you add]) --> B[One loop: every part of it<br/>once, compared with the original]
    B --> C{Two loops and a decent mark,<br/>or three loops?}
    C -->|no| B
    C -->|yes| D([Finished. Nothing runs<br/>until you add another])

    classDef go fill:#ffd22e,stroke:#0e0f16,color:#0e0f16
    classDef step fill:#2a3cff,stroke:#0e0f16,color:#ffffff
    class A,D go
    class B,C step
```

**Auto** stops by itself after two or three loops. You can also choose an exact number from 1 to 10, for one reel or several. The models themselves are not changed: what is learned is kept as rules, habits and examples.

What the Recreator learns:

| It learns | How |
|---|---|
| Which clips to choose | When one clip beats another, what it was like counts for more next time |
| Which moments to avoid | Moments that lost are picked less |
| How captions should look | If many were hard to read, they get bigger or clearer |
| How to see cuts | It knows exactly where the cuts of its own edits are, so it checks its cut finder on them. New settings are used only if they do no worse on reels marked by hand |

It tunes how it edits. It cannot invent effects it does not have.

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
- For the Editor, and to change an edit in your own words, you also need [Ollama](https://ollama.com) and the model that matches the words and designs graphics (about 7 GB, free): `ollama pull gemma4:12b-it-qat`.
- `fonts install` fetches Google Fonts (about 730 MB), used both to recognise a reel's fonts and to draw captions.
- The models for recreating reels (about 450 MB) download the first time you use them.
- `uv run reelforge doctor` checks everything at any time.

Then **double-click the Reel Recreator icon**. It opens in your browser at `http://127.0.0.1:8765`. Closing the tab leaves it running, so a video can be finished. **Shut down** in the menu ends it, together with the AI it started.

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
| `src/reelforge/director/pattern.py` | Measures what is laid over a reel: cards, logos, windows, subtitles |
| `src/reelforge/director/like.py` | Matches your words to the reel's, places everything, measures the likeness |
| `src/reelforge/director/seen.py`, `talk.py` | Reads a talking reel (windows, titles, two-colour subtitles) and builds it with your lines |
| `src/reelforge/director/borrow.py` | Takes the recordings over from the reel |
| `src/reelforge/director/post.py` | Name, captions, titles and descriptions |
| `src/reelforge/director/hand.py` | To the desktop, or into CapCut |
| `src/reelforge/director/make.py` | From raw clips to a finished video |
| `src/reelforge/director/motion/` | Draws the motion graphics |
| `src/reelforge/director/train.py` | Training of the designer, in loops |
| `src/reelforge/director/sides.py` | The reel's side clips and texts in the Editor |
| `src/reelforge/director/edits.py` | Changes in plain words in the Editor |
| `src/reelforge/director/both.py` | One place for example reels |
| `src/reelforge/editor/people.py` | Whose shot is it: the creator, somebody else, or something else |
| `src/reelforge/editor/overlay.py`, `pictures.py` | Text and pictures that stand on the screen |
| `src/reelforge/editor/plain.py`, `sound.py` | Edits that follow your voice, and what is heard |
| `src/reelforge/editor/wishes.py` | Changes in plain words in the Recreator |
| `src/reelforge/editor/study.py` | Measures the reference: picture area, zooms, transitions |
| `src/reelforge/editor/library.py` | Looks through your clips once and remembers |
| `src/reelforge/editor/needs.py` | The shot list |
| `src/reelforge/editor/plan.py` | Chooses clips, places words, picks effects |
| `src/reelforge/editor/engine.py` | Camera, transitions, masks, text, rendering |
| `src/reelforge/editor/critic.py` | Finds and fixes its own mistakes |
| `src/reelforge/editor/trainer.py` | Training of the Recreator |
| `src/reelforge/editor/memory.py` | The same without an AI, for simple wishes |
| `src/reelforge/editor/taste.py` | What it remembers |
| `src/reelforge/analyzers/` | Cuts, stems, beats, speech, captions, fonts, layers |
| `src/reelforge/writers/` | One file per editing program |

```bash
uv run pytest -m "not slow"     # quick tests
uv run pytest                   # everything (needs the models and a GPU)
cd ui && npm run dev            # the UI, reloading as you type
cd ui && npm run test:e2e       # the whole app in a real browser
```

## Limits

- A copied reel is drawn again, not pixel for pixel: cards, logos, windows and subtitles come out close, 3D characters and hand-drawn art do not.
- It is slow: a one-minute video can take an hour or more on a laptop.
- An edit can only be as good as its clips. A few clips will repeat over a long reel.
- In a recreated CapCut project, words, zooms and transitions are part of the clips: move, trim or delete them there, or change them in Reel Recreator.
- Reading captions is the slow step. A short reel takes minutes; a 30 second one can take 15 or more.
- Very stylised or handwritten captions can be misread. Click the word on the timeline to fix it.
- Paid fonts come back as their closest free match.
- Layers are a reconstruction: colour grades, speed ramps and baked-in effects stay in the picture.

## Use it fairly

Only use reels, songs and clips you have the right to use. That includes recordings and openings taken over from the reel. A link is downloaded only when you paste it.

Models and libraries keep their own licences: Demucs, Whisper, TransNetV2, beat_this and CLIP are MIT; the body model comes with torchvision (BSD-3-Clause); PaddleOCR and EasyOCR are Apache-2.0; Robust Video Matting is GPL-3.0; ProPainter is for non-commercial use only. The line icons in the motion graphics are Lucide (ISC, see `src/reelforge/director/motion/LICENSES.txt`), the logos are from Simple Icons (CC0; the logos stay their owners' trademarks).

---

<div align="center">

Made by **[Ranvir](https://github.com/buildwithranvir)**

</div>
