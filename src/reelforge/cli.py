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
