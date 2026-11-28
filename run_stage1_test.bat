@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
if not exist episodes mkdir episodes
echo Checking FFmpeg...
where ffmpeg >nul 2>&1 || (echo FFmpeg is not installed. Run: winget install ffmpeg  then try again. & echo FFMPEG_MISSING > episodes\stage1_test_log.txt & pause & exit /b 1)
echo Installing Stage 1 packages into .venv (first time takes a few minutes)...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check requests python-dotenv numpy yt-dlp librosa==0.11.0 > episodes\stage1_install_log.txt 2>&1
echo Running Stage 1 tests (English + 3 Arabic settings)...
".venv\Scripts\python.exe" -u scripts\stage1_tests.py > episodes\stage1_test_log.txt 2>&1
type episodes\stage1_test_log.txt
echo.
echo Finished. You can close this window.
pause
