"""Command line: reelforge run | regenerate | doctor | ui | models."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

import typer

from .errors import ReelForgeError
from .log import setup_logging

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="Reconstruct a downloaded Instagram Reel as an editable Premiere Pro timeline (runs locally).")
models_app = typer.Typer(help="Model weights cache.")
app.add_typer(models_app, name="models")
fonts_app = typer.Typer(help="Font library used to rebuild captions as editable text.")
app.add_typer(fonts_app, name="fonts")
log = logging.getLogger("reelforge")


def _fail(exc: ReelForgeError) -> None:
    typer.secho(f"\nError: {exc.message}", fg="red", err=True)
    if exc.fix:
        typer.secho(f"Fix:   {exc.fix}", fg="yellow", err=True)
    raise typer.Exit(2)


def _expand_sources(sources: list[Path]) -> list[Path]:
    """Files as given; folders expand to the video files directly inside them (sorted)."""
    from .ingest import VIDEO_EXTS

    out: list[Path] = []
    for s in sources:
        if s.is_dir():
            found = sorted(p for p in s.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS)
            if not found:
                typer.secho(f"No video files ({', '.join(VIDEO_EXTS)}) in folder {s}", fg="yellow", err=True)
            out += found
        else:
            out.append(s)
    return out


@app.command()
def run(
    sources: list[Path] = typer.Argument(..., help="Downloaded reel video file(s), or folder(s) of them."),
    out: Path = typer.Option(Path("out"), "--out", help="Output root; results go to OUT/<reel_id>/."),
    mode: str = typer.Option("full", "--mode", help="fast | full"),
    inpaint: Optional[bool] = typer.Option(None, "--inpaint/--no-inpaint", help="Paint the burned-in text / overlays out of the footage with ProPainter (GPU, non-commercial licence). Default: on when text layers were rebuilt and a GPU is present."),
    text_layers: bool = typer.Option(True, "--text-layers/--no-text-layers", help="Rebuild on-screen text as editable text layers (font, colours, keyframes) and find overlays, insets and effects."),
    motion: Optional[bool] = typer.Option(None, "--motion/--no-motion", help="Zoom/pan estimation (default: on in full mode)."),
    apply_motion: bool = typer.Option(False, "--apply-motion", help="Write zoom/pan keyframes into the XML (experimental)."),
    open_folder: bool = typer.Option(False, "--open", help="Open the output folder when done."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Analyse downloaded reel video(s) and write the Premiere timeline, stems, captions and report."""
    setup_logging(logging.DEBUG if verbose else logging.INFO)
    if mode not in ("fast", "full"):
        raise typer.BadParameter("--mode must be fast or full")
    if inpaint is not False:
        typer.secho("Note: ProPainter is licensed for non-commercial use only (NTU S-Lab License 1.0).", fg="yellow")
    from .pipeline import RunOptions, run_pipeline

    files = _expand_sources(sources)
    if not files:
        raise typer.Exit(2)
    failed: list[tuple[Path, ReelForgeError]] = []
    for n, src in enumerate(files, 1):
        if len(files) > 1:
            typer.secho(f"\n[{n}/{len(files)}] {src}", bold=True)
        opts = RunOptions(source=str(src), out_root=out, mode=mode, inpaint=inpaint, motion=motion,
                          apply_motion=apply_motion, text_layers=text_layers)
        try:
            res = run_pipeline(opts)
        except ReelForgeError as exc:
            if len(files) == 1:
                _fail(exc)
            typer.secho(f"Error: {exc.message}" + (f"\nFix:   {exc.fix}" if exc.fix else ""), fg="red", err=True)
            failed.append((src, exc))
            continue
        typer.echo("")
        for s in res.report["stages"]:
            colour = {"done": "green", "failed": "red"}.get(s["status"], "bright_black")
            typer.secho(f"  {s['name']:<12} {s['status']:<7} {s['seconds']:6.1f}s  {s['summary']}", fg=colour)
        typer.secho(f"\nDone. Premiere timeline: {res.exports.get('premiere_xml')}", fg="green", bold=True)
        if res.exports.get("filmcraft_project"):
            typer.secho(f"FilmCraft project: {res.exports['filmcraft_project']}", fg="green", bold=True)
        if res.exports.get("capcut_draft"):
            where = res.exports.get("capcut_installed")
            typer.secho(f"CapCut draft: {res.exports['capcut_draft']}" +
                        (" (listed in CapCut's Projects)" if where else " (zip: exports/capcut_draft.zip)"),
                        fg="green", bold=True)
        typer.echo(f"Report: {res.out_dir / 'report.md'}")
        if open_folder:
            _open(res.out_dir)
    if len(files) > 1:
        typer.secho(f"\n{len(files) - len(failed)} of {len(files)} videos done.", fg="green" if not failed else "yellow")
        for src, exc in failed:
            typer.secho(f"  failed: {src.name}: {exc.message}", fg="red")
    if failed:
        raise typer.Exit(1)


