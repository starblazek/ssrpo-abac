@echo off
cd /d "%~dp0"
echo Starting ABAC Tickets app at http://127.0.0.1:8000
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
