@echo off
rem Double-click: start the Reel Recreator web UI (http://127.0.0.1:8765) and open it in your browser.
cd /d "%~dp0"
where uv >nul 2>nul || (echo uv not found. Run setup.ps1 first. & pause & exit /b 1)
echo Starting Reel Recreator... close this window to stop it.
uv run --no-sync reelforge ui --out "%~dp0out"
if errorlevel 1 pause