@app.command()
def regenerate(
    out_dir: Path = typer.Argument(..., help="An existing out/<reel_id> folder."),
    labels: Optional[Path] = typer.Option(None, "--labels-dir", help="Also write eval labels here (e.g. eval/labels)."),
) -> None:
    """Rebuild the timeline and all exports from cached analysis + corrections.json (no models run)."""
    setup_logging()
    from .pipeline import regenerate as regen

    try:
        res = regen(out_dir, write_labels_to=labels)
    except ReelForgeError as exc:
        _fail(exc)
        return
    typer.secho(f"Regenerated {res.exports.get('premiere_xml')}", fg="green")


@app.command()
def train(
    videos: Path = typer.Option(Path("training/videos"), "--videos", help="Folder of your reels (searched recursively)."),
    out: Path = typer.Option(Path("training/runs"), "--out", help="Where the reels' results and the scorecard go."),
    font_steps: int = typer.Option(20000, "--font-steps", help="Font-recognizer training steps (0 = skip)."),
    fonts_only: bool = typer.Option(False, "--fonts-only", help="Only train the font recognizer."),
    rerun: bool = typer.Option(False, "--rerun", help="Run reels that already have results again."),
    mode: str = typer.Option("full", "--mode", help="fast | full"),
) -> None:
    """Train the font recognizer on the GPU, run every reel in the training folder and write a scorecard
    (training/runs/summary.md): which texts were rebuilt, how well their fonts fit, and which are weak."""
    setup_logging()
    from .training import summarize_runs

    if font_steps > 0:
        from . import fontnet

        typer.secho(f"Font recognizer: {font_steps} training steps (resumes from earlier training)", bold=True)
        res = fontnet.train(steps=font_steps, batch=256, resume=True)
        typer.secho(f"Font recognizer: val top-1 {res.get('val_top1', 0):.3f}, top-20 {res.get('val_top20', 0):.3f}",
                    fg="green")
    if fonts_only:
        return
    from .pipeline import RunOptions, run_pipeline

    files = [f for f in sorted(videos.rglob("*")) if f.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm")]
    if not files:
        typer.secho(f"No videos in {videos}.", fg="yellow")
    done = {p.parent.name.rsplit("-", 1)[0] for p in out.glob("*/report.json")} if out.is_dir() else set()
    for n, src in enumerate(files, 1):
        if not rerun and src.stem in done:
            typer.echo(f"[{n}/{len(files)}] {src.name}: already done (--rerun to redo)")
            continue
        typer.secho(f"\n[{n}/{len(files)}] {src}", bold=True)
        try:
            run_pipeline(RunOptions(source=str(src), out_root=out, mode=mode, inpaint=False))
        except ReelForgeError as exc:
            typer.secho(f"  failed: {exc.message}", fg="red")
    s = summarize_runs(out)
    typer.secho(f"\nScorecard: {out / 'summary.md'} ({s['videos']} reels, {s['texts']} texts, mean font fit "
                f"{s['mean_fit']})", fg="green", bold=True)


@app.command()
def remake(
    reel: Path = typer.Argument(..., help="The reel to recreate."),
    out: Path = typer.Option(Path("out"), "--out"),
    name: str = typer.Option("", "--name", help="Name of the CapCut project."),
    effects: Optional[bool] = typer.Option(None, "--effects/--no-effects", help="Effects on the person, transitions, colours. Left out: what suits the reel."),
    captions: Optional[bool] = typer.Option(None, "--captions/--no-captions", help="Left out: only when the reel has captions."),
    sound: str = typer.Option("", "--sound", help="mine (your voice) or reel. Left out: what suits the reel."),
    render_only: bool = typer.Option(False, "--render-only", help="Render the saved plan.json again."),
) -> None:
    """Recreate a reel with your own clips."""
    setup_logging()
    from .editor.remake import RemakeOptions, run as go

    try:
        for phase in ("render",) if render_only else ("study", "edit"):
            res = go(RemakeOptions(str(reel), out, name=name, effects=effects, captions=captions, sound=sound if sound in ("mine", "reel") else "", phase=phase))
    except ReelForgeError as exc:
        _fail(exc)
        return
    typer.secho(f"Done: {res.out_dir / 'final.mp4'}", fg="green")


@app.command()
def capcut(
    out_dir: Path = typer.Argument(..., help="An existing out/<reel_id> folder."),
    launch: bool = typer.Option(True, "--launch/--no-launch", help="Start CapCut afterwards."),
) -> None:
    """Write the job's CapCut draft from its cached timeline and list it in CapCut desktop's Projects."""
    setup_logging()
    from .timeline.model import Timeline
    from .writers.capcut import capcut_drafts_root, install_capcut_draft, launch_capcut, write_capcut_draft

    tl_p = out_dir / "analysis" / "timeline.json"
    if not tl_p.is_file():
        _fail(ReelForgeError(f"No timeline in {out_dir}.", "Run the job first (reelforge run <video>)."))
        return
    r = write_capcut_draft(Timeline.model_validate_json(tl_p.read_text(encoding="utf-8")), out_dir / "exports")
    typer.secho(f"CapCut draft: {r.draft} ({r.v1_clips} shots, {r.text_layers} text layers)", fg="green")
    if capcut_drafts_root() is None:
        typer.secho("CapCut desktop not found: copy that folder into CapCut's drafts folder.", fg="yellow")
        return
    dest = install_capcut_draft(r.draft)
    typer.secho(f"Listed in CapCut: {dest}", fg="green", bold=True)
    if launch:
        launch_capcut()


@app.command()
def doctor() -> None:
    """Check ffmpeg, Python packages, GPU, model cache, Node, Premiere Pro and disk space."""
    setup_logging(logging.WARNING)
    from .doctor import print_table, run_checks

    raise typer.Exit(print_table(run_checks()))


@app.command()
def ui(
    port: int = typer.Option(8765, "--port"),
    no_browser: bool = typer.Option(False, "--no-browser"),
    out: Path = typer.Option(Path("out"), "--out", help="Output root for jobs started from the UI."),
) -> None:
    """Start the local web interface on 127.0.0.1 and open the browser."""
    setup_logging()
    from .api.server import serve

    serve(port=port, open_browser=not no_browser, out_root=out)


@models_app.command("download")
def models_download(
    with_inpaint: bool = typer.Option(False, "--with-inpaint", help="Also fetch ProPainter (~0.5 GB)."),
    all_whisper: bool = typer.Option(False, "--all-whisper", help="Fetch every Whisper size, not just this machine's."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before downloading."),
) -> None:
    """Print sizes, then download every model's weights into the local cache."""
    setup_logging()
    from .modelstore import download_all

    def confirm(total_mb: float) -> bool:
        return yes or typer.confirm(f"Download {total_mb / 1000:.2f} GB of model weights?", default=True)

    results = download_all(with_inpaint=with_inpaint, confirm=confirm, all_whisper=all_whisper)
    bad = [r for r in results if r[1].startswith("failed")]
    for k, status in results:
        typer.echo(f"  {k:<24} {status}")
    raise typer.Exit(1 if bad else 0)


@fonts_app.command("install")
def fonts_install(
    google: bool = typer.Option(True, "--google/--no-google",
                                help="Also download the whole Google Fonts library (~1,300 families, ~730 MB) "
                                     "to identify fonts against. Only the fonts a reel actually uses get installed."),
) -> None:
    """Download the reel font library (installed for this Windows user, no admin rights), the Google Fonts
    library (kept in ReelForge's folder), and build the glyph index used to identify fonts."""
    setup_logging()
    from . import fontindex, fontlib

    def prog(i: int, n: int, name: str) -> None:
        typer.echo(f"  [{i}/{n}] {name}")

    info = fontlib.ensure_library(install=True, progress=prog)
    typer.secho(f"Reel font library ready: {info}", fg="green")
    if google:
        typer.echo("Downloading the Google Fonts library (resumable; already downloaded files are skipped)...")

        def gprog(i: int, n: int, name: str) -> None:
            if i % 100 == 0 or i == n:
                typer.echo(f"  [{i}/{n}] {name}")

        g = fontlib.download_google(progress=gprog)
        typer.secho(f"Google Fonts: {g}", fg="green")
    fontlib.candidates.cache_clear()
    fontlib.custom_dir().mkdir(parents=True, exist_ok=True)
    typer.echo(f"Custom fonts: put .ttf/.otf files in {fontlib.custom_dir()} (they are tried first).")
    typer.echo("Building the glyph index...")
    idx = fontindex.ensure_index(progress=lambda i, n: typer.echo(f"  [{i}/{n}]") if i % 1000 == 0 else None)
    typer.secho(f"Font index ready: {len(idx.faces)} faces.", fg="green")


@fonts_app.command("uninstall")
def fonts_uninstall() -> None:
    """Remove the fonts ReelForge installed for this user (only those)."""
    setup_logging()
    from . import fontlib

    typer.secho(f"Removed {fontlib.uninstall_library()} font files.", fg="green")


@fonts_app.command("status")
def fonts_status() -> None:
    """How many library fonts are installed, and how many faces the matcher can try."""
    setup_logging(logging.WARNING)
    from . import fontlib

    faces = fontlib.candidates()
    typer.echo(f"  installed library fonts: {fontlib.installed_library_count()}")
    typer.echo(f"  faces tried when matching: {len(faces)} ("
               f"{sum(f.source == 'google' for f in faces)} Google Fonts, "
               f"{sum(f.source == 'library' for f in faces)} library, "
               f"{sum(f.source == 'custom' for f in faces)} custom, "
               f"{sum(f.source == 'system' for f in faces)} installed on this computer)")
    typer.echo(f"  custom fonts folder: {fontlib.custom_dir()}")


@models_app.command("list")
def models_list() -> None:
    """Show model cache status."""
    setup_logging(logging.WARNING)
    from .modelstore import specs

    for s in specs():
        typer.echo(f"  {s.label:<52} {s.approx_mb:8.0f} MB  {'cached' if s.is_cached() else 'missing'}")


def _open(path: Path) -> None:
    import os
    import subprocess

    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    else:
        subprocess.run(["xdg-open", str(path)], check=False)


if __name__ == "__main__":
    app()
