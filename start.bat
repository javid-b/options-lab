@echo off
REM Options Lab - start script (Windows). Requires Python 3.10+ on PATH ("py" launcher or "python").
cd /d "%~dp0backend"
if not exist .venv (
  echo Creating virtual environment...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
if "%PORT%"=="" set PORT=8000
echo Options Lab running at http://127.0.0.1:%PORT%  (close this window to stop)
start "" http://127.0.0.1:%PORT%
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
