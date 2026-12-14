@echo off
rem LocalChat launcher for Windows. Double-click this file.
rem It starts Ollama and the LocalChat server, then opens the chat in your browser.
title LocalChat
cd /d "%~dp0"
set URL=http://localhost:8000

rem Already running? Just open the page.
curl -s -m 1 %URL%/api/health >nul 2>&1
if %errorlevel%==0 (
  start "" %URL%
  exit /b
)

rem Make sure Ollama is running.
curl -s -m 1 http://127.0.0.1:11434/api/version >nul 2>&1
if not %errorlevel%==0 (
  where ollama >nul 2>&1
  if errorlevel 1 (
    echo LocalChat needs Ollama to run AI models. Opening the download page...
    echo Install it, then double-click LocalChat.bat again.
    start "" https://ollama.com/download
    pause
    exit /b
  )
  start "" /min ollama serve
)

rem First run only: create the Python environment.
if not exist ".venv\Scripts\python.exe" (
  echo First start: setting up LocalChat. This takes about a minute...
  py -3 -m venv .venv >nul 2>&1 || python -m venv .venv
  if not exist ".venv\Scripts\python.exe" (
    echo Python 3 is not installed. Opening the download page...
    echo During installation, tick "Add python.exe to PATH".
    start "" https://www.python.org/downloads/windows/
    pause
    exit /b
  )
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
)

rem Start the server in a minimized window (closing that window stops LocalChat).
start "LocalChat server - close this window to stop" /min ".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000

echo Starting LocalChat...
for /l %%i in (1,1,40) do (
  curl -s -m 1 %URL%/api/health >nul 2>&1 && (
    start "" %URL%
    exit /b
  )
  timeout /t 1 /nobreak >nul
)
echo LocalChat didn't start. Check the minimized "LocalChat server" window for errors.
pause
