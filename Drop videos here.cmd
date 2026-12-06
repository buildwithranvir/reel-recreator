@echo off
rem Drag one or more downloaded reel videos (or a folder of them) onto this file to process them.
rem Results go to the "out" folder next to this file. For quicker runs add --mode fast after %* below.
set "RF_DIR=%~dp0"
if "%~1"=="" (echo Drag your downloaded reel video^(s^) onto this file. & pause & exit /b 1)
cd /d "%RF_DIR%"
where uv >nul 2>nul || (echo uv not found. Run setup.ps1 first. & pause & exit /b 1)
uv run --no-sync reelforge run %* --out "%RF_DIR%out" --open
echo.
pause
