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
                  help="Reconstruct an Instagram Reel as an editable Premiere Pro timeline (runs locally).")
models_app = typer.Typer(help="Model weights cache.")
app.add_typer(models_app, name="models")
log = logging.getLogger("reelforge")


def _fail(exc: ReelForgeError) -> None:
    typer.secho(f"\nError: {exc.message}", fg="red", err=True)
    if exc.fix:
        typer.secho(f"Fix:   {exc.fix}", fg="yellow", err=True)
    raise typer.Exit(2)


@app.command()
def run(
    source: str = typer.Argument(..., help="Instagram reel URL or local video path."),
    out: Path = typer.Option(Path("out"), "--out", help="Output root; results go to OUT/<reel_id>/."),
    cookies_from_browser: Optional[str] = typer.Option(None, "--cookies-from-browser",
                                                       help="Browser to read Instagram cookies from (firefox, chrome, edge...)."),
    cookies: Optional[Path] = typer.Option(None, "--cookies", help="Netscape cookies.txt file (alternative)."),
    mode: str = typer.Option("full", "--mode", help="fast | full"),
    inpaint: bool = typer.Option(False, "--inpaint", help="Remove OCR captions with ProPainter (GPU, non-commercial licence)."),
    motion: Optional[bool] = typer.Option(None, "--motion/--no-motion", help="Zoom/pan estimation (default: on in full mode)."),
    apply_motion: bool = typer.Option(False, "--apply-motion", help="Write zoom/pan keyframes into the XML (experimental)."),
    open_folder: bool = typer.Option(False, "--open", help="Open the output folder when done."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Analyse a reel and write the Premiere timeline, stems, captions and report."""
    setup_logging(logging.DEBUG if verbose else logging.INFO)
    if mode not in ("fast", "full"):
        raise typer.BadParameter("--mode must be fast or full")
    if inpaint:
        typer.secho("Note: ProPainter is licensed for non-commercial use only (NTU S-Lab License 1.0).", fg="yellow")
    from .pipeline import RunOptions, run_pipeline

    opts = RunOptions(source=source, out_root=out, mode=mode, browser=cookies_from_browser,
                      cookies_file=str(cookies) if cookies else None, inpaint=inpaint, motion=motion,
                      apply_motion=apply_motion)
    try:
        res = run_pipeline(opts)
    except ReelForgeError as exc:
        _fail(exc)
        return
    stages = res.report["stages"]
    typer.echo("")
    for s in stages:
        colour = {"done": "green", "failed": "red"}.get(s["status"], "bright_black")
        typer.secho(f"  {s['name']:<12} {s['status']:<7} {s['seconds']:6.1f}s  {s['summary']}", fg=colour)
    typer.secho(f"\nDone. Premiere timeline: {res.exports.get('premiere_xml')}", fg="green", bold=True)
    typer.echo(f"Report: {res.out_dir / 'report.md'}")
    if open_folder:
        _open(res.out_dir)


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
    """Check ffmpeg, Python packages, GPU, model cache, Node, Premiere Pro, cookies browser."""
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
