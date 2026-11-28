@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
echo Installing laughter/music and speaker tools into .venv (large download, can take 10+ minutes)...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check torch panns-inference pyannote.audio >> episodes\stage1_full_install_log.txt 2>&1
echo Running full Stage 1...
".venv\Scripts\python.exe" -u scripts\stage1_full.py > episodes\stage1_full_log.txt 2>&1
type episodes\stage1_full_log.txt
echo.
echo Finished. You can close this window.
pause
