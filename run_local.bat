@echo off
cd /d %~dp0
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
python -m pip install -r requirements.txt
set DEV_MODE=1
set ADMIN_KEY=ash-local-admin-change-me
start "ASH API" cmd /k "call .venv\Scripts\activate && set DEV_MODE=1 && set ADMIN_KEY=ash-local-admin-change-me && uvicorn app:app --host 127.0.0.1 --port 8000"
timeout /t 3 >nul
start http://127.0.0.1:8000
